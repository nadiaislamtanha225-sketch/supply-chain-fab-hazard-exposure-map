"""Command-line interface: ``sc-hazard-map <command>``."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from . import __version__
from .analysis import backtest, clusters, group_exposure, load_earthquake_disruptions
from .geocode import NOMINATIM_URL, geocode_sites
from .mapsite import build_map
from .net import NetworkError
from .seismic import (EARTHQUAKES_FILE, FETCH_RADIUS_KM, INDEX_RADIUS_KM, TIERS, USGS_URL, exposures,
                      fetch_all, load_earthquakes, save_earthquakes)
from .sites import SITES_FILE, SitesError, label, load_sites, require_coordinates, save_sites

INFO_FILE = "catalog_info.json"
EVENTS_FILE = "events_snapshot.csv"


def _data_dir(args: argparse.Namespace) -> Path:
    if args.data_dir:
        return Path(args.data_dir)
    local = Path.cwd() / "data"
    return local if (local / SITES_FILE).exists() else Path(__file__).resolve().parents[2] / "data"


def _parse_date(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise SitesError(f"not a date (YYYY-MM-DD): {text!r}") from None


def _catalog_end(directory: Path) -> date | None:
    info = directory / INFO_FILE
    if not info.exists():
        return None
    return date.fromisoformat(json.loads(info.read_text(encoding="utf-8"))["catalog_end"])


def _load(args: argparse.Namespace):
    """Sites, earthquakes and the as-of date used for scoring."""
    directory = _data_dir(args)
    sites = load_sites(directory / SITES_FILE)
    require_coordinates(sites)
    quakes = load_earthquakes(directory / EARTHQUAKES_FILE)
    end = _catalog_end(directory)
    as_of = _parse_date(args.as_of) if getattr(args, "as_of", None) else (end or date.today())
    if end and as_of > end:
        raise SitesError(f"--as-of {as_of} is after the end of the stored earthquake record ({end}); "
                         "run 'sc-hazard-map fetch-earthquakes' to update it")
    return directory, sites, quakes, as_of


# ---------------------------------------------------------------- commands


def cmd_geocode(args: argparse.Namespace) -> int:
    directory = _data_dir(args)
    sites = load_sites(directory / SITES_FILE)
    todo = len(sites) if args.force else sum(1 for s in sites if not s.located)
    if not todo:
        print("every site already has coordinates (use --force to look them up again)")
        return 0
    updated, not_found = geocode_sites(sites, force=args.force, base_url=args.url, progress=print)
    save_sites(updated, directory / SITES_FILE)
    print(f"located {todo - len(not_found)} of {todo} site(s); wrote {directory / SITES_FILE}")
    if not_found:
        print("not found (fix the locality or enter coordinates by hand): " + ", ".join(not_found))
        return 1
    return 0


def cmd_fetch(args: argparse.Namespace) -> int:
    directory = _data_dir(args)
    sites = load_sites(directory / SITES_FILE)
    require_coordinates(sites)
    end = _parse_date(args.end) if args.end else date.today()
    quakes = fetch_all(sites, end=end, base_url=args.url, progress=print)
    save_earthquakes(quakes, directory / EARTHQUAKES_FILE)
    (directory / INFO_FILE).write_text(json.dumps({
        "source": "USGS Earthquake Catalog (FDSN event web service)",
        "service_url": args.url, "fetched": date.today().isoformat(),
        "catalog_start": "1975-01-01", "catalog_end": end.isoformat(),
        "minimum_magnitude": 6.0, "radius_km": FETCH_RADIUS_KM, "rows": len(quakes),
    }, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {len(quakes)} site-earthquake rows to {directory / EARTHQUAKES_FILE}")
    return 0


def _tier_text(tier: str) -> str:
    return label(tier)


def cmd_exposure(args: argparse.Namespace) -> int:
    _, sites, quakes, as_of = _load(args)
    exposure = exposures(sites, quakes, as_of=as_of)
    order = sorted(sites, key=lambda s: (-TIERS.index(exposure[s.site_id].tier),
                                         -exposure[s.site_id].per_decade, s.site_id))
    if args.json:
        print(json.dumps([{
            "site_id": s.site_id, "site_name": s.site_name, "country": s.country, "status": s.status,
            "tier": exposure[s.site_id].tier, "m6_within_150km": exposure[s.site_id].n_m6_within_150km,
            "per_decade": exposure[s.site_id].per_decade, "m7_within_300km": exposure[s.site_id].n_m7_within_300km,
            "max_magnitude_within_300km": exposure[s.site_id].max_magnitude_within_300km,
        } for s in order], indent=2, ensure_ascii=False))
        return 0
    print(f"Seismic exposure of {len(sites)} supply-chain sites, earthquake record 1975 to {as_of}")
    print(f"  {'SITE':<27}{'':<3}{'TIER':<11}{'M6+ <=' + str(INDEX_RADIUS_KM) + 'km':>13}{'/decade':>9}"
          f"{'M7+ <=' + str(FETCH_RADIUS_KM) + 'km':>13}{'MAX':>6}")
    for site in order:
        e = exposure[site.site_id]
        largest = "" if e.max_magnitude_within_300km is None else f"{e.max_magnitude_within_300km:.1f}"
        flag = "" if site.status == "operating" else f" ({site.status})"
        print(f"  {site.site_id:<27}{site.country:<3}{_tier_text(e.tier):<11}{e.n_m6_within_150km:>13}"
              f"{e.per_decade:>9.1f}{e.n_m7_within_300km:>13}{largest:>6}{flag}")
    return 0


def cmd_groups(args: argparse.Namespace) -> int:
    _, sites, quakes, as_of = _load(args)
    rows = group_exposure(sites, exposures(sites, quakes, as_of=as_of), by=args.by)
    weighted = any(s.capacity_weight is not None for s in sites)
    print(f"Share of listed operating sites in the high or very high seismic tier, by {label(args.by).lower()}"
          + (" (capacity-weighted)" if weighted else ""))
    print(f"  {'GROUP':<28}{'SITES':>6}{'ELEVATED':>10}{'SHARE':>8}   LOW/MODERATE/HIGH/VERY HIGH")
    for row in rows:
        tiers = "/".join(str(row.by_tier[t]) for t in TIERS)
        name = row.group if args.by in ("country", "operator") else label(row.group)
        print(f"  {name:<28}{row.sites:>6}{row.elevated_sites:>10}{row.elevated_share:>8.0%}   {tiers}")
    print("\nThe site list is not a census: read these as shares of the listed sites, not of world capacity.")
    return 0


def cmd_clusters(args: argparse.Namespace) -> int:
    _, sites, quakes, as_of = _load(args)
    found = clusters(sites, exposures(sites, quakes, as_of=as_of), distance_km=args.distance_km)
    print(f"{len(found)} cluster(s) of operating sites within {args.distance_km:g} km of one another")
    for n, cluster in enumerate(found, start=1):
        countries = ", ".join(sorted({s.country for s in cluster.sites}))
        print(f"\n  Cluster {n}: {len(cluster.sites)} sites in {countries}, {cluster.span_km:g} km across, "
              f"highest seismic tier: {label(cluster.highest_tier).lower()}")
        print(f"    Product groups: {', '.join(label(g) for g in cluster.product_groups)}")
        for site in cluster.sites:
            print(f"    - {site.site_name} ({site.operator})")
    print("\nSites in one cluster can be hit by the same regional event; they are not independent sources.")
    return 0


def cmd_backtest(args: argparse.Namespace) -> int:
    directory, sites, quakes, _ = _load(args)
    events = load_earthquake_disruptions(args.events or directory / EVENTS_FILE)
    result = backtest(sites, quakes, events)
    if not result["site_disruptions"]:
        print("no earthquake disruptions in the events file match a listed site")
        return 0
    print("Back-test: was each site already in an elevated tier before the earthquake that disrupted it?")
    print("Each score uses only earthquakes recorded up to the day before the event.\n")
    print(f"  {'EVENT':<14}{'DATE':<12}{'SITE':<24}{'TIER BEFORE':<13}{'M6+/DECADE':>11}")
    for row in result["rows"]:
        print(f"  {row.event.event_id:<14}{row.event.start.isoformat():<12}{row.site.site_id:<24}"
              f"{label(row.exposure.tier):<13}{row.exposure.per_decade:>11.1f}")
    print(f"\n  {result['flagged_in_advance']} of {result['site_disruptions']} site disruptions "
          f"({result['hit_rate']:.0%}) across {result['events']} earthquakes were in the high or very high tier beforehand.")
    print(f"  On the same dates, {result['mean_share_of_all_sites_elevated']:.0%} of all listed sites were in those tiers.")
    print("\n  Caution: sites are in the list because something disrupted them, so this is a consistency")
    print("  check on a small, selected sample, not proof of predictive power.")
    return 0


def cmd_map(args: argparse.Namespace) -> int:
    _, sites, quakes, as_of = _load(args)
    output = build_map(sites, exposures(sites, quakes, as_of=as_of), Path(args.output), as_of=as_of)
    print(f"wrote map of {len(sites)} sites to {output}")
    return 0


# ------------------------------------------------------------------ parser


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sc-hazard-map",
        description="Map semiconductor supply-chain sites against natural-hazard exposure.",
    )
    parser.add_argument("--version", action="version", version=f"sc-hazard-map {__version__}")
    parser.add_argument("--data-dir", metavar="DIR", help="folder with sites.csv (default: ./data)")
    sub = parser.add_subparsers(dest="command", required=True, metavar="<command>")

    scored = argparse.ArgumentParser(add_help=False)
    scored.add_argument("--as-of", metavar="DATE",
                        help="score using earthquakes before this date (default: end of the stored record)")

    p = sub.add_parser("exposure", parents=[scored], help="seismic exposure of every site")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_exposure)

    p = sub.add_parser("groups", parents=[scored], help="share of each group's sites in elevated tiers")
    p.add_argument("--by", choices=("product_group", "supply_chain_stage", "country", "operator"),
                   default="product_group")
    p.set_defaults(func=cmd_groups)

    p = sub.add_parser("clusters", parents=[scored], help="sites close enough to share one regional event")
    p.add_argument("--distance-km", type=float, default=100)
    p.set_defaults(func=cmd_clusters)

    p = sub.add_parser("backtest", help="check the index against past earthquake disruptions")
    p.add_argument("--events", metavar="FILE", help="disruption events CSV (default: data/events_snapshot.csv)")
    p.set_defaults(func=cmd_backtest)

    p = sub.add_parser("map", parents=[scored], help="build the interactive HTML map")
    p.add_argument("-o", "--output", default="docs/index.html", metavar="FILE")
    p.set_defaults(func=cmd_map)

    p = sub.add_parser("geocode", help="look up missing site coordinates (uses the internet)")
    p.add_argument("--force", action="store_true", help="look up every site again")
    p.add_argument("--url", default=NOMINATIM_URL, help=argparse.SUPPRESS)
    p.set_defaults(func=cmd_geocode)

    p = sub.add_parser("fetch-earthquakes", help="download each site's earthquake history (uses the internet)")
    p.add_argument("--end", metavar="DATE", help="last day of the record (default: today)")
    p.add_argument("--url", default=USGS_URL, help=argparse.SUPPRESS)
    p.set_defaults(func=cmd_fetch)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (SitesError, NetworkError, FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
