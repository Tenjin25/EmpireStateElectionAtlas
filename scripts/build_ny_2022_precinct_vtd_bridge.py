"""Cross 2022 RDH NY election precincts to Census VTD20 polygons."""

from pathlib import Path

import geopandas as gpd
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
MIN_SHARE = 0.01
TARGET_CRS = "EPSG:5070"


def main():
    counties = gpd.read_file("zip://" + (DATA / "tl_2020_36_county20.zip").resolve().as_posix(),
                             columns=["COUNTYFP20", "NAME20"])
    names = dict(zip(counties.COUNTYFP20, counties.NAME20.str.upper()))
    source = "zip://" + (DATA / "ny_2022_gen_prec.zip").resolve().as_posix() + "!ny_2022_gen_prec/ny_2022_gen_prec.shp"
    precinct = gpd.read_file(source, columns=["UNIQUE_ID", "COUNTYFP", "EDName"])
    precinct = precinct.rename(columns={"UNIQUE_ID": "source_id", "EDName": "ed_name"})
    if precinct.source_id.duplicated().any():
        raise ValueError("Duplicate RDH 2022 source precinct ID")
    precinct["county"] = precinct.COUNTYFP.map(names)
    if precinct.county.isna().any():
        raise ValueError("Unknown 2022 precinct county FIPS")
    precinct = precinct.to_crs(TARGET_CRS)
    precinct["precinct_area_m2"] = precinct.geometry.area

    vtd = gpd.read_file("zip://" + (DATA / "tl_2020_36_vtd20.zip").resolve().as_posix(),
                        columns=["GEOID20", "COUNTYFP20", "VTDST20"])
    vtd["county"] = vtd.COUNTYFP20.map(names)
    vtd["vtd_key"] = vtd.county + " - " + vtd.VTDST20.str.upper()
    vtd = vtd.to_crs(TARGET_CRS)
    vtd["vtd_area_m2"] = vtd.geometry.area

    parts = []
    for county in sorted(names.values()):
        a = precinct[precinct.county == county][["source_id", "ed_name", "precinct_area_m2", "geometry"]]
        b = vtd[vtd.county == county][["GEOID20", "vtd_key", "vtd_area_m2", "geometry"]]
        if a.empty or b.empty:
            continue
        inter = gpd.overlay(a, b, how="intersection", keep_geom_type=False)
        if inter.empty:
            continue
        inter["intersection_area_m2"] = inter.geometry.area
        inter = inter[inter.intersection_area_m2 > 0].copy()
        inter["precinct_share"] = inter.intersection_area_m2 / inter.precinct_area_m2
        inter["vtd_share"] = inter.intersection_area_m2 / inter.vtd_area_m2
        inter = inter[(inter.precinct_share >= MIN_SHARE) | (inter.vtd_share >= MIN_SHARE)].copy()
        if inter.empty:
            continue
        inter["county"] = county
        parts.append(inter.drop(columns="geometry"))
        print(county, len(inter), "overlaps", flush=True)
    if not parts:
        raise ValueError("No 2022 precinct/VTD overlaps")
    out = pd.concat(parts, ignore_index=True).rename(columns={"GEOID20": "vtd_geoid20"})
    out = out.sort_values(["source_id", "intersection_area_m2", "vtd_key"], ascending=[True, False, True])
    out["allocation_weight"] = out.intersection_area_m2 / out.groupby("source_id").intersection_area_m2.transform("sum")
    out["min_share"] = MIN_SHARE
    path = DATA / "crosswalks/ny_2022_precinct_to_vtd20.csv"
    out.to_csv(path, index=False)
    print("wrote", len(out), "overlaps; source precincts", out.source_id.nunique(), "/", len(precinct),
          "VTDs", out.vtd_key.nunique(), "/", len(vtd), flush=True)


if __name__ == "__main__":
    main()
