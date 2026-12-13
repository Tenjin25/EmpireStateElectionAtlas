"""Build NY atlas contest slices from RDH 2020-block election archives.

Writes data/contests and district_contests* only. County totals live inside
the contest slices, matching the NC atlas index's active data path.
"""

import csv
import io
import json
import struct
import zipfile
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CONTESTS_BY_YEAR = {
    2016: {
        "president": ("G16PREDCLI", "G16PRERTRU", ("G16PRELJOH", "G16PREGSTE", "G16PREOWRI"),
                      "Hillary Clinton", "Donald J. Trump"),
        "us_senate": ("G16USSDSCH", "G16USSRLON", ("G16USSLMER", "G16USSGWIL", "G16USSOWRI"),
                      "Charles E. Schumer", "Wendy Long"),
    },
    2018: {
        "us_senate": ("G18USSDGIL", "G18USSRFAR", "G18USSOWRI",
                      "Kirsten E. Gillibrand", "Chele Chiavacci Farley"),
        "governor": ("G18GOVDCUO", "G18GOVRMOL", ("G18GOVLSHA", "G18GOVGHAW", "G18GOVSMIN", "G18GOVOWRI"),
                     "Andrew M. Cuomo", "Marc Molinaro"),
        "comptroller": ("G18COMDDIN", "G18COMRTRI", ("G18COMLGAL", "G18COMGDUN", "G18COMOWRI"),
                        "Thomas P. DiNapoli", "Jonathan Trichter"),
        "attorney_general": ("G18ATGDJAM", "G18ATGRWOF", ("G18ATGLGAR", "G18ATGGSUS", "G18ATGOSLI", "G18ATGOWRI"),
                             "Letitia A. James", "Keith Wofford"),
    },
    2020: {
        "president": ("G20PREDBID", "G20PRERTRU", ("G20PRELJOR", "G20PREGHAW", "G20PREIPIE", "G20PREOWRI"),
                      "Joseph R. Biden", "Donald J. Trump"),
    },
    2024: {
        "president": ("G24PREDHAR", "G24PRERTRU", "G24PREOWRI",
                      "Kamala D. Harris", "Donald J. Trump"),
        "us_senate": ("G24USSDGIL", "G24USSRSAP", ("G24USSLSAR", "G24USSOWRI"),
                      "Kirsten E. Gillibrand", "Michael D. Sapraicone"),
        "us_house": ("G24COND", "G24CONR", "G24CONO",
                     "Democratic candidates", "Republican candidates"),
        "state_house": ("G24SLD", "G24SLR", "G24SLO",
                        "Democratic candidates", "Republican candidates"),
        "state_senate": ("G24SUD", "G24SUR", "G24SUO",
                         "Democratic candidates", "Republican candidates"),
    },
}
PLANS = {
    "2022": {
        "congressional": "block20_to_cd118.csv",
        "state_house": "block20_to_2022_state_house.csv",
        "state_senate": "block20_to_2022_state_senate.csv",
    },
    "2024": {
        "congressional": "block20_to_cd119.csv",
        "state_house": "block20_to_2024_state_house.csv",
        "state_senate": "block20_to_2022_state_senate.csv",
    },
}


def read_one_to_one(path, key_col, value_col):
    mapping = {}
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            source = row[key_col]
            if source in mapping:
                raise ValueError(f"Duplicate block in {path}: {source}")
            if "area_weight" in row and Decimal(row["area_weight"]) != 1:
                raise ValueError(f"Split block in {path}: {source}")
            mapping[source] = row[value_col]
    return mapping


def vote(value, geoid):
    amount = Decimal(value or "0")
    if amount < 0:
        raise ValueError(f"Invalid block votes for {geoid}: {value}")
    return amount


def apportion(values, target):
    """Round nonnegative fractions while preserving their integer target."""
    allocated = {name: int(amount) for name, amount in values.items()}
    remaining = target - sum(allocated.values())
    if remaining < 0 or remaining > len(allocated):
        raise ValueError(f"Cannot apportion {target} votes across {len(values)} destinations")
    for name in sorted(values, key=lambda k: (-(values[k] - allocated[k]), k))[:remaining]:
        allocated[name] += 1
    return allocated


def color(margin_pct):
    absolute = abs(margin_pct)
    if absolute < 0.5:
        return "#f7f7f7"
    republican = margin_pct > 0
    for threshold, rep_color, dem_color in (
        (40, "#67000d", "#08306b"), (30, "#a50f15", "#08519c"),
        (20, "#cb181d", "#3182bd"), (10, "#ef3b2c", "#6baed6"),
        (5.5, "#fb6a4a", "#9ecae1"), (1, "#fcae91", "#c6dbef"),
    ):
        if absolute >= threshold:
            return rep_color if republican else dem_color
    return "#fee8c8" if republican else "#e1f5fe"


def result(dem, rep, other, dem_name, rep_name, district=False):
    total = dem + rep + other
    margin = rep - dem
    pct = round(margin / total * 100, 4) if total else 0
    row = dict(dem_votes=dem, rep_votes=rep, other_votes=other, total_votes=total,
               dem_candidate=dem_name, rep_candidate=rep_name, margin=margin,
               margin_pct=pct, winner="REP" if margin > 0 else "DEM" if margin < 0 else "TIE")
    if district:
        row["competitiveness"] = {"color": color(pct)}
    else:
        row["color"] = color(pct)
    return row


def save(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def save_manifest(path, entries):
    """Keep the precinct-sourced 2022 and historical OpenElections entries."""
    old = json.loads(path.read_text(encoding="utf-8"))["files"] if path.exists() else []
    entries = entries + [entry for entry in old
                         if entry["year"] == 2022 or entry.get("source_type") in ("openelections_county", "nyboe_county", "dra_vtd20", "nyboe_certified_district", "nyboe_certified_county")]
    entries.sort(key=lambda entry: (entry["year"], entry["contest_type"], entry.get("scope", "")))
    save(path, {"files": entries})


def archive_rows(year, fields):
    """Stream selected DBF fields, or the supplied 2024 CSV, from its zip."""
    if year == 2024:
        path = ROOT / "data/ny_2024_gen_2020_blocks_csv.zip"
        with zipfile.ZipFile(path) as archive:
            with archive.open("ny_2024_gen_2020_blocks.csv") as raw:
                reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig", newline=""))
                if not fields.issubset(reader.fieldnames):
                    raise ValueError(f"Missing {year} fields: {fields - set(reader.fieldnames)}")
                for row in reader:
                    yield {name: row[name] for name in fields}
        return

    path = ROOT / f"data/ny_{year}_gen_2020_blocks.zip"
    with zipfile.ZipFile(path) as archive:
        name = next(item for item in archive.namelist() if item.lower().endswith(".dbf"))
        with archive.open(name) as raw:
            head = raw.read(32)
            record_count, header_len, record_len = struct.unpack_from("<IHH", head, 4)
            offsets = {}
            offset = 1
            consumed = 32
            while True:
                first = raw.read(1)
                consumed += 1
                if first == b"\r":
                    break
                descriptor = first + raw.read(31)
                consumed += 31
                field = descriptor[:11].split(b"\0")[0].decode("ascii")
                width = descriptor[16]
                offsets[field] = (offset, width)
                offset += width
            missing = fields - set(offsets)
            if missing:
                raise ValueError(f"Missing {year} fields: {missing}")
            if header_len > consumed:
                raw.read(header_len - consumed)
            for _ in range(record_count):
                record = raw.read(record_len)
                if len(record) != record_len:
                    raise ValueError(f"Truncated {year} DBF")
                if record[0:1] == b"*":
                    continue
                yield {field: record[start:start + width].decode("ascii", errors="replace").strip()
                       for field in fields for start, width in (offsets[field],)}


def build_year(year, vtd, district_maps):
    contests = CONTESTS_BY_YEAR[year]
    fields = {"GEOID20", "COUNTYFP"}
    for dem_col, rep_col, other_cols, _, _ in contests.values():
        fields.update((dem_col, rep_col))
        fields.update((other_cols,) if isinstance(other_cols, str) else other_cols)
    source_totals = defaultdict(Counter)
    by_county = defaultdict(lambda: defaultdict(Counter))
    by_vtd = defaultdict(lambda: defaultdict(Counter))
    by_district_county = defaultdict(lambda: defaultdict(Counter))
    counties = set()
    blocks = set()

    for row in archive_rows(year, fields):
        geoid = row["GEOID20"]
        if geoid in blocks:
            raise ValueError(f"Duplicate source block {geoid}")
        blocks.add(geoid)
        precinct = vtd.get(geoid)
        if not precinct:
            raise ValueError(f"No VTD20 for source block {geoid}")
        county = precinct.split(" - ", 1)[0]
        counties.add(county)
        if geoid[2:5] != row["COUNTYFP"].zfill(3):
            raise ValueError(f"County/GEOID mismatch {geoid}")
        for contest, (dem_col, rep_col, other_cols, _, _) in contests.items():
            other_fields = (other_cols,) if isinstance(other_cols, str) else other_cols
            values = (vote(row[dem_col], geoid), vote(row[rep_col], geoid),
                      sum(vote(row[field], geoid) for field in other_fields))
            counts = dict(zip(("dem", "rep", "other"), values))
            source_totals[contest].update(counts)
            by_county[contest][county].update(counts)
            by_vtd[contest][precinct].update(counts)
            for (lines, scope), mapping in district_maps.items():
                district = mapping.get(geoid)
                if district is None:
                    raise ValueError(f"No {lines} {scope} district for {geoid}")
                by_district_county[contest, lines, scope, county][str(int(district))].update(counts)

    # Older RDH block files retain fractional VAP allocations. Round each
    # candidate within county, then use the same county target for VTDs and
    # district plans so every geography reconciles to its county source.
    by_district = defaultdict(lambda: defaultdict(Counter))
    for contest in contests:
        for county, county_counts in by_county[contest].items():
            for party in ("dem", "rep", "other"):
                target = int(county_counts[party].to_integral_value(rounding=ROUND_HALF_UP))
                county_counts[party] = target
                vtd_values = {precinct: counts[party] for precinct, counts in by_vtd[contest].items()
                              if precinct.startswith(county + " - ")}
                for precinct, count in apportion(vtd_values, target).items():
                    by_vtd[contest][precinct][party] = count
                for lines, scopes in PLANS.items():
                    for scope in scopes:
                        district_counts = by_district_county[contest, lines, scope, county]
                        values = {district: counts[party] for district, counts in district_counts.items()}
                        for district, count in apportion(values, target).items():
                            by_district[contest, lines, scope][district][party] += count
        source_totals[contest] = Counter()
        for counts in by_county[contest].values():
            source_totals[contest].update(counts)

    contest_manifest = []
    district_manifests = {lines: [] for lines in PLANS}
    for contest, (_, _, _, dem_name, rep_name) in contests.items():
        totals = source_totals[contest]
        archive_name = f"ny_{year}_gen_2020_blocks_csv.zip" if year == 2024 else f"ny_{year}_gen_2020_blocks.zip"
        method = ("VAP_MOD block allocation and Hamilton rounding in source; direct whole-block aggregation"
                  if year == 2024 else
                  "VAP_MOD block allocation in source; county-preserving largest-remainder rounding to VTDs and districts")
        shared_meta = dict(source=f"Redistricting Data Hub NY {year} general, allocated to 2020 blocks",
                           input_archive=f"data/{archive_name}",
                           method=method,
                           source_counties=len(counties), source_blocks=len(blocks),
                           dem_total=totals["dem"], rep_total=totals["rep"],
                           other_total=totals["other"], total_votes=sum(totals.values()),
                           major_party_contested=True, vote_coverage_pct=100,
                           coverage_basis="all votes in the supplied block file; not certified statewide totals",
                           spatial_status=f"estimated allocation to 2020 blocks from {year} precinct returns")
        if year == 2024:
            shared_meta["official_reconciliation"] = "data/reports/ny_2024_block_vs_certified.csv"
        county_totals = {county: result(counts["dem"], counts["rep"], counts["other"], dem_name, rep_name)
                         for county, counts in sorted(by_county[contest].items())}
        rows = [dict(year=year, county=precinct,
                     **result(counts["dem"], counts["rep"], counts["other"], dem_name, rep_name))
                for precinct, counts in sorted(by_vtd[contest].items())]
        assert sum(r["total_votes"] for r in rows) == shared_meta["total_votes"]
        assert sum(r["total_votes"] for r in county_totals.values()) == shared_meta["total_votes"]
        filename = f"{contest}_{year}.json"
        save(ROOT / "data/contests" / filename,
             dict(year=year, contest_type=contest, meta={**shared_meta, "rows_geography": "2020 Census VTD"},
                  county_totals=county_totals, rows=rows))
        contest_manifest.append(dict(year=year, contest_type=contest, file=filename, rows=len(rows),
                                     dem_total=totals["dem"], rep_total=totals["rep"],
                                     major_party_contested=True))

        for lines, scopes in PLANS.items():
            for scope in scopes:
                own_scope = {"us_house": "congressional", "state_house": "state_house",
                             "state_senate": "state_senate"}.get(contest)
                if own_scope and scope != own_scope:
                    continue
                if year == 2024 and lines == "2022" and contest in ("us_house", "state_house"):
                    continue
                counts_by_district = by_district[contest, lines, scope]
                results = {district: result(counts["dem"], counts["rep"], counts["other"],
                                            dem_name, rep_name, district=True)
                           for district, counts in sorted(counts_by_district.items(), key=lambda x: int(x[0]))}
                assert sum(r["total_votes"] for r in results.values()) == shared_meta["total_votes"]
                name = f"{scope}_{contest}_{year}.json"
                out_dir = "district_contests" if lines == "2022" else "district_contests_2024_lines"
                out_path = ROOT / "data" / out_dir / name
                if out_path.exists():
                    existing = json.loads(out_path.read_text(encoding="utf-8"))
                    if existing.get("meta", {}).get("source", "").startswith("New York State Board of Elections certified"):
                        continue
                save(out_path,
                     dict(year=year, scope=scope, contest_type=contest,
                          meta={**shared_meta, "district_lines_year": 2022 if scope == "state_senate" else int(lines),
                                "crosswalk": f"data/crosswalks/{scopes[scope]}"},
                          general={"results": results}))
                district_manifests[lines].append(dict(year=year, scope=scope, contest_type=contest,
                                                      file=name, districts=len(results)))
    print(year, "built", len(contest_manifest), "contest slices; blocks", len(blocks),
          "counties", len(counties))
    return contest_manifest, district_manifests


def main():
    vtd = read_one_to_one(ROOT / "data/crosswalks/block20_to_vtd20.csv", "block_geoid20", "precinct_id")
    district_maps = {(lines, scope): read_one_to_one(ROOT / "data/crosswalks" / filename,
                                                       "block_geoid20", "district")
                     for lines, scopes in PLANS.items() for scope, filename in scopes.items()}
    all_contests = []
    all_districts = {lines: [] for lines in PLANS}
    for year in sorted(CONTESTS_BY_YEAR):
        contests, districts = build_year(year, vtd, district_maps)
        all_contests.extend(contests)
        for lines, entries in districts.items():
            all_districts[lines].extend(entries)
    save_manifest(ROOT / "data/contests/manifest.json", all_contests)
    for lines, entries in all_districts.items():
        out_dir = "district_contests" if lines == "2022" else "district_contests_2024_lines"
        save_manifest(ROOT / "data" / out_dir / "manifest.json", entries)
    print("total", len(all_contests), "contest slices and",
          sum(map(len, all_districts.values())), "district slices")


if __name__ == "__main__":
    main()
