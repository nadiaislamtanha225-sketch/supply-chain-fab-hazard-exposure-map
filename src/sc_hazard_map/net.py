"""Minimal JSON-over-HTTP client (standard library only)."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "sc-hazard-map/0.1 (open research tool)"


class NetworkError(Exception):
    """A public data service could not be reached or answered with an error."""


def get_json(base_url: str, params: dict, *, timeout: float = 30.0, retries: int = 2, pause: float = 2.0):
    """GET ``base_url`` with query ``params`` and decode the JSON answer."""
    if not base_url.lower().startswith(("http://", "https://")):
        raise NetworkError(f"not an http(s) URL: {base_url}")
    url = f"{base_url}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    last = "no attempt made"
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last = f"HTTP {exc.code}"
            if exc.code not in (429, 500, 502, 503, 504):
                break                      # a client error will not improve on retry
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = str(getattr(exc, "reason", exc)) or type(exc).__name__
        except json.JSONDecodeError:
            last = "the answer was not JSON"
            break
        if attempt < retries:
            time.sleep(pause * (attempt + 1))
    raise NetworkError(f"{base_url}: {last}")
