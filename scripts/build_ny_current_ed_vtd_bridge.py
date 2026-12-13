"""Cross current NY election districts with Census VTD20 using NC's split rule."""

from pathlib import Path

import geopandas as gpd
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
MIN_SHARE = 0.01
TARGET_CRS = "EPSG:5070"


def main() -> None:
    counties = gpd.read_file("zip://" + (DATA / "tl_2020_36_county20.zip").resolve().as_posix())
    names = dict(zip(counties.COUNTYFP20, counties.NAME20.str.upper()))
    valid_counties = set(names.values())

    ed = gpd.read_file(DATA / "ny_election_districts_current.geojson")[["County", "Municipality", "Election_District", "geometry"]]
    ed["county"] = ed.County.str.upper().str.strip().replace({"ST LAWRENCE": "ST. LAWRENCE"})
    ed["ed_name"] = ed.Election_District.astype(str).str.replace(r"\s+", " ", regex=True).str.strip()
    ed["ed_key"] = ed.county + " - " + ed.ed_name.str.upper()
    if set(ed.county) != valid_counties:
        raise ValueError(f"Election-district counties differ from Census: {set(ed.county) ^ valid_counties}")
    ed = ed[["county", "ed_name", "ed_key", "geometry"]].to_crs(TARGET_CRS)
    ed = ed.dissolve(by="ed_key", as_index=False, aggfunc="first")
    ed["ed_area_m2"] = ed.geometry.area

    vtd = gpd.read_file("zip://" + (DATA / "tl_2020_36_vtd20.zip").resolve().as_posix())[["GEOID20", "COUNTYFP20", "VTDST20", "geometry"]]
    vtd["county"] = vtd.COUNTYFP20.map(names)
    vtd["vtd_key"] = vtd.county + " - " + vtd.VTDST20.str.upper()
    vtd = vtd.to_crs(TARGET_CRS)
    vtd["vtd_area_m2"] = vtd.geometry.area

    parts = []
    for county in sorted(valid_counties):
        a = ed[ed.county == county][["ed_key", "ed_name", "ed_area_m2", "geometry"]]
        b = vtd[vtd.county == county][["GEOID20", "VTDST20", "vtd_key", "vtd_area_m2", "geometry"]]
        inter = gpd.overlay(a, b, how="intersection", keep_geom_type=False)
        if inter.empty:
            continue
        inter["intersection_area_m2"] = inter.geometry.area
        inter = inter[inter.intersection_area_m2 > 0].copy()
        inter["ed_share"] = inter.intersection_area_m2 / inter.ed_area_m2
        inter["vtd_share"] = inter.intersection_area_m2 / inter.vtd_area_m2
        inter = inter[(inter.ed_share >= MIN_SHARE) | (inter.vtd_share >= MIN_SHARE)].copy()
        if inter.empty:
            continue
        inter["county"] = county
        parts.append(inter.drop(columns="geometry"))
        print(f"{county}: {len(inter):,} overlaps", flush=True)
    if not parts:
        raise ValueError("No election-district/VTD overlaps found")
    out = pd.concat(parts, ignore_index=True).rename(columns={"GEOID20": "vtd_geoid20", "VTDST20": "vtd_code"})
    out = out.sort_values(["ed_key", "intersection_area_m2", "vtd_key"], ascending=[True, False, True])
    out["rank_for_ed"] = out.groupby("ed_key").cumcount() + 1
    out["rank_for_vtd"] = out.groupby("vtd_key").intersection_area_m2.rank(method="first", ascending=False).astype(int)
    out["allocation_weight"] = out.intersection_area_m2 / out.groupby("ed_key").intersection_area_m2.transform("sum")
    out["min_share"] = MIN_SHARE
    path = DATA / "crosswalks" / "current_ed_to_vtd20.csv"
    out.to_csv(path, index=False)
    print(f"Wrote {len(out):,} overlaps, {out.ed_key.nunique():,}/{len(ed):,} EDs, {out.vtd_key.nunique():,}/{len(vtd):,} VTDs to {path}")


if __name__ == "__main__":
    main()
