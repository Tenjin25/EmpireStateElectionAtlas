"""Aggregate historical OpenElections CSVs into county-only atlas slices."""

import csv
import json
import re
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from build_ny_block_atlas_slices import result, save


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OE = DATA / "openelections-data-ny"
SOURCES = {
    2000: "20001107__ny__general.csv",
    2002: "20021105__ny__general.csv",
    2004: "20041102__ny__general.csv",
    2006: "20061107__ny__general.csv",
    2014: "20141104__ny__general.csv",
}
# The candidate name determines fusion-line attribution. Party abbreviations
# vary between counties and years, including D/R and full party names.
CONTESTS = {
    2000: {
        "president": ("President", "Gore", "Bush", "Al Gore", "George W. Bush"),
        "us_senate": ("U.S. Senate", "Clinton", "Lazio", "Hillary Clinton", "Rick Lazio"),
    },
    2002: {
        "governor": ("Governor", "McCall", "Pataki", "Carl McCall", "George Pataki"),
        "attorney_general": ("Attorney General", "Spitzer", "Irizarry", "Eliot L. Spitzer", "Dora Irizarry"),
        "comptroller": ("Comptroller", "Hevesi", "Faso", "Alan G. Hevesi", "John Faso"),
    },
    2004: {
        "president": ("President", "Kerry", "Bush", "John Kerry", "George W. Bush"),
        "us_senate": ("U.S. Senate", "Schumer", "Mills", "Charles E. Schumer", "Howard Mills"),
    },
    2006: {
        "governor": ("Governor", "Spitzer", "Faso", "Eliot Spitzer", "John Faso"),
        "us_senate": ("U.S. Senate", "Clinton", "Spencer", "Hillary Rodham Clinton", "John Spencer"),
        "attorney_general": ("Attorney General", "Cuomo", "Pirro", "Andrew M. Cuomo", "Jeanine Pirro"),
        "comptroller": ("Comptroller", "Hevesi", "Callaghan", "Alan G. Hevesi", "J. Christopher Callaghan"),
    },
    2014: {
        "governor": ("Governor", "Cuomo", "Astorino", "Andrew M. Cuomo", "Rob Astorino"),
        "attorney_general": ("Attorney General", "Schneiderman", "Cahill", "Eric T. Schneiderman", "John Cahill"),
        "comptroller": ("Comptroller", "DiNapoli", "Antonacci", "Thomas P. DiNapoli", "Robert Antonacci"),
    },
}
COUNTY_ALIASES = {
    "CHAUTAUGUA": "CHAUTAUQUA", "GENESSEE": "GENESEE", "NEWYORK": "NEW YORK",
    "ST LAWRENCE": "ST. LAWRENCE", "ST.LAWRENCE": "ST. LAWRENCE",
}
INVALID_CANDIDATE = re.compile(
    r"BLANK|VOID|SCATTER|TOTAL|BALLOTS? CAST|REGISTERED|VOTER REGISTRATION|"
    r"OVER.?VOTE|UNDER.?VOTE|PUBLIC COUNTER|MACHINE TURNOUT|ABSENTEE|"
    r"AFFIDAVIT|FEDERAL|^BVS$|^Z$", re.I)
NAME_ALIASES = {"DINAPOLI": ("DINAPOLI", "DI NAPOLI", "DENAPOLI"),
                "ANTONACCI": ("ANTONACCI", "ANTONACI"),
                "ASTORINO": ("ASTORINO", "ASTRONIO"),
                "SCHNEIDERMAN": ("SCHNEIDERMAN", "SCNEIDERMAN", "SCHNEIDERMEN")}


def normalize_county(raw, valid):
    name = re.sub(r"\s+", " ", (raw or "").strip().upper())
    name = COUNTY_ALIASES.get(name, name)
    return name if name in valid else None


def matches(name, surname):
    name = re.sub(r"[^A-Z ]", " ", name.upper())
    name = re.sub(r"\s+", " ", name).strip()
    return any(re.search(r"\b" + re.escape(alias) + r"\b", name)
               for alias in NAME_ALIASES.get(surname.upper(), (surname.upper(),)))


def main():
    canonical = json.loads((DATA / "contests/president_2024.json").read_text(encoding="utf-8"))["county_totals"]
    valid = set(canonical)
    audit = []
    entries = []
    for year, filename in SOURCES.items():
        source = OE / str(year) / filename
        offices = {spec[0]: contest for contest, spec in CONTESTS[year].items()}
        by_contest = defaultdict(lambda: defaultdict(Counter))
        skipped_unknown = Counter()
        skipped_invalid = Counter()
        skipped_non_numeric = Counter()
        skipped_anomaly = Counter()
        unclassified = Counter()
        with source.open(newline="", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                contest = offices.get((row.get("office") or "").strip())
                if not contest:
                    continue
                county = normalize_county(row.get("county"), valid)
                if not county:
                    skipped_unknown[contest] += 1
                    continue
                candidate = (row.get("candidate") or "").strip()
                party = (row.get("party") or "").strip()
                if INVALID_CANDIDATE.search(candidate) or INVALID_CANDIDATE.search(party):
                    skipped_invalid[contest] += 1
                    continue
                raw_votes = (row.get("votes") or row.get("vote") or "").replace(",", "").strip()
                if not raw_votes:
                    continue
                try:
                    decimal_votes = Decimal(raw_votes)
                except Exception:
                    skipped_non_numeric[contest] += 1
                    continue
                if decimal_votes != decimal_votes.to_integral_value():
                    raise ValueError(f"Fractional votes in {source}: {row}")
                votes = int(decimal_votes)
                if votes < 0:
                    raise ValueError(f"Negative votes in {source}: {row}")
                if year == 2004 and contest == "president" and party.upper() == "WRITE-IN" and votes > 10000:
                    # Richmond contains a 160,806-vote "Michael Halpin" row,
                    # far beyond a plausible individual write-in count.
                    skipped_anomaly[contest] += 1
                    continue
                _, dem_surname, rep_surname, _, _ = CONTESTS[year][contest]
                if matches(candidate, dem_surname):
                    category = "dem"
                elif matches(candidate, rep_surname):
                    category = "rep"
                else:
                    category = "other"
                    if votes:
                        unclassified[contest] += votes
                by_contest[contest][county][category] += votes

        for contest, (_, _, _, dem_name, rep_name) in CONTESTS[year].items():
            counties = by_contest[contest]
            if not counties:
                continue
            totals = Counter()
            for counts in counties.values():
                totals.update(counts)
            county_totals = {county: result(counts["dem"], counts["rep"], counts["other"], dem_name, rep_name)
                             for county, counts in sorted(counties.items())}
            rows = [dict(year=year, county=county,
                         **result(counts["dem"], counts["rep"], counts["other"], dem_name, rep_name))
                    for county, counts in sorted(counties.items())]
            if sum(item["total_votes"] for item in rows) != sum(totals.values()):
                raise ValueError(f"County reconciliation failed: {contest} {year}")
            scope = "statewide" if len(counties) == len(valid) else "partial"
            meta = dict(source=f"OpenElections NY {year} general election CSV",
                        input_csv=str(source.relative_to(ROOT)).replace("\\", "/"),
                        method="candidate-name fusion aggregation from county rows",
                        rows_geography="county", geographic_coverage=scope,
                        source_counties=len(counties), possible_counties=len(valid),
                        dem_total=totals["dem"], rep_total=totals["rep"],
                        other_total=totals["other"], total_votes=sum(totals.values()),
                        major_party_contested=True,
                        coverage_basis="counties with rows in this OpenElections CSV; not certified statewide totals")
            output = f"{contest}_{year}.json"
            save(DATA / "contests" / output,
                 dict(year=year, contest_type=contest, meta=meta,
                      county_totals=county_totals, rows=rows))
            entries.append(dict(year=year, contest_type=contest, file=output,
                                rows=len(rows), geography="county", coverage=scope,
                                source_type="openelections_county", dem_total=totals["dem"],
                                rep_total=totals["rep"], major_party_contested=True))
            audit.append(dict(year=year, contest=contest, counties=len(counties), possible_counties=len(valid),
                              dem_votes=totals["dem"], rep_votes=totals["rep"],
                              other_votes=totals["other"], total_votes=sum(totals.values()),
                              skipped_unknown_county_rows=skipped_unknown[contest],
                              skipped_counter_rows=skipped_invalid[contest],
                              skipped_non_numeric_rows=skipped_non_numeric[contest],
                              skipped_anomaly_rows=skipped_anomaly[contest],
                              third_party_and_unclassified_votes=unclassified[contest],
                              input_csv=meta["input_csv"]))
            print(year, contest, len(counties), "counties", sum(totals.values()), "votes")

    manifest = DATA / "contests/manifest.json"
    old = json.loads(manifest.read_text(encoding="utf-8"))["files"]
    merged = [entry for entry in old if entry.get("source_type") != "openelections_county"] + entries
    merged.sort(key=lambda entry: (entry["year"], entry["contest_type"]))
    save(manifest, {"files": merged})
    report = DATA / "reports/ny_openelections_historical_coverage.csv"
    with report.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(audit[0]))
        writer.writeheader()
        writer.writerows(audit)
    print("built", len(entries), "county-only slices; report:", report)


if __name__ == "__main__":
    main()
