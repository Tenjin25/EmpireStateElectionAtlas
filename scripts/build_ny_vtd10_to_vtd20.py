"""Build NY VTD10-to-VTD20 overlap crosswalk with NC's 1% split rule."""

from pathlib import Path

import geopandas as gpd
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
TARGET_CRS = "EPSG:5070"
MIN_SHARE = 0.01


def read_zip(name: str) -> gpd.GeoDataFrame:
    return gpd.read_file("zip://" + (DATA / name).resolve().as_posix())


def main() -> None:
    counties = read_zip("tl_2020_36_county20.zip")
    names = dict(zip(counties.COUNTYFP20, counties.NAME20.str.upper()))
    old = read_zip("tl_2012_36_vtd10.zip")[["GEOID10", "COUNTYFP10", "VTDST10", "geometry"]].to_crs(TARGET_CRS)
    new = read_zip("tl_2020_36_vtd20.zip")[["GEOID20", "COUNTYFP20", "VTDST20", "geometry"]].to_crs(TARGET_CRS)
    old["old_area_m2"] = old.geometry.area
    new["new_area_m2"] = new.geometry.area
    old["old_precinct_key"] = old.COUNTYFP10.map(names) + " - " + old.VTDST10.str.upper()
    new["new_precinct_key"] = new.COUNTYFP20.map(names) + " - " + new.VTDST20.str.upper()
    if old.old_precinct_key.isna().any() or new.new_precinct_key.isna().any():
        raise ValueError("Missing NY county name for a VTD")

    parts = []
    for county in sorted(set(old.COUNTYFP10) | set(new.COUNTYFP20)):
        a = old[old.COUNTYFP10 == county][["GEOID10", "old_precinct_key", "old_area_m2", "geometry"]]
        b = new[new.COUNTYFP20 == county][["GEOID20", "new_precinct_key", "new_area_m2", "geometry"]]
        if a.empty or b.empty:
            continue
        inter = gpd.overlay(a, b, how="intersection", keep_geom_type=False)
        if inter.empty:
            continue
        inter["intersection_area_m2"] = inter.geometry.area
        inter = inter[inter.intersection_area_m2 > 0].copy()
        inter["old_share"] = inter.intersection_area_m2 / inter.old_area_m2
        inter["new_share"] = inter.intersection_area_m2 / inter.new_area_m2
        inter = inter[(inter.old_share >= MIN_SHARE) | (inter.new_share >= MIN_SHARE)].copy()
        if inter.empty:
            continue
        inter["jaccard"] = inter.intersection_area_m2 / (inter.old_area_m2 + inter.new_area_m2 - inter.intersection_area_m2)
        parts.append(inter.drop(columns="geometry"))
    if not parts:
        raise ValueError("No VTD10/VTD20 overlaps found")
    out = pd.concat(parts, ignore_index=True).rename(columns={"GEOID10": "old_vtd_geoid10", "GEOID20": "new_vtd_geoid20"})
    out = out.sort_values(["old_precinct_key", "intersection_area_m2", "new_precinct_key"], ascending=[True, False, True])
    out["rank_for_old"] = out.groupby("old_precinct_key").cumcount() + 1
    out["rank_for_new"] = out.groupby("new_precinct_key").intersection_area_m2.rank(method="first", ascending=False).astype(int)
    out["is_best_for_old"] = out.rank_for_old == 1
    out["is_best_for_new"] = out.rank_for_new == 1
    out["allocation_weight"] = out.intersection_area_m2 / out.groupby("old_precinct_key").intersection_area_m2.transform("sum")
    out["min_share"] = MIN_SHARE
    path = DATA / "crosswalks" / "vtd10_to_vtd20.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(path, index=False)
    old_matched = out.old_precinct_key.nunique()
    new_matched = out.new_precinct_key.nunique()
    print(f"{path.name}: {len(out):,} overlaps; old VTDs {old_matched:,}/{len(old):,}; new VTDs {new_matched:,}/{len(new):,}")
    print(f"Split old VTDs: {(out.groupby('old_precinct_key').new_precinct_key.nunique() > 1).sum():,}")
    print(f"Split new VTDs: {(out.groupby('new_precinct_key').old_precinct_key.nunique() > 1).sum():,}")
    if old_matched != len(old) or new_matched != len(new):
        raise ValueError("VTD overlap crosswalk did not cover every old and new VTD")


if __name__ == "__main__":
    main()
