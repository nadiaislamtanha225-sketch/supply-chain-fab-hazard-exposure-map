"""Supply-chain questions asked of the site exposures.

* Which product groups have most of their listed sites in elevated tiers?
* Which sites sit close enough together that one event could hit them all?
* Would the index have flagged, in advance, the sites that earthquakes went
  on to disrupt?
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable

from .seismic import TIERS, Earthquake, SeismicExposure, exposures
from .sites import Site, haversine_km

# --------------------------------------------------------- group exposure


@dataclass(frozen=True)
class GroupExposure:
    group: str
    sites: int
    weight: float
    elevated_sites: int
    elevated_weight: float
    by_tier: dict[str, int]

    @property
    def elevated_share(self) -> float:
        return self.elevated_weight / self.weight if self.weight else 0.0


def group_exposure(sites: Iterable[Site], exposure: dict[str, SeismicExposure], *,
                   by: str = "product_group", operating_only: bool = True) -> list[GroupExposure]:
    """Share of each group's listed sites (weighted by capacity when given) in the high and very-high tiers."""
    if by not in ("product_group", "supply_chain_stage", "country", "operator"):
        raise ValueError(f"cannot group by {by!r}")
    groups: dict[str, list[Site]] = {}
    for site in sites:
        if operating_only and site.status != "operating":
            continue
        groups.setdefault(getattr(site, by), []).append(site)
    rows = []
    for name, members in groups.items():
        elevated = [s for s in members if exposure[s.site_id].elevated]
        rows.append(GroupExposure(
            group=name, sites=len(members), weight=sum(s.weight for s in members),
            elevated_sites=len(elevated), elevated_weight=sum(s.weight for s in elevated),
            by_tier={t: sum(1 for s in members if exposure[s.site_id].tier == t) for t in TIERS},
        ))
    return sorted(rows, key=lambda r: (-r.elevated_share, -r.sites, r.group))


# ---------------------------------------------------------------- clusters


@dataclass(frozen=True)
class Cluster:
    sites: tuple[Site, ...]
    span_km: float
    highest_tier: str

    @property
    def product_groups(self) -> tuple[str, ...]:
        return tuple(sorted({s.product_group for s in self.sites}))


def clusters(sites: Iterable[Site], exposure: dict[str, SeismicExposure], *, distance_km: float = 100,
             operating_only: bool = True) -> list[Cluster]:
    """Groups of two or more sites linked by gaps of at most ``distance_km``.

    Sites in one cluster can be hit by the same regional event (an
    earthquake, a storm, a grid failure, a lockdown), so they should not be
    counted as independent sources of supply.
    """
    if distance_km <= 0:
        raise ValueError("distance_km must be positive")
    pool = [s for s in sites if s.located and (s.status == "operating" or not operating_only)]
    parent = list(range(len(pool)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(pool)):
        for j in range(i + 1, len(pool)):
            a, b = pool[i], pool[j]
            if haversine_km(a.latitude, a.longitude, b.latitude, b.longitude) <= distance_km:
                parent[find(i)] = find(j)
    members: dict[int, list[Site]] = {}
    for i, site in enumerate(pool):
        members.setdefault(find(i), []).append(site)

    found = []
    for group in members.values():
        if len(group) < 2:
            continue
        span = max(haversine_km(a.latitude, a.longitude, b.latitude, b.longitude)
                   for a in group for b in group)
        top = max((exposure[s.site_id].tier for s in group), key=TIERS.index)
        found.append(Cluster(tuple(sorted(group, key=lambda s: s.site_id)), round(span, 1), top))
    return sorted(found, key=lambda c: (-TIERS.index(c.highest_tier), -len(c.sites), c.sites[0].site_id))


# ---------------------------------------------------------------- backtest


@dataclass(frozen=True)
class DisruptionEvent:
    event_id: str
    event_name: str
    start: date


def load_earthquake_disruptions(path: str | Path) -> list[DisruptionEvent]:
    """Earthquake disruptions from a semiconductor-disruption-events table."""
    file = Path(path)
    if not file.exists():
        raise FileNotFoundError(f"events file not found: {file}")
    with file.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        needed = ("event_id", "event_name", "start_date", "cause_category")
        missing = [c for c in needed if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{file.name} is missing column(s): {', '.join(missing)}")
        events = []
        for row in reader:
            if row["cause_category"].strip() != "natural_disaster":
                continue
            if "earthquake" not in row["event_name"].lower():
                continue
            parts = row["start_date"].strip().split("-")
            if len(parts) != 3:
                continue                   # a back-test needs the exact day
            events.append(DisruptionEvent(row["event_id"].strip(), row["event_name"].strip(),
                                          date(int(parts[0]), int(parts[1]), int(parts[2]))))
    return sorted(events, key=lambda e: e.start)


@dataclass(frozen=True)
class BacktestRow:
    event: DisruptionEvent
    site: Site
    exposure: SeismicExposure          # computed only from earthquakes before the event
    share_of_sites_elevated: float     # same day, all listed sites


def backtest(sites: list[Site], quakes: list[Earthquake], events: list[DisruptionEvent]) -> dict:
    """For each earthquake disruption, score the affected sites using only the
    catalog as it stood the day before, and compare with all listed sites.

    The comparison answers: were the disrupted sites already in an elevated
    tier, and how selective is that tier (what share of every listed site was
    in it on the same day)?
    """
    rows = []
    for event in events:
        # Catalog times are UTC and the event date is local, so stop a full day early:
        # the triggering earthquake itself can then never leak into its own score.
        day_before = event.start - timedelta(days=1)
        at_that_time = exposures(sites, quakes, as_of=day_before)
        share = sum(1 for e in at_that_time.values() if e.elevated) / len(sites)
        for site in sites:
            if event.event_id in site.related_events:
                rows.append(BacktestRow(event, site, at_that_time[site.site_id], round(share, 3)))
    n = len(rows)
    flagged = sum(1 for r in rows if r.exposure.elevated)
    return {
        "events": len({r.event.event_id for r in rows}),
        "site_disruptions": n,
        "flagged_in_advance": flagged,
        "hit_rate": round(flagged / n, 3) if n else None,
        "mean_share_of_all_sites_elevated": round(sum(r.share_of_sites_elevated for r in rows) / n, 3) if n else None,
        "rows": rows,
    }
