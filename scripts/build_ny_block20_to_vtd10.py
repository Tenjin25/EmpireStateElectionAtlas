"""Bridge NY 2020 blocks to 2010 VTDs through NHGIS block crosswalks."""

from pathlib import Path
from zipfile import ZipFile

import geopandas as gpd
import pandas as pd
import pyogrio


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def zip_uri(name: str) -> str:
    return "zip://" + (DATA / name).resolve().as_posix()


def main() -> None:
    counties = pyogrio.read_dataframe(zip_uri("tl_2020_36_county20.zip"), columns=["COUNTYFP20", "NAME20"], read_geometry=False)
    names = dict(zip(counties.COUNTYFP20, counties.NAME20.str.upper()))
    blocks10 = pyogrio.read_dataframe(
        zip_uri("tl_2012_36_tabblock10.zip"),
        columns=["GEOID", "COUNTYFP10", "INTPTLAT", "INTPTLON"],
        read_geometry=False,
    )
    points = gpd.GeoDataFrame(
        blocks10[["GEOID", "COUNTYFP10"]].copy(),
        geometry=gpd.points_from_xy(pd.to_numeric(blocks10.INTPTLON), pd.to_numeric(blocks10.INTPTLAT)),
        crs="EPSG:4326",
    )
    vtd10 = gpd.read_file(zip_uri("tl_2012_36_vtd10.zip"))[["COUNTYFP10", "VTDST10", "geometry"]].to_crs(points.crs)
    vtd10 = vtd10.rename(columns={"COUNTYFP10": "vtd_countyfp10"})
    joined = gpd.sjoin(points, vtd10, how="left", predicate="within")
    joined = joined[joined.COUNTYFP10 == joined.vtd_countyfp10]
    joined = joined.sort_values(["GEOID", "VTDST10"]).drop_duplicates("GEOID")
    joined["precinct_id"] = joined.COUNTYFP10.map(names) + " - " + joined.VTDST10
    by_old_block = joined[["GEOID", "precinct_id"]].rename(columns={"GEOID": "blk2010ge"})

    nhgis_zip = DATA / "nhgis_blk2010_blk2020_36.zip"
    with ZipFile(nhgis_zip) as archive:
        with archive.open("nhgis_blk2010_blk2020_36.csv") as handle:
            bridge = pd.read_csv(handle, dtype=str, usecols=["blk2010ge", "blk2020ge", "weight"])
    bridge = bridge[bridge.blk2020ge.str.fullmatch(r"36\d{13}")].copy()
    bridge["weight"] = pd.to_numeric(bridge.weight, errors="coerce").fillna(0)
    bridge = bridge.merge(by_old_block, on="blk2010ge", how="left", validate="many_to_one")
    bridge = bridge[bridge.precinct_id.notna()].copy()
    bridge = bridge.groupby(["blk2020ge", "precinct_id"], as_index=False).weight.sum()
    bridge = bridge.sort_values(["blk2020ge", "weight", "precinct_id"], ascending=[True, False, True])
    best = bridge.drop_duplicates("blk2020ge")

    blocks20 = pyogrio.read_dataframe(
        zip_uri("tl_2020_36_tabblock20.zip"),
        columns=["GEOID20", "COUNTYFP20", "INTPTLAT20", "INTPTLON20"],
        read_geometry=False,
    )
    out = blocks20.merge(best[["blk2020ge", "precinct_id"]], left_on="GEOID20", right_on="blk2020ge", how="left", validate="one_to_one")
    wrong_county = out.precinct_id.notna() & (out.precinct_id.str.split(" - ", n=1).str[0] != out.COUNTYFP20.map(names))
    if wrong_county.any():
        print(f"Rechecking {wrong_county.sum():,} cross-county NHGIS links by point containment", flush=True)
        out.loc[wrong_county, "precinct_id"] = None
    # Boundary-change blocks without a NY 2010 predecessor use their 2020
    # internal point against the older VTD geography, within the same county.
    missing = out.precinct_id.isna()
    if missing.any():
        no_match = out.loc[missing].copy()
        fallback_points = gpd.GeoDataFrame(
            no_match[["GEOID20", "COUNTYFP20"]],
            geometry=gpd.points_from_xy(pd.to_numeric(no_match.INTPTLON20), pd.to_numeric(no_match.INTPTLAT20)),
            crs="EPSG:4326",
        )
        fallback = gpd.sjoin(fallback_points, vtd10, how="left", predicate="within")
        fallback = fallback[fallback.COUNTYFP20 == fallback.vtd_countyfp10]
        fallback = fallback.sort_values(["GEOID20", "VTDST10"]).drop_duplicates("GEOID20")
        fallback_name = fallback.vtd_countyfp10.map(names) + " - " + fallback.VTDST10
        out.loc[missing, "precinct_id"] = out.loc[missing, "GEOID20"].map(dict(zip(fallback.GEOID20, fallback_name)))
        print(f"Recovered {missing.sum() - out.precinct_id.isna().sum():,} blocks by VTD10 point containment", flush=True)
        if out.precinct_id.isna().any():
            projected_vtd = vtd10.to_crs("EPSG:5070")
            projected_points = fallback_points.to_crs("EPSG:5070").set_index("GEOID20")
            for block in out.loc[out.precinct_id.isna()].itertuples():
                candidates = projected_vtd[projected_vtd.vtd_countyfp10 == block.COUNTYFP20]
                distances = candidates.geometry.distance(projected_points.loc[block.GEOID20].geometry)
                best_index = distances.idxmin()
                distance_m = distances.loc[best_index]
                if distance_m > 25000:
                    raise ValueError(f"No nearby VTD10 for block {block.GEOID20} ({distance_m:.0f} m)")
                code = candidates.loc[best_index, "VTDST10"]
                out.loc[out.GEOID20 == block.GEOID20, "precinct_id"] = names[block.COUNTYFP20] + " - " + code
                print(f"Nearest VTD10 fallback: block {block.GEOID20}, {distance_m:.0f} m", flush=True)
    if out.precinct_id.isna().any():
        raise ValueError(f"{out.precinct_id.isna().sum():,} 2020 blocks still lack a VTD10 match")
    out = out.rename(columns={"GEOID20": "block_geoid20", "COUNTYFP20": "countyfp20"})[["block_geoid20", "countyfp20", "precinct_id"]]
    path = DATA / "crosswalks" / "block20_to_vtd10.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(path, index=False)
    print(f"Wrote {len(out):,} blocks; {out.precinct_id.notna().sum():,} matched to VTD10: {path}")


if __name__ == "__main__":
    main()
