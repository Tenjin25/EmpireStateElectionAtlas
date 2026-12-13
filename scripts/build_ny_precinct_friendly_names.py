"""Build the atlas-friendly NY VTD name JSON from verified county/code labels."""

import csv
import json
from pathlib import Path

import pyogrio


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
SOURCE = DATA / "mappings" / "ny_vtd_friendly_names.csv"
OUTPUT = DATA / "precinct_friendly_names.json"


def main() -> None:
    counties_path = (DATA / "tl_2020_36_county20.zip").resolve()
    vtd_path = (DATA / "tl_2020_36_vtd20.zip").resolve()
    counties = pyogrio.read_dataframe("zip://" + counties_path.as_posix(), columns=["COUNTYFP20", "NAME20"], read_geometry=False)
    vtd = pyogrio.read_dataframe("zip://" + vtd_path.as_posix(), columns=["COUNTYFP20", "VTDST20"], read_geometry=False)
    names = dict(zip(counties.COUNTYFP20, counties.NAME20.str.upper()))
    valid = {(names[row.COUNTYFP20], row.VTDST20.upper()) for row in vtd.itertuples()}

    output_counties: dict[str, dict[str, str]] = {}
    with SOURCE.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            county = " ".join(str(row["county"]).upper().split())
            code = str(row["vtdst20"]).strip().upper()
            label = " ".join(str(row["display_name"]).split())
            if not county and not code and not label:
                continue
            if not label or (county, code) not in valid:
                raise ValueError(f"Unverified or incomplete friendly name: {county} / {code} / {label}")
            per_county = output_counties.setdefault(county, {})
            if code in per_county:
                raise ValueError(f"Duplicate friendly name: {county} / {code}")
            per_county[code] = label

    payload = {
        "version": 1,
        "generated_from": [
            "data/mappings/ny_vtd_friendly_names.csv",
            "data/crosswalks/current_ed_to_vtd20.csv",
            "data/ny_election_districts_current.geojson",
            "data/tl_2020_36_vtd20.zip",
        ],
        "counties": {county: dict(sorted(codes.items())) for county, codes in sorted(output_counties.items())},
    }
    OUTPUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {sum(map(len, output_counties.values()))} mapped names across {len(output_counties)} counties to {OUTPUT}")


if __name__ == "__main__":
    main()
