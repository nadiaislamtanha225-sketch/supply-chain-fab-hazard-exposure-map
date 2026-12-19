"""Fill in site coordinates from OpenStreetMap's Nominatim geocoder.

Coordinates are those of the named locality (a town, district or city), not
of the plant itself. That is accurate to roughly 5 to 20 km, which is enough
for hazards that act over tens of kilometres and not enough for hazards that
depend on the exact plot of land, such as river flooding.

Nominatim's usage policy allows at most one request per second; the default
pause respects it. Results are (c) OpenStreetMap contributors, ODbL.
"""

from __future__ import annotations

import time
from datetime import date
from typing import Callable

from .net import NetworkError, get_json
from .sites import Site

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"


def geocode(locality: str, country: str, *, base_url: str = NOMINATIM_URL, timeout: float = 30.0):
    """Return ``(latitude, longitude, display_name)`` for a locality, or ``None`` when not found."""
    answer = get_json(base_url, {"q": locality, "format": "jsonv2", "limit": 1,
                                 "countrycodes": country.lower(), "accept-language": "en"}, timeout=timeout)
    if not isinstance(answer, list) or not answer:
        return None
    hit = answer[0]
    try:
        return float(hit["lat"]), float(hit["lon"]), str(hit.get("display_name", ""))
    except (KeyError, TypeError, ValueError):
        raise NetworkError("the geocoder returned an unexpected answer") from None


def geocode_sites(
    sites: list[Site],
    *,
    force: bool = False,
    base_url: str = NOMINATIM_URL,
    pause: float = 1.1,
    today: date | None = None,
    progress: Callable[[str], None] | None = None,
) -> tuple[list[Site], list[str]]:
    """Locate every site that has no coordinates (or all of them with ``force``).

    Sites sharing a locality are looked up once. Returns the updated sites
    and the ids of those that could not be found.
    """
    stamp = (today or date.today()).isoformat()
    cache: dict[tuple[str, str], tuple[float, float, str] | None] = {}
    updated, not_found = [], []
    first = True
    for site in sites:
        if site.located and not force:
            updated.append(site)
            continue
        key = (site.locality, site.country)
        if key not in cache:
            if not first:
                time.sleep(pause)
            first = False
            cache[key] = geocode(site.locality, site.country, base_url=base_url)
        hit = cache[key]
        if hit is None:
            not_found.append(site.site_id)
            updated.append(site)
            if progress:
                progress(f"not found: {site.site_id} ({site.locality})")
            continue
        latitude, longitude, name = hit
        updated.append(site.with_coordinates(
            latitude, longitude, f"OpenStreetMap Nominatim, centroid of '{site.locality}', {stamp}"))
        if progress:
            progress(f"{site.site_id}: {latitude:.3f}, {longitude:.3f}  ({name})")
    return updated, not_found
