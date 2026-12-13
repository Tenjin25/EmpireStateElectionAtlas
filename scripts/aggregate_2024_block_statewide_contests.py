"""Aggregate RDH's 2024 NY block-level statewide votes to district lines.

The input archive is already allocated and rounded to 2020 Census blocks. Each
block maps to one district in the Census block equivalency crosswalks, so no
additional vote allocation or precinct-name matching is performed here.
"""

import csv
import io
import zipfile
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "data/ny_2024_gen_2020_blocks_csv.zip"
OUT = ROOT / "data/reports"
PLANS = {
    "congress_2024": "block20_to_cd119.csv",
    "assembly_2024": "block20_to_2024_state_house.csv",
    "senate_2022_lines": "block20_to_2022_state_senate.csv",
}
CONTESTS = {
    "President": {
        "G24PREDHAR": "Kamala D. Harris",
        "G24PRERTRU": "Donald J. Trump",
        "G24PREOWRI": "Other / write-in",
    },
    "U.S. Senate": {
        "G24USSDGIL": "Kirsten E. Gillibrand",
        "G24USSRSAP": "Michael D. Sapraicone",
        "G24USSLSAR": "Diane Sare",
        "G24USSOWRI": "Other / write-in",
    },
    "Proposition 1": {
        "G24PRO1YES": "Yes",
        "G24PRO1NO": "No",
    },
}


def int_votes(value, geoid, field):
    amount = Decimal(value or "0")
    if amount != amount.to_integral_value() or amount < 0:
        raise ValueError(f"Noninteger or negative votes in {geoid} {field}: {value}")
    return int(amount)


def write_csv(path, fields, rows):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def load_plans():
    plans = {}
    for plan, name in PLANS.items():
        by_block = {}
        with (ROOT / "data/crosswalks" / name).open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                geoid = row["block_geoid20"]
                if geoid in by_block or Decimal(row["area_weight"]) != 1:
                    raise ValueError(f"Expected one whole-block district in {plan}: {geoid}")
                by_block[geoid] = str(int(row["district"]))
        plans[plan] = by_block
    return plans


def main():
    plans = load_plans()
    source = Counter()
    allocated = Counter()
    district_votes = Counter()
    missing_votes = Counter()
    missing_blocks = Counter()
    counties = set()
    seen_blocks = set()

    with zipfile.ZipFile(ARCHIVE) as archive:
        with archive.open("ny_2024_gen_2020_blocks.csv") as raw:
            for row in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig", newline="")):
                geoid = row["GEOID20"]
                if geoid in seen_blocks:
                    raise ValueError(f"Repeated source block: {geoid}")
                seen_blocks.add(geoid)
                counties.add(row["COUNTYFP"].zfill(3))
                if geoid[:2] != "36" or geoid[2:5] != row["COUNTYFP"].zfill(3):
                    raise ValueError(f"County/GEOID mismatch: {geoid}")
                votes = {(office, candidate): int_votes(row[field], geoid, field)
                         for office, candidates in CONTESTS.items()
                         for field, candidate in candidates.items()}
                for (office, candidate), count in votes.items():
                    source[office, candidate] += count
                for plan, by_block in plans.items():
                    district = by_block.get(geoid)
                    if district is None:
                        missing_blocks[plan] += 1
                        for (office, candidate), count in votes.items():
                            missing_votes[plan, office, candidate] += count
                        continue
                    for (office, candidate), count in votes.items():
                        district_votes[office, plan, district, candidate] += count
                        allocated[plan, office, candidate] += count

    audit = []
    for office, candidates in CONTESTS.items():
        source_votes = sum(source[office, candidate] for candidate in candidates.values())
        for plan in PLANS:
            output_votes = sum(allocated[plan, office, candidate] for candidate in candidates.values())
            omitted_votes = sum(missing_votes[plan, office, candidate] for candidate in candidates.values())
            assert source_votes == output_votes + omitted_votes
            audit.append(dict(office=office, plan=plan, source_counties=len(counties),
                              source_blocks=len(seen_blocks), missing_blocks=missing_blocks[plan],
                              source_votes=source_votes, allocated_votes=output_votes,
                              missing_votes=omitted_votes,
                              vote_coverage=round(output_votes / source_votes, 8) if source_votes else 0))
    rows = [dict(office=office, plan=plan, district=district, candidate=candidate, votes=votes)
            for (office, plan, district, candidate), votes in sorted(district_votes.items())]
    OUT.mkdir(parents=True, exist_ok=True)
    write_csv(OUT / "ny_2024_block_statewide_district_totals.csv",
              ["office", "plan", "district", "candidate", "votes"], rows)
    write_csv(OUT / "ny_2024_block_statewide_district_audit.csv", list(audit[0]), audit)
    for row in audit:
        print(row)
    print("candidate totals:", dict(source))


if __name__ == "__main__":
    main()
