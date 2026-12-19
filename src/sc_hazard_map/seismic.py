"""Seismic exposure from the historical earthquake record.

For each site the tool asks the USGS earthquake catalog for every earthquake
of magnitude 6.0 or more within 300 km since 1975, and summarises how often
strong earthquakes have occurred nearby. The catalog is considered complete
worldwide at this magnitude over that period.

This is an index of *historical seismicity*, not a probabilistic hazard
model: it does not account for fault geometry, soil conditions, depth or
building standards, and a quiet half-century does not prove a site is safe.
Its strengths are that it is global, public, simple to check and available
for any date in the past, which makes back-testing possible.
"""

from __future__ import annotations

import csv
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

from .net import get_json
from .sites import Site, haversine_km

USGS_URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"
EARTHQUAKES_FILE = "earthquakes.csv"

CATALOG_START = date(1975, 1, 1)
FETCH_RADIUS_KM = 300
FETCH_MIN_MAGNITUDE = 6.0

#: Index definition: strong earthquakes (M >= 6.0) within this distance, per decade.
INDEX_RADIUS_KM = 150
TIERS = ("low", "moderate", "high", "very_high")
#: lower bound of each tier, in M>=6 earthquakes within 150 km per decade
TIER_BOUNDS = {"very_high": 4.0, "high": 1.0, "moderate": 0.0}

_COLUMNS = ("site_id", "usgs_id", "time_utc", "magnitude", "depth_km", "latitude", "longitude",
            "distance_km", "place")


@dataclass(frozen=True)
class Earthquake:
    site_id: str
    usgs_id: str
    time_utc: datetime
    magnitude: float
    depth_km: float | None
    latitude: float
    longitude: float
    distance_km: float
    place: str


@dataclass(frozen=True)
class SeismicExposure:
    site_id: str
    as_of: date
    window_years: float
    n_m6_within_150km: int
    n_m7_within_300km: int
    per_decade: float
    max_magnitude_within_300km: float | None
    nearest_m6_km: float | None
    tier: str

    @property
    def elevated(self) -> bool:
        return self.tier in ("high", "very_high")


def tier_for(per_decade: float) -> str:
    """Tier from the rate of M>=6.0 earthquakes within 150 km, per decade."""
    if per_decade >= TIER_BOUNDS["very_high"]:
        return "very_high"
    if per_decade >= TIER_BOUNDS["high"]:
        return "high"
    if per_decade > TIER_BOUNDS["moderate"]:
        return "moderate"
    return "low"


def fetch_site_earthquakes(site: Site, *, end: date, base_url: str = USGS_URL,
                           timeout: float = 60.0) -> list[Earthquake]:
    """Query the USGS catalog for one site (needs coordinates)."""
    if not site.located:
        raise ValueError(f"{site.site_id} has no coordinates")
    answer = get_json(base_url, {
        "format": "geojson", "eventtype": "earthquake", "orderby": "time-asc",
        "starttime": CATALOG_START.isoformat(), "endtime": end.isoformat(),
        "latitude": site.latitude, "longitude": site.longitude,
        "maxradiuskm": FETCH_RADIUS_KM, "minmagnitude": FETCH_MIN_MAGNITUDE,
    }, timeout=timeout)
    quakes = []
    for feature in answer.get("features", []):
        properties, coordinates = feature["properties"], feature["geometry"]["coordinates"]
        if properties.get("mag") is None:
            continue
        longitude, latitude = float(coordinates[0]), float(coordinates[1])
        depth = coordinates[2] if len(coordinates) > 2 else None
        quakes.append(Earthquake(
            site_id=site.site_id,
            usgs_id=str(feature["id"]),
            time_utc=datetime.fromtimestamp(properties["time"] / 1000, tz=timezone.utc).replace(microsecond=0),
            magnitude=float(properties["mag"]),
            depth_km=None if depth is None else round(float(depth), 1),
            latitude=round(latitude, 4), longitude=round(longitude, 4),
            distance_km=round(haversine_km(site.latitude, site.longitude, latitude, longitude), 1),
            place=str(properties.get("place") or ""),
        ))
    return quakes


def fetch_all(sites: Iterable[Site], *, end: date, base_url: str = USGS_URL, pause: float = 0.4,
              progress: Callable[[str], None] | None = None) -> list[Earthquake]:
    """Query the catalog once per distinct location and share the result between co-located sites."""
    by_location: dict[tuple[float, float], list[Earthquake]] = {}
    quakes: list[Earthquake] = []
    for site in sites:
        key = (site.latitude, site.longitude)
        if key not in by_location:
            if by_location:
                time.sleep(pause)
            by_location[key] = fetch_site_earthquakes(site, end=end, base_url=base_url)
        found = [Earthquake(site.site_id, q.usgs_id, q.time_utc, q.magnitude, q.depth_km, q.latitude,
                            q.longitude, q.distance_km, q.place) for q in by_location[key]]
        quakes.extend(found)
        if progress:
            progress(f"{site.site_id}: {len(found)} earthquakes of M>={FETCH_MIN_MAGNITUDE:g} "
                     f"within {FETCH_RADIUS_KM} km")
    return quakes


def save_earthquakes(quakes: Iterable[Earthquake], path: str | Path) -> None:
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(_COLUMNS)
        for q in quakes:
            writer.writerow([q.site_id, q.usgs_id, q.time_utc.strftime("%Y-%m-%dT%H:%M:%SZ"), f"{q.magnitude:g}",
                             "" if q.depth_km is None else f"{q.depth_km:g}", f"{q.latitude:g}",
                             f"{q.longitude:g}", f"{q.distance_km:g}", q.place])


def load_earthquakes(path: str | Path) -> list[Earthquake]:
    file = Path(path)
    if not file.exists():
        raise FileNotFoundError(f"earthquake file not found: {file} (run 'sc-hazard-map fetch-earthquakes')")
    with file.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        missing = [c for c in _COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{file.name} is missing column(s): {', '.join(missing)}")
        return [Earthquake(
            site_id=row["site_id"], usgs_id=row["usgs_id"],
            time_utc=datetime.strptime(row["time_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc),
            magnitude=float(row["magnitude"]),
            depth_km=float(row["depth_km"]) if row["depth_km"] else None,
            latitude=float(row["latitude"]), longitude=float(row["longitude"]),
            distance_km=float(row["distance_km"]), place=row["place"],
        ) for row in reader]


def seismic_exposure(site_id: str, quakes: Iterable[Earthquake], *, as_of: date) -> SeismicExposure:
    """Summarise the earthquakes near one site that happened BEFORE ``as_of``."""
    if as_of <= CATALOG_START:
        raise ValueError(f"as_of must be after {CATALOG_START.isoformat()}")
    cutoff = datetime(as_of.year, as_of.month, as_of.day, tzinfo=timezone.utc)
    seen = [q for q in quakes if q.site_id == site_id and q.time_utc < cutoff]
    years = (as_of - CATALOG_START).days / 365.25
    near = [q for q in seen if q.magnitude >= 6.0 and q.distance_km <= INDEX_RADIUS_KM]
    per_decade = len(near) / years * 10
    return SeismicExposure(
        site_id=site_id, as_of=as_of, window_years=round(years, 1),
        n_m6_within_150km=len(near),
        n_m7_within_300km=sum(1 for q in seen if q.magnitude >= 7.0),
        per_decade=round(per_decade, 2),
        max_magnitude_within_300km=max((q.magnitude for q in seen), default=None),
        nearest_m6_km=min((q.distance_km for q in seen), default=None),
        tier=tier_for(per_decade),
    )


def exposures(sites: Iterable[Site], quakes: list[Earthquake], *, as_of: date) -> dict[str, SeismicExposure]:
    by_site: dict[str, list[Earthquake]] = {}
    for q in quakes:
        by_site.setdefault(q.site_id, []).append(q)
    return {s.site_id: seismic_exposure(s.site_id, by_site.get(s.site_id, []), as_of=as_of) for s in sites}
