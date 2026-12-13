"""Download the public NY GIS Election Districts feature layer as GeoJSON."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
SERVICE = (
    "https://services6.arcgis.com/EbVsqZ18sv1kVJ3k/arcgis/rest/services/"
    "NYS_Elections_Districts_and_Polling_Locations/FeatureServer/4"
)
PAGE_SIZE = 1000


def query(params: dict[str, str | int], attempts: int = 3) -> dict:
    url = SERVICE + "/query?" + urlencode({"where": "1=1", **params})
    for attempt in range(attempts):
        try:
            with urlopen(url, timeout=90) as response:
                payload = json.load(response)
            if "error" in payload:
                raise ValueError(payload["error"])
            return payload
        except Exception:
            if attempt == attempts - 1:
                raise
            time.sleep(2 * (attempt + 1))
    raise AssertionError("unreachable")


def main() -> None:
    expected = int(query({"returnCountOnly": "true", "f": "json"})["count"])
    output = DATA / "ny_election_districts_current.geojson"
    temporary = output.with_suffix(".geojson.part")
    ids: set[int] = set()
    written = 0
    with temporary.open("w", encoding="utf-8") as handle:
        handle.write('{"type":"FeatureCollection","features":[')
        for offset in range(0, expected, PAGE_SIZE):
            payload = query({
                "outFields": "OBJECTID,County,Municipality,Election_District",
                "returnGeometry": "true",
                "outSR": "4326",
                "orderByFields": "OBJECTID ASC",
                "resultOffset": offset,
                "resultRecordCount": PAGE_SIZE,
                "f": "geojson",
            })
            features = payload.get("features")
            if not isinstance(features, list) or not features:
                raise ValueError(f"Empty feature page at offset {offset}")
            for feature in features:
                oid = int(feature["properties"]["OBJECTID"])
                if oid in ids:
                    raise ValueError(f"Duplicate OBJECTID {oid}")
                ids.add(oid)
                if written:
                    handle.write(",")
                json.dump(feature, handle, separators=(",", ":"), ensure_ascii=False)
                written += 1
            print(f"Downloaded {written:,}/{expected:,} features", flush=True)
        handle.write("]}")
    if written != expected:
        raise ValueError(f"Expected {expected:,} features; received {written:,}")
    temporary.replace(output)
    provenance = {
        "source_item": "https://www.arcgis.com/home/item.html?id=23a056702cfd40848deef9597945a998",
        "source_layer": SERVICE,
        "downloaded_at_utc": datetime.now(timezone.utc).isoformat(),
        "feature_count": written,
        "fields": ["OBJECTID", "County", "Municipality", "Election_District"],
        "note": "Current service geography; do not assume historical ED boundaries match.",
    }
    (DATA / "ny_election_districts_current_source.json").write_text(json.dumps(provenance, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {output} ({output.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
