"""Assign NY 2020 Census block internal points to 2020 voting districts."""

from pathlib import Path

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
    blocks = pyogrio.read_dataframe(
        zip_uri("tl_2020_36_tabblock20.zip"),
        columns=["GEOID20", "COUNTYFP20", "INTPTLAT20", "INTPTLON20"],
        read_geometry=False,
    )
    points = gpd.GeoDataFrame(
        blocks[["GEOID20", "COUNTYFP20"]].copy(),
        geometry=gpd.points_from_xy(pd.to_numeric(blocks.INTPTLON20), pd.to_numeric(blocks.INTPTLAT20)),
        crs="EPSG:4326",
    )
    vtd = gpd.read_file(zip_uri("tl_2020_36_vtd20.zip"))[["COUNTYFP20", "VTDST20", "geometry"]].to_crs(points.crs)
    vtd = vtd.rename(columns={"COUNTYFP20": "vtd_countyfp20"})
    joined = gpd.sjoin(points, vtd, how="left", predicate="within")
    joined = joined[joined.COUNTYFP20 == joined.vtd_countyfp20]
    joined = joined.sort_values(["GEOID20", "VTDST20"]).drop_duplicates("GEOID20")
    if len(joined) != len(blocks):
        missing = set(blocks.GEOID20) - set(joined.GEOID20)
        raise ValueError(f"{len(missing):,} NY blocks lack a VTD20 match; no partial CSV written")
    out = pd.DataFrame({
        "block_geoid20": joined.GEOID20,
        "countyfp20": joined.COUNTYFP20,
        "precinct_id": joined.COUNTYFP20.map(names) + " - " + joined.VTDST20,
    }).sort_values("block_geoid20")
    path = DATA / "crosswalks" / "block20_to_vtd20.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(path, index=False)
    print(f"Wrote {len(out):,} blocks, {out.precinct_id.nunique():,} VTDs to {path}")


if __name__ == "__main__":
    main()
