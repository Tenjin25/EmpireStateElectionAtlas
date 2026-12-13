"""Build county-view 2010 contests from official NYSBOE county exports."""

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

from build_ny_block_atlas_slices import result, save


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
SOURCE = DATA / "nyboe_2010"
CONTESTS = {
    "governor": (2086, "list", "Andrew M. Cuomo and Robert Duffy",
                 "Carl P. Paladino and Greg Edwards", "Andrew M. Cuomo", "Carl P. Paladino"),
    "us_senate": (2083, "table", "Charles E. Schumer", "Jay Townsend",
                  "Charles E. Schumer", "Jay Townsend"),
    "us_senate_special": (2238, "table", "Kirsten E. Gillibrand", "Joseph J. DioGuardi",
                          "Kirsten E. Gillibrand", "Joseph J. DioGuardi"),
    "attorney_general": (2084, "table", "Eric T. Schneiderman", "Dan Donovan",
                         "Eric T. Schneiderman", "Dan Donovan"),
    "comptroller": (2085, "table", "Thomas P. DiNapoli", "Harry Wilson",
                    "Thomas P. DiNapoli", "Harry Wilson"),
}
EXCLUDED = {"Blank", "Void", "Total Votes"}


def read_table(path):
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.reader(handle)
        names = next(reader)
        next(reader)  # fusion-party ballot lines
        for row in reader:
            if row[0] != "County":
                continue
            county = row[1].upper()
            counts = Counter()
            for name, votes in zip(names[2:], row[2:]):
                counts[name] += int(votes or 0)
            yield county, counts


def read_list(path):
    by_county = defaultdict(Counter)
    with path.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if row["division_type"] != "County":
                raise ValueError(f"Unexpected division in {path}: {row['division_type']}")
            by_county[row["division_name"].upper()][row["candidate_name"]] += int(row["votes"] or 0)
    return sorted(by_county.items())


def main():
    entries = []
    for contest, (source_id, layout, dem_source, rep_source, dem_name, rep_name) in CONTESTS.items():
        filename = f"{source_id}_{layout}.csv"
        county_rows = list(read_list(SOURCE / filename) if layout == "list" else read_table(SOURCE / filename))
        if len(county_rows) != 62 or len({county for county, _ in county_rows}) != 62:
            raise ValueError(f"Incomplete county coverage: {contest}")
        county_totals = {}
        totals = Counter()
        for county, source_counts in county_rows:
            dem, rep = source_counts[dem_source], source_counts[rep_source]
            others = sum(votes for name, votes in source_counts.items()
                         if name not in {dem_source, rep_source, *EXCLUDED})
            cast = dem + rep + others
            if cast + source_counts["Blank"] + source_counts["Void"] != source_counts["Total Votes"]:
                raise ValueError(f"Ballot count mismatch: {contest} {county}")
            county_totals[county] = result(dem, rep, others, dem_name, rep_name)
            totals.update(dem=dem, rep=rep, other=others)
        output = f"{contest}_2010.json"
        save(DATA / "contests" / output,
             dict(year=2010, contest_type=contest,
                  meta=dict(source="New York State Board of Elections certified 2010 county results",
                            source_url=f"https://results.elections.ny.gov/contest/{source_id}",
                            input_csv=f"data/nyboe_2010/{filename}",
                            method="sum fusion-party ballot lines by candidate; exclude blank and void ballots",
                            source_counties=62, rows_geography="county",
                            spatial_status="county totals only",
                            dem_total=totals["dem"], rep_total=totals["rep"],
                            other_total=totals["other"], total_votes=sum(totals.values()),
                            major_party_contested=True),
                  county_totals=dict(sorted(county_totals.items())),
                  rows=[dict(year=2010, county=county, **item)
                        for county, item in sorted(county_totals.items())]))
        entries.append(dict(year=2010, contest_type=contest, file=output,
                            rows=62, geography="county", coverage="statewide",
                            source_type="nyboe_county", dem_total=totals["dem"],
                            rep_total=totals["rep"], major_party_contested=True))
        print(contest, totals)
    manifest = DATA / "contests/manifest.json"
    old = json.loads(manifest.read_text(encoding="utf-8"))["files"]
    merged = [entry for entry in old if entry.get("source_type") != "nyboe_county"] + entries
    merged.sort(key=lambda entry: (entry["year"], entry["contest_type"]))
    save(manifest, {"files": merged})


if __name__ == "__main__":
    main()
