# Data

## `sites.csv`: the supply-chain sites

One row per site. Every site in version 0.1.0 is named in the
[semiconductor-disruption-events](https://github.com/nadiaislamtanha225-sketch/semiconductor-disruption-events)
dataset as affected by a documented disruption.

| Column | Meaning |
|---|---|
| `site_id` | Short identifier: lowercase words joined by hyphens |
| `site_name`, `operator` | The facility and the company that runs it |
| `locality` | Place name sent to the geocoder (town or district, region, country) |
| `country` | ISO 3166-1 alpha-2 code |
| `supply_chain_stage` | `raw_materials`, `gases_and_chemicals`, `wafers_and_substrates`, `equipment`, `fabrication`, `assembly_test_packaging` or `unspecified` |
| `product_group` | Broad product family, or `unspecified` when the sources do not say |
| `status` | `operating`, `halted` or `closed` |
| `related_events` | Event ids from the disruption dataset, separated by `;` |
| `capacity_weight` | Optional relative capacity. Blank means the site counts once |
| `latitude`, `longitude` | Centroid of the locality, not the plant |
| `coordinate_basis` | Where the coordinates came from, and when |
| `notes` | Caveats, including details not confirmed by a listed source |

Coordinates are (c) OpenStreetMap contributors, obtained from the Nominatim
geocoder on 2026-12-18 and available under the Open Database Licence (ODbL):
<https://www.openstreetmap.org/copyright>.

## `earthquakes.csv`: earthquake history near each site

One row per site and earthquake: every earthquake of magnitude 6.0 or more
within 300 km of a site from 1975-01-01 to 2026-11-30. An earthquake near
several sites appears once per site, with its distance to that site.

Source: U.S. Geological Survey Earthquake Catalog
(<https://earthquake.usgs.gov/earthquakes/search/>), queried on 2026-12-18.
USGS data is in the public domain. `catalog_info.json` records the query.
Magnitudes and locations are as the catalog held them on that date; USGS
revises its catalog over time.

## `events_snapshot.csv`: disruption events for the back-test

An unmodified copy of `data/events.csv` from the semiconductor-disruption-events
dataset, version 0.1.0, licensed CC BY 4.0
(<https://creativecommons.org/licenses/by/4.0/>).
