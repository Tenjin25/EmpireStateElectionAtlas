"""Report NC-style 99.5% county cluster fallback eligibility for NY lines."""

from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
THRESHOLD = 0.995
FILES = (
    "precinct_to_cd118.csv",
    "precinct_to_cd119.csv",
    "precinct_to_2022_state_house.csv",
    "precinct_to_2024_state_house.csv",
    "precinct_to_2022_state_senate.csv",
)


def main() -> None:
    rows = []
    for name in FILES:
        path = ROOT / "data" / "crosswalks" / name
        crosswalk = pd.read_csv(path, dtype={"precinct_key": str, "district_code": str})
        crosswalk["county"] = crosswalk.precinct_key.str.split(" - ", n=1).str[0]
        mass = crosswalk.groupby(["county", "district_code"], as_index=False).area_weight.sum()
        mass["county_share"] = mass.area_weight / mass.groupby("county").area_weight.transform("sum")
        for county, group in mass.groupby("county"):
            top = group.sort_values(["county_share", "district_code"], ascending=[False, True]).iloc[0]
            rows.append({
                "line_set": name.removesuffix(".csv"),
                "county": county,
                "top_district": top.district_code,
                "top_share": top.county_share,
                "district_count": len(group),
                "cluster_fallback_eligible": top.county_share >= THRESHOLD,
                "threshold": THRESHOLD,
            })
    out = pd.DataFrame(rows).sort_values(["line_set", "county"])
    dest = ROOT / "data" / "reports" / "ny_county_cluster_rule.csv"
    dest.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(dest, index=False)
    for line_set, group in out.groupby("line_set"):
        print(f"{line_set}: {group.cluster_fallback_eligible.sum()}/{len(group)} counties meet the 99.5% rule")
    print(dest)


if __name__ == "__main__":
    main()
