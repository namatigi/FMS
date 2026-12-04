# Demo walkthrough (staging)

A script for showing the FMS on the staging environment to the regulator (ERB), the tax authority
(ZRA) or a station owner.

## What the demo is

- **40 stations in all ten provinces.** The station sites are real (from OpenStreetMap).
- **Everything else is fictional:**
  - five operating companies: Zambezi Petroleum, Copper Fuels, Kafue Oil, Luangwa Energy and Barotse
    Petroleum;
  - the station names, licences, prices and sales.
- **Every station's pump controller is simulated and live.** The controllers send:
  - **sales,** busiest in the mornings and evenings and on Fridays and Saturdays;
  - **tank readings and deliveries:** a tank is refilled when it drops to about a quarter full;
  - **the odd pump outage,** about one a day per station, which clears itself;
  - **a rare manual-mode sale** (about 1 in 1,000): fuel leaves the pump without a recorded sale,
    the pattern the system flags as possible theft.
- **History:** a week of it was uploaded when the demo started, so the charts aren't empty.
- **Fiscal receipts:** every sale is signed by a stand-in for ZRA's VSDC (`mock-vsdc`), not by ZRA.
- **Prices:**
  - the ERB caps are K 32.15/L petrol and K 30.29/L diesel;
  - stations price at or just under the cap;
  - Luangwa Mbala and Copper Fuels Mwinilunga price K 0.30 over it on purpose.

Say this up front: **the companies and figures are made up.** Only the station sites are real.

## Before you start

- **Address:** the staging address is in `deploy/railway/README.md`, and its "Demo accounts" table
  lists every account.
- **Password:** all demo accounts share one password, the `FMS_DEMO_PASSWORD` set on staging's
  core-api. Ask whoever runs staging for it. It isn't written down anywhere in the repository.
- **Lockout:** an account locks for 15 minutes after 5 wrong passwords.
- **Browser windows:** use a private window per account if you switch roles often. Each window keeps
  its own sign-in.
- **Live updates:** figures change as you watch, because sales arrive every few seconds. "Updated just
  now" on a page is the live feed.

## For the regulator (ERB): about 10 minutes

Sign in as `erb.national@demo.example`. It sees every station, read-only. For a provincial view,
sign in as `erb.copperbelt@demo.example`, which sees the Copperbelt only.

1. **National overview** (`/erb`):
   - stations reporting (40 of 40);
   - open alerts;
   - stations at high stock-out risk;
   - compliance issues;
   - stock, capacity, fill and **days of cover** for petrol and diesel, with the last 24 hours'
     sales.

   *Point:* one screen with the country's fuel position, from live data, not monthly returns.
2. **Provinces** (`/erb/provinces`):
   - the map is coloured by the worst days-of-cover risk;
   - click a province for its stations.

   *Point:* where shortages would start, before they happen.
3. **Sales trends** (`/erb/sales`):
   - daily litres or kwacha, by product or by province;
   - switch "By province" to compare regions;
   - "Show data table" gives the exact figures.
4. **Compliance** (`/erb/compliance`):
   - **Price violations:** Luangwa Mbala (NOR-2002) and Copper Fuels Mwinilunga (NWE-2003), both
     K 0.30 over the cap. *Point:* a price over the cap shows up the moment the station charges it.
   - **Stock variance anomalies:** each one is a nozzle whose meter moved more than its recorded
     sales. That's fuel dispensed without a sale, the theft pattern.
   - **Offline stations:** normally none. Mention that a station silent for 24 hours appears here.
5. **A station up close.** Click a station, for example Zambezi Kapiri Mposhi (CEN-2003), then:
   - **Reconciliation:** a daily stock balance per product:
     `(opening + deliveries − sales) − closing`.
     - Days over 0.5% of sales are highlighted.
     - Petrol usually shows a few highlighted days with small losses, from the simulated manual-mode
       sales.
     - Diesel usually balances to zero.
   - **Deliveries:** each refill, with volumes from the tank probe.
   - **Tanks:** live levels, water and temperature.
6. **Forecasts & AI** (`/erb/forecasts`):
   - **National reserve:** days of cover nationally and by province.
   - **Stock-out risk:** every station and product ranked by days of cover, with a predicted
     stock-out date. The busiest city stations are near the top.
   - **Demand forecast:** expected demand per product.
   - **Anomalies:** stock losses, totaliser mismatches and price deviations over a date range (the
     last 30 days by default), by province.
   - **Pricing simulator:** an indicative pump price built up from the FOB price, exchange rate,
     freight, taxes and margins, shown as a waterfall. *Point:* how a cap could be set from inputs
     the regulator can see.
7. **Cap prices** (`/erb/prices`): the caps in force. **Export** (`/erb/export`): the per-station
   daily return as a file.

## For a station owner: about 10 minutes

Sign in as `owner.zambezi@demo.example`. It sees Zambezi Petroleum's 8 stations, and no other
company's.

1. **Dashboard:** today's sales, stock position and alerts across the owner's stations.
2. **Stations → Map:** the 8 stations on the map, with status.
3. **A station.** Open Zambezi Lusaka Central (LUS-2001):
   - **Pumps:** each nozzle's electronic totaliser and today's sales.
   - **Sales** and **Transactions:** every sale, with its fiscal (ZRA) status.
   - **Reconciliation:** the same daily stock balance the regulator sees.
   - **Prices:** the station's prices beside the ERB cap.
     - Try setting a price above the cap: it's refused.
     - *Point:* the system stops a breach before it happens.
   - **Alerts:**
     - "Open" lists what needs attention.
     - "Cleared" lists what the equipment reported fixed by itself (a pump back online, a tank
       refilled). Nobody has to dismiss those.
     - Acknowledge one to show the audit trail.
4. **Receipts:** fiscal receipts for the owner's sales.
5. **A station with an on-site gateway.** Open Zambezi Lusaka Dedan Kimathi Road (LUS-2009).
   - The other stations send to the cloud directly. This one runs an **edge gateway** at the
     station: it signs each sale with ZRA's VSDC, prints the receipt, and keeps working if the
     internet drops, catching up afterwards.
   - Its sales and receipts look the same as the others'.
   - *Point:* stations with poor connectivity lose nothing and still print a ZRA receipt at the
     pump.

To show the owner is limited to their own company, sign in as `owner.copperfuels@demo.example` in
another window: none of the Zambezi stations appear.

### Managers and forecourt staff

- **`manager.zambezi@demo.example`** sees Lusaka Central and Lusaka North only, the two stations
  assigned to them.
- **`operator.zambezi@demo.example`** is the shift supervisor at Lusaka Central only.
  - **Shifts:** open a shift, then close it.
  - Closing asks for the cash, mobile money and card collected, plus the operator's password as
    approval.
  - A difference above K 50 needs a note.

  *Point:* the cash count at handover is tied to the pumps' own readings.

## For the tax authority (ZRA): about 5 minutes

Sign in as `zra.auditor@demo.example`.

1. **Fiscal receipts:** the signing status of every sale nationwide.
   - In the demo they're all signed; fiscalisation failures are normally 0.
   - Open one to see its receipt and QR code.
2. **Transactions:** pump sales with their fiscal status, per station.
   - *Point:* every litre sold at a monitored pump reaches ZRA.
   - A sale that couldn't be signed stays visible as "pending" or "failed" until it is.
3. **A station's ZRA device tab:** which VSDC device the station signs with.

## Questions people ask

- **Is this real data?** No. The sites are real, and everything else is generated.
- **What happens when a station loses its connection?**
  - The controller (or the station's edge gateway) keeps every sale.
  - It uploads them in order when the link returns. The demo's first week arrived exactly like
    that, as one backlog.
  - Nothing is lost or counted twice.
- **What does a station need?**
  - Its existing PTS-2 forecourt controller.
  - Optionally, an edge gateway, for receipt printing and offline buffering.
  - No change at the pumps.
- **Where is the data hosted?** Staging runs on Railway, outside Zambia. Production would be hosted
  wherever ZRA and ERB require.

## Looking after the demo

- **It runs by itself.** Stopping the `pts-simulator` service on Railway freezes it: the stations
  then show as offline after 5 minutes.
- **Station layout:**
  - The stations come from `services/cloud/fms_cloud/core/demo/zambia.json`.
  - To change them, see `tools/demo-data/README.md`.
  - A changed file is only added to a fresh database. The loader never overwrites what's already
    there.
- **The alert count only grows with real problems.** Pump outages and refilled tanks clear
  themselves; meter mismatches stay until someone acknowledges them.
- **Price-cap breaches:** the 4 price violations (2 stations × 2 products) stay, because the
  simulator doesn't change prices.
