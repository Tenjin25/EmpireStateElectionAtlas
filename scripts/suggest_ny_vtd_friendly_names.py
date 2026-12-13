"""Promote high-confidence current ED labels to NY VTD friendly-name inputs."""

from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
MAPPING = DATA / "mappings" / "ny_vtd_friendly_names.csv"
SOURCE = "NY GIS current ED; mutual polygon overlap >=99%"


def normalize(series: pd.Series) -> pd.Series:
    return series.fillna("").str.upper().str.replace(r"[^A-Z0-9]+", " ", regex=True).str.strip().str.replace(r"\s+", " ", regex=True)


def main() -> None:
    bridge = pd.read_csv(DATA / "crosswalks" / "current_ed_to_vtd20.csv", dtype={"vtd_code": str})
    candidates = bridge[
        bridge.rank_for_ed.eq(1)
        & bridge.rank_for_vtd.eq(1)
        & bridge.ed_share.ge(0.99)
        & bridge.vtd_share.ge(0.99)
        & ~bridge.ed_name.str.fullmatch(r"[0-9 ._-]+")
    ].copy()
    if candidates[["county", "vtd_code"]].duplicated().any():
        raise ValueError("Duplicate high-confidence VTD names")

    raw = pd.read_csv(DATA / "reports" / "ny_2024_unmatched_precincts.csv", dtype=str)
    raw_keys = set(normalize(raw.county) + " - " + normalize(raw.precinct))
    candidates["in_2024_open_elections"] = (normalize(candidates.county) + " - " + normalize(candidates.ed_name)).isin(raw_keys)
    report = candidates[["county", "vtd_code", "ed_name", "ed_share", "vtd_share", "in_2024_open_elections"]].sort_values(["county", "vtd_code"])
    report.to_csv(DATA / "reports" / "ny_vtd_friendly_name_candidates.csv", index=False)

    automated = report[["county", "vtd_code", "ed_name"]].rename(columns={"vtd_code": "vtdst20", "ed_name": "display_name"})
    automated["source"] = SOURCE
    existing = pd.read_csv(MAPPING, dtype=str).fillna("")
    manual = existing[existing.source.ne(SOURCE)].copy()
    manual["vtdst20"] = manual.vtdst20.str.zfill(6)
    manual_keys = set(zip(manual.county.str.upper(), manual.vtdst20))
    automated = automated[~pd.Series(list(zip(automated.county, automated.vtdst20)), index=automated.index).isin(manual_keys)]
    output = pd.concat([automated, manual], ignore_index=True).sort_values(["county", "vtdst20"])
    output.to_csv(MAPPING, index=False)
    print(f"{len(automated):,} automated labels; {len(manual):,} manual labels; {report.in_2024_open_elections.sum():,} labels also occur in 2024 OpenElections")


if __name__ == "__main__":
    main()
