"""Build assets/places.csv.gz, the offline list of places for sunrise and sunset.

Source: GeoNames cities15000 (every place with 15,000 people or more), CC BY 4.0,
https://www.geonames.org/. GeoNames' own download site isn't reachable from every build
machine, so this reads the same data as packaged on PyPI by `geonamescache`:

    py -m pip install geonamescache
    py tools/make_places.py

Columns: geonameid, name, ascii name, region (US state; GeoNames' admin1 names for
other countries aren't in that package), country, country code, lat, lon, population.
luiimu stores the coordinates it uses, so updating this file can never move anyone.
"""
from __future__ import annotations

import csv
import gzip
import io
import json
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "places.csv.gz"
LIMIT_BYTES = 1_500_000


def ascii_name(name: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", name)
                   if not unicodedata.combining(c)).encode("ascii", "ignore").decode()


def main(argv: list[str]) -> int:
    if argv:
        data = Path(argv[0])
    else:
        import geonamescache
        data = Path(geonamescache.__file__).parent / "data"
    cities = json.loads((data / "cities15000.json").read_text(encoding="utf-8"))
    countries = json.loads((data / "countries.json").read_text(encoding="utf-8"))
    states = json.loads((data / "us_states.json").read_text(encoding="utf-8"))
    state_names = {code: v["name"] for code, v in states.items()}
    rows = []
    for c in cities.values():
        cc = c["countrycode"]
        region = state_names.get(c.get("admin1code", ""), "") if cc == "US" else ""
        rows.append((c["geonameid"], c["name"], ascii_name(c["name"]), region,
                     countries.get(cc, {}).get("name", cc), cc,
                     f"{c['latitude']:.4f}", f"{c['longitude']:.4f}", c["population"]))
    rows.sort(key=lambda r: -r[8])
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(("geonameid", "name", "ascii", "region", "country", "cc", "lat", "lon",
                "population"))
    w.writerows(rows)
    raw = gzip.compress(buf.getvalue().encode("utf-8"), compresslevel=9, mtime=0)
    if len(raw) > LIMIT_BYTES:
        print(f"places file is {len(raw)} bytes, over {LIMIT_BYTES}", file=sys.stderr)
        return 1
    OUT.write_bytes(raw)
    print(f"{len(rows)} places, {len(raw):,} bytes -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
