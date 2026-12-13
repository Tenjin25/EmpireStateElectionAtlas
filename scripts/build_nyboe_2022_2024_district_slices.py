"""Build direct certified district races from NYSBOE county-detail exports."""

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

from build_ny_block_atlas_slices import result, save


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
SOURCES = {
    2022: DATA / "nyboe_certified/2022_general_county.csv",
    2024: DATA / "nyboe_certified/2024_all_elections_county.csv",
}
OFFICES = {
    "Representative in Congress": ("congressional", "us_house", 26),
    "Member of Assembly": ("state_house", "state_house", 150),
    "State Senator": ("state_senate", "state_senate", 63),
}
SUMMARY_NAMES = {"Scattering", "Blank", "Blank Enrollment", "Void", "Total Votes"}


def upsert_manifest(path, entries):
    old = json.loads(path.read_text(encoding="utf-8"))["files"] if path.exists() else []
    keys = {(e["year"], e["scope"], e["contest_type"]) for e in entries}
    old = [e for e in old if (e["year"], e["scope"], e["contest_type"]) not in keys]
    old.extend(entries)
    old.sort(key=lambda e: (e["year"], e["contest_type"], e["scope"]))
    save(path, {"files": old})


def parse_source(year):
    with SOURCES[year].open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    rows = [r for r in rows if r["election_date"].startswith(f"{year}-11-")
            and r["election_type"] == "General" and r["office_name"] in OFFICES]
    if not rows:
        raise ValueError(f"No general election district races in {SOURCES[year]}")
    if any(r["division_type"] != "County" for r in rows):
        raise ValueError(f"Expected county detail in {SOURCES[year]}")
    return rows


def build_scope(year, office, source_rows):
    scope, contest, expected = OFFICES[office]
    lines_year = 2022 if year == 2022 or scope == "state_senate" else 2024
    rows = [r for r in source_rows if r["office_name"] == office]
    contests = defaultdict(list)
    for row in rows:
        district = int(row["district_name"])
        if not 1 <= district <= expected:
            raise ValueError(f"Unexpected {office} district {district}")
        contests[district].append(row)
    if set(contests) != set(range(1, expected + 1)):
        raise ValueError(f"Missing {office} districts: {set(range(1, expected + 1)) - set(contests)}")

    district_results = {}
    county_totals = defaultdict(Counter)
    statewide = Counter()
    for district, district_rows in sorted(contests.items()):
        candidates = defaultdict(lambda: {"votes": 0, "parties": set(), "winner": False})
        county_candidate_votes = defaultdict(Counter)
        county_summary = defaultdict(Counter)
        for row in district_rows:
            name = row["candidate_name"].strip()
            party = row["candidate_party_name"].strip()
            county = row["division_name"].strip().upper()
            votes = int(row["votes"])
            if name in SUMMARY_NAMES:
                county_summary[county][name] += votes
            elif party:
                candidates[name]["votes"] += votes
                candidates[name]["parties"].add(party)
                candidates[name]["winner"] |= row["is_winner"].lower() == "true"
                county_candidate_votes[county][name] += votes
            else:
                raise ValueError(f"Unclassified source row: {year} {office} {district} {name}")
        if not candidates:
            raise ValueError(f"No candidates: {year} {office} {district}")
        category = {name: "dem" if "Democratic" in item["parties"]
                    else "rep" if "Republican" in item["parties"] else "other"
                    for name, item in candidates.items()}
        ranked = sorted(candidates.items(), key=lambda item: (-item[1]["votes"], item[0]))
        winner_name, winner_item = ranked[0]
        dem_name = next((name for name, _ in ranked if category[name] == "dem"), "")
        rep_name = next((name for name, _ in ranked if category[name] == "rep"), "")
        counts = Counter()
        for name, item in candidates.items():
            counts[category[name]] += item["votes"]
        counts["other"] += sum(s["Scattering"] for s in county_summary.values())
        row = result(counts["dem"], counts["rep"], counts["other"], dem_name, rep_name, district=True)
        row.update(winner=category[winner_name].upper(), winner_candidate=winner_name,
                   winner_party=category[winner_name].upper(), winner_votes=winner_item["votes"])
        district_results[str(district)] = row
        statewide.update(counts)
        for county in set(county_candidate_votes) | set(county_summary):
            summary = county_summary[county]
            cast = sum(county_candidate_votes[county].values()) + summary["Scattering"]
            blanks = summary["Blank"] + summary["Blank Enrollment"]
            if cast + blanks + summary["Void"] != summary["Total Votes"]:
                raise ValueError(f"Ballot total differs: {year} {office} {district} {county}")
            for name, votes in county_candidate_votes[county].items():
                county_totals[county][category[name]] += votes
            county_totals[county]["other"] += summary["Scattering"]
    if len(county_totals) != 62 or sum(county_totals.values(), Counter()) != statewide:
        raise ValueError(f"Incomplete or inconsistent county coverage: {year} {office}")

    common = dict(source="New York State Board of Elections certified general election results",
                  source_url=f"https://results.elections.ny.gov/search?df={year}&dt={year}",
                  input_csv=str(SOURCES[year].relative_to(ROOT)).replace("\\", "/"),
                  method="direct certified district and county-portion totals; fusion ballot lines summed by candidate",
                  source_districts=expected, source_counties=62, dem_total=statewide["dem"],
                  rep_total=statewide["rep"], other_total=statewide["other"],
                  total_votes=sum(statewide.values()), major_party_contested=True,
                  spatial_status="direct district totals; no statewide precinct allocation")
    payload = dict(year=year, scope=scope, contest_type=contest,
                   meta={**common, "district_lines_year": lines_year},
                   general={"results": district_results})
    filename = f"{scope}_{contest}_{year}.json"
    dirs = ["district_contests" if year == 2022 else "district_contests_2024_lines"]
    if year == 2024 and scope == "state_senate":
        dirs.append("district_contests")
    for directory in dirs:
        save(DATA / directory / filename, payload)
        upsert_manifest(DATA / directory / "manifest.json",
                        [dict(year=year, scope=scope, contest_type=contest, file=filename,
                              districts=expected, source_type="nyboe_certified_district")])
    if year == 2022:
        county_rows = {county: result(v["dem"], v["rep"], v["other"],
                                      "Democratic candidates", "Republican candidates")
                       for county, v in sorted(county_totals.items())}
        save(DATA / "contests" / f"{contest}_{year}.json",
             dict(year=year, contest_type=contest,
                  meta={**common, "rows_geography": "county"},
                  county_totals=county_rows,
                  rows=[dict(year=year, county=county, **votes)
                        for county, votes in county_rows.items()]))
        manifest = DATA / "contests/manifest.json"
        old = json.loads(manifest.read_text(encoding="utf-8"))["files"]
        old = [e for e in old if not (e["year"] == year and e["contest_type"] == contest)]
        old.append(dict(year=year, contest_type=contest, file=f"{contest}_{year}.json",
                        rows=62, geography="county", coverage="statewide",
                        source_type="nyboe_certified_district", dem_total=statewide["dem"],
                        rep_total=statewide["rep"], major_party_contested=True))
        old.sort(key=lambda e: (e["year"], e["contest_type"]))
        save(manifest, {"files": old})
    print(year, contest, expected, "districts", sum(statewide.values()), "cast votes")


def main():
    for year in SOURCES:
        rows = parse_source(year)
        for office in OFFICES:
            build_scope(year, office, rows)


if __name__ == "__main__":
    main()
