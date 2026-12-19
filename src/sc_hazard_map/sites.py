"""The list of supply-chain sites: loading, saving and checking it."""

from __future__ import annotations

import csv
import math
import re
from dataclasses import dataclass, fields, replace
from pathlib import Path

SITES_FILE = "sites.csv"

STAGES = ("raw_materials", "gases_and_chemicals", "wafers_and_substrates", "equipment",
          "fabrication", "assembly_test_packaging", "unspecified")
PRODUCT_GROUPS = ("logic_foundry", "memory_dram", "memory_nand", "automotive_and_mcu", "power_and_analog",
                  "image_sensors", "silicon_wafers", "high_purity_quartz", "specialty_gases",
                  "lithography_components", "assembly_and_test", "unspecified")
STATUSES = ("operating", "halted", "closed")

COLUMNS = ("site_id", "site_name", "operator", "locality", "country", "supply_chain_stage", "product_group",
           "status", "related_events", "capacity_weight", "latitude", "longitude", "coordinate_basis", "notes")

_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_COUNTRY_RE = re.compile(r"^[A-Z]{2}$")


class SitesError(Exception):
    """The sites file is missing or invalid."""


@dataclass(frozen=True)
class Site:
    site_id: str
    site_name: str
    operator: str
    locality: str
    country: str
    supply_chain_stage: str
    product_group: str
    status: str
    related_events: tuple[str, ...] = ()
    capacity_weight: float | None = None
    latitude: float | None = None
    longitude: float | None = None
    coordinate_basis: str = ""
    notes: str = ""

    @property
    def located(self) -> bool:
        return self.latitude is not None and self.longitude is not None

    @property
    def weight(self) -> float:
        """Capacity weight, or 1 when none is recorded (each site counts once)."""
        return 1.0 if self.capacity_weight is None else self.capacity_weight

    def with_coordinates(self, latitude: float, longitude: float, basis: str) -> "Site":
        return replace(self, latitude=round(latitude, 4), longitude=round(longitude, 4), coordinate_basis=basis)


_LABELS = {
    "automotive_and_mcu": "Automotive and MCU",
    "memory_dram": "Memory (DRAM)",
    "memory_nand": "Memory (NAND)",
    "assembly_test_packaging": "Assembly, test and packaging",
    "high_purity_quartz": "High-purity quartz",
}


def label(value: str) -> str:
    """Human-readable form of a vocabulary value."""
    return _LABELS.get(value) or value.replace("_", " ").capitalize()


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0088 * math.asin(min(1.0, math.sqrt(a)))


def _number(text: str, name: str, line: int, low: float, high: float) -> float | None:
    text = text.strip()
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        raise SitesError(f"line {line}: {name} is not a number: {text!r}") from None
    if not low <= value <= high:
        raise SitesError(f"line {line}: {name} {value} is outside {low} to {high}")
    return value


def load_sites(path: str | Path) -> list[Site]:
    """Read and check the sites file. Raises :class:`SitesError` on the first problem."""
    file = Path(path)
    if not file.exists():
        raise SitesError(f"sites file not found: {file}")
    with file.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise SitesError(f"{file.name} is missing column(s): {', '.join(missing)}")
        sites, seen = [], set()
        for line, row in enumerate(reader, start=2):
            row = {k: (v or "").strip() for k, v in row.items() if k}
            site_id = row["site_id"]
            if not _ID_RE.match(site_id):
                raise SitesError(f"line {line}: site_id must be lowercase words joined by hyphens: {site_id!r}")
            if site_id in seen:
                raise SitesError(f"line {line}: duplicate site_id {site_id!r}")
            seen.add(site_id)
            for name in ("site_name", "operator", "locality"):
                if not row[name]:
                    raise SitesError(f"line {line}: {name} is empty")
            if not _COUNTRY_RE.match(row["country"]):
                raise SitesError(f"line {line}: country must be a two-letter ISO code: {row['country']!r}")
            for name, allowed in (("supply_chain_stage", STAGES), ("product_group", PRODUCT_GROUPS),
                                  ("status", STATUSES)):
                if row[name] not in allowed:
                    raise SitesError(f"line {line}: {name} {row[name]!r} is not one of: {', '.join(allowed)}")
            latitude = _number(row["latitude"], "latitude", line, -90, 90)
            longitude = _number(row["longitude"], "longitude", line, -180, 180)
            if (latitude is None) != (longitude is None):
                raise SitesError(f"line {line}: give both latitude and longitude, or neither")
            weight = _number(row["capacity_weight"], "capacity_weight", line, 0, float("inf"))
            sites.append(Site(
                site_id=site_id, site_name=row["site_name"], operator=row["operator"], locality=row["locality"],
                country=row["country"], supply_chain_stage=row["supply_chain_stage"],
                product_group=row["product_group"], status=row["status"],
                related_events=tuple(e.strip() for e in row["related_events"].split(";") if e.strip()),
                capacity_weight=weight, latitude=latitude, longitude=longitude,
                coordinate_basis=row["coordinate_basis"], notes=row["notes"],
            ))
    return sites


def save_sites(sites: list[Site], path: str | Path) -> None:
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(COLUMNS)
        for site in sites:
            record = {f.name: getattr(site, f.name) for f in fields(site)}
            record["related_events"] = "; ".join(site.related_events)
            for name in ("capacity_weight", "latitude", "longitude"):
                record[name] = "" if record[name] is None else f"{record[name]:g}"
            writer.writerow([record[c] for c in COLUMNS])


def require_coordinates(sites: list[Site]) -> None:
    missing = [s.site_id for s in sites if not s.located]
    if missing:
        raise SitesError(f"{len(missing)} site(s) have no coordinates (run 'sc-hazard-map geocode'): "
                         + ", ".join(missing[:8]) + ("..." if len(missing) > 8 else ""))
