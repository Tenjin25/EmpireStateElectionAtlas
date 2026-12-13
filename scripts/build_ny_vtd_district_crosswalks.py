"""Build area-weighted NY VTD20-to-district CSVs in the NC atlas format."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
TARGET_CRS = "EPSG:5070"
MIN_AREA_WEIGHT = 0.001  # Match NC's precinct-to-district split rule: drop <0.1% slivers.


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
    Plan("tl_2022_36_cd118.zip", "precinct_to_cd118.csv", "CD118FP", 2, "CD", "Congressional District", "congressional", 2022, "ny_cd118"),
    Plan("tl_2024_36_cd119.zip", "precinct_to_cd119.csv", "CD119FP", 2, "CD", "Congressional District", "congressional", 2024, "ny_cd119"),
    Plan("tl_2022_36_sldl.zip", "precinct_to_2022_state_house.csv", "SLDLST", 3, "AD", "State Assembly District", "state_house", 2022, "ny_assembly_2022"),
    Plan("tl_2024_36_sldl.zip", "precinct_to_2024_state_house.csv", "SLDLST", 3, "AD", "State Assembly District", "state_house", 2024, "ny_assembly_2024"),
    Plan("tl_2022_36_sldu.zip", "precinct_to_2022_state_senate.csv", "SLDUST", 2, "SD", "State Senate District", "state_senate", 2022, "ny_senate_2022"),
)


def read_zip(name: str) -> gpd.GeoDataFrame:
    path = DATA / name
    if not path.exists():
        raise FileNotFoundError(path)
    return gpd.read_file("zip://" + path.resolve().as_posix())


def load_vtds() -> gpd.GeoDataFrame:
    counties = read_zip("tl_2020_36_county20.zip")
    county_by_fips = dict(zip(counties.COUNTYFP20, counties.NAME20))
    vtd = read_zip("tl_2020_36_vtd20.zip")
    required = {"GEOID20", "COUNTYFP20", "VTDST20", "NAME20"}
    if not required.issubset(vtd.columns):
        raise ValueError(f"VTD shapefile lacks {sorted(required - set(vtd.columns))}")
    vtd = vtd[["GEOID20", "COUNTYFP20", "VTDST20", "NAME20", "geometry"]].copy()
    vtd["county_name"] = vtd.COUNTYFP20.map(county_by_fips)
    if vtd.county_name.isna().any():
        raise ValueError("VTDs have county FIPS values absent from the NY county file")
    vtd["precinct_key"] = vtd.county_name.str.upper() + " - " + vtd.VTDST20.str.upper()
    if vtd.precinct_key.duplicated().any():
        raise ValueError("Duplicate NY VTD precinct keys")
    vtd = vtd.to_crs(TARGET_CRS)
    vtd["precinct_area_m2"] = vtd.geometry.area
    return vtd


def build(vtd: gpd.GeoDataFrame, plan: Plan) -> None:
    districts = read_zip(plan.source)
    if plan.field not in districts:
        raise ValueError(f"{plan.source} lacks {plan.field}")
    name_field = "NAMELSAD20" if "NAMELSAD20" in districts else "NAMELSAD"
    geoid_field = "GEOID20" if "GEOID20" in districts else "GEOID"
    districts = districts[[plan.field, name_field, geoid_field, "geometry"]].copy()
    districts = districts.rename(columns={plan.field: "district_code", name_field: "district_name", geoid_field: "district_geoid"})
    districts = districts.to_crs(TARGET_CRS)

    overlap = gpd.overlay(vtd, districts, how="intersection", keep_geom_type=False)
    overlap["intersect_area_m2"] = overlap.geometry.area
    overlap = overlap[overlap.intersect_area_m2 > 0].copy()
    overlap = overlap[(overlap.intersect_area_m2 / overlap.precinct_area_m2) >= MIN_AREA_WEIGHT].copy()
    overlap["district_code"] = overlap.district_code.astype(str).str.zfill(plan.width)
    grouped = overlap.groupby(["precinct_key", "district_code"], as_index=False).agg(
        intersect_area_m2=("intersect_area_m2", "sum"),
        precinct_area_m2=("precinct_area_m2", "first"),
        district_geoid=("district_geoid", "first"),
        district_name=("district_name", "first"),
        vtd_geoid20=("GEOID20", "first"),
        countyfp20=("COUNTYFP20", "first"),
        vtdst20=("VTDST20", "first"),
        vtd_name20=("NAME20", "first"),
    )
    grouped["area_weight"] = grouped.intersect_area_m2 / grouped.groupby("precinct_key").intersect_area_m2.transform("sum")
    grouped["district_num"] = grouped.district_code.astype(int)
    grouped["district"] = grouped.district_code
    grouped["district_label"] = plan.prefix + "-" + grouped.district_code
    grouped["district_name"] = plan.office + " " + grouped.district_num.astype(str)
    grouped["district_type"] = plan.district_type
    grouped["target_year"] = plan.year
    grouped["plan_id"] = plan.plan_id
    grouped["plan_label"] = f"New York {plan.office} lines, {plan.year} (VTD20 area weighted)"
    columns = [
        "precinct_key", "district", "district_geoid", "district_name", "intersect_area_m2",
        "precinct_area_m2", "area_weight", "district_num", "district_code", "district_label",
        "district_type", "target_year", "plan_id", "plan_label", "vtd_geoid20", "countyfp20",
        "vtdst20", "vtd_name20",
    ]
    out = grouped[columns].sort_values(["precinct_key", "area_weight"], ascending=[True, False])
    path = DATA / "crosswalks" / plan.output
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(path, index=False)
    sums = out.groupby("precinct_key").area_weight.sum()
    print(f"{plan.output}: {len(out):,} rows, {len(sums):,}/{len(vtd):,} VTDs, weights {sums.min():.6f}–{sums.max():.6f}", flush=True)
    if len(sums) != len(vtd) or not sums.between(0.999999, 1.000001).all():
        raise ValueError(f"Incomplete or invalid VTD weights in {plan.output}")


def main() -> None:
    vtd = load_vtds()
    for plan in PLANS:
        build(vtd, plan)


if __name__ == "__main__":
    main()
