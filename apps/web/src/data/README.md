# Map data

`zambia-provinces.json` holds the boundaries of Zambia's 10 provinces, used by
`src/components/ProvinceMap.tsx` on the ERB Provinces pages.

- **Source:** geoBoundaries, gbOpen ZMB ADM1 (source: Zambia Data Hub, 2020),
  https://www.geoboundaries.org
- **Licence:** Creative Commons Attribution 4.0 (CC BY 4.0). The map shows the required
  credit ("Boundaries: geoBoundaries (CC BY 4.0)") next to the OpenStreetMap credit.
- **Processing:** the simplified geoBoundaries file was reduced further with
  Ramer-Douglas-Peucker (tolerance 0.006°, about 650 m) and coordinates rounded to 3
  decimals (about 110 m), giving 63 KB. Each feature carries the FMS province `id`, `code`
  and `name` (`db/migrations/001_core.sql`).
