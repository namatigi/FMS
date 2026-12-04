"""Load the staging demo data: companies, stations with their controllers, tanks, grades and nozzles,
the ERB price caps and one demo account per role.

    FMS_DEMO_PTS_SECRET=... [FMS_DEMO_PASSWORD=...] python manage.py fms_load_demo

The data is fms_cloud/core/demo/zambia.json: fictional operators on real station sites from
OpenStreetMap. The same file is the PTS simulator's --station-map, so the simulated controllers
match these stations exactly; they sign their uploads with FMS_DEMO_PTS_SECRET.

The demo accounts are created only when FMS_DEMO_PASSWORD is set; they all get that password.
An edge-mode station's gateway is registered only when FMS_DEMO_GATEWAY_KEY is set (the key the
staging edge-gateway service authenticates with; only its SHA-256 is stored).
Passwords are never stored in the repository (unlike the dev seed's), so this can run on a public
staging environment.

Safe to run on every start (docker-entrypoint.sh does when FMS_DEMO_DATA=true): what already exists
is left alone, an existing user's password is never changed, and only a controller's secret is
updated, so the secret can be rotated. Never run it against production.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from fms_cloud.common.crypto import hash_password, sha256_hex
from fms_cloud.common.db import tx
from fms_cloud.core.audit import audit

from .fms_create_admin import MAX_PASSWORD, MIN_PASSWORD

DATA = Path(__file__).resolve().parents[2] / "demo" / "zambia.json"
MIN_SECRET = 16
PRODUCTS = {1: ("PETROL", "ZM1NTLTR0000001"), 2: ("DIESEL", "ZM1NTLTR0000002")}


class Command(BaseCommand):
    help = "Load the staging demo stations, controllers and accounts (fms_cloud/core/demo/zambia.json). Idempotent."

    def add_arguments(self, parser):
        parser.add_argument("--file", default=str(DATA), help="demo data file (default: the bundled zambia.json)")

    def handle(self, *args, **opts):
        doc = json.loads(Path(opts["file"]).read_text(encoding="utf-8"))
        secret = os.environ.get("FMS_DEMO_PTS_SECRET", "")
        if len(secret) < MIN_SECRET:
            raise CommandError(f"set FMS_DEMO_PTS_SECRET ({MIN_SECRET}+ characters): the simulated controllers sign with it")
        password = os.environ.get("FMS_DEMO_PASSWORD")
        gateway_key = os.environ.get("FMS_DEMO_GATEWAY_KEY") or None
        if gateway_key is not None and len(gateway_key) < MIN_SECRET:
            raise CommandError(f"FMS_DEMO_GATEWAY_KEY must be {MIN_SECRET}+ characters")
        if password is not None and not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
            raise CommandError(f"FMS_DEMO_PASSWORD must be {MIN_PASSWORD} to {MAX_PASSWORD} characters")

        # Never on a live system: refuse a database where stations that are not in the demo file have
        # sold fuel recently. The demo's national ERB caps and accounts would otherwise mix with real
        # ones (an operator setting FMS_DEMO_DATA on production by mistake).
        codes = [st["code"] for st in doc["stations"]]
        with tx() as c:
            live = c.scalar(
                """SELECT count(DISTINCT s.id)::int FROM fms.stations s
                    WHERE NOT (s.code = ANY($1::text[]))
                      AND EXISTS (SELECT 1 FROM fms.pump_transactions t
                                   WHERE t.station_id = s.id AND t.ended_at > now() - interval '90 days')""",
                [codes],
            )
        if live:
            raise CommandError(
                f"refusing to load demo data: {live} station(s) not in the demo file sold fuel in the last 90 days, "
                "so this is a live system. Unset FMS_DEMO_DATA."
            )

        n = {"companies": 0, "stations": 0, "users": 0, "caps": 0}
        with tx() as c:
            for co in doc["companies"]:
                n["companies"] += c.execute(
                    """INSERT INTO fms.companies (id, name, zra_tpin, erb_licence_no, contact_email)
                       VALUES ($1, $2, $3, $4, $5) ON CONFLICT DO NOTHING""",
                    [co["id"], co["name"], co["zra_tpin"], co["erb_licence_no"], co["contact_email"]],
                )
            station_ids = {}
            for s in doc["stations"]:
                n["stations"] += self._station(c, s, secret, gateway_key)
                station_ids[s["code"]] = c.scalar("SELECT id FROM fms.stations WHERE code = $1", [s["code"]])
            for cap in doc["erb_caps"]:
                n["caps"] += c.execute(
                    """INSERT INTO fms.price_changes (product_code, price, kind, effective_at)
                       SELECT $1, $2, 'erb_cap', $3::timestamptz
                        WHERE NOT EXISTS (SELECT 1 FROM fms.price_changes WHERE kind = 'erb_cap' AND product_code = $1
                                             AND station_id IS NULL AND province_id IS NULL AND effective_at = $3::timestamptz)""",
                    [cap["product_code"], cap["price"], cap["effective_at"]],
                )
            if password is not None:
                pw_hash = hash_password(password)  # one hash for all: scrypt is slow on purpose
                for u in doc["users"]:
                    n["users"] += self._user(c, u, pw_hash, station_ids)
            audit(c, None, "demo.load", entity="demo", entity_id="zambia", details={**n, "via": "fms_load_demo"}, actor_type="system")

        self.stdout.write(
            f"demo data: {n['stations']} station(s), {n['companies']} company(ies), {n['caps']} ERB cap(s) "
            f"and {n['users']} account(s) added; {len(doc['stations'])} stations in the file"
        )
        if password is None:
            self.stdout.write("demo accounts skipped: set FMS_DEMO_PASSWORD to create them")
        if gateway_key is None and any(s.get("connection_mode") == "edge" for s in doc["stations"]):
            self.stdout.write("edge gateways skipped: set FMS_DEMO_GATEWAY_KEY to register them")

    def _station(self, c, s: dict, secret: str, gateway_key: str | None) -> int:
        added = c.execute(
            """INSERT INTO fms.stations (company_id, code, name, province_id, district, town, latitude, longitude,
                                         erb_licence_no, zra_branch_id, connection_mode)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11) ON CONFLICT (code) DO NOTHING""",
            [
                s["company_id"],
                s["code"],
                s["name"],
                s["province_id"],
                s["district"],
                s["town"],
                s["latitude"],
                s["longitude"],
                s["erb_licence_no"],
                s["zra_branch_id"],
                s.get("connection_mode", "direct"),
            ],
        )
        sid = c.scalar("SELECT id FROM fms.stations WHERE code = $1", [s["code"]])
        # The secret may be rotated: update it, but only on this station's own controller.
        c.execute(
            """INSERT INTO fms.controllers (station_id, pts_id, hmac_secret) VALUES ($1, $2, $3)
               ON CONFLICT (pts_id) DO UPDATE SET hmac_secret = excluded.hmac_secret
                WHERE fms.controllers.station_id = excluded.station_id""",
            [sid, s["pts_id"], secret],
        )
        if s.get("gateway_code") and gateway_key is not None:
            # The key may be rotated: update its hash, but only on this station's own gateway.
            c.execute(
                """INSERT INTO fms.edge_gateways (station_id, gateway_code, api_key_hash) VALUES ($1, $2, $3)
                   ON CONFLICT (gateway_code) DO UPDATE SET api_key_hash = excluded.api_key_hash
                    WHERE fms.edge_gateways.station_id = excluded.station_id""",
                [sid, s["gateway_code"], sha256_hex(gateway_key)],
            )
        for t in s["tanks_config"]:
            product = PRODUCTS[t["gradeId"]][0]
            c.execute(
                """INSERT INTO fms.tanks (station_id, tank_no, product_code, capacity_l, low_level_l)
                   VALUES ($1, $2, $3, $4, $4 * 0.2) ON CONFLICT DO NOTHING""",
                [sid, t["no"], product, t["capacityL"]],
            )
        for g in s["grades"]:
            product, item = PRODUCTS[g["id"]]
            c.execute(
                """INSERT INTO fms.fuel_grades (station_id, pts_grade_id, name, product_code, zra_item_code, price)
                   VALUES ($1, $2, $3, $4, $5, $6) ON CONFLICT DO NOTHING""",
                [sid, g["id"], g["name"], product, item, g["price"]],
            )
        # As the simulator wires them: on every pump, nozzle n dispenses grade n from that grade's tank.
        c.execute(
            """INSERT INTO fms.nozzles (station_id, pump_no, nozzle_no, fuel_grade_id, tank_id)
               SELECT $1, p, fg.pts_grade_id, fg.id, t.id
                 FROM generate_series(1, $2::int) p
                 JOIN fms.fuel_grades fg ON fg.station_id = $1
                 JOIN fms.tanks t ON t.station_id = $1 AND t.product_code = fg.product_code
               ON CONFLICT DO NOTHING""",
            [sid, s["pumps"]],
        )
        return added

    def _user(self, c, u: dict, pw_hash: str, station_ids: dict) -> int:
        row = c.one(
            """INSERT INTO fms.users (email, full_name, password_hash, role, company_id, province_id)
               VALUES ($1, $2, $3, $4, $5, $6) ON CONFLICT (email) DO NOTHING RETURNING id""",
            [u["email"], u["full_name"], pw_hash, u["role"], u.get("company_id"), u.get("province_id")],
        )
        if row is None:
            return 0  # exists: never touch its password or scope
        for code in u.get("stations", []):
            c.execute(
                "INSERT INTO fms.user_station_access (user_id, station_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
                [row["id"], station_ids[code]],
            )
        audit(
            c,
            None,
            "admin.user.create",
            entity="user",
            entity_id=row["id"],
            details={"email": u["email"], "role": u["role"], "via": "fms_load_demo"},
            actor_type="system",
        )
        return 1
