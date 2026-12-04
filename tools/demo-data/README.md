# Staging demo data (`services/cloud/fms_cloud/core/demo/zambia.json`)

The demo stations for staging: **real station sites** from OpenStreetMap with **fictional
operators**. Station names, licences, prices, sales and accounts are all made up. Real brands are
left out on purpose: made-up sales next to a real company's name could be taken for real data.

The file is used twice:
- `manage.py fms_load_demo` loads it into the database: companies, stations, controllers, tanks,
  grades, nozzles, ERB caps and one demo account per role. core-api runs it on start when
  `FMS_DEMO_DATA=true`.
- The PTS simulator reads it as its `--station-map` (`deploy/railway/simulator/Dockerfile`), so the
  simulated controllers match the stations exactly.

## Regenerating it

Only needed to change which sites, companies, sizes or accounts are used. Commit the new file.

```powershell
mkdir osm
curl.exe -s -A "fms-demo-data" --data-urlencode 'data=[out:json][timeout:90];area["ISO3166-1"="ZM"][admin_level=2]->.zm;(node["amenity"="fuel"](area.zm);way["amenity"="fuel"](area.zm););out center tags;' https://overpass-api.de/api/interpreter -o osm/zm_fuel.json
python -I tools/demo-data/pick_sites.py osm/zm_fuel.json osm/sites.json
python -I tools/demo-data/build_demo.py osm/sites.json services/cloud/fms_cloud/core/demo/zambia.json
```

- `pick_sites.py` holds the towns, how many stations each gets and their size class.
- `build_demo.py` holds the companies, which company runs which province, each size class's pumps,
  tanks and sales rate, and the accounts.

Station codes and PTS ids follow the order of the sites. Re-picking from newer OpenStreetMap data
can move a code to a different site, so on an environment already loaded, keep the old file or
start from a fresh database.

Map data © OpenStreetMap contributors, [ODbL 1.0](https://www.openstreetmap.org/copyright).
