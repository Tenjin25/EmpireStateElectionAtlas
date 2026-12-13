"""Audit 2024 statewide precinct votes allocated to 2024 district lines.

This is a coverage test, not a publishable statewide result. Name matches must
be unique within their county; missing precincts and counties stay unallocated.
"""

import csv
import glob
from collections import defaultdict
from pathlib import Path

from ny_2024_precinct_name_match import build_index, key, match


ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "data" / "reports"
OFFICES = ("President", "U.S. Senate")
PLANS = {
    "congress_2024": "precinct_to_cd119.csv",
    "assembly_2024": "precinct_to_2024_state_house.csv",
    "senate_2022_lines": "precinct_to_2022_state_senate.csv",
}


def write_csv(path, rows, fields):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def largest_remainder(votes, weights):
    exact = {district: votes * weight for district, weight in weights.items()}
    allocated = {district: int(amount) for district, amount in exact.items()}
    remainder = votes - sum(allocated.values())
    for district in sorted(exact, key=lambda d: (-(exact[d] - allocated[d]), d))[:remainder]:
        allocated[district] += 1
    return allocated


def main():
    bridge = defaultdict(lambda: defaultdict(float))
    with (ROOT / "data/crosswalks/current_ed_to_vtd20.csv").open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            ed = key(row["county"]) + "|" + key(row["ed_name"])
            bridge[ed][row["vtd_key"]] += float(row["allocation_weight"])
    name_index = build_index(bridge)

    vote_rows = defaultdict(int)
    source_counties = set()
    source_precincts = defaultdict(set)
    for filename in glob.glob(str(ROOT / "data/openelections-data-ny/2024/counties/*__precinct.csv")):
        with open(filename, newline="", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                if row["office"] not in OFFICES:
                    continue
                county = key(row["county"])
                precinct = key(row["precinct"])
                source_counties.add(county)
                source_precincts[row["office"]].add((county, precinct))
                # Sum fusion ballot lines by candidate before allocating votes.
                vote_rows[row["office"], county, precinct, row["candidate"]] += int(row["votes"].replace(",", ""))

    name_matches = {(county, precinct): match(county, precinct, bridge, name_index)
                    for precincts in source_precincts.values() for county, precinct in precincts}
    by_ed = defaultdict(list)
    for source, (ed, method) in name_matches.items():
        if ed:
            by_ed[ed].append((source, method))
    for ed, sources in by_ed.items():
        if len(sources) > 1:
            # Two distinct source precincts cannot safely share one ED geometry.
            for source, method in sources:
                if method != "exact":
                    name_matches[source] = (None, "source_collision")

    plans = {}
    for plan, filename in PLANS.items():
        mapping = defaultdict(lambda: defaultdict(float))
        with (ROOT / "data/crosswalks" / filename).open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                mapping[row["precinct_key"]][row["district_num"]] += float(row["area_weight"])
        plans[plan] = mapping

    totals = defaultdict(int)
    district_totals = defaultdict(int)
    missing = defaultdict(int)
    matched_names = defaultdict(int)
    matched_precincts = defaultdict(set)
    for (office, county, precinct, candidate), votes in vote_rows.items():
        totals[office, "source"] += votes
        ed, method = name_matches[county, precinct]
        if ed is None:
            missing[office, county, precinct] += votes
            continue
        totals[office, "matched"] += votes
        totals[office, method] += votes
        matched_names[office, county, precinct, ed, method] += votes
        matched_precincts[office, method].add((county, precinct))
        for plan, mapping in plans.items():
            district_weights = defaultdict(float)
            for vtd, ed_weight in bridge[ed].items():
                for district, vtd_weight in mapping[vtd].items():
                    district_weights[district] += ed_weight * vtd_weight
            weight_sum = sum(district_weights.values())
            if not weight_sum:
                raise ValueError(f"No {plan} destination for {ed}")
            normalized = {district: weight / weight_sum for district, weight in district_weights.items()}
            for district, allocated in largest_remainder(votes, normalized).items():
                district_totals[office, plan, district, candidate] += allocated
                totals[office, plan] += allocated

    coverage = []
    for office in OFFICES:
        matched_precinct_count = sum(len(matched_precincts[office, method]) for method in ("exact", "normalized_unique"))
        for plan in PLANS:
            coverage.append({
                "office": office,
                "plan": plan,
                "source_counties": len(source_counties),
                "source_precincts": len(source_precincts[office]),
                "matched_precincts": matched_precinct_count,
                "exact_precincts": len(matched_precincts[office, "exact"]),
                "normalized_precincts": len(matched_precincts[office, "normalized_unique"]),
                "source_votes": totals[office, "source"],
                "matched_votes": totals[office, "matched"],
                "exact_votes": totals[office, "exact"],
                "normalized_votes": totals[office, "normalized_unique"],
                "unmatched_votes": totals[office, "source"] - totals[office, "matched"],
                "allocated_votes": totals[office, plan],
                "vote_coverage": round(totals[office, "matched"] / totals[office, "source"], 6),
            })
            assert totals[office, plan] == totals[office, "matched"]

    REPORT.mkdir(parents=True, exist_ok=True)
    write_csv(REPORT / "ny_2024_statewide_district_aggregation_coverage.csv", coverage, list(coverage[0]))
    rows = [dict(office=office, plan=plan, district=district, candidate=candidate, votes=votes)
            for (office, plan, district, candidate), votes in sorted(district_totals.items())]
    write_csv(REPORT / "ny_2024_statewide_district_aggregation_partial.csv", rows,
              ["office", "plan", "district", "candidate", "votes"])
    missing_rows = [dict(office=office, county=county, precinct=precinct, votes=votes)
                    for (office, county, precinct), votes in sorted(missing.items())]
    write_csv(REPORT / "ny_2024_statewide_district_aggregation_unmatched.csv", missing_rows,
              ["office", "county", "precinct", "votes"])
    matched_rows = [dict(office=office, county=county, precinct=precinct, ed_name=ed.split("|", 1)[1], method=method, votes=votes)
                    for (office, county, precinct, ed, method), votes in sorted(matched_names.items())]
    write_csv(REPORT / "ny_2024_statewide_district_aggregation_matches.csv", matched_rows,
              ["office", "county", "precinct", "ed_name", "method", "votes"])
    for row in coverage:
        print(row)


if __name__ == "__main__":
    main()
