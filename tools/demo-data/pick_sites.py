"""Pick real fuel-station sites from an OpenStreetMap export: per town, nearest the centre first, 1.5 km apart."""
import json, math, sys

osm = json.load(open(sys.argv[1], encoding="utf-8"))["elements"]
# town, province id, centre, how many, size class
TOWNS = [
 ("Lusaka",5,-15.4167,28.2833,6,"city"),("Kafue",5,-15.7667,28.1833,1,"town"),("Chongwe",5,-15.3289,28.6822,1,"small"),
 ("Kitwe",2,-12.8024,28.2132,2,"city"),("Ndola",2,-12.9587,28.6366,2,"city"),("Chingola",2,-12.5289,27.8536,1,"town"),
 ("Mufulira",2,-12.5498,28.2407,1,"town"),("Luanshya",2,-13.1367,28.4166,1,"town"),
 ("Kabwe",1,-14.4469,28.4464,2,"town"),("Kapiri Mposhi",1,-13.9711,28.6806,1,"transit"),("Mkushi",1,-13.6203,29.3939,1,"small"),
 ("Chipata",3,-13.6333,32.6500,2,"town"),("Petauke",3,-14.2433,31.3233,1,"small"),("Katete",3,-14.0581,32.0397,1,"small"),
 ("Mansa",4,-11.1997,28.8943,1,"town"),("Samfya",4,-11.3649,29.5565,1,"small"),
 ("Kasama",7,-10.2129,31.1808,1,"town"),("Mbala",7,-8.8402,31.3662,1,"small"),
 ("Mpika",6,-11.8343,31.4529,1,"transit"),("Nakonde",6,-9.3270,32.7579,1,"transit"),("Chinsali",6,-10.5414,32.0816,1,"small"),
 ("Solwezi",8,-12.1688,26.3894,2,"town"),("Mwinilunga",8,-11.7358,24.4293,1,"small"),
 ("Livingstone",9,-17.8419,25.8543,2,"town"),("Choma",9,-16.8065,26.9531,1,"town"),("Mazabuka",9,-15.8560,27.7480,1,"town"),
 ("Monze",9,-16.2803,27.4733,1,"small"),("Mongu",10,-15.2484,23.1274,1,"town"),("Kaoma",10,-14.7833,24.8000,1,"small"),
]
def km(a,b,c,d):
    return 6371*2*math.asin(math.sqrt(math.sin(math.radians(c-a)/2)**2+math.cos(math.radians(a))*math.cos(math.radians(c))*math.sin(math.radians(d-b)/2)**2))
pts=[]
for e in osm:
    lat=e.get("lat") or e.get("center",{}).get("lat"); lon=e.get("lon") or e.get("center",{}).get("lon")
    if lat is None: continue
    t=e.get("tags",{})
    pts.append({"osm":f'{e["type"]}/{e["id"]}',"lat":lat,"lon":lon,"street":t.get("addr:street") or "","suburb":t.get("addr:suburb") or ""})
# Added later, so they go at the end: codes and PTS ids follow the order, and staging already has the
# stations above. Edge-mode stations run behind an edge gateway (receipt printing, offline buffering).
EXTRA = [("Lusaka",5,-15.4167,28.2833,1,"city","edge")]
used=set(); out=[]
for town,pid,la,lo,n,size,*mode in [*TOWNS, *EXTRA]:
    near=sorted((km(la,lo,p["lat"],p["lon"]),i) for i,p in enumerate(pts) if i not in used)
    near=[(d,i) for d,i in near if d<12]
    # spread them out within a town: skip sites within 1.5 km of one already picked there
    chosen=[]
    for d,i in near:
        if len(chosen)>=n: break
        if any(km(pts[i]["lat"],pts[i]["lon"],pts[j]["lat"],pts[j]["lon"])<1.5 for j in chosen): continue
        chosen.append(i)
    for i in chosen:
        used.add(i); p=pts[i]
        out.append({"town":town,"province_id":pid,"size":size,**p,"dist_km":round(km(la,lo,p["lat"],p["lon"]),1),
                    **({"connection_mode":mode[0]} if mode else {})})
    if len(chosen)<n: print(f"# {town}: only {len(chosen)} of {n} within 12 km", file=sys.stderr)
json.dump(out, open(sys.argv[2],"w",encoding="utf-8"), indent=1)
print(len(out),"sites picked")
for o in out: print(f'{o["town"]:14} {o["lat"]:.5f},{o["lon"]:.5f} {o["dist_km"]:>4}km street={o["street"]!r} suburb={o["suburb"]!r} {o["osm"]}')
