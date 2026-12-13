"""Build certified 2026 congressional and legislative district contest slices."""

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

import openpyxl

from build_ny_block_atlas_slices import result, save


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
SOURCE = DATA / "2026 GE Accessible Results CERTIFIED 12092026.xlsx"
SCOPES = {"CD": ("congressional", "us_house", 26, "district_contests_2024_lines", 2024),
          "SD": ("state_senate", "state_senate", 63, "district_contests_2024_lines", 2022),
          "AD": ("state_house", "state_house", 150, "district_contests_2024_lines", 2024)}
COUNTY_RE = re.compile(r"(?:Part of )?(.+?)(?: County)?\s+Vote Results", re.I)
CANDIDATE_RE = re.compile(r"^(.+?) \(([A-Z]+)\)$")


def county_name(label):
    match = COUNTY_RE.search(str(label).replace("\n", " ").strip())
    if not match:
        raise ValueError(f"Unknown county column: {label}")
    return match.group(1).strip().upper()


def parse_district(sheet):
    rows = list(sheet.values)
    headings = rows[1]
    if headings[-2:] != ("Total Votes by Party", "Total Votes by Candidate"):
        raise ValueError(f"Unexpected workbook layout: {sheet.title}")
    counties = [county_name(label) for label in headings[1:-2]]
    candidates = defaultdict(lambda: {"parties": set(), "votes": 0})
    expected_candidate_totals = {}
    by_county_candidate = defaultdict(Counter)
    ballot_totals = defaultdict(Counter)
    for row in rows[2:]:
        label = str(row[0] or "").strip()
        if not label:
            continue
        county_votes = [int(value or 0) for value in row[1:-2]]
        supplied_total = int(row[-2] or 0)
        if sum(county_votes) != supplied_total:
            raise ValueError(f"County and district totals differ: {sheet.title} {label}")
        match = CANDIDATE_RE.match(label)
        if match:
            name, party = match.groups()
            candidates[name]["parties"].add(party)
            candidates[name]["votes"] += supplied_total
            for county, votes in zip(counties, county_votes):
                by_county_candidate[county][name] += votes
        elif label in ("Blank", "Void", "Scattering", "Total Votes by County"):
            for county, votes in zip(counties, county_votes):
                ballot_totals[county][label] += votes
        else:
            raise ValueError(f"Unrecognized row: {sheet.title} {label}")
        if match and row[-1] is not None:
            expected_candidate_totals[name] = int(row[-1])
    if not candidates:
        raise ValueError(f"No candidates: {sheet.title}")
    for name, expected in expected_candidate_totals.items():
        if candidates[name]["votes"] != expected:
            raise ValueError(f"Candidate total differs: {sheet.title} {name}")
    for county, totals in ballot_totals.items():
        cast = sum(by_county_candidate[county].values()) + totals["Scattering"]
        if cast + totals["Blank"] + totals["Void"] != totals["Total Votes by County"]:
            raise ValueError(f"Ballot reconciliation failed: {sheet.title} {county}")
    return candidates, by_county_candidate, ballot_totals


def party_bucket(parties):
    if "DEM" in parties:
        return "dem"
    if "REP" in parties:
        return "rep"
    return "other"


def main():
    workbook = openpyxl.load_workbook(SOURCE, read_only=True, data_only=True)
    statewide_entries = []
    for prefix, (scope, contest, expected, out_dir, lines_year) in SCOPES.items():
        district_results = {}
        by_county = defaultdict(Counter)
        district_totals = Counter()
        for number in range(1, expected + 1):
            sheet = workbook[f"{prefix} {number}"]
            candidates, county_candidates, ballot_totals = parse_district(sheet)
            category = {name: party_bucket(info["parties"]) for name, info in candidates.items()}
            ranked = sorted(candidates.items(), key=lambda item: (-item[1]["votes"], item[0]))
            dem_name = next((name for name, info in ranked if category[name] == "dem"), "")
            rep_name = next((name for name, info in ranked if category[name] == "rep"), "")
            counts = Counter()
            for name, info in candidates.items():
                counts[category[name]] += info["votes"]
            counts["other"] += sum(totals["Scattering"] for totals in ballot_totals.values())
            winner_name, winner_info = ranked[0]
            winner_bucket = category[winner_name]
            district_result = result(counts["dem"], counts["rep"], counts["other"], dem_name, rep_name, district=True)
            district_result.update(winner=winner_bucket.upper(), winner_candidate=winner_name,
                                   winner_party=winner_bucket.upper(), winner_votes=winner_info["votes"])
            district_results[str(number)] = district_result
            district_totals.update(counts)
            for county, candidate_votes in county_candidates.items():
                for name, votes in candidate_votes.items():
                    by_county[county][category[name]] += votes
                by_county[county]["other"] += ballot_totals[county]["Scattering"]
        if sum(by_county.values(), Counter()) != district_totals:
            raise ValueError(f"County/district votes differ for {contest}")
        if len(district_results) != expected or len(by_county) != 62:
            raise ValueError(f"Incomplete certified coverage for {contest}")
        common = dict(source="New York State Board of Elections certified November 2026 general election",
                      input_workbook=f"data/{SOURCE.name}", method="direct certified district and county-portion totals; fusion ballot lines summed by candidate",
                      source_districts=expected, source_counties=len(by_county),
                      dem_total=district_totals["dem"], rep_total=district_totals["rep"],
                      other_total=district_totals["other"], total_votes=sum(district_totals.values()),
                      major_party_contested=True, spatial_status="direct district totals; no statewide precinct allocation")
        filename = f"{scope}_{contest}_2026.json"
        payload = dict(year=2026, scope=scope, contest_type=contest,
                       meta={**common, "district_lines_year": lines_year,
                             "district_assignment": "direct 2026 return on latest district lines already used by the map"},
                       general={"results": district_results})
        output_dirs = [out_dir] + (["district_contests"] if scope == "state_senate" else [])
        for directory in output_dirs:
            save(DATA / directory / filename, payload)
            directory_manifest = DATA / directory / "manifest.json"
            old = json.loads(directory_manifest.read_text(encoding="utf-8"))["files"] if directory_manifest.exists() else []
            old = [entry for entry in old if not (entry["year"] == 2026 and entry["contest_type"] == contest and entry["scope"] == scope)]
            old.append(dict(year=2026, scope=scope, contest_type=contest, file=filename,
                            districts=expected, source_type="nyboe_certified_district"))
            old.sort(key=lambda item: (item["year"], item["contest_type"], item["scope"]))
            save(directory_manifest, {"files": old})
        county_totals = {county: result(votes["dem"], votes["rep"], votes["other"], "Democratic candidates", "Republican candidates")
                         for county, votes in sorted(by_county.items())}
        contest_filename = f"{contest}_2026.json"
        save(DATA / "contests" / contest_filename,
             dict(year=2026, contest_type=contest,
                  meta={**common, "rows_geography": "county"}, county_totals=county_totals,
                  rows=[dict(year=2026, county=county, **votes) for county, votes in county_totals.items()]))
        statewide_entries.append(dict(year=2026, contest_type=contest, file=contest_filename,
                                      rows=62, geography="county", coverage="statewide",
                                      source_type="nyboe_certified_district", dem_total=district_totals["dem"],
                                      rep_total=district_totals["rep"], major_party_contested=True))
        print(contest, expected, "districts,", len(by_county), "counties,", sum(district_totals.values()), "votes")
    manifest = DATA / "contests/manifest.json"
    old = json.loads(manifest.read_text(encoding="utf-8"))["files"]
    old = [entry for entry in old if not (entry.get("source_type") == "nyboe_certified_district" and entry.get("year") == 2026)] + statewide_entries
    old.sort(key=lambda item: (item["year"], item["contest_type"]))
    save(manifest, {"files": old})


if __name__ == "__main__":
    main()
