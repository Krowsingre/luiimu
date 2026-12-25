"""Places for sunrise and sunset, from the bundled GeoNames list (assets/places.csv.gz).

Offline: nothing here opens a network connection. Search matches the start of a place's
name (or of any word in it), ignoring accents and case, and ranks by population.
Typing "lat, lon" gives that point.
"""
from __future__ import annotations

import csv
import gzip
import io
import re
import unicodedata
from dataclasses import dataclass

from .core import log, resource


@dataclass(frozen=True)
class Place:
    id: int | None          # GeoNames id; None for typed coordinates
    name: str
    region: str
    country: str
    lat: float
    lon: float
    population: int = 0
    cc: str = ""            # ISO country code

    @property
    def label(self) -> str:
        return ", ".join(p for p in (self.name, self.region, self.country) if p)


def fold(text: str) -> str:
    """Lower case, accents removed: "Zürich" -> "zurich"."""
    return "".join(c for c in unicodedata.normalize("NFKD", text)
                   if not unicodedata.combining(c)).casefold()


_places: list[tuple[str, Place]] | None = None


def load() -> list[tuple[str, Place]]:
    """(folded name, Place), largest first. Read once, on first search."""
    global _places
    if _places is None:
        out = []
        try:
            text = gzip.decompress(resource("places.csv.gz").read_bytes()).decode("utf-8")
            for row in csv.DictReader(io.StringIO(text)):
                p = Place(int(row["geonameid"]), row["name"], row["region"], row["country"],
                          float(row["lat"]), float(row["lon"]), int(row["population"]),
                          row["cc"])
                out.append((fold(row["name"]) + "\n" + fold(row["ascii"]), p))
        except (OSError, ValueError, KeyError):
            log.exception("Places list unreadable; only typed coordinates will work")
        _places = out
    return _places


_COORDS = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)\s*$")


def parse_coords(text: str) -> Place | None:
    m = _COORDS.match(text)
    if not m:
        return None
    lat, lon = float(m.group(1)), float(m.group(2))
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return Place(None, f"{lat:.4f}, {lon:.4f}", "", "", lat, lon)


def search(text: str, limit: int = 8, country: str = "") -> list[Place]:
    """Up to `limit` places whose name (or a word of it) starts with `text`. With an
    empty query, the largest places in `country` (the Windows region's ISO code)."""
    point = parse_coords(text)
    if point is not None:
        return [point]
    q = fold(text.strip())
    places = load()
    if not q:
        if not country:
            return []
        return [p for _k, p in places if p.cc == country][:limit]
    starts, words = [], []
    for key, p in places:
        if any(k.startswith(q) for k in key.split("\n")):
            starts.append(p)
        elif f" {q}" in key or f"-{q}" in key:
            words.append(p)
        if len(starts) >= limit:
            break
    return (starts + words)[:limit]


def find(place_id: int) -> Place | None:
    return next((p for _k, p in load() if p.id == place_id), None)
