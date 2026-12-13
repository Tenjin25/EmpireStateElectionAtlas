"""Audit direct OpenElections precinct-name matches against the NY VTD keyspace."""

from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
ELECTION_FILES = DATA / "openelections-data-ny" / "2024" / "counties"


def normalize(value: pd.Series) -> pd.Series:
    return value.fillna("").astype(str).str.upper().str.replace(r"\s+", " ", regex=True).str.strip()


def main() -> None:
    files = sorted(ELECTION_FILES.glob("*__general__*__precinct.csv"))
    if not files:
        raise FileNotFoundError(f"No 2024 county precinct CSVs in {ELECTION_FILES}")
    raw = pd.concat((pd.read_csv(path, usecols=["county", "precinct"], dtype=str) for path in files), ignore_index=True)
    raw["county"] = normalize(raw.county)
    raw["precinct"] = normalize(raw.precinct)
    raw = raw[(raw.county != "") & (raw.precinct != "")].drop_duplicates()
    raw["precinct_key"] = raw.county + " - " + raw.precinct

    crosswalk = pd.read_csv(DATA / "crosswalks" / "precinct_to_cd119.csv", usecols=["precinct_key"], dtype=str)
    keys = set(normalize(crosswalk.precinct_key))
    raw["direct_match"] = raw.precinct_key.isin(keys)
    summary = raw.groupby("county", as_index=False).agg(raw_precincts=("precinct_key", "nunique"), direct_matches=("direct_match", "sum"))
    summary["match_rate"] = summary.direct_matches / summary.raw_precincts
    report_dir = DATA / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    summary.to_csv(report_dir / "ny_2024_precinct_match_summary.csv", index=False)
    raw.loc[~raw.direct_match, ["county", "precinct", "precinct_key"]].to_csv(report_dir / "ny_2024_unmatched_precincts.csv", index=False)
    print(f"{len(files)} county files; {len(raw):,} unique precincts; {raw.direct_match.sum():,} direct VTD20 matches")


if __name__ == "__main__":
    main()
