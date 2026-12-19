# supply-chain-fab-hazard-exposure-map

Maps semiconductor supply-chain sites against natural-hazard exposure, and
shows how much of a product group or region shares the same exposure.

An earthquake cannot be prevented, but its effect on supply can be reduced by
knowing in advance which sites are exposed and which of them would be hit
together. This tool takes a list of sites (fabs, wafer plants, material
suppliers, assembly and test sites), scores each one against the public
earthquake record, and answers three supply-chain questions:

1. **Which sites are exposed?** A seismic exposure tier for every site.
2. **How concentrated is the exposure?** The share of each product group's
   listed sites in elevated tiers.
3. **Which sites would be hit together?** Clusters of sites close enough to
   share one regional event.

It also produces an interactive map (`docs/index.html`).

## What version 0.1.0 covers

- **One hazard: earthquakes.** Other hazards (storms, flooding, water stress)
  are not yet included. Earthquakes caused 8 of the 11 natural-disaster
  events in the
  [semiconductor-disruption-events](https://github.com/nadiaislamtanha225-sketch/semiconductor-disruption-events)
  dataset.
- **39 sites**, all taken from that dataset: every listed site is one that a
  documented disruption has affected. The list is **not a census** of the
  industry, so shares are shares of the listed sites, not of world capacity.
- **Real data.** Coordinates come from OpenStreetMap and earthquake history
  from the USGS catalog: 1,443 site-earthquake records from 1975 to
  2026-11-30.

## Results on the bundled data

| Finding | Value |
|---|---|
| Listed sites in the high or very high tier | 19 of 39 (18 of the 36 operating) |
| Where the elevated sites are | Japan (13) and Taiwan (6); none elsewhere |
| Sites in the moderate tier | none: the listed sites are either clearly exposed or not |
| Product groups with every operating site elevated | silicon wafers (3 of 3), image sensors (1 of 1), power and analog (1 of 1) |
| Logic-foundry sites elevated | 6 of 9 |
| Clusters of operating sites within 100 km | 11, five of them in elevated tiers |

Counts by group use operating sites only. Run `sc-hazard-map groups` and
`sc-hazard-map exposure` for the full tables.

### Back-test

For each of the 8 earthquake disruptions in the dataset, the affected sites
were scored using only earthquakes recorded up to the day before.

- **21 of 21** site disruptions were already in the high or very high tier.
- On the same dates, **47%** of all listed sites were in those tiers.

Read this for what it is. The index cleanly separates sites in Japan and
Taiwan from sites elsewhere, and every earthquake disruption on record
happened in Japan or Taiwan. It does **not** show that the index can tell
which Japanese or Taiwanese site will be hit next. The sample is small and
the sites are in the list because something disrupted them.

## Install and use

Requires Python 3.10 or later. No third-party dependencies.

```
python -m pip install -e ".[dev]"

sc-hazard-map exposure                  # tier and earthquake counts for every site
sc-hazard-map groups                    # exposure by product group
sc-hazard-map groups --by country
sc-hazard-map clusters --distance-km 100
sc-hazard-map backtest
sc-hazard-map map                       # rebuild docs/index.html
sc-hazard-map exposure --as-of 2011-03-10   # as it would have looked on a past date
```

### Use your own sites

Edit `data/sites.csv` (columns are described in [data/README.md](data/README.md)).
Leave `latitude` and `longitude` blank for new sites, then:

```
sc-hazard-map geocode             # coordinates from OpenStreetMap, one request per second
sc-hazard-map fetch-earthquakes   # earthquake history from the USGS catalog
```

Both commands use the internet and only send the place names and coordinates
in the sites file. Fill in `capacity_weight` to weight sites by capacity;
when it is blank every site counts once.

## How the seismic index works

For each site, the tool counts earthquakes of magnitude 6.0 or more within
150 km since 1975 and expresses the count per decade.

| Tier | Magnitude 6.0+ earthquakes within 150 km, per decade |
|---|---|
| Very high | 4 or more |
| High | 1 to under 4 |
| Moderate | more than 0, under 1 |
| Low | none |

It also reports earthquakes of magnitude 7.0 or more within 300 km and the
largest magnitude on record nearby. The thresholds were fixed before the
back-test was run.

Clusters join sites linked by gaps of at most the chosen distance, so a
chain of nearby sites forms one cluster; the tool reports how far across
each cluster is.

## Limitations

- **Historical seismicity is not a hazard model.** The index ignores fault
  geometry, depth, soil and building standards, and a quiet 50 years does not
  make a site safe. For engineering decisions use a probabilistic seismic
  hazard assessment.
- **Aftershocks are counted.** A large earthquake and its aftershocks all
  add to the count, which raises the rate for sites near past major events.
- **Coordinates are locality centroids**, accurate to roughly 5 to 20 km.
  That suits a 150 km index and does not suit hazards that depend on the
  exact plot, such as flooding.
- **The site list is selected, not sampled.** See above.
- **Exposure is not vulnerability.** Two sites in the same tier can differ
  greatly in how well they are built and how quickly they recover.

## Data and licences

Code: MIT ([LICENSE](LICENSE)). Data sources and their licences are listed in
[data/README.md](data/README.md): OpenStreetMap (ODbL), USGS (public domain)
and the semiconductor-disruption-events dataset (CC BY 4.0). The map uses
Leaflet with basemap tiles from OpenStreetMap, loaded from the internet when
the page is opened.
