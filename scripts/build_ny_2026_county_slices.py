"""Build certified 2026 statewide county contests from the NYSBOE workbook."""

import json
import re
from collections import Counter
from pathlib import Path

import openpyxl

from build_ny_block_atlas_slices import result, save


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
SOURCE = DATA / "2026 GE Accessible Results CERTIFIED 12092026.xlsx"
CONTESTS = {
    "Governor": "governor",
    "Attorney General": "attorney_general",
    "Comptroller": "comptroller",
}
SPECIAL = {"Blank", "Void", "Scattering", "Total Votes by County"}
CANDIDATE = re.compile(r"^(.+?)\s*\(([A-Z]+)\)$")


def parse_sheet(sheet):
    rows = list(sheet.values)
    headers = [str(value or "").replace("\n", " ").strip() for value in rows[1]]
    if headers[0] != "County" or headers[-1] != "Total Votes by County":
        raise ValueError(f"Unexpected statewide sheet layout: {sheet.title}")
    candidate_columns = {}
    for index, header in enumerate(headers[1:-1], 1):
        if header in SPECIAL:
            continue
        match = CANDIDATE.match(header)
        if not match:
            raise ValueError(f"Unrecognized candidate heading: {sheet.title} {header}")
        name, party = match.groups()
        name = name.split("/")[0].strip()
        candidate_columns[index] = (name, party)
    if not candidate_columns:
        raise ValueError(f"No candidates in {sheet.title}")
    candidate_parties = {}
    for name, party in candidate_columns.values():
        candidate_parties.setdefault(name, set()).add(party)
    buckets = {name: "dem" if "DEM" in parties else "rep" if "REP" in parties else "other"
               for name, parties in candidate_parties.items()}
    dem_name = next((name for name, bucket in buckets.items() if bucket == "dem"), "")
    rep_name = next((name for name, bucket in buckets.items() if bucket == "rep"), "")
    county_results = {}
    column_totals = [0] * len(headers)
    for row in rows[2:-2]:
        county = str(row[0] or "").strip().removesuffix(" County").upper()
        if not county or county in county_results:
            raise ValueError(f"Invalid or repeated county: {sheet.title} {county}")
        votes = [0] + [int(value or 0) for value in row[1:]]
        for index in range(1, len(headers)):
            column_totals[index] += votes[index]
        counts = Counter()
        for index, (name, _) in candidate_columns.items():
            counts[buckets[name]] += votes[index]
        counts["other"] += votes[headers.index("Scattering")]
        cast = sum(counts.values())
        if cast + votes[headers.index("Blank")] + votes[headers.index("Void")] != votes[-1]:
            raise ValueError(f"Ballot total differs: {sheet.title} {county}")
        county_results[county] = result(counts["dem"], counts["rep"], counts["other"], dem_name, rep_name)
    if len(county_results) != 62:
        raise ValueError(f"Expected 62 counties in {sheet.title}, got {len(county_results)}")
    reported = rows[-2]
    for index in range(1, len(headers)):
        if column_totals[index] != int(reported[index] or 0):
            raise ValueError(f"Statewide party-line total differs: {sheet.title} {headers[index]}")
    totals = Counter()
    for row in county_results.values():
        totals["dem"] += row["dem_votes"]
        totals["rep"] += row["rep_votes"]
        totals["other"] += row["other_votes"]
    return county_results, totals


def main():
    workbook = openpyxl.load_workbook(SOURCE, read_only=True, data_only=True)
    manifest_path = DATA / "contests/manifest.json"
    entries = json.loads(manifest_path.read_text(encoding="utf-8"))["files"]
    entries = [entry for entry in entries if not (entry["year"] == 2026 and entry["contest_type"] in CONTESTS.values())]
    for sheet_name, contest in CONTESTS.items():
        county_results, totals = parse_sheet(workbook[sheet_name])
        common = dict(source="New York State Board of Elections certified November 2026 general election",
                      input_workbook=f"data/{SOURCE.name}",
                      method="direct certified county totals; fusion ballot lines summed by candidate; blank and void ballots excluded",
                      source_counties=62, rows_geography="county", spatial_status="county totals only",
                      dem_total=totals["dem"], rep_total=totals["rep"], other_total=totals["other"],
                      total_votes=sum(totals.values()), major_party_contested=True)
        filename = f"{contest}_2026.json"
        save(DATA / "contests" / filename,
             dict(year=2026, contest_type=contest, meta=common, county_totals=county_results,
                  rows=[dict(year=2026, county=county, **votes)
                        for county, votes in sorted(county_results.items())]))
        entries.append(dict(year=2026, contest_type=contest, file=filename, rows=62,
                            geography="county", coverage="statewide", source_type="nyboe_certified_county",
                            dem_total=totals["dem"], rep_total=totals["rep"], major_party_contested=True))
        print(contest, "62 counties,", sum(totals.values()), "cast votes")
    entries.sort(key=lambda entry: (entry["year"], entry["contest_type"]))
    save(manifest_path, {"files": entries})


if __name__ == "__main__":
    main()
