"""Build 2022 NY atlas slices from RDH precinct returns and spatial bridges."""

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

import pyogrio

from build_ny_block_atlas_slices import color, result, save


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
SOURCE = "zip://" + (DATA / "ny_2022_gen_prec.zip").resolve().as_posix() + "!ny_2022_gen_prec/ny_2022_gen_prec.shp"
CONTESTS = {
    "governor": ("G22GOVDHOC", "G22GOVRZEL", ("G22GOVOWRI",), "Kathy C. Hochul", "Lee Zeldin"),
    "us_senate": ("G22USSDSCH", "G22USSRPIN", ("G22USSLSAR", "G22USSOWRI"), "Charles E. Schumer", "Joe Pinion"),
    "attorney_general": ("G22ATGDJAM", "G22ATGRHEN", ("G22ATGOWRI",), "Letitia A. James", "Michael Henry"),
    "comptroller": ("G22COMDDIN", "G22COMRROD", ("G22COMOWRI",), "Thomas P. DiNapoli", "Paul Rodriguez"),
}
DIRECT_DISTRICTS = {
    "congressional": "CONG_DIST",
    "state_house": "SLDL_DIST",
    "state_senate": "SLDU_DIST",
}
NEW_DISTRICTS = {
    "congressional": "precinct_to_cd119.csv",
    "state_house": "precinct_to_2024_state_house.csv",
}


def allocate(total, weights):
    """Split integer precinct votes using largest remainders."""
    if not weights:
        if total:
            raise ValueError("Votes have no spatial destination")
        return {}
    denominator = sum(weights.values())
    if denominator <= 0:
        raise ValueError("Nonpositive allocation weights")
    exact = {key: total * weight / denominator for key, weight in weights.items()}
    counts = {key: int(value) for key, value in exact.items()}
    remaining = total - sum(counts.values())
    for key in sorted(exact, key=lambda k: (-(exact[k] - counts[k]), k))[:remaining]:
        counts[key] += 1
    return counts


def read_bridge():
    bridge = defaultdict(dict)
    with (DATA / "crosswalks/ny_2022_precinct_to_vtd20.csv").open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            bridge[row["source_id"]][row["vtd_key"]] = float(row["allocation_weight"])
    return bridge


def read_new_districts(filename):
    by_vtd = defaultdict(dict)
    with (DATA / "crosswalks" / filename).open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            key = row["precinct_key"]
            district = str(int(row["district"]))
            by_vtd[key][district] = by_vtd[key].get(district, 0) + float(row["area_weight"])
    return by_vtd


def merged_manifest(path, new_entries):
    old = json.loads(path.read_text(encoding="utf-8"))["files"] if path.exists() else []
    entries = [entry for entry in old if entry["year"] != 2022 or entry.get("source_type") == "nyboe_certified_district"] + new_entries
    entries.sort(key=lambda entry: (entry["year"], entry["contest_type"], entry.get("scope", "")))
    save(path, {"files": entries})


def main():
    fields = {"UNIQUE_ID", "COUNTYFP", *DIRECT_DISTRICTS.values()}
    for dem, rep, others, _, _ in CONTESTS.values():
        fields.update((dem, rep, *others))
    source = pyogrio.read_dataframe(SOURCE, columns=sorted(fields), read_geometry=False)
    if source.UNIQUE_ID.duplicated().any():
        raise ValueError("Duplicate 2022 source precinct")
    bridge = read_bridge()
    new_districts = {scope: read_new_districts(filename) for scope, filename in NEW_DISTRICTS.items()}
    by_county = defaultdict(lambda: defaultdict(Counter))
    by_vtd = defaultdict(lambda: defaultdict(Counter))
    by_district = defaultdict(lambda: defaultdict(Counter))
    missing = []

    for row in source.itertuples(index=False):
        precinct = row.UNIQUE_ID
        county_code = row.COUNTYFP
        weights = bridge.get(precinct, {})
        if not weights:
            missing.append(precinct)
        county = next((key.split(" - ", 1)[0] for key in weights), None)
        if county is None:
            # A source precinct without geometry can be omitted only if every
            # selected statewide contest has zero votes there.
            if any(int(getattr(row, col) or 0) for col in fields if col.startswith("G22")):
                raise ValueError(f"Unmapped precinct has votes: {precinct}")
            continue
        if int(county_code) != int(precinct.split("-:-", 1)[0]):
            raise ValueError(f"Source precinct/county mismatch: {precinct}")
        destination_weights = {}
        for scope, vtd_map in new_districts.items():
            weights_by_district = defaultdict(float)
            for vtd, vtd_weight in weights.items():
                destinations = vtd_map.get(vtd)
                if not destinations:
                    raise ValueError(f"No 2024 {scope} district for {vtd}")
                for district, district_weight in destinations.items():
                    weights_by_district[district] += vtd_weight * district_weight
            destination_weights[scope] = weights_by_district

        for contest, (dem_col, rep_col, other_cols, _, _) in CONTESTS.items():
            votes = {"dem": int(getattr(row, dem_col) or 0),
                     "rep": int(getattr(row, rep_col) or 0),
                     "other": sum(int(getattr(row, col) or 0) for col in other_cols)}
            if min(votes.values()) < 0:
                raise ValueError(f"Negative votes: {precinct}")
            by_county[contest][county].update(votes)
            for party, amount in votes.items():
                for vtd, count in allocate(amount, weights).items():
                    by_vtd[contest][vtd][party] += count
                for scope, field in DIRECT_DISTRICTS.items():
                    district = str(int(getattr(row, field)))
                    by_district[contest, "2022", scope][district][party] += amount
                for scope, district_weights in destination_weights.items():
                    for district, count in allocate(amount, district_weights).items():
                        by_district[contest, "2024", scope][district][party] += count

    contest_entries = []
    district_entries = {"2022": [], "2024": []}
    for contest, (_, _, _, dem_name, rep_name) in CONTESTS.items():
        county_totals = {county: result(counts["dem"], counts["rep"], counts["other"], dem_name, rep_name)
                         for county, counts in sorted(by_county[contest].items())}
        totals = Counter()
        for counts in by_county[contest].values():
            totals.update(counts)
        meta = dict(source="Redistricting Data Hub NY 2022 general precinct returns",
                    input_archive="data/ny_2022_gen_prec.zip",
                    method="direct precinct return aggregation; precinct-to-VTD20 area split with 1% overlap rule and largest-remainder vote allocation",
                    source_precincts=len(source), mapped_precincts=len(source) - len(missing),
                    source_counties=len(by_county[contest]), dem_total=totals["dem"],
                    rep_total=totals["rep"], other_total=totals["other"],
                    total_votes=sum(totals.values()), major_party_contested=True,
                    vote_coverage_pct=100,
                    coverage_basis="all votes in the supplied precinct file; not certified statewide totals",
                    spatial_status="2022 precinct returns directly reported; VTD20 assignments estimated by area")
        rows = [dict(year=2022, county=vtd,
                     **result(counts["dem"], counts["rep"], counts["other"], dem_name, rep_name))
                for vtd, counts in sorted(by_vtd[contest].items())]
        if sum(item["total_votes"] for item in rows) != meta["total_votes"]:
            raise ValueError(f"VTD totals disagree for {contest}")
        filename = f"{contest}_2022.json"
        save(DATA / "contests" / filename,
             dict(year=2022, contest_type=contest,
                  meta={**meta, "rows_geography": "2020 Census VTD", "crosswalk": "data/crosswalks/ny_2022_precinct_to_vtd20.csv"},
                  county_totals=county_totals, rows=rows))
        contest_entries.append(dict(year=2022, contest_type=contest, file=filename,
                                    rows=len(rows), dem_total=totals["dem"], rep_total=totals["rep"],
                                    major_party_contested=True))
        for lines, scopes in (("2022", DIRECT_DISTRICTS), ("2024", NEW_DISTRICTS)):
            for scope in scopes:
                counts = by_district[contest, lines, scope]
                results = {district: result(votes["dem"], votes["rep"], votes["other"],
                                            dem_name, rep_name, district=True)
                           for district, votes in sorted(counts.items(), key=lambda pair: int(pair[0]))}
                if sum(item["total_votes"] for item in results.values()) != meta["total_votes"]:
                    raise ValueError(f"District totals disagree for {contest} {lines} {scope}")
                out_dir = "district_contests" if lines == "2022" else "district_contests_2024_lines"
                district_file = f"{scope}_{contest}_2022.json"
                district_meta = {**meta, "district_lines_year": int(lines),
                                 "district_assignment": "direct source precinct field" if lines == "2022" else "estimated through VTD20 area bridges"}
                if lines == "2024":
                    district_meta["crosswalk"] = f"data/crosswalks/{NEW_DISTRICTS[scope]}"
                save(DATA / out_dir / district_file,
                     dict(year=2022, scope=scope, contest_type=contest,
                          meta=district_meta, general={"results": results}))
                district_entries[lines].append(dict(year=2022, scope=scope,
                                                    contest_type=contest, file=district_file,
                                                    districts=len(results)))
    merged_manifest(DATA / "contests/manifest.json", contest_entries)
    for lines, entries in district_entries.items():
        out_dir = "district_contests" if lines == "2022" else "district_contests_2024_lines"
        merged_manifest(DATA / out_dir / "manifest.json", entries)
    print("built", len(contest_entries), "2022 contest slices and",
          sum(map(len, district_entries.values())), "district slices;",
          len(missing), "unmapped zero-vote precincts:", missing)


if __name__ == "__main__":
    main()
