"""Normalize NYC BOE 2026 general-election ED returns and check certified totals."""

import csv
import json
from collections import defaultdict
from pathlib import Path

from openpyxl import load_workbook


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "2026"
CERTIFIED = ROOT / "data" / "2026 GE Accessible Results CERTIFIED 12092026.xlsx"
COUNTIES = {"Bronx", "Kings", "New York", "Queens", "Richmond"}
OFFICES = {
    "governor": {
        "source": "raw/nyc_governor_ed.csv",
        "sheet": "Governor",
        "certified_columns": {
            "Kathy C. Hochul / Adrienne E. Adams (Democratic)": 1,
            "Bruce A. Blakeman / Todd Hood (Republican)": 2,
            "Bruce A. Blakeman / Todd Hood (Conservative)": 3,
            "Kathy C. Hochul / Adrienne E. Adams (Working Families)": 4,
            "Bruce A. Blakeman / Todd Hood (Vote Affordable)": 5,
        },
    },
    "comptroller": {
        "source": "raw/nyc_comptroller_ed.csv",
        "sheet": "Comptroller",
        "certified_columns": {
            "Thomas P. DiNapoli (Democratic)": 1,
            "Joseph Hernandez (Republican)": 2,
            "Joseph Hernandez (Conservative)": 3,
            "Thomas P. DiNapoli (Working Families)": 4,
        },
    },
}


def load_ed_rows(source, candidate_names):
    eds = {}
    with source.open(newline="", encoding="utf-8-sig") as stream:
        for raw in csv.reader(stream):
            if len(raw) != 22 or raw[:11] != [
                "AD", "ED", "County", "EDAD Status", "Event",
                "Party/Independent Body", "Office/Position Title", "District Key",
                "VoteFor", "Unit Name", "Tally",
            ]:
                raise ValueError(f"Unexpected NYC BOE row in {source}: {raw[:11]}")
            county, status, unit = raw[13], raw[14], raw[20]
            if county not in COUNTIES:
                raise ValueError(f"Unexpected county: {county}")
            votes = int(raw[21].replace(",", ""))
            if votes < 0:
                raise ValueError("Negative vote count")
            if status != "IN-PLAY":
                if votes:
                    raise ValueError("Combined ED has nonzero votes")
                continue
            if unit not in candidate_names and unit != "Scattered":
                continue  # Ballot-method counters are not candidate votes.
            key = (county, raw[11].zfill(2), raw[12].zfill(3))
            choices = eds.setdefault(key, {})
            if unit in choices:
                raise ValueError(f"Duplicate choice {key}: {unit}")
            choices[unit] = votes
    return eds


def main():
    workbook = load_workbook(CERTIFIED, read_only=True, data_only=True)
    report = {
        "election_date": "2026-11-03",
        "county_coverage": "All 62 New York counties",
        "ed_coverage": "NYC five counties only",
        "offices": {},
    }
    county_results = {}
    for office, config in OFFICES.items():
        eds = load_ed_rows(DATA / config["source"], config["certified_columns"])
        certified = {}
        county_records = []
        for row in workbook[config["sheet"]].values:
            label = str(row[0]).strip() if row[0] else ""
            if not label.endswith(" County"):
                continue
            county = label.removesuffix(" County")
            county_records.append({
                "county": county,
                "votes": {name: row[column] for name, column in config["certified_columns"].items()},
            })
            if county in COUNTIES:
                certified[county] = row
        if len(county_records) != 62:
            raise ValueError(f"Expected 62 counties for {office}, got {len(county_records)}")
        county_results[office] = sorted(county_records, key=lambda item: item["county"])
        totals = defaultdict(lambda: defaultdict(int))
        records = []
        for (county, ad, ed), choices in sorted(eds.items()):
            for name in config["certified_columns"]:
                if name not in choices:
                    raise ValueError(f"Missing candidate line {county}/{ad}/{ed}: {name}")
                totals[county][name] += choices[name]
            records.append({"county": county, "ad": ad, "ed": ed, "votes": choices})
        checks = []
        for county in sorted(COUNTIES):
            for name, column in config["certified_columns"].items():
                actual = totals[county][name]
                expected = certified[county][column]
                if actual != expected:
                    raise ValueError(f"{office} {county} {name}: ED sum {actual} != certified {expected}")
                checks.append({"county": county, "choice": name, "votes": actual})
        output = DATA / f"nyc_{office}_ed.json"
        output.write_text(json.dumps({
            "election_date": "2026-11-03", "office": office,
            "coverage": "Bronx, Kings, New York, Queens, Richmond",
            "source": config["source"], "records": records,
        }, separators=(",", ":")), encoding="utf-8")
        report["offices"][office] = {
            "ed_count": len(records), "candidate_line_checks": len(checks),
            "certified_county_count": len(county_records),
            "all_candidate_line_totals_match_certified_county_results": True,
            "by_county": {county: sum(1 for record in records if record["county"] == county)
                          for county in sorted(COUNTIES)},
            "output": output.name,
        }
    (DATA / "ny_county_results.json").write_text(json.dumps({
        "election_date": "2026-11-03", "coverage": "All 62 New York counties",
        "source": "../2026 GE Accessible Results CERTIFIED 12092026.xlsx",
        "offices": county_results,
    }, separators=(",", ":")), encoding="utf-8")
    (DATA / "coverage.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
