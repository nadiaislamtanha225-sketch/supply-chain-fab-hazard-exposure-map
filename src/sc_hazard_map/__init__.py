"""supply-chain-fab-hazard-exposure-map: where semiconductor supply-chain
sites sit relative to natural hazards, and how much supply shares the same
exposure.

    >>> from datetime import date
    >>> from sc_hazard_map import load_sites, load_earthquakes, exposures
    >>> sites = load_sites("data/sites.csv")
    >>> scores = exposures(sites, load_earthquakes("data/earthquakes.csv"), as_of=date(2026, 11, 30))
"""

__version__ = "0.1.0"

from .analysis import backtest, clusters, group_exposure, load_earthquake_disruptions  # noqa: E402
from .seismic import (  # noqa: E402
    TIERS, Earthquake, SeismicExposure, exposures, load_earthquakes, seismic_exposure, tier_for,
)
from .sites import Site, SitesError, haversine_km, load_sites, save_sites  # noqa: E402

__all__ = [
    "Earthquake", "SeismicExposure", "Site", "SitesError", "TIERS", "__version__", "backtest", "clusters",
    "exposures", "group_exposure", "haversine_km", "load_earthquake_disruptions", "load_earthquakes",
    "load_sites", "save_sites", "seismic_exposure", "tier_for",
]
