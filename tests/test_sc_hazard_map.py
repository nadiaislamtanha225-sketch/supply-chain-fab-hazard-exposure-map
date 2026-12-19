from __future__ import annotations

import csv
import json
import shutil
import threading
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from sc_hazard_map import (
    Earthquake,
    Site,
    SitesError,
    backtest,
    clusters,
    exposures,
    group_exposure,
    haversine_km,
    load_earthquake_disruptions,
    load_earthquakes,
    load_sites,
    save_sites,
    seismic_exposure,
    tier_for,
)
from sc_hazard_map.analysis import DisruptionEvent
from sc_hazard_map.cli import main
from sc_hazard_map.geocode import geocode, geocode_sites
from sc_hazard_map.mapsite import render_map
from sc_hazard_map.net import NetworkError, get_json
from sc_hazard_map.seismic import CATALOG_START, fetch_all, fetch_site_earthquakes, save_earthquakes
from sc_hazard_map.sites import COLUMNS

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "data"


def site(site_id: str, lat: float | None = 35.0, lon: float | None = 139.0, *, group: str = "logic_foundry",
         status: str = "operating", events: tuple[str, ...] = (), weight: float | None = None,
         country: str = "JP") -> Site:
    return Site(site_id, site_id.title(), "Operator", "Somewhere", country, "fabrication", group, status,
                events, weight, lat, lon)


def quake(site_id: str, when: str, magnitude: float, distance: float) -> Earthquake:
    stamp = datetime.fromisoformat(when).replace(tzinfo=timezone.utc)
    return Earthquake(site_id, f"us{abs(hash((site_id, when))) % 10**8}", stamp, magnitude, 10.0, 35.0, 139.0,
                      distance, "somewhere")


# ------------------------------------------------------------------- sites


def test_haversine_matches_known_distances():
    assert haversine_km(0, 0, 1, 0) == pytest.approx(111.19, abs=0.05)      # one degree of latitude
    assert haversine_km(35.0, 139.0, 35.0, 139.0) == 0
    assert haversine_km(0, 179.5, 0, -179.5) == pytest.approx(111.19, abs=0.05)   # across the date line


def test_bundled_sites_load_and_round_trip(tmp_path):
    sites = load_sites(DATA / "sites.csv")
    assert len(sites) >= 30 and all(s.located for s in sites)
    assert len({s.site_id for s in sites}) == len(sites)
    save_sites(sites, tmp_path / "copy.csv")
    assert load_sites(tmp_path / "copy.csv") == sites


def write_sites(path: Path, **changes) -> Path:
    row = {"site_id": "fab-a", "site_name": "Fab A", "operator": "Op", "locality": "Town", "country": "JP",
           "supply_chain_stage": "fabrication", "product_group": "logic_foundry", "status": "operating",
           "related_events": "", "capacity_weight": "", "latitude": "35", "longitude": "139",
           "coordinate_basis": "", "notes": ""}
    row.update(changes)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerow(row)
    return path


@pytest.mark.parametrize("changes, fragment", [
    ({"site_id": "Fab A"}, "site_id"),
    ({"country": "Japan"}, "two-letter"),
    ({"product_group": "widgets"}, "product_group"),
    ({"status": "fine"}, "status"),
    ({"latitude": "95"}, "outside"),
    ({"longitude": ""}, "both latitude and longitude"),
    ({"latitude": "north"}, "not a number"),
    ({"capacity_weight": "-1"}, "outside"),
    ({"operator": ""}, "operator is empty"),
])
def test_site_file_rules(tmp_path, changes, fragment):
    with pytest.raises(SitesError, match=fragment):
        load_sites(write_sites(tmp_path / "sites.csv", **changes))


def test_site_file_errors(tmp_path):
    with pytest.raises(SitesError, match="not found"):
        load_sites(tmp_path / "none.csv")
    bad = tmp_path / "bad.csv"
    bad.write_text("site_id\nfab-a\n", encoding="utf-8")
    with pytest.raises(SitesError, match="missing column"):
        load_sites(bad)


# ----------------------------------------------------------------- seismic


def test_tier_boundaries():
    assert [tier_for(r) for r in (0, 0.01, 0.99, 1.0, 3.99, 4.0, 20)] == [
        "low", "moderate", "moderate", "high", "high", "very_high", "very_high"]


def test_exposure_counts_distance_magnitude_and_time():
    quakes = [
        quake("a", "1990-01-01", 6.5, 100),     # counts
        quake("a", "2000-01-01", 6.0, 150),     # counts: on the radius
        quake("a", "2005-01-01", 6.8, 151),     # too far for the index
        quake("a", "2010-01-01", 7.4, 290),     # far, but a nearby M7
        quake("a", "2024-06-01", 6.2, 20),      # after the as-of date
        quake("b", "1995-01-01", 8.0, 10),      # another site
    ]
    e = seismic_exposure("a", quakes, as_of=date(2020, 1, 1))
    assert e.n_m6_within_150km == 2 and e.n_m7_within_300km == 1
    assert e.max_magnitude_within_300km == 7.4 and e.nearest_m6_km == 100
    assert e.window_years == pytest.approx(45.0, abs=0.1)
    assert e.per_decade == pytest.approx(2 / 45 * 10, abs=0.01) and e.tier == "moderate"
    later = seismic_exposure("a", quakes, as_of=date(2025, 1, 1))
    assert later.n_m6_within_150km == 3 and later.nearest_m6_km == 20
    empty = seismic_exposure("c", quakes, as_of=date(2020, 1, 1))
    assert empty.tier == "low" and empty.max_magnitude_within_300km is None and not empty.elevated
    with pytest.raises(ValueError):
        seismic_exposure("a", quakes, as_of=CATALOG_START)


def test_earthquake_file_round_trip(tmp_path):
    quakes = [quake("a", "1990-01-01T12:30:05", 6.5, 100.4), quake("b", "2001-02-03", 7.1, 12)]
    save_earthquakes(quakes, tmp_path / "q.csv")
    assert load_earthquakes(tmp_path / "q.csv") == quakes
    with pytest.raises(FileNotFoundError):
        load_earthquakes(tmp_path / "none.csv")


# ------------------------------------------------- public-service clients


class _Service(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        url = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        self.server.requests.append((url.path, query))
        if url.path == "/search":
            body = [] if query["q"] == "Nowhere" else [
                {"lat": "36.3960", "lon": "140.5350", "display_name": f"{query['q']} (found)"}]
        elif url.path == "/quakes":
            body = {"features": [
                {"id": "us1", "properties": {"mag": 7.1, "time": 1300000000000, "place": "offshore"},
                 "geometry": {"coordinates": [141.0, 36.0, 24.0]}},
                {"id": "us2", "properties": {"mag": None, "time": 1300000000000, "place": "unknown size"},
                 "geometry": {"coordinates": [141.0, 36.0, 5.0]}},
            ]}
        elif url.path == "/broken":
            self.send_response(404)
            self.end_headers()
            return
        else:
            body = "not json"
        payload = (body if isinstance(body, str) else json.dumps(body)).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def service():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Service)
    httpd.requests = []
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", httpd.requests
    httpd.shutdown()
    httpd.server_close()


def test_geocode_client(service):
    base, requests = service
    assert geocode("Hitachinaka, Ibaraki, Japan", "JP", base_url=base + "/search") == (
        36.396, 140.535, "Hitachinaka, Ibaraki, Japan (found)")
    assert requests[-1][1]["countrycodes"] == "jp" and requests[-1][1]["limit"] == "1"
    assert geocode("Nowhere", "JP", base_url=base + "/search") is None


def test_geocode_sites_fills_only_missing_and_reuses_lookups(service):
    base, requests = service
    sites = [site("a", None, None), site("b", None, None), site("c", 1.0, 2.0)]
    before = len(requests)
    updated, missing = geocode_sites(sites, base_url=base + "/search", pause=0, today=date(2026, 12, 18))
    assert missing == [] and len(requests) - before == 1        # a and b share a locality
    assert (updated[0].latitude, updated[0].longitude) == (36.396, 140.535)
    assert "OpenStreetMap Nominatim" in updated[0].coordinate_basis and "2026-12-18" in updated[0].coordinate_basis
    assert updated[2] == sites[2]                                # already located: untouched


def test_usgs_client(service):
    base, requests = service
    found = fetch_site_earthquakes(site("a", 36.4, 140.5), end=date(2026, 11, 30), base_url=base + "/quakes")
    assert len(found) == 1                                       # the event with no magnitude is skipped
    q = found[0]
    assert (q.usgs_id, q.magnitude, q.depth_km, q.place) == ("us1", 7.1, 24.0, "offshore")
    assert q.time_utc == datetime(2011, 3, 13, 7, 6, 40, tzinfo=timezone.utc)
    assert q.distance_km == pytest.approx(haversine_km(36.4, 140.5, 36.0, 141.0), abs=0.1)
    sent = requests[-1][1]
    assert sent["minmagnitude"] == "6.0" and sent["maxradiuskm"] == "300" and sent["starttime"] == "1975-01-01"
    with pytest.raises(ValueError):
        fetch_site_earthquakes(site("b", None, None), end=date(2026, 11, 30), base_url=base + "/quakes")

    before = len(requests)
    both = fetch_all([site("a", 36.4, 140.5), site("b", 36.4, 140.5)], end=date(2026, 11, 30),
                     base_url=base + "/quakes", pause=0)
    assert [q.site_id for q in both] == ["a", "b"] and len(requests) - before == 1   # same place, one request


def test_network_errors_are_reported(service):
    base, _ = service
    with pytest.raises(NetworkError, match="HTTP 404"):
        get_json(base + "/broken", {})
    with pytest.raises(NetworkError, match="not JSON"):
        get_json(base + "/other", {})
    with pytest.raises(NetworkError, match="not an http"):
        get_json("file:///etc/passwd", {})
    with pytest.raises(NetworkError):
        get_json("http://127.0.0.1:9/none", {}, retries=0, timeout=2)


# ---------------------------------------------------------------- analysis


def test_group_exposure_counts_and_weights():
    sites = [site("a", group="logic_foundry", weight=3), site("b", group="logic_foundry", weight=1),
             site("c", group="memory_dram"), site("d", group="memory_dram", status="closed")]
    quakes = [quake("a", f"{1980 + i}-01-01", 6.5, 50) for i in range(10)] + [quake("d", "1990-01-01", 6.5, 5)]
    exposure = exposures(sites, quakes, as_of=date(2020, 1, 1))
    rows = {r.group: r for r in group_exposure(sites, exposure)}
    assert rows["logic_foundry"].sites == 2 and rows["logic_foundry"].elevated_sites == 1
    assert rows["logic_foundry"].elevated_share == pytest.approx(0.75)      # 3 of 4 by capacity weight
    assert rows["memory_dram"].sites == 1 and rows["memory_dram"].elevated_share == 0   # closed site left out
    assert rows["logic_foundry"].by_tier == {"low": 1, "moderate": 0, "high": 1, "very_high": 0}
    assert len(group_exposure(sites, exposure, operating_only=False)) == 2
    with pytest.raises(ValueError):
        group_exposure(sites, exposure, by="notes")


def test_clusters_link_chains_and_ignore_closed_sites():
    sites = [site("a", 35.0, 139.0), site("b", 35.5, 139.0),      # about 56 km from a
             site("c", 36.0, 139.0),                               # about 56 km from b, 111 km from a
             site("far", 10.0, 100.0), site("shut", 35.1, 139.0, status="closed")]
    exposure = exposures(sites, [quake("b", f"{1980 + i}-01-01", 6.5, 50) for i in range(8)],
                         as_of=date(2020, 1, 1))
    found = clusters(sites, exposure, distance_km=100)
    assert len(found) == 1
    assert [s.site_id for s in found[0].sites] == ["a", "b", "c"]      # a and c are linked through b
    assert found[0].span_km == pytest.approx(111.2, abs=0.2) and found[0].highest_tier == "high"
    assert clusters(sites, exposure, distance_km=10) == []
    assert len(clusters(sites, exposure, distance_km=100, operating_only=False)[0].sites) == 4
    with pytest.raises(ValueError):
        clusters(sites, exposure, distance_km=0)


def test_backtest_uses_only_earlier_earthquakes():
    sites = [site("hit", events=("E1",)), site("calm")]
    quakes = [quake("hit", f"{1980 + i}-01-01", 6.5, 50) for i in range(5)]      # 5 before the event
    quakes += [quake("hit", "2010-06-01T02:00:00", 8.0, 20),                       # the event itself
               quake("hit", "2010-06-02", 6.5, 20), quake("hit", "2015-01-01", 6.5, 20)]   # aftershock, later
    result = backtest(sites, quakes, [DisruptionEvent("E1", "Test earthquake", date(2010, 6, 1))])
    row = result["rows"][0]
    assert row.site.site_id == "hit" and row.exposure.n_m6_within_150km == 5
    assert row.exposure.max_magnitude_within_300km == 6.5              # the M8 did not leak in
    assert result["site_disruptions"] == 1 and result["hit_rate"] == 1.0
    assert result["mean_share_of_all_sites_elevated"] == 0.5
    assert backtest(sites, quakes, [])["hit_rate"] is None


def test_disruption_loader_keeps_only_dated_earthquakes(tmp_path):
    path = tmp_path / "events.csv"
    path.write_text(
        "event_id,event_name,start_date,cause_category\n"
        "E1,2016 Kumamoto earthquakes,2016-04-14,natural_disaster\n"
        "E2,Hurricane flooding,2024-09-26,natural_disaster\n"
        "E3,Earthquake drill fire,2020-01-01,fire_or_industrial_accident\n"
        "E4,Old earthquake,2001,natural_disaster\n", encoding="utf-8")
    events = load_earthquake_disruptions(path)
    assert [(e.event_id, e.start) for e in events] == [("E1", date(2016, 4, 14))]


# --------------------------------------------------------------------- map


def test_map_embeds_data_safely():
    sites = [Site("a", "</script><script>alert(1)</script>", "Op", "Town", "JP", "fabrication",
                  "logic_foundry", "operating", (), None, 35.0, 139.0)]
    html = render_map(sites, exposures(sites, [], as_of=date(2020, 1, 1)), as_of=date(2020, 1, 1),
                      generated=date(2026, 12, 18))
    assert "<script>alert(1)" not in html
    start = html.index('type="application/json">') + len('type="application/json">')
    payload = json.loads(html[start:html.index("</script>", start)])
    assert payload["sites"][0]["name"] == "</script><script>alert(1)</script>"
    assert payload["sites"][0]["tier"] == "low" and payload["meta"]["as_of"] == "2020-01-01"
    assert [t["id"] for t in payload["tiers"]] == ["low", "moderate", "high", "very_high"]


# ----------------------------------------------------- bundled data + cli


def test_bundled_data_is_consistent():
    sites = load_sites(DATA / "sites.csv")
    ids = {s.site_id for s in sites}
    quakes = load_earthquakes(DATA / "earthquakes.csv")
    assert {q.site_id for q in quakes} <= ids
    assert all(q.magnitude >= 6.0 and q.distance_km <= 300.5 for q in quakes)
    info = json.loads((DATA / "catalog_info.json").read_text(encoding="utf-8"))
    assert info["rows"] == len(quakes)
    assert max(q.time_utc.date() for q in quakes) <= date.fromisoformat(info["catalog_end"])
    with (DATA / "events_snapshot.csv").open(newline="", encoding="utf-8") as handle:
        known = {row["event_id"] for row in csv.DictReader(handle)}
    assert {e for s in sites for e in s.related_events} <= known


def test_cli_on_bundled_data(capsys, tmp_path):
    assert main(["exposure", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    by_id = {r["site_id"]: r for r in rows}
    assert by_id["renesas-naka"]["tier"] == "very_high" and by_id["asml-berlin"]["tier"] == "low"
    assert rows[0]["per_decade"] >= rows[-1]["per_decade"]

    assert main(["groups"]) == 0 and "not a census" in capsys.readouterr().out
    assert main(["groups", "--by", "country"]) == 0 and "JP" in capsys.readouterr().out
    assert main(["clusters", "--distance-km", "50"]) == 0 and "Cluster 1" in capsys.readouterr().out
    assert main(["backtest"]) == 0
    out = capsys.readouterr().out
    assert "SDE-2011-001" in out and "site disruptions" in out and "Caution" in out

    target = tmp_path / "site" / "index.html"
    assert main(["map", "-o", str(target)]) == 0 and target.exists()
    assert main(["exposure", "--as-of", "2011-03-10"]) == 0
    capsys.readouterr()
    assert main(["exposure", "--as-of", "2030-01-01"]) == 2
    assert "after the end of the stored earthquake record" in capsys.readouterr().err
    assert main(["exposure", "--as-of", "soon"]) == 2


def test_cli_network_commands_against_a_local_service(service, tmp_path, capsys):
    base, _ = service
    data = tmp_path / "data"
    data.mkdir()
    write_sites(data / "sites.csv", latitude="", longitude="")
    assert main(["--data-dir", str(data), "exposure"]) == 2
    assert "no coordinates" in capsys.readouterr().err

    assert main(["--data-dir", str(data), "geocode", "--url", base + "/search"]) == 0
    assert load_sites(data / "sites.csv")[0].located
    assert main(["--data-dir", str(data), "geocode", "--url", base + "/search"]) == 0
    assert "already has coordinates" in capsys.readouterr().out

    assert main(["--data-dir", str(data), "fetch-earthquakes", "--url", base + "/quakes",
                 "--end", "2026-11-30"]) == 0
    assert json.loads((data / "catalog_info.json").read_text())["catalog_end"] == "2026-11-30"
    capsys.readouterr()
    assert main(["--data-dir", str(data), "exposure"]) == 0
    assert "fab-a" in capsys.readouterr().out

    shutil.rmtree(data)
    assert main(["--data-dir", str(data), "exposure"]) == 2
