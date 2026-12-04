"""Build services/cloud/fms_cloud/core/demo/zambia.json from the sites pick_sites.py chose (see README.md)."""
import json, math, sys
from collections import defaultdict

sites = json.load(open(sys.argv[1], encoding="utf-8"))
PROV = {1: "CEN", 2: "COP", 3: "EAS", 4: "LUA", 5: "LUS", 6: "MUC", 7: "NOR", 8: "NWE", 9: "SOU", 10: "WES"}
CO = {
    "zambezi": ("11111111-1111-1111-1111-111111111111", "Zambezi Petroleum Ltd", "Zambezi", "1000000001", "ERB/OMC/001"),
    "copper": ("22222222-2222-2222-2222-222222222222", "Copper Fuels Ltd", "Copper Fuels", "1000000002", "ERB/OMC/002"),
    "kafue": ("33333333-3333-3333-3333-333333333333", "Kafue Oil Ltd", "Kafue Oil", "1000000003", "ERB/OMC/003"),
    "luangwa": ("44444444-4444-4444-4444-444444444444", "Luangwa Energy Ltd", "Luangwa", "1000000004", "ERB/OMC/004"),
    "barotse": ("55555555-5555-5555-5555-555555555555", "Barotse Petroleum Ltd", "Barotse", "1000000005", "ERB/OMC/005"),
}
SIZE = {  # pumps, sales/s on average, petrol L, diesel L
    "city": (6, 0.004, 40000, 50000), "town": (4, 0.002, 30000, 40000),
    "transit": (4, 0.003, 30000, 60000), "small": (2, 0.001, 20000, 30000),
}
CAPS = {"PETROL": 32.15, "DIESEL": 30.29}
ABOVE_CAP = {"Mwinilunga", "Mbala"}  # remote stations priced over the cap: the compliance screens flag them

def company(s, k):
    p, t = s["province_id"], s["town"]
    if p == 5: return "kafue" if (t == "Kafue" or k % 2) else "zambezi"
    if p in (2, 8): return "copper"
    if p == 1: return "zambezi"
    if p in (3, 4, 6, 7): return "luangwa"
    return "kafue" if t in ("Mazabuka", "Monze") else "barotse"

def where(s, centre_lat, centre_lon, n_in_town):
    if n_in_town == 1: return ""
    dy, dx = s["lat"] - centre_lat, (s["lon"] - centre_lon) * math.cos(math.radians(centre_lat))
    if math.hypot(dx, dy) < 0.006: return " Central"
    a = (math.degrees(math.atan2(dy, dx)) + 360) % 360
    return " " + ["East", "North-East", "North", "North-West", "West", "South-West", "South", "South-East"][int(((a + 22.5) % 360) // 45)]

by_town = defaultdict(list)
for s in sites:
    if "connection_mode" not in s:  # the later additions don't change the original stations' names
        by_town[s["town"]].append(s)
stations, seq, used_names = [], defaultdict(int), set()
for k, s in enumerate(sites):
    town = by_town[s["town"]]
    clat, clon = sum(x["lat"] for x in town) / len(town), sum(x["lon"] for x in town) / len(town)
    edge = s.get("connection_mode") == "edge"
    key = "zambezi" if edge else company(s, k); co = CO[key]
    pumps, rate, pet, dsl = SIZE[s["size"]]
    seq[s["province_id"]] += 1
    i = len(stations) + 1
    name = f'{co[2]} {s["town"]} {s["street"] or "Gateway"}' if edge else f'{co[2]} {s["town"]}{where(s, clat, clon, len(town))}'
    while name in used_names: name += " II"
    used_names.add(name)
    bump = 0.30 if s["town"] in ABOVE_CAP else -round(((k * 7) % 5) * 0.05, 2)
    stations.append({
        "code": f'{PROV[s["province_id"]]}-{2000 + seq[s["province_id"]]}',
        "name": name, "company_id": co[0], "province_id": s["province_id"],
        "district": s["town"], "town": s["town"],
        "latitude": round(s["lat"], 6), "longitude": round(s["lon"], 6), "osm": s["osm"],
        "erb_licence_no": f"ERB/RS/D{100 + i}", "zra_branch_id": f"{i:03d}",
        "pts_id": f"0D3E{i:020X}",
        **({"connection_mode": "edge", "gateway_code": f"GW-{PROV[s['province_id']]}-{2000 + seq[s['province_id']]}",
            # the simulator uploads to the station's edge gateway, not to the cloud
            "url": "http://edge-gateway.railway.internal:8100/jsonPTS"} if edge else {}),
        "pumps": pumps, "tanks": 2, "rate": rate,
        "grades": [{"id": 1, "name": "Unleaded Petrol", "price": round(CAPS["PETROL"] + bump, 2)},
                   {"id": 2, "name": "Diesel LSD", "price": round(CAPS["DIESEL"] + bump, 2)}],
        "tanks_config": [{"no": 1, "gradeId": 1, "capacityL": pet}, {"no": 2, "gradeId": 2, "capacityL": dsl}],
    })

users = []
for key, co in CO.items():
    mine = [s for s in stations if s["company_id"] == co[0]]
    slug = co[2].lower().replace(" ", "")
    users += [
        {"email": f"owner.{slug}@demo.example", "full_name": f"{co[2]} Owner", "role": "owner", "company_id": co[0]},
        {"email": f"manager.{slug}@demo.example", "full_name": f'{mine[0]["town"]} Area Manager', "role": "manager",
         "company_id": co[0], "stations": [s["code"] for s in mine[:2]]},
        {"email": f"operator.{slug}@demo.example", "full_name": f'{mine[0]["name"]} Supervisor', "role": "operator",
         "company_id": co[0], "stations": [mine[0]["code"]]},
    ]
users += [
    {"email": "erb.national@demo.example", "full_name": "ERB National Analyst", "role": "erb_national"},
    {"email": "erb.copperbelt@demo.example", "full_name": "ERB Copperbelt Officer", "role": "erb_provincial", "province_id": 2},
    {"email": "zra.auditor@demo.example", "full_name": "ZRA Auditor", "role": "zra_auditor"},
]
doc = {
    "about": "Staging/demo data: fictional operators on real station sites. Loaded by `manage.py fms_load_demo`; "
             "also the PTS simulator's --station-map. Never load into production.",
    "source": "Station sites (latitude, longitude, osm) from OpenStreetMap (amenity=fuel), "
              "(c) OpenStreetMap contributors, ODbL 1.0, https://www.openstreetmap.org/copyright. "
              "Operators, station names, licences, prices and sales are fictional.",
    "companies": [{"id": c[0], "name": c[1], "zra_tpin": c[3], "erb_licence_no": c[4],
                   "contact_email": f'ops@{c[2].lower().replace(" ", "")}.example'} for c in CO.values()],
    "erb_caps": [{"product_code": p, "price": v, "effective_at": "2026-11-01T00:00:00+02:00"} for p, v in
                 [("PETROL", 32.15), ("DIESEL", 30.29), ("KEROSENE", 26.80)]],
    "stations": stations,
    "users": users,
}
json.dump(doc, open(sys.argv[2], "w", encoding="utf-8", newline="\n"), indent=1, ensure_ascii=False)
open(sys.argv[2], "a", encoding="utf-8", newline="\n").write("\n")
print(len(stations), "stations,", len(users), "users")
for s in stations: print(f'{s["code"]:9} {s["name"]:32} pumps={s["pumps"]} rate={s["rate"]} petrol={s["grades"][0]["price"]}')
