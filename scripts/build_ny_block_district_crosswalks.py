"""Convert NY Census block-equivalency assignments to NC-style crosswalk CSVs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


@dataclass(frozen=True)
class Plan:
    source: str
    output: str
    field: str
    width: int
    prefix: str
    office: str
    district_type: str
    year: int
    plan_id: str


PLANS = (
    Plan("36_NY_CD118.txt", "block20_to_cd118.csv", "CDFP", 2, "CD", "Congressional District", "congressional", 2022, "ny_cd118_bef"),
    Plan("36_NY_CD119.txt", "block20_to_cd119.csv", "CDFP", 2, "CD", "Congressional District", "congressional", 2024, "ny_cd119_bef"),
    Plan("36_NY_SLDL22.txt", "block20_to_2022_state_house.csv", "SLDLST", 3, "AD", "State Assembly District", "state_house", 2022, "ny_assembly_2022_bef"),
    Plan("36_NY_SLDL24.txt", "block20_to_2024_state_house.csv", "SLDLST", 3, "AD", "State Assembly District", "state_house", 2024, "ny_assembly_2024_bef"),
    Plan("36_NY_SLDU22.txt", "block20_to_2022_state_senate.csv", "SLDUST", 2, "SD", "State Senate District", "state_senate", 2022, "ny_senate_2022_bef"),
)


def build(plan: Plan) -> None:
    source = DATA / plan.source
    raw = pd.read_csv(source, dtype=str, skipinitialspace=True)
    raw.columns = raw.columns.str.strip()
    if not {"GEOID", plan.field}.issubset(raw.columns):
        raise ValueError(f"{source} lacks GEOID or {plan.field}")
    block = raw.GEOID.str.strip()
    district = raw[plan.field].str.strip().str.zfill(plan.width)
    if block.isna().any() or not block.str.fullmatch(r"36\d{13}").all():
        raise ValueError(f"{source} has invalid NY block GEOIDs")
    if district.isna().any() or not district.str.fullmatch(r"\d+").all():
        raise ValueError(f"{source} has invalid district codes")
    if block.duplicated().any():
        raise ValueError(f"{source} has duplicate block GEOIDs")

    out = pd.DataFrame({
        "block_geoid20": block,
        "countyfp20": block.str.slice(2, 5),
        "district": district,
        "district_geoid": "36" + district,
        "district_name": plan.office + " " + district.astype(int).astype(str),
        "district_code": district,
        "district_label": plan.prefix + "-" + district,
        "district_type": plan.district_type,
        "target_year": plan.year,
        "plan_id": plan.plan_id,
        "plan_label": f"New York Census Block Equivalency File, {plan.office} {plan.year}",
        "area_weight": 1.0,
    }).sort_values("block_geoid20")
    path = DATA / "crosswalks" / plan.output
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(path, index=False)
    print(f"{plan.output}: {len(out):,} blocks, {out.district.nunique()} districts", flush=True)


def main() -> None:
    for plan in PLANS:
        build(plan)


if __name__ == "__main__":
    main()
