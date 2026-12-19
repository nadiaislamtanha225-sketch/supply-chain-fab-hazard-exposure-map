"""Build the interactive map page (one HTML file with the data embedded)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .seismic import FETCH_RADIUS_KM, INDEX_RADIUS_KM, TIER_BOUNDS, TIERS, SeismicExposure
from .sites import PRODUCT_GROUPS, Site, label

_TEMPLATE = Path(__file__).parent / "templates" / "map.html"
_PLACEHOLDER = "__SC_HAZARD_PAYLOAD__"


def build_payload(sites: list[Site], exposure: dict[str, SeismicExposure], *, as_of: date,
                  generated: date | None = None) -> dict:
    from . import __version__

    records = []
    for site in sites:
        e = exposure[site.site_id]
        records.append({
            "id": site.site_id, "name": site.site_name, "operator": site.operator,
            "locality": site.locality, "country": site.country,
            "stage": label(site.supply_chain_stage), "group": site.product_group,
            "status": site.status, "lat": site.latitude, "lon": site.longitude,
            "tier": e.tier, "per_decade": e.per_decade, "n_m6": e.n_m6_within_150km,
            "n_m7": e.n_m7_within_300km, "max_mag": e.max_magnitude_within_300km,
            "events": list(site.related_events), "notes": site.notes,
        })
    return {
        "meta": {
            "version": __version__, "as_of": as_of.isoformat(),
            "generated": (generated or date.today()).isoformat(),
            "index_radius_km": INDEX_RADIUS_KM, "fetch_radius_km": FETCH_RADIUS_KM,
            "tier_bounds": TIER_BOUNDS,
        },
        "tiers": [{"id": t, "label": label(t)} for t in TIERS],
        "groups": {g: label(g) for g in PRODUCT_GROUPS},
        "sites": records,
    }


def render_map(sites: list[Site], exposure: dict[str, SeismicExposure], *, as_of: date,
               generated: date | None = None) -> str:
    template = _TEMPLATE.read_text(encoding="utf-8")
    if _PLACEHOLDER not in template:
        raise RuntimeError("map template has no data placeholder")
    data = json.dumps(build_payload(sites, exposure, as_of=as_of, generated=generated), ensure_ascii=False)
    return template.replace(_PLACEHOLDER, data.replace("<", "\\u003c"))


def build_map(sites: list[Site], exposure: dict[str, SeismicExposure], output: Path, *, as_of: date,
              generated: date | None = None) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render_map(sites, exposure, as_of=as_of, generated=generated),
                      encoding="utf-8", newline="\n")
    return output
