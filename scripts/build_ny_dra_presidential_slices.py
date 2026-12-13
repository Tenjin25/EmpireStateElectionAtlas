"""Build 2008 and 2012 presidential VTD and district slices from DRA."""

import csv
import io
import json
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from build_ny_block_atlas_slices import result, save
from build_ny_2022_precinct_atlas_slices import allocate


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
ARCHIVE = DATA / "dra_election_data_ny_v08.zip"
PLANS = {
    "2022": {"congressional": "precinct_to_cd118.csv",
             "state_house": "precinct_to_2022_state_house.csv",
             "state_senate": "precinct_to_2022_state_senate.csv"},
    "2024": {"congressional": "precinct_to_cd119.csv",
             "state_house": "precinct_to_2024_state_house.csv"},
}
CANDIDATES = {
    2008: ("Barack Obama", "John McCain"),
    2012: ("Barack Obama", "Mitt Romney"),
}


def district_bridges():
    keys = {}
    bridges = {}
    for lines, scopes in PLANS.items():
        for scope, name in scopes.items():
            bridge = defaultdict(lambda: defaultdict(float))
            with (DATA / "crosswalks" / name).open(newline="", encoding="utf-8") as handle:
                for row in csv.DictReader(handle):
                    geoid = row["vtd_geoid20"]
                    key = row["precinct_key"]
                    if geoid in keys and keys[geoid] != key:
                        raise ValueError(f"Inconsistent VTD label: {geoid}")
                    keys[geoid] = key
                    bridge[geoid][str(int(row["district"]))] += float(row["area_weight"])
            bridges[lines, scope] = bridge
    return keys, bridges


def merge_manifest(path, additions):
    old = json.loads(path.read_text(encoding="utf-8"))["files"] if path.exists() else []
    replaced = {(item["year"], item["contest_type"], item.get("scope")) for item in additions}
    kept = [item for item in old if (item["year"], item["contest_type"], item.get("scope")) not in replaced]
    merged = sorted(kept + additions, key=lambda item: (item["year"], item["contest_type"], item.get("scope", "")))
    save(path, {"files": merged})


def main():
    keys, bridges = district_bridges()
    by_vtd = {year: {} for year in CANDIDATES}
    with zipfile.ZipFile(ARCHIVE) as archive:
        with archive.open("election_data_NY.v08.csv") as raw:
            for row in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig", newline="")):
                geoid = row["GEOID20"]
                if geoid not in keys:
                    raise ValueError(f"Unmapped source VTD: {geoid}")
                for year in CANDIDATES:
                    prefix = f"E_{year % 100:02d}_PRES_"
                    dem = int(row[prefix + "Dem"])
                    rep = int(row[prefix + "Rep"])
                    total = int(row[prefix + "Total"])
                    other = total - dem - rep
                    if min(dem, rep, other) < 0 or geoid in by_vtd[year]:
                        raise ValueError(f"Invalid or duplicate VTD: {year} {geoid}")
                    by_vtd[year][geoid] = Counter(dem=dem, rep=rep, other=other)

    contest_entries = []
    district_entries = {lines: [] for lines in PLANS}
    for year, (dem_name, rep_name) in CANDIDATES.items():
        by_county = defaultdict(Counter)
        for geoid, counts in by_vtd[year].items():
            by_county[keys[geoid].split(" - ", 1)[0]].update(counts)
        totals = sum(by_county.values(), Counter())
        if len(by_county) != 62 or len(by_vtd[year]) != 14191:
            raise ValueError(f"Incomplete DRA coverage for {year}")
        common_meta = dict(
            source="Dave's Redistricting New York 2020 VTD election data v08",
            source_url="https://github.com/dra2020/vtd_data/blob/master/2020_VTD/NY/Election_Data_NY.v08.zip",
            input_archive="data/dra_election_data_ny_v08.zip",
            method="direct VTD20 vote aggregation; district votes split by VTD area weights using largest remainders",
            source_vtds=len(by_vtd[year]), source_counties=len(by_county),
            dem_total=totals["dem"], rep_total=totals["rep"], other_total=totals["other"],
            total_votes=sum(totals.values()), major_party_contested=True,
            coverage_basis="DRA source totals; 2012 supplies major-party votes only" if year == 2012 else "all votes in DRA source file; not certified statewide totals",
            spatial_status="2008/2012 results assigned by DRA to 2020 Census VTDs",
            source_license="CC BY-SA 4.0; DRA archive prohibits sale",
        )
        if year == 2012:
            common_meta["vote_coverage"] = "two_party_only"
        rows = [dict(year=year, county=keys[geoid],
                     **result(counts["dem"], counts["rep"], counts["other"], dem_name, rep_name))
                for geoid, counts in sorted(by_vtd[year].items())]
        counties = {county: result(counts["dem"], counts["rep"], counts["other"], dem_name, rep_name)
                    for county, counts in sorted(by_county.items())}
        save(DATA / "contests" / f"president_{year}.json",
             dict(year=year, contest_type="president",
                  meta={**common_meta, "rows_geography": "2020 Census VTD"},
                  county_totals=counties, rows=rows))
        contest_entries.append(dict(year=year, contest_type="president", file=f"president_{year}.json",
                                    rows=len(rows), source_type="dra_vtd20",
                                    **({"vote_coverage": "two_party_only"} if year == 2012 else {}),
                                    dem_total=totals["dem"], rep_total=totals["rep"],
                                    major_party_contested=True))
        for lines, scopes in PLANS.items():
            for scope, name in scopes.items():
                by_district = defaultdict(Counter)
                bridge = bridges[lines, scope]
                for geoid, counts in by_vtd[year].items():
                    weights = bridge.get(geoid)
                    if not weights:
                        raise ValueError(f"No {lines} {scope} bridge: {geoid}")
                    for party in ("dem", "rep", "other"):
                        for district, amount in allocate(counts[party], weights).items():
                            by_district[district][party] += amount
                if sum(by_district.values(), Counter()) != totals:
                    raise ValueError(f"District votes do not reconcile: {year} {lines} {scope}")
                results = {district: result(counts["dem"], counts["rep"], counts["other"],
                                            dem_name, rep_name, district=True)
                           for district, counts in sorted(by_district.items(), key=lambda item: int(item[0]))}
                directory = "district_contests" if lines == "2022" else "district_contests_2024_lines"
                filename = f"{scope}_president_{year}.json"
                save(DATA / directory / filename,
                     dict(year=year, scope=scope, contest_type="president",
                          meta={**common_meta, "district_lines_year": int(lines),
                                "crosswalk": f"data/crosswalks/{name}"},
                          general={"results": results}))
                district_entries[lines].append(dict(year=year, scope=scope,
                                                    contest_type="president", file=filename,
                                                    districts=len(results), source_type="dra_vtd20"))
        print(year, len(rows), "VTDs,", len(counties), "counties,", sum(totals.values()), "votes")
    merge_manifest(DATA / "contests/manifest.json", contest_entries)
    for lines, entries in district_entries.items():
        directory = "district_contests" if lines == "2022" else "district_contests_2024_lines"
        merge_manifest(DATA / directory / "manifest.json", entries)


if __name__ == "__main__":
    main()
