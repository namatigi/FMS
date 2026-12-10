# -*- coding: utf-8 -*-
"""
Zambia Fuel Monitoring System  -  forecourt receipt-printer & PTS-2 / ATG enclosure, parametric FreeCAD model
=====================================================================================

Run inside FreeCAD (Macro > Execute) or headless:
    freecadcmd kiosk_model.py            (builds + saves FCStd/STEP next to this file)

Everything is generated from the parameter block below (all dimensions in mm).
Global axes:  X = left->right (as seen by the user standing in front)
              Y = front->back  (user stands at -Y)
              Z = up, Z = 0 is finished ground level (FGL)

Main assemblies
  A  Foundation      concrete plinth, grout pad, 4 x M16 J-anchor bolts, 3 x cable conduits
  B  Support         RHS 200x100x5 column, base plate 300x300x12 (4 holes), gussets,
                     head plate, cable exit window, hand-hole, earth boss
  C  Enclosure body  SS304 1.5 mm, 600 W x 600 H x 272 D, internal divider (2 compartments),
                     flat top flush with the doors (no canopy), louvres + filters, gland plate
  D  Doors           LH printer door (attendant key) with receipt slot, hood and funnel;
                     RH electrical door (technician key) with swing handle and document pocket
  E  Printer bay     Epson TM-T88VI mounted vertically (front paper exit) on WH-10 bracket,
                     carrier plate + full-extension telescopic drawer, spare-roll shelf
  F  Electrical bay  mounting plate, DIN rails, Schneider ABL8RPS24050 PSU, MCB, SPD, RCBO,
                     socket, terminals (power distribution + data), RS-485 SPDs,
                     PTS-2 BOX (IP box on DIN adaptor clips), Ethernet switch, earth bar, wiring ducts
  G  Cable entry     cable glands (M25/M20/M12 vent), bottom cable shroud, field cables
"""
import math
import os

import FreeCAD as App
import Part

V = App.Vector

# --------------------------------------------------------------------------------------
# PARAMETERS
# --------------------------------------------------------------------------------------
P = dict(
    # --- enclosure body ---------------------------------------------------------------
    W=600.0, H=600.0, D=250.0,          # D = flange (door stop) to back; body front is FRONT
    FRONT=-22.0, GAP=2.0,               # flush doors: body walls run forward to the door face (y=-22); 2 mm door gaps
    ZA=495.0, WD3_Z0=405.0,             # top DIN rail (A) centre / lower edge of duct WD3
    T=1.5,                              # body sheet thickness (SS304)
    FL=20.0,                            # front return flange width (door seal land)
    DIV_X=235.0,                        # divider centre line (printer bay | electrical bay)
    MULL=20.0,                          # centre mullion width
    ENC_Z=1200.0,                       # underside of enclosure above FGL  ("about 1.2 m")
    EX0=-300.0, EY0=-190.0,             # enclosure local origin in global coordinates
    # --- column / foundation ----------------------------------------------------------
    RHS_W=200.0, RHS_D=100.0, RHS_T=5.0,
    BP=300.0, BP_T=12.0, BP_HOLE=18.0, BP_BOLT=125.0,   # base plate, bolt offset from centre
    PLINTH=500.0, PLINTH_UP=75.0, PLINTH_DN=600.0, GROUT=25.0,
    # --- printer (Epson TM-T88VI, vertical / front-exit orientation) ---------------------
    PR_W=145.0, PR_H=195.0, PR_D=148.0,
    PR_EXIT_FROM_TOP=45.0, PR_EXIT_X_OFF=5.5,
    PR_STEP=20.0, PR_STEP_H=90.0,       # back is stepped: lower part sticks out 20, step 90 high (both user-confirmed)
    STANDOFF=17.0,                      # WH-10 bracket to carrier plate standoffs (clears the step by 5 mm)
    TRAY_Z=30.0,                        # drawer tray underside
    PR_Z=85.0,                          # printer bottom (connector side) above enclosure floor
    PR_Y=12.0,                          # printer front face behind body front plane
    SLIDE_L=200.0, SLIDE_T=12.7, SLIDE_H=45.0,
    # --- Technotrade PTS-2 BOX (client data 160 W x 110 H x 45 D) ----------------------
    PTS_W=160.0, PTS_H=110.0, PTS_D=45.0, PTS_X0=362.0, PTS_ADP=10.0,   # IP box on DIN adaptor clips
)

# State of moving parts (overridden for the "service" variant)
STATE_CLOSED = dict(door_l=0.0, door_r=0.0, drawer=0.0, cover=0.0, receipt=True, ground=True)
STATE_SERVICE = dict(door_l=-110.0, door_r=105.0, drawer=170.0, cover=95.0, receipt=False, ground=True)

FONT_DIR = "/System/Library/Fonts/Supplemental/"
FONT_FILE = "Arial Bold.ttf"

# --------------------------------------------------------------------------------------
# COLOURS
# --------------------------------------------------------------------------------------
C = dict(
    SS=(0.80, 0.81, 0.82), SS_D=(0.62, 0.63, 0.65), GALV=(0.72, 0.74, 0.72),
    POLE=(0.22, 0.26, 0.30), CONC=(0.72, 0.71, 0.68), GROUT=(0.55, 0.55, 0.53),
    GROUND=(0.42, 0.40, 0.37), STEEL=(0.45, 0.46, 0.48), ZINC=(0.78, 0.78, 0.74),
    BLACK=(0.07, 0.07, 0.08), RUBBER=(0.04, 0.04, 0.04), PRN=(0.12, 0.12, 0.13),
    PRN_G=(0.42, 0.43, 0.45), WHITE=(0.95, 0.95, 0.93), MOD=(0.93, 0.93, 0.91),
    PSU=(0.86, 0.87, 0.87), PTS=(0.15, 0.30, 0.55), TERM=(0.55, 0.57, 0.60),
    TERM_N=(0.20, 0.35, 0.78), TERM_PE=(0.40, 0.70, 0.15), DUCT=(0.62, 0.64, 0.66),
    DIN=(0.82, 0.83, 0.84), GLAND=(0.13, 0.13, 0.14), CAB_P=(0.05, 0.05, 0.05),
    CAB_D=(0.50, 0.52, 0.55), CAB_IS=(0.30, 0.60, 0.90), CAB_LAN=(0.20, 0.55, 0.30),
    YEL=(0.98, 0.80, 0.05), CU=(0.82, 0.50, 0.25), PAPER=(0.99, 0.99, 0.97),
    FILTER=(0.86, 0.86, 0.90), GREEN=(0.10, 0.60, 0.25), RED=(0.85, 0.10, 0.10),
    ORANGE=(0.95, 0.45, 0.05), PVC=(0.55, 0.55, 0.57), DARK=(0.25, 0.25, 0.27),
)

# --------------------------------------------------------------------------------------
# GEOMETRY HELPERS
# --------------------------------------------------------------------------------------

def box(x0, y0, z0, x1, y1, z1):
    xa, xb = sorted((x0, x1)); ya, yb = sorted((y0, y1)); za, zb = sorted((z0, z1))
    return Part.makeBox(xb - xa, yb - ya, zb - za, V(xa, ya, za))


def cylz(r, x, y, z0, z1):
    return Part.makeCylinder(r, z1 - z0, V(x, y, z0), V(0, 0, 1))


def cyly(r, x, z, y0, y1):
    return Part.makeCylinder(r, y1 - y0, V(x, y0, z), V(0, 1, 0))


def cylx(r, y, z, x0, x1):
    return Part.makeCylinder(r, x1 - x0, V(x0, y, z), V(1, 0, 0))


def tube_z(ro, ri, x, y, z0, z1):
    return cylz(ro, x, y, z0, z1).cut(cylz(ri, x, y, z0 - 1, z1 + 1))


def hexz(af, x, y, z0, z1):
    r = af / math.sqrt(3.0)
    pts = [V(x + r * math.cos(math.radians(30 + 60 * i)), y + r * math.sin(math.radians(30 + 60 * i)), z0)
           for i in range(6)]
    return Part.Face(Part.makePolygon(pts + [pts[0]])).extrude(V(0, 0, z1 - z0))


def hexy(af, x, z, y0, y1):
    r = af / math.sqrt(3.0)
    pts = [V(x + r * math.cos(math.radians(60 * i)), y0, z + r * math.sin(math.radians(60 * i)))
           for i in range(6)]
    return Part.Face(Part.makePolygon(pts + [pts[0]])).extrude(V(0, y1 - y0, 0))


def prism_yz(pts, x0, x1):
    """closed polygon given as (y, z) pairs in plane x = x0, extruded to x1"""
    vs = [V(x0, y, z) for (y, z) in pts]
    return Part.Face(Part.makePolygon(vs + [vs[0]])).extrude(V(x1 - x0, 0, 0))


def prism_xz(pts, y0, y1):
    vs = [V(x, y0, z) for (x, z) in pts]
    return Part.Face(Part.makePolygon(vs + [vs[0]])).extrude(V(0, y1 - y0, 0))


def prism_xy(pts, z0, z1):
    vs = [V(x, y, z0) for (x, y) in pts]
    return Part.Face(Part.makePolygon(vs + [vs[0]])).extrude(V(0, 0, z1 - z0))


def fillet_edges(shape, r, axis=None):
    """fillet the edges parallel to axis ('x','y','z') or all edges"""
    try:
        if axis is None:
            edges = shape.Edges
        else:
            idx = 'xyz'.index(axis)
            edges = []
            for e in shape.Edges:
                a, b = e.Vertexes[0].Point, e.Vertexes[-1].Point
                d = [abs(a.x - b.x), abs(a.y - b.y), abs(a.z - b.z)]
                if d[idx] > 1e-3 and sum(d) - d[idx] < 1e-3:
                    edges.append(e)
        return shape.makeFillet(r, edges)
    except Exception:
        return shape


def rbox(x0, y0, z0, x1, y1, z1, r, axis=None):
    return fillet_edges(box(x0, y0, z0, x1, y1, z1), r, axis)


def comp(shapes):
    return Part.makeCompound([s for s in shapes if s is not None])


def fuse_all(shapes):
    s = shapes[0]
    for o in shapes[1:]:
        s = s.fuse(o)
    try:
        s = s.removeSplitter()
    except Exception:
        pass
    return s


def cut_all(shape, tools):
    for t in tools:
        shape = shape.cut(t)
    return shape


def text_solid(txt, height, x, y, z, depth=0.6, plane='front', center=False):
    """Embossed text. plane='front' -> reads in XZ, extruded toward -Y; 'top' -> XY"""
    try:
        wires = Part.makeWireString(txt, FONT_DIR, FONT_FILE, height, 0)
        faces = []
        for ch in wires:
            if not ch:
                continue
            try:
                faces.append(Part.makeFace(ch, 'Part::FaceMakerBullseye'))
            except Exception:
                pass
        if not faces:
            return None
        sol = comp([f.extrude(V(0, 0, depth)) for f in faces])
        bb = sol.BoundBox
        dx = -bb.XMin - (bb.XLength / 2.0 if center else 0.0)
        sol.translate(V(dx, -bb.YMin, 0))
        if plane == 'front':
            sol.rotate(V(0, 0, 0), V(1, 0, 0), 90)        # XY -> XZ, extrusion toward -Y
        sol.translate(V(x, y, z))
        return sol
    except Exception as ex:  # font missing etc.
        App.Console.PrintWarning("text '%s' skipped: %s\n" % (txt, ex))
        return None


def pipe_along(points, dia):
    """round cable/pipe swept along a smooth spline through points (list of tuples)"""
    pts = [V(*p) for p in points]
    sp = Part.BSplineCurve()
    sp.interpolate(pts)
    edge = sp.toShape()
    tan = sp.tangent(sp.FirstParameter)[0]
    circ = Part.Wire(Part.makeCircle(dia / 2.0, pts[0], tan))
    return Part.Wire(edge).makePipeShell([circ], True, True)


# --------------------------------------------------------------------------------------
# DOCUMENT BUILDER
# --------------------------------------------------------------------------------------

class Builder(object):
    def __init__(self, doc):
        self.doc = doc
        self.groups = {}
        self.objs = []

    def group(self, name, parent=None):
        g = self.doc.addObject("App::DocumentObjectGroup", name)
        g.Label = name
        if parent is not None:
            self.groups[parent].addObject(g)
        self.groups[name] = g
        return name

    def add(self, shape, name, grp, color, transp=0, local=False, tag="", desc="", mat=""):
        if shape is None:
            return None
        s = shape.copy()
        if local:
            s.translate(V(P['EX0'], P['EY0'], P['ENC_Z']))
        o = self.doc.addObject("Part::Feature", name.replace(" ", "_").replace("-", "_"))
        o.Label = name
        o.Shape = s
        for prop, typ, val in (("Tag", "App::PropertyString", tag),
                               ("Description", "App::PropertyString", desc),
                               ("Material", "App::PropertyString", mat)):
            o.addProperty(typ, prop, "Kiosk")
            setattr(o, prop, val)
        o.addProperty("App::PropertyColor", "Colour", "Kiosk")
        o.Colour = tuple(color)
        o.addProperty("App::PropertyPercent", "Transp", "Kiosk")
        o.Transp = int(transp)
        if App.GuiUp:
            apply_colour(o)
        self.groups[grp].addObject(o)
        self.objs.append(o)
        return o


def apply_colour(o):
    try:
        vo = o.ViewObject
        vo.ShapeColor = tuple(o.Colour)[:3]
        vo.Transparency = int(o.Transp)
        try:
            vo.LineColor = (0.15, 0.15, 0.15)
            vo.LineWidth = 1.0
        except Exception:
            pass
    except Exception:
        pass


# --------------------------------------------------------------------------------------
# A + B : FOUNDATION AND SUPPORT COLUMN (global coordinates)
# --------------------------------------------------------------------------------------

def build_foundation(b, st):
    g = b.group("A_Foundation")
    pu, pd, pl = P['PLINTH_UP'], P['PLINTH_DN'], P['PLINTH'] / 2
    conduit_x = (-60.0, 0.0, 60.0)
    zb, R = -380.0, 150.0

    # conduits (PVC Ø50 x 3) - vertical riser + 90° long bend + horizontal run
    conduits = []
    for i, cx in enumerate(conduit_x):
        segs_o, segs_i = [], []
        for r, lst in ((25.0, segs_o), (22.0, segs_i)):
            lst.append(cylz(r, cx, 0, zb, pu + (0 if r == 25 else 1)))
            prof = Part.Face(Part.Wire(Part.makeCircle(r, V(cx, 0, zb), V(0, 0, 1))))
            lst.append(prof.revolve(V(cx, -R, zb), V(-1, 0, 0), 90))
            lst.append(cyly(r, cx, zb - R, -R - (450 - R) - (1 if r == 22 else 0), -R))
        o = fuse_all(segs_o)
        i_ = fuse_all(segs_i)
        conduits.append(o.cut(i_))
    names = ("Conduit C1 - mains 230VAC", "Conduit C2 - pump comms + LAN", "Conduit C3 - ATG (IS) power + data")
    for c, n in zip(conduits, names):
        b.add(c, n, g, C['PVC'], tag=n.split()[1], desc=n, mat="PVC Ø50 heavy duty")

    bolt_pos = [(sx * P['BP_BOLT'], sy * P['BP_BOLT']) for sx in (-1, 1) for sy in (-1, 1)]
    bpz = pu + P['GROUT']             # base plate underside
    bolts = []
    for (x, y) in bolt_pos:
        dx = (1 if x > 0 else -1)
        shank = cylz(8.0, x, y, -420, bpz + P['BP_T'] + 33)
        hook = cylx(8.0, y, -420, min(x, x + dx * 60), max(x, x + dx * 60))
        bolts.append(fuse_all([shank, hook, Part.makeSphere(8.0, V(x, y, -420))]))

    def hexnut(x, y, z0, z1):
        return hexz(24, x, y, z0, z1).cut(cylz(8.0, x, y, z0 - 1, z1 + 1))

    plinth = box(-pl, -pl, -pd, pl, pl, pu)
    try:
        top_edges = [e for e in plinth.Edges if all(abs(v.Point.z - pu) < 1e-6 for v in e.Vertexes)]
        plinth = plinth.makeChamfer(15.0, top_edges)
    except Exception:
        pass
    plinth = cut_all(plinth, [fuse_all([cylz(25.0, cx, 0, zb, pu + 1),
                                        Part.Face(Part.Wire(Part.makeCircle(25.0, V(cx, 0, zb), V(0, 0, 1)))).revolve(V(cx, -R, zb), V(-1, 0, 0), 90),
                                        cyly(25.0, cx, zb - R, -460, -R)]) for cx in conduit_x])
    plinth = cut_all(plinth, bolts)
    b.add(plinth, "Concrete plinth 500x500x675", g, C['CONC'], tag="FND1",
          desc="Concrete plinth C25/30, 500x500, 600 below FGL, 75 above FGL, 15 chamfer",
          mat="Concrete C25/30 + T10 cage")

    gz0, gz1 = pu, pu + P['GROUT']
    grout = box(-165, -165, gz0, 165, 165, gz1)
    grout = cut_all(grout, [cylz(28.0, cx, 0, gz0 - 1, gz1 + 1) for cx in conduit_x] +
                    [cylz(9.0, x, y, gz0 - 1, gz1 + 1) for x, y in bolt_pos] +
                    [hexz(24, x, y, bpz - 13, bpz) for x, y in bolt_pos])
    b.add(grout, "Non-shrink grout pad 25", g, C['GROUT'], tag="FND2",
          desc="Non-shrink cementitious grout under base plate, 25 thick", mat="Grout")

    if st.get('ground', True):
        ground = box(-700, -700, -60, 700, 700, 0).cut(box(-pl - 1, -pl - 1, -61, pl + 1, pl + 1, 1))
        b.add(ground, "Forecourt paving (reference)", g, C['GROUND'], transp=55, tag="REF",
              desc="Finished ground level reference only")

    # J anchor bolts M16 + levelling nuts + washers + nuts + lock nuts
    for i, (x, y) in enumerate(bolt_pos):
        bolt = bolts[i]
        b.add(bolt, "Anchor bolt M16 J-type %d" % (i + 1), g, C['ZINC'], tag="FND3",
              desc="M16 x 600 J-bolt, HDG, cast in plinth", mat="Gr 8.8 HDG")
        hw = comp([hexnut(x, y, bpz - 13, bpz),                                         # levelling nut
                   tube_z(15, 8.5, x, y, bpz + P['BP_T'], bpz + P['BP_T'] + 3),          # washer
                   hexnut(x, y, bpz + P['BP_T'] + 3, bpz + P['BP_T'] + 16),              # nut
                   hexnut(x, y, bpz + P['BP_T'] + 16, bpz + P['BP_T'] + 26)])            # lock nut
        b.add(hw, "Anchor nuts+washer %d" % (i + 1), g, C['ZINC'], tag="FND4",
              desc="M16 levelling nut, washer, nut + lock nut", mat="HDG")
    return conduit_x


def build_support(b, st):
    g = b.group("B_Support_Column")
    bpz = P['PLINTH_UP'] + P['GROUT']
    bpt = bpz + P['BP_T']
    w, d, t = P['RHS_W'] / 2, P['RHS_D'] / 2, P['RHS_T']
    ztop = P['ENC_Z'] - 10.0          # underside of head plate

    # base plate 300x300x12 with 4 x Ø18 + 3 x Ø56 cable holes
    bp = box(-P['BP'] / 2, -P['BP'] / 2, bpz, P['BP'] / 2, P['BP'] / 2, bpt)
    bp = fillet_edges(bp, 10.0, 'z')
    holes = [cylz(P['BP_HOLE'] / 2, sx * P['BP_BOLT'], sy * P['BP_BOLT'], bpz - 1, bpt + 1)
             for sx in (-1, 1) for sy in (-1, 1)]
    holes += [cylz(28.0, cx, 0, bpz - 1, bpt + 1) for cx in (-60.0, 0.0, 60.0)]
    b.add(cut_all(bp, holes), "Base plate 300x300x12", g, C['POLE'], tag="SUP1",
          desc="Base plate 300x300x12, 4 x Ø18 on 250x250 PCD, 3 x Ø56 cable holes",
          mat="S275JR, HDG + powder coat")

    # RHS column 200x100x5
    outer = fillet_edges(box(-w, -d, bpt, w, d, ztop), 10.0, 'z')
    inner = fillet_edges(box(-w + t, -d + t, bpt - 1, w - t, d - t, ztop + 1), 5.0, 'z')
    col = outer.cut(inner)
    # cable exit window (front face, just below head plate) + hand-hole (rear face)
    exit_win = rbox(-60, -d - 1, 1050, 60, -d + t + 1, 1150, 15.0, 'y')
    hand = rbox(-40, d - t - 1, 350, 40, d + 1, 550, 15.0, 'y')
    col = col.cut(exit_win).cut(hand)
    b.add(col, "RHS column 200x100x5 L=%d" % int(ztop - bpt), g, C['POLE'], tag="SUP2",
          desc="Rectangular hollow section 200x100x5, cable exit 120x100 front, hand-hole 80x200 rear",
          mat="S355J2H, HDG + powder coat RAL 7016")

    # gussets (4)
    gus = []
    gus.append(prism_xz([(w, bpt), (w + 50, bpt), (w, bpt + 150)], -5, 5))
    gus.append(prism_xz([(-w, bpt), (-w - 50, bpt), (-w, bpt + 150)], -5, 5))
    gus.append(prism_yz([(d, bpt), (d + 95, bpt), (d, bpt + 150)], -5, 5))
    gus.append(prism_yz([(-d, bpt), (-d - 95, bpt), (-d, bpt + 150)], -5, 5))
    b.add(comp(gus), "Gussets 10 mm (4x)", g, C['POLE'], tag="SUP3",
          desc="Triangular stiffeners 10 thk, fillet weld 6 all round", mat="S275JR")

    # head plate 280 x 110 x 10, bolted to enclosure floor with 4 x M10
    hp = box(-140, -50, ztop, 140, 60, ztop + 10)
    hpos = [(-122, -25), (-122, 35), (122, -25), (122, 35)]
    hp = cut_all(hp, [cylz(5.5, x, y, ztop - 1, ztop + 11) for x, y in hpos])
    b.add(hp, "Head plate 280x110x10", g, C['POLE'], tag="SUP4",
          desc="Head plate welded to column, 4 x Ø11 for M10 enclosure fixing", mat="S275JR")
    bolts = []
    for x, y in hpos:
        bolts.append(hexz(17, x, y, ztop - 6.4, ztop))
        bolts.append(cylz(5.0, x, y, ztop - 6.4, P['ENC_Z'] + 18))
        bolts.append(tube_z(10, 5.3, x, y, P['ENC_Z'] + 4.5, P['ENC_Z'] + 6.5))
        bolts.append(hexz(17, x, y, P['ENC_Z'] + 6.5, P['ENC_Z'] + 14.5))
    b.add(comp(bolts), "Enclosure fixing M10x30 A4 (4x)", g, C['ZINC'], tag="SUP5",
          desc="M10 bolts, washers, nyloc nuts A4 stainless")

    # cable-exit edge protection + hand-hole cover + earth boss
    trim = box(-63, -d - 3, 1047, 63, -d, 1153).cut(box(-60, -d - 4, 1050, 60, -d + 1, 1150))
    b.add(trim, "Edge protection grommet strip", g, C['RUBBER'], tag="SUP6",
          desc="EPDM U-edge trim on cable exit window")
    cov = rbox(-55, d, 335, 55, d + 3, 565, 8.0, 'y')
    cov = comp([cov, cyly(5, 0, 350, d + 3, d + 7), cyly(5, 0, 550, d + 3, d + 7)])
    b.add(cov, "Hand-hole cover", g, C['POLE'], tag="SUP7",
          desc="Bolted hand-hole cover 110x230x3, 2 x M6 tamper screws")
    earth = comp([cylx(10, 0, 300, w, w + 12), cylx(5, 0, 300, w + 12, w + 35), hexy(13, w + 22, 300, -5, 5)])
    earth = comp([cylx(10, 0, 300, w, w + 12), cylx(5, 0, 300, w + 12, w + 35)])
    b.add(earth, "Earth boss M10", g, C['CU'], tag="SUP8",
          desc="Welded earth boss + M10 stud for earth electrode / equipotential bonding")


# --------------------------------------------------------------------------------------
# C : ENCLOSURE BODY (local coordinates: origin = front-left-bottom corner of body)
# --------------------------------------------------------------------------------------

def build_body(b, st):
    g = b.group("C_Enclosure_Body")
    W, H, D, T, FL = P['W'], P['H'], P['D'], P['T'], P['FL']
    dx = P['DIV_X']
    m0, m1 = dx - P['MULL'] / 2, dx + P['MULL'] / 2

    F = P['FRONT']
    shell = box(0, F, 0, W, D, H).cut(box(T, F - 1, T, W - T, D - T, H - T))   # walls run forward to the flush door face
    frame = box(0, 0, 0, W, T, H)
    frame = frame.cut(box(T + FL, -1, T + FL, m0, T + 1, H - T - FL))
    frame = frame.cut(box(m1, -1, T + FL, W - T - FL, T + 1, H - T - FL))
    frame = fuse_all([frame, box(T, T, T, 2 * T, 20, H - T), box(W - 2 * T, T, T, W - T, 20, H - T),
                      box(2 * T, T, H - 2 * T, W - 2 * T, 20, H - T), box(2 * T, T, T, W - 2 * T, 12, 2 * T)])
    body = shell.fuse(frame)
    cuts = [box(270, 25, -1, 565, 115, T + 1)]                               # gland window
    cuts += [cylz(5.5, x, y, -1, T + 1) for x, y in [(178, 165), (178, 225), (422, 165), (422, 225)]]
    cuts += [box(-1, 70, 490, T + 1, 180, 570)]                              # LH louvre
    cuts += [box(W - T - 1, 60, 80, W + 1, 190, 170), box(W - T - 1, 60, 470, W + 1, 190, 560)]  # RH louvres
    body = cut_all(body, cuts)
    b.add(body, "Enclosure body %dx%dx%d" % (W, H, D - F), g, C['SS'], local=True, tag="ENC1",
          desc="Body SS304 1.5 mm, welded corners, 20 mm front seal flange, IP55",
          mat="AISI 304 #4 brushed")

    # divider / mullion (separates SELV printer bay from 230 V electrical bay)
    div = box(dx - T / 2, T, T, dx + T / 2, D - T, H - T)
    div = div.cut(box(160, 140, 0, 440, D, T + 3.01))
    div = div.cut(box(dx - T, T - 0.01, T - 0.01, dx + T, 12, 2 * T))            # notch over frame bottom return
    div = div.cut(box(dx - T, T - 0.01, H - 2 * T, dx + T, 20, H - T + 0.01))    # notch over frame top return
    div = div.cut(cylx(16, 225, 60, dx - 5, dx + 5))
    b.add(div, "Compartment divider", g, C['SS'], local=True, tag="ENC2",
          desc="Internal divider 1.5 SS, segregates printer bay (24 V) from 230 V bay", mat="AISI 304")
    gr = cylx(19, 225, 60, dx - 4, dx + 4).cut(cylx(11, 225, 60, dx - 5, dx + 5))
    b.add(gr, "Divider grommet Ø32", g, C['RUBBER'], local=True, tag="ENC3",
          desc="Rubber grommet for printer power + data cable")

    # floor reinforcement (column fixing)
    rp = box(160, 140, T, 440, D - T, T + 3)
    rp = cut_all(rp, [cylz(5.5, x, y, 0, 10) for x, y in [(178, 165), (178, 225), (422, 165), (422, 225)]])
    b.add(rp, "Floor reinforcement plate 3mm", g, C['SS_D'], local=True, tag="ENC4",
          desc="Doubler plate 3 mm under column fixing bolts", mat="AISI 304")

    # gland plate + gasket
    gas = box(260, 15, T, 575, 125, T + 2).cut(box(270, 25, 0, 565, 115, 10))
    b.add(gas, "Gland plate gasket", g, C['RUBBER'], local=True, tag="ENC5", desc="EPDM gasket 2 mm")
    gp = box(260, 15, T + 2, 575, 125, T + 4)
    gp = cut_all(gp, [cylz(g_['thread'] / 2 + 0.3, g_['x'], g_['y'], 0, 10) for g_ in GLANDS])
    screws = [cylz(4.5, x, y, T + 4, T + 7) for x in (267, 417, 568) for y in (20, 120)]
    b.add(comp([gp] + screws), "Removable gland plate 315x110x2", g, C['SS'], local=True, tag="ENC6",
          desc="Removable gland plate SS 2 mm, 6 x M5, punched for glands G1-G9", mat="AISI 304")

    # louvres (outside) + filter mats (inside)
    def louvre(side, y0, y1, z0, z1):
        parts = []
        if side > 0:
            xo = W
            fr = box(xo, y0 - 10, z0 - 10, xo + 6, y1 + 10, z1 + 10).cut(box(xo - 1, y0, z0, xo + 7, y1, z1))
            parts.append(fr)
            n = int((z1 - z0) / 15)
            for i in range(n):
                zz = z0 + 4 + i * 15
                parts.append(prism_xz([(xo, zz), (xo + 6, zz - 8), (xo + 6, zz - 6.5), (xo, zz + 1.5)], y0, y1))
            filt = box(W - T - 6, y0 - 6, z0 - 6, W - T, y1 + 6, z1 + 6)
        else:
            xo = 0
            fr = box(xo - 6, y0 - 10, z0 - 10, xo, y1 + 10, z1 + 10).cut(box(xo - 7, y0, z0, xo + 1, y1, z1))
            parts.append(fr)
            n = int((z1 - z0) / 15)
            for i in range(n):
                zz = z0 + 4 + i * 15
                parts.append(prism_xz([(xo, zz), (xo - 6, zz - 8), (xo - 6, zz - 6.5), (xo, zz + 1.5)], y0, y1))
            filt = box(T, y0 - 6, z0 - 6, T + 6, y1 + 6, z1 + 6)
        return comp(parts), filt

    for i, (s, y0, y1, z0, z1) in enumerate([(-1, 70, 180, 490, 570), (1, 60, 190, 80, 170), (1, 60, 190, 470, 560)]):
        lv, fi = louvre(s, y0, y1, z0, z1)
        b.add(lv, "Louvre IP54 %d" % (i + 1), g, C['SS'], local=True, tag="ENC7",
              desc="Rain-proof louvre with insect mesh", mat="AISI 304")
        b.add(fi, "Filter mat %d" % (i + 1), g, C['FILTER'], local=True, tag="ENC8",
              desc="G3 filter mat, replaceable")

    # no canopy: the top wall is a flat, unpierced panel whose front edge lies in the door plane (y = FRONT)

    # external earth stud on RH wall
    es = comp([cylx(8, 225, 40, W, W + 6), cylx(4, 225, 40, W + 6, W + 25), hexy(13, W + 14, 40, 225 - 5, 225 + 5)])
    es = comp([cylx(8, 225, 40, W, W + 6), cylx(4, 225, 40, W + 6, W + 25)])
    b.add(es, "External earth stud M8", g, C['CU'], local=True, tag="ENC11",
          desc="Enclosure earth stud M8 brass, bonded to column earth boss")

    # internal: slide brackets in printer bay
    pb = []
    lw0, lw1 = 26.05, 28.05
    rw0, rw1 = 218.45, 220.45
    for (wx0, wx1, fx0, fx1) in ((lw0, lw1, T, lw0), (rw0, rw1, rw1, dx - T / 2)):
        pb.append(box(wx0, 21, 20, wx1, 210, 80))
        pb.append(box(fx0, 21, 18, fx1, 210, 20))
        pb.append(box(fx0, 21, 80, fx1, 210, 82))
    b.add(comp(pb), "Drawer slide brackets (2x)", g, C['SS_D'], local=True, tag="ENC12",
          desc="U-channel slide brackets 2 mm, fixed to side wall and divider", mat="AISI 304")

    # spare paper-roll shelf
    shelf = comp([box(T, 60, 330, dx - T / 2, D - T, 331.5), box(T, 60, 331.5, dx - T / 2, 61.5, 345),
                  box(T, D - 3, 300, dx - T / 2, D - T, 330)])
    b.add(shelf, "Spare roll shelf", g, C['SS'], local=True, tag="ENC13",
          desc="Shelf for 2 spare 80 mm thermal rolls", mat="AISI 304")
    rolls = [cylx(40, 150, 372, 25, 105).cut(cylx(6, 150, 372, 20, 110)),
             cylx(40, 150, 372, 130, 210).cut(cylx(6, 150, 372, 125, 215))]
    b.add(comp(rolls), "Spare thermal rolls 80x80 (2x)", g, C['PAPER'], local=True, tag="CON1",
          desc="Thermal paper 80 mm x Ø80 (TM-T88VI max Ø83)")


# --------------------------------------------------------------------------------------
# D : DOORS
# --------------------------------------------------------------------------------------

def slot_geom():
    pr_x0 = (P['T'] + P['FL'] + (P['DIV_X'] - P['MULL'] / 2)) / 2 - P['PR_W'] / 2
    xc = pr_x0 + P['PR_W'] / 2 + P['PR_EXIT_X_OFF']
    zc = P['PR_Z'] + P['PR_H'] - P['PR_EXIT_FROM_TOP']
    return pr_x0, xc, zc


# --------------------------------------------------------------------------------------
# DR4 / DR6 : 3D-PRINTED RECEIPT OUTLET PARTS
# coordinates: x and z measured from the slot centre, y = door-local (door skin outer face y=-22, inner y=-20)
# DR4 (outside, ASA) clamps the door skin against DR6 (inside, PETG/ASA); four snap tongues on DR6 lock into
# grooves on DR4's neck. Release only from inside (door open).
# --------------------------------------------------------------------------------------
RX = dict(BEZ_W=116.0, BEZ_Z0=-24.0, BEZ_Z1=56.0, BEZ_T=3.0, GASKET=1.5,
          NECK_HX=49.0, NECK_HZ=7.0, NECK_END=-4.0, SLOT_HX=46.0, SLOT_HZ=4.0,
          CUT_HX=50.0, CUT_HZ=8.0, CLR=0.4, WALL=1.6, SOCK_HX=52.5,
          TONGUE_X=(-38.0, 22.0), TONGUE_W=16.0, BARB=1.0,
          MOUTH_HX=55.0, MOUTH_HZ=12.5, MOUTH_Y=8.0, HOOD_ROOT=26.0, LIP_Z=-10.0, CHAMF=3.4)


def dr4_shapes():
    """outer part: bezel + neck + rain hood + catch lip; returns (body, embossed text)"""
    R = RX
    yb = -22.0 - R['GASKET']                    # bezel back (on the foam gasket)
    yf = yb - R['BEZ_T']                        # bezel front face
    hw = R['BEZ_W'] / 2
    zt, zl = R['HOOD_ROOT'], R['LIP_Z']
    bez = box(-hw, yf, R['BEZ_Z0'], hw, yb, R['BEZ_Z1'])
    neck = box(-R['NECK_HX'], yb, -R['NECK_HZ'], R['NECK_HX'], R['NECK_END'], R['NECK_HZ'])
    hood = prism_yz([(yf, zt), (-64, zt - 10), (-64, zt - 16), (-61.5, zt - 16), (-61.5, zt - 12), (yf, zt - 2.5)], -hw, hw)
    cheeks = [prism_yz([(yf, zt), (-64, zt - 10), (-64, zt - 16), (yf, -2)], xs, xs + 2.5) for xs in (-hw, hw - 2.5)]
    lip = prism_yz([(yf, zl), (-56, zl - 6), (-56, zl + 2), (-53.5, zl + 2), (-53.5, zl - 3.5), (yf, zl + 2.5)], -hw, hw)
    part = fuse_all([bez, neck, hood, lip] + cheeks)
    part = part.cut(box(-R['SLOT_HX'], yf - 1, -R['SLOT_HZ'], R['SLOT_HX'], R['NECK_END'] + 1, R['SLOT_HZ']))
    for x0 in R['TONGUE_X']:                    # snap grooves for DR6 barbs, top and bottom
        x1 = x0 + R['TONGUE_W']
        part = part.cut(box(x0 - 0.3, -16.2, R['NECK_HZ'] - 1.2, x1 + 0.3, -13.2, R['NECK_HZ'] + 0.5))
        part = part.cut(box(x0 - 0.3, -16.2, -R['NECK_HZ'] - 0.5, x1 + 0.3, -13.2, -R['NECK_HZ'] + 1.2))
    text = text_solid("RECEIPT", 11, 0.0, yf, 32.0, depth=0.8, center=True)
    return part, text


def dr4_gasket():
    R = RX
    hw = R['BEZ_W'] / 2
    return box(-hw, -22.0 - R['GASKET'], R['BEZ_Z0'], hw, -22.0, R['BEZ_Z1']).cut(
        box(-R['CUT_HX'] - 0.5, -25, -R['CUT_HZ'] - 0.5, R['CUT_HX'] + 0.5, -20, R['CUT_HZ'] + 0.5))


def door_cutout():
    R = RX
    return rbox(-R['CUT_HX'], -23, -R['CUT_HZ'], R['CUT_HX'], -19, R['CUT_HZ'], 2.0, 'y')


def dr6_shape():
    """inner part: flange + socket with 4 snap tongues + collar + funnel (mouth 110 x 28 -> slot 92 x 8)"""
    R = RX
    ci_x, ci_z = R['NECK_HX'] + R['CLR'], R['NECK_HZ'] + R['CLR']
    co_x, co_z = R['SOCK_HX'], ci_z + R['WALL']
    ye = R['NECK_END']
    fl = rbox(-62, -20, -20, 62, -17, 20, 5.0, 'y').cut(box(-ci_x, -21, -ci_z, ci_x, -16, ci_z))
    sock = box(-co_x, -17, -co_z, co_x, ye, co_z).cut(box(-ci_x, -18, -ci_z, ci_x, ye + 0.1, ci_z))
    barbs = []
    for x0 in R['TONGUE_X']:
        x1 = x0 + R['TONGUE_W']
        for s_ in (1, -1):
            za, zb_ = (ci_z - 0.1, co_z + 0.1) if s_ > 0 else (-co_z - 0.1, -ci_z + 0.1)
            sock = sock.cut(box(x0 - 1, -17.1, za, x0, -6, zb_))          # side slits
            sock = sock.cut(box(x1, -17.1, za, x1 + 1, -6, zb_))
            sock = sock.cut(box(x0 - 1, -17.1, za, x1 + 1, -16, zb_))      # free tip (1 mm gap to flange)
            zi = ci_z * s_
            zbarb = (ci_z - R['BARB']) * s_
            barbs.append(prism_yz([(-16, zi), (-15, zbarb), (-13.5, zbarb), (-13.5, zi)], x0, x1))
    def rect(y, hx, hz):
        return Part.makePolygon([V(-hx, y, -hz), V(hx, y, -hz), V(hx, y, hz), V(-hx, y, hz), V(-hx, y, -hz)])
    # collar: the neck tip stops on a 45-degree chamfer (self-supporting when printed flange-down)
    ch = R['CHAMF']
    collar = box(-co_x, ye, -co_z, co_x, ye + ch, co_z).cut(
        Part.makeLoft([rect(ye - 0.01, ci_x, ci_z), rect(ye + ch + 0.01, R['SLOT_HX'], R['SLOT_HZ'])], True))
    y0, y1 = ye + ch, R['MOUTH_Y']
    sx, sz, mx, mz = R['SLOT_HX'], R['SLOT_HZ'], R['MOUTH_HX'], R['MOUTH_HZ']
    kx, kz = (mx - sx) / (y1 - y0), (mz - sz) / (y1 - y0)
    outer = Part.makeLoft([rect(y0, sx + 2, sz + 2), rect(y1, mx + 2, mz + 2)], True)
    inner = Part.makeLoft([rect(y0 - 1, sx - kx, sz - kz), rect(y1 + 1, mx + kx, mz + kz)], True)
    return fuse_all([fl, sock, collar, outer.cut(inner)] + barbs)


def place_door(shape, side, ang):
    s = shape.copy()
    if ang:
        hx = P['T'] + P['GAP'] if side == 'L' else P['W'] - P['T'] - P['GAP']   # pivot at the door's front corner
        s.rotate(V(hx, P['FRONT'] - 2.5, 0), V(0, 0, 1), ang)
    return s


def build_doors(b, st):
    g = b.group("D_Doors")
    W, H = P['W'], P['H']
    dx = P['DIV_X']
    _, sxc, szc = slot_geom()

    za, zb2 = P['T'] + P['GAP'], H - P['T'] - P['GAP']          # flush doors sit inside the body frame

    def leaf(x0, x1):
        sk = box(x0, -22, za, x1, -2, zb2).cut(box(x0 + 2, -20, za + 2, x1 - 2, -1, zb2 - 2))
        gk = box(x0 + 4, -2, za + 4, x1 - 4, 0, zb2 - 4).cut(box(x0 + 12, -3, za + 12, x1 - 12, 1, zb2 - 12))
        return sk, gk

    py_ = P['FRONT'] - 2.5                                   # hinge pin axis, 2.5 mm proud of the flush face

    def hinges(side):
        """flush-door lift-off hinges: knuckle at the door's front corner, leaf on the door face"""
        parts = []
        px_ = P['T'] + P['GAP'] if side == 'L' else W - P['T'] - P['GAP']
        for z0 in (70.0, H - 130.0):
            parts.append(cylz(2.5, px_, py_, z0, z0 + 60))
            parts.append(cylz(2.8, px_, py_, z0 + 60, z0 + 62))
            if side == 'L':
                parts.append(box(px_, -24, z0 + 2, px_ + 22, -22, z0 + 58))
            else:
                parts.append(box(px_ - 22, -24, z0 + 2, px_, -22, z0 + 58))
        return comp(parts)

    def hinge_body(side):
        """body leaf wraps the front edge of the side wall"""
        parts = []
        for z0 in (70.0, H - 130.0):
            if side == 'L':
                parts += [box(-2, py_ - 2.5, z0 + 2, 1.0, P['FRONT'], z0 + 58), box(-2, P['FRONT'], z0 + 2, 0, 20, z0 + 58)]
            else:
                parts += [box(W - 1.0, py_ - 2.5, z0 + 2, W + 2, P['FRONT'], z0 + 58), box(W, P['FRONT'], z0 + 2, W + 2, 20, z0 + 58)]
        return comp(parts)

    # ---------------- LH printer door ----------------
    aL = st['door_l']
    lx0, lx1 = P['T'] + P['GAP'], dx - P['GAP']
    sk, gk = leaf(lx0, lx1)
    cut = door_cutout()
    cut.translate(V(sxc, 0, szc))
    sk = sk.cut(cut).cut(cyly(9.8, lx1 - 23, 330, -23, -19))
    b.add(place_door(sk, 'L', aL), "LH printer door", g, C['SS'], local=True, tag="DR1",
          desc="Printer compartment door 2 mm SS, cutout 100x16 R2 for DR4/DR6, attendant key", mat="AISI 304")
    b.add(place_door(gk, 'L', aL), "LH door gasket", g, C['RUBBER'], local=True, tag="DR2",
          desc="EPDM sponge gasket 12x4")
    b.add(place_door(hinges('L'), 'L', aL), "LH door hinges (2x)", g, C['SS_D'], local=True, tag="DR3",
          desc="Flush-door lift-off hinges (stainless), pivot at door front corner, 120°")
    b.add(hinge_body('L'), "LH hinge body leaves", g, C['SS_D'], local=True, tag="DR3")

    # receipt outlet: 3D-printed DR4 (outside) + DR6 (inside), snap-locked through the door cutout
    def at_slot(sh):
        sh = sh.copy()
        sh.translate(V(sxc, 0, szc))
        return place_door(sh, 'L', aL)
    d4, d4t = dr4_shapes()
    b.add(at_slot(d4), "DR4 receipt bezel + hood (3D printed)", g, (0.16, 0.17, 0.19), local=True, tag="DR4",
          desc="3D-printed ASA bezel with rain hood, catch lip and RECEIPT lettering; neck through door cutout",
          mat="ASA (UV-stable), black")
    if d4t is not None:
        b.add(at_slot(d4t), "DR4 embossed text RECEIPT", g, C['WHITE'], local=True, tag="DR4",
              desc="Embossed lettering, part of DR4 (paint-filled white)")
    b.add(at_slot(dr4_gasket()), "DR4 gasket EPDM foam 1.5", g, C['RUBBER'], local=True, tag="DR4g",
          desc="Self-adhesive EPDM foam gasket 1.5 mm under DR4 bezel")
    b.add(at_slot(dr6_shape()), "DR6 receipt funnel (3D printed)", g, (0.95, 0.55, 0.12), local=True, tag="DR6",
          desc="3D-printed PETG/ASA funnel 110x28 -> 92x8 with 4 snap tongues locking onto DR4 neck",
          mat="PETG or ASA")
    tx2 = text_solid("PAPER ROLL ACCESS", 7, 20, -22, H - 40, depth=0.4)
    if tx2 is not None:
        b.add(place_door(tx2, 'L', aL), "Text PAPER ROLL ACCESS", g, C['DARK'], local=True, tag="DR5")

    # printer door: key lock only - quarter-turn cam lock, key A (attendant); no handle, no padlock, no seal
    lk = comp([cyly(12, lx1 - 23, 330, -25, -22), cyly(9.5, lx1 - 23, 330, -22, 2),
               hexy(22, lx1 - 23, 330, -20, -17).cut(cyly(9.6, lx1 - 23, 330, -21, -16)),   # lock nut behind skin
               box(lx1 - 37, 2, 325, dx - P['T'] / 2 - 0.5, 5, 335)])          # cam hooks behind the mullion flange
    b.add(place_door(lk, 'L', aL), "LH cam lock (key A)", g, C['SS_D'], local=True, tag="DR7",
          desc="Key lock only: quarter-turn cam lock Ø24 flange / Ø19 body, nut M19, cam behind divider flange, key A")
    kh = box(lx1 - 24, -25.6, 325, lx1 - 22, -25.0, 335)
    b.add(place_door(kh, 'L', aL), "LH lock keyway", g, C['BLACK'], local=True, tag="DR7")

    # ---------------- RH electrical door ----------------
    aR = st['door_r']
    rx0, rx1 = dx + P['GAP'], W - P['T'] - P['GAP']
    sk, gk = leaf(rx0, rx1)
    sk = sk.cut(box(rx0 + 18, -23, 190, rx0 + 42, -19, 330))
    b.add(place_door(sk, 'R', aR), "RH electrical door", g, C['SS'], local=True, tag="DR8",
          desc="Electrical compartment door 2 mm SS, swing handle, key B (technician)", mat="AISI 304")
    b.add(place_door(gk, 'R', aR), "RH door gasket", g, C['RUBBER'], local=True, tag="DR2")
    b.add(place_door(hinges('R'), 'R', aR), "RH door hinges (2x)", g, C['SS_D'], local=True, tag="DR3")
    b.add(hinge_body('R'), "RH hinge body leaves", g, C['SS_D'], local=True, tag="DR3")
    hx = rx0 + 30
    # padlock + seal hasp: two 3 mm tabs under the lever (one on the lever, one fixed to the housing),
    # drilled through along X with a padlock hole and a separate seal hole; either one stops the lever swinging out
    HZ0, HZ1, HY0 = 176.0, 200.0, -50.0                      # tab bottom/top, tab outer face
    PADLOCK_YZ, PADLOCK_D = (-33.0, 191.0), 8.5
    SEAL_YZ, SEAL_D = (-44.0, 181.0), 5.0
    holes = [cylx(PADLOCK_D / 2, PADLOCK_YZ[0], PADLOCK_YZ[1], hx - 6, hx + 6),
             cylx(SEAL_D / 2, SEAL_YZ[0], SEAL_YZ[1], hx - 6, hx + 6)]
    tab_lever = cut_all(box(hx - 4, HY0, HZ0, hx - 1, -26, HZ1), holes)
    tab_fixed = cut_all(box(hx + 1, HY0, HZ0, hx + 4, -26, HZ1), holes)
    handle = comp([box(hx - 15, -26, 172, hx + 15, -22, 335), box(hx - 11.5, -22, 191, hx + 11.5, -14, 329),
                   rbox(hx - 9, -42, 200, hx + 9, -26, 300, 4.0, 'z'),
                   cyly(7, hx, 318, -30, -26),
                   (box(hx - 30, 2, 255, hx + 15, 5, 265) if not aR else box(hx - 5, 2, 238, hx + 5, 5, 282)),
                   cyly(6, hx, 260, -20, 2),
                   tab_lever, tab_fixed])
    b.add(place_door(handle, 'R', aR), "RH swing handle lock (key B)", g, C['DARK'], local=True, tag="DR9",
          desc="Swing handle key B, IP65, with padlock hasp (hole Ø%g) and seal hole Ø%g in two 3 mm SS tabs"
               % (PADLOCK_D, SEAL_D))
    if not aR:                                                # shown fitted only with the door closed
        zc = PADLOCK_YZ[1] + 0.3 - 12.0                       # shackle arc centre (R12, Ø6 rod)
        ring = Part.makeTorus(12.0, 3.0, V(hx, PADLOCK_YZ[0], zc), V(0, 1, 0))
        arc = ring.common(box(hx - 20, PADLOCK_YZ[0] - 5, zc, hx + 20, PADLOCK_YZ[0] + 5, zc + 20))
        shackle = comp([arc, cylz(3.0, hx - 12, PADLOCK_YZ[0], 160, zc), cylz(3.0, hx + 12, PADLOCK_YZ[0], 160, zc)])
        body = rbox(hx - 20, PADLOCK_YZ[0] - 7.5, 122, hx + 20, PADLOCK_YZ[0] + 7.5, 160, 3.0, 'y')
        b.add(place_door(shackle, 'R', aR), "Padlock shackle", g, C['SS_D'], local=True, tag="DR9a",
              desc="Padlock 40 mm, Ø6 hardened shackle - supplied by the site owner")
        b.add(place_door(body, 'R', aR), "Padlock body 40 mm", g, (0.80, 0.62, 0.20), local=True, tag="DR9a",
              desc="Brass padlock body 40x38x15")
        wz = SEAL_YZ[1] - 6.5                                 # seal wire loop R6.5 through the seal hole
        wire = Part.makeTorus(6.5, 0.6, V(hx, SEAL_YZ[0], wz), V(0, 1, 0))
        tag_ = rbox(hx - 5, SEAL_YZ[0] - 3, 150, hx + 5, SEAL_YZ[0] + 3, wz - 6.5, 1.5, 'y')
        b.add(place_door(wire, 'R', aR), "Seal wire", g, C['SS'], local=True, tag="DR9b",
              desc="Tamper-evident seal wire Ø1.2")
        b.add(place_door(tag_, 'R', aR), "Seal body (numbered)", g, C['RED'], local=True, tag="DR9b",
              desc="Numbered tamper-evident seal - fitted by the site owner / authority")
    pocket = box(rx0 + 120, -20, 290, rx1 - 30, -6, 470).cut(box(rx0 + 122, -18, 292, rx1 - 32, -8, 480))
    b.add(place_door(pocket, 'R', aR), "Document pocket A4", g, C['DARK'], local=True, tag="DR10",
          desc="Wiring diagram / document pocket")
    nm = box(rx0 + 40, -22.6, H - 70, rx1 - 40, -22, H - 35)
    b.add(place_door(nm, 'R', aR), "Name plate", g, C['BLACK'], local=True, tag="DR11",
          desc="Engraved name plate 279.5x35, 'ZAMBIA FUEL MONITORING SYSTEM'")
    for txt, zc, h in (("ZAMBIA FUEL MONITORING SYSTEM", H - 52.5, 10.0),):       # zc = plate centre
        tt = text_solid(txt, h, (rx0 + rx1) / 2, -22.6, zc - 0.485 * h, depth=0.5, center=True)
        if tt is not None:
            b.add(place_door(tt, 'R', aR), "Text name plate", g, C['WHITE'], local=True, tag="DR11")
    # company brand plate, lower half of the RH door, centred under the name plate and below the handle
    bxc, bzc = (rx0 + rx1) / 2, 137.5
    brand = box(bxc - 122.5, -22.6, bzc - 22.5, bxc + 122.5, -22, bzc + 22.5)
    b.add(place_door(brand, 'R', aR), "Brand plate OXO AFRICA ZAMBIA", g, C['BLACK'], local=True, tag="DR13",
          desc="Brand plate 245x45, engraved traffolyte black/white (or etched SS), bonded with 3M VHB - no holes",
          mat="Traffolyte / SS")
    bt = text_solid("OXO AFRICA ZAMBIA", 16, bxc, -22.6, bzc - 7.75, depth=0.5, center=True)
    if bt is not None:
        b.add(place_door(bt, 'R', aR), "Text brand OXO AFRICA ZAMBIA", g, C['WHITE'], local=True, tag="DR13")
    tri_c = (rx1 - 80, 360.0)
    s_ = 60.0
    tri = prism_xz([(tri_c[0] - s_ / 2, tri_c[1]), (tri_c[0] + s_ / 2, tri_c[1]), (tri_c[0], tri_c[1] + s_ * 0.866)], -22.6, -22)
    bolt = prism_xz([(tri_c[0] + 2, tri_c[1] + 42), (tri_c[0] - 7, tri_c[1] + 22), (tri_c[0] + 1, tri_c[1] + 22),
                     (tri_c[0] - 3, tri_c[1] + 8), (tri_c[0] + 8, tri_c[1] + 28), (tri_c[0], tri_c[1] + 28),
                     (tri_c[0] + 6, tri_c[1] + 42)], -23.0, -22.6)
    b.add(place_door(tri, 'R', aR), "Warning label 230V", g, C['YEL'], local=True, tag="DR12",
          desc="ISO 7010 W012 electrical hazard label")
    b.add(place_door(bolt, 'R', aR), "Warning label symbol", g, C['BLACK'], local=True, tag="DR12")
    t3 = text_solid("230 V AC", 8, tri_c[0], -22.6, tri_c[1] - 16, depth=0.4, center=True)
    if t3 is not None:
        b.add(place_door(t3, 'R', aR), "Text 230V", g, C['BLACK'], local=True, tag="DR12")


# --------------------------------------------------------------------------------------
# E : PRINTER BAY (Epson TM-T88VI vertical, on drawer)
# --------------------------------------------------------------------------------------

def build_printer_bay(b, st):
    g = b.group("E_Printer_Bay")
    ext = st['drawer']
    pr_x0, sxc, szc = slot_geom()
    pw, ph, pd = P['PR_W'], P['PR_H'], P['PR_D']
    px0, px1 = pr_x0, pr_x0 + pw
    py0, py1 = P['PR_Y'], P['PR_Y'] + pd
    pz0, pz1 = P['PR_Z'], P['PR_Z'] + ph
    tz = P['TRAY_Z']
    tx0, tx1 = px0 - 10, px1 + 10
    st_ = P['SLIDE_T']

    def mv(s):
        s = s.copy()
        s.translate(V(0, -ext, 0))
        return s

    # telescopic slides (3-section, full extension, 45 kg)
    sl_fixed, sl_mid, sl_in = [], [], []
    for side in (-1, 1):
        if side < 0:
            xo = (tx0 - st_, tx0 - st_ + 4.0); xm = (xo[1], xo[1] + 4.35); xi = (xm[1], tx0)
        else:
            xo = (tx1 + st_ - 4.0, tx1 + st_); xm = (xo[0] - 4.35, xo[0]); xi = (tx1, xm[0])
        zc = tz + 20.0
        sl_fixed.append(box(xo[0], 5, zc - 22.5, xo[1], 5 + P['SLIDE_L'], zc + 22.5))
        sl_mid.append(box(xm[0], 5, zc - 19.5, xm[1], 5 + P['SLIDE_L'], zc + 19.5))
        sl_in.append(box(xi[0], 5, zc - 16.5, xi[1], 5 + P['SLIDE_L'], zc + 16.5))
    b.add(comp(sl_fixed), "Drawer slides - fixed members", g, C['ZINC'], local=True, tag="PB1",
          desc="Full-extension ball-bearing slides 200 mm, 45 mm high, lock-in/lock-out (pair)")
    mid = comp(sl_mid)
    mid.translate(V(0, -ext / 2.0, 0))
    b.add(mid, "Drawer slides - intermediate", g, C['STEEL'], local=True, tag="PB1")
    b.add(mv(comp(sl_in)), "Drawer slides - inner", g, C['ZINC'], local=True, tag="PB1")

    # tray + carrier plate
    ty1 = 225.0                                            # tray rear (overhangs the 200 mm slides by 20)
    rear = box(tx0, ty1 - 1.5, tz, tx1, ty1, tz + 40).cut(box(tx1 - 45, ty1 - 2, tz + 8, tx1 + 1, ty1 + 1, tz + 41))
    tray = [box(tx0, 5, tz, tx1, ty1, tz + 1.5),
            box(tx0, 5, tz, tx0 + 1.5, ty1, tz + 40), box(tx1 - 1.5, 5, tz, tx1, ty1, tz + 40), rear]
    fl = box(tx0, 5, tz, tx1, 6.5, tz + 20).cut(rbox((tx0 + tx1) / 2 - 25, 4, tz + 5, (tx0 + tx1) / 2 + 25, 8, tz + 15, 4.0, 'y'))
    tray.append(fl)
    cy0 = py1 + 8.0 + P['STANDOFF']                         # carrier plate front face: 5 mm behind the printer's step
    carrier = box(tx0 + 5, cy0, tz + 1.5, tx1 - 5, cy0 + 2, pz1 - 10)
    carrier = carrier.cut(rbox(px0 + 30, cy0 - 1, tz, px1 - 30, cy0 + 3, tz + 30, 6.0, 'y'))
    tray.append(carrier)
    tray.append(prism_yz([(cy0 + 2, tz + 1.5), (cy0 + 2, tz + 60), (cy0 + 32, tz + 1.5)], tx0 + 5, tx0 + 7))
    tray.append(prism_yz([(cy0 + 2, tz + 1.5), (cy0 + 2, tz + 60), (cy0 + 32, tz + 1.5)], tx1 - 7, tx1 - 5))
    b.add(mv(comp(tray)), "Printer drawer tray + carrier plate", g, C['SS'], local=True, tag="PB2",
          desc="Drawer tray 165x220 with finger pull, cable notch, and carrier plate set back to clear the printer's stepped back",
          mat="AISI 304 1.5 mm")
    zs = pz0 + P['PR_STEP_H']                               # top of the stepped (deeper) lower back
    wh = box(px0 + 10, py1, zs + 5, px1 - 10, py1 + 8, pz1 - 15)
    b.add(mv(wh), "Epson WH-10 wall hanging bracket", g, C['DARK'], local=True, tag="PB3",
          desc="Epson WH-10 bracket on the flat upper part of the printer's back")
    so = comp([cyly(4, x, z, py1 + 8, cy0) for x in (px0 + 25, px1 - 25) for z in (zs + 20, pz1 - 30)])
    b.add(mv(so), "WH-10 standoffs M4 x 17 (4x)", g, C['ZINC'], local=True, tag="PB4",
          desc="Stainless M4 standoffs 17 mm, WH-10 bracket to carrier plate")

    # printer: body + roll cover (opens frontwards about its lower edge)
    cov_x0, cov_z0, cov_z1 = px0 + 18.0, pz0 + 6.0, szc - 7.0
    cov_d = 18.0
    roll_y, roll_z = py0 + cov_d + 45.0, pz0 + 80.0
    body = rbox(px0, py0, pz0, px1, py1, pz1, 6.0)
    body = fuse_all([body, rbox(px0, py1 - 8, pz0, px1, py1 + P['PR_STEP'], pz0 + P['PR_STEP_H'], 6.0)])   # stepped back
    body = body.cut(box(cov_x0, py0 - 1, cov_z0, px1 + 1, py0 + cov_d, cov_z1))
    body = body.cut(cylx(43.5, roll_y, roll_z, sxc - 42, sxc + 42))
    body = body.cut(box(sxc - 42, py0 + cov_d - 1, roll_z - 43.5, sxc + 42, roll_y, roll_z + 43.5))   # open paper bucket
    body = body.cut(box(sxc - 41, py0 - 1, szc - 3, sxc + 41, py0 + 10, szc + 3))
    body = body.cut(box(px0 + 40, py0 + 40, pz0 - 1, px1 - 30, py1 - 15, pz0 + 6))
    b.add(mv(body), "Epson TM-T88VI printer body", g, C['PRN'], local=True, tag="PR1",
          desc="Epson TM-T88VI, upright (front exit), 145 W x 195 H x 148 D; lower back steps out 20 mm")
    cover = rbox(cov_x0, py0, cov_z0, px1 - 0.5, py0 + cov_d, cov_z1, 3.0, 'y')
    cang = st['cover']
    if cang:
        cover.rotate(V(0, py0, cov_z0), V(1, 0, 0), cang)
    b.add(mv(cover), "TM-T88VI roll paper cover", g, C['PRN'], local=True, tag="PR1",
          desc="Roll paper cover - opens frontwards (press cover-open button)")
    feat = comp([box(sxc - 50, py0 - 1.5, szc - 13, sxc + 50, py0, szc + 13).cut(box(sxc - 41, py0 - 2, szc - 3, sxc + 41, py0 + 1, szc + 3)),
                 box(px0 + 1, py0 - 1, pz0 + 60, cov_x0 - 1, py0, pz1 - 20),
                 box(px0 + 40, py0 + 40, pz0 + 5, px1 - 30, py1 - 15, pz0 + 6)])
    b.add(mv(feat), "TM-T88VI exit bezel + control strip", g, C['PRN_G'], local=True, tag="PR1")
    btn = comp([cyly(5, px0 + 9, pz1 - 35, py0 - 3, py0 - 1), cyly(5, px0 + 9, pz1 - 75, py0 - 3, py0 - 1)])
    b.add(mv(btn), "TM-T88VI power / feed buttons", g, C['BLACK'], local=True, tag="PR1")
    led = comp([cyly(1.8, px0 + 9, pz1 - 100 - i * 9, py0 - 1.8, py0 - 1.0) for i in range(2)])
    b.add(mv(led), "TM-T88VI status LEDs", g, C['GREEN'], local=True, tag="PR1")
    roll = cylx(41.5, roll_y, roll_z, sxc - 40, sxc + 40).cut(cylx(7, roll_y, roll_z, sxc - 45, sxc + 45))
    b.add(mv(roll), "Paper roll in printer 80mm", g, C['PAPER'], local=True, tag="CON1")
    tag_ = text_solid("EPSON", 8, (px0 + px1) / 2, py0 - 0.1, pz0 + 15, depth=0.3, center=True)
    if tag_ is not None and not cang:
        b.add(mv(tag_), "Printer logo", g, C['WHITE'], local=True, tag="PR1")

    # receipt being dispensed (closed state)
    if st.get('receipt') and not ext:
        rp = [box(sxc - 40, -40, szc - 0.25, sxc + 40, py0 + 2, szc + 0.25),
              prism_yz([(-40, szc + 0.25), (-75, szc - 12), (-75, szc - 12.5), (-40, szc - 0.25)], sxc - 40, sxc + 40)]
        b.add(comp(rp), "Printed receipt (illustrative)", g, C['PAPER'], local=True, tag="CON2",
              desc="Receipt issued through door slot")

    # printer power + data cables with service loop to divider grommet
    try:
        dx = P['DIV_X']
        # cables leave the printer's underside, pass the carrier-plate cut-out and the tray's rear notch
        c1 = pipe_along([(sxc - 10, py0 + 80, pz0 - 2), (sxc - 10, py0 + 86, tz + 22), (sxc + 5, cy0 + 25, tz + 24),
                         (tx1 - 20, ty1 - 12, tz + 30), (tx1 - 10, ty1 + 2, tz + 32), (dx - 10, 224, 62),
                         (dx + 6, 222, 62), (dx + 9, 222, 62.5)], 6.0)
        c2 = pipe_along([(sxc + 15, py0 + 90, pz0 - 2), (sxc + 15, py0 + 96, tz + 24), (sxc + 25, cy0 + 22, tz + 26),
                         (tx1 - 14, ty1 - 10, tz + 33), (tx1 - 6, ty1 + 4, tz + 28), (dx - 10, 229, 57),
                         (dx + 6, 228, 57), (dx + 9, 228, 56.5)], 5.0)
        b.add(comp([c1, c2]), "Printer DC + data cables (service loop)", g, C['CAB_P'], local=True, tag="W1",
              desc="24 V DC (Epson PS-180 type plug) + USB/LAN to PTS-2, 300 mm service loop")
    except Exception as ex:
        App.Console.PrintWarning("printer cable skipped: %s\n" % ex)


# --------------------------------------------------------------------------------------
# F : ELECTRICAL BAY
# --------------------------------------------------------------------------------------
YR = 228.5          # front face of DIN rails (local Y)
PL_Y = 236.0        # mounting plate front face


def din_rail(x0, x1, zc):
    p = [box(x0, YR + 6.5, zc - 12.5, x1, PL_Y, zc + 12.5),
         box(x0, YR, zc - 13.5, x1, PL_Y, zc - 12.5), box(x0, YR, zc + 12.5, x1, PL_Y, zc + 13.5),
         box(x0, YR, zc - 17.5, x1, YR + 1, zc - 13.5), box(x0, YR, zc + 13.5, x1, YR + 1, zc + 17.5)]
    return comp(p)


def modular(x0, w, zc, depth=70.0, head=45.0, full=85.0):
    base = box(x0, YR - 44, zc - full / 2, x0 + w, YR, zc + full / 2)
    hd = box(x0 + 0.3, YR - depth, zc - head / 2, x0 + w - 0.3, YR - 44, zc + head / 2)
    return base.fuse(hd)


def terminal(x0, w, zc, kind="std"):
    pts = [(YR, zc - 23.5), (YR, zc + 23.5), (YR - 18, zc + 23.5), (YR - 30, zc + 14), (YR - 42, zc + 8),
           (YR - 42, zc - 8), (YR - 30, zc - 14), (YR - 18, zc - 23.5)]
    s = prism_yz(pts, x0, x0 + w)
    if kind == "fuse":
        s = s.fuse(box(x0 + 0.5, YR - 54, zc - 6, x0 + w - 0.5, YR - 40, zc + 26))
    return s


def build_electrical(b, st):
    g = b.group("F_Electrical_Bay")
    dx = P['DIV_X']

    # mounting plate on 4 studs
    HP = P['H'] - 8.0
    plate = box(245, PL_Y, 8, 590, PL_Y + 2.5, HP)
    studs = comp([cyly(5, x, z, PL_Y + 2.5, P['D'] - P['T']) for x in (255, 580) for z in (18, HP - 10)])
    b.add(plate, "Mounting plate 345x%dx2.5" % (HP - 8), g, C['GALV'], local=True, tag="EB1",
          desc="Galvanised mounting plate 2.5 mm on 4 x M6 studs", mat="DX51D+Z275")
    b.add(studs, "Mounting plate studs M6 (4x)", g, C['SS_D'], local=True, tag="EB1")

    # wiring ducts 40x40 (grey, slotted) - horizontal + one vertical
    ducts = [box(272, PL_Y - 40, 65, 585, PL_Y, 105), box(272, PL_Y - 40, 180, 355, PL_Y, 220),
             box(272, PL_Y - 40, P['WD3_Z0'], 585, PL_Y, P['WD3_Z0'] + 40), box(247, PL_Y - 40, 65, 272, PL_Y, HP - 7)]
    slots = []
    for (x0, x1, z0, z1) in ((272, 585, 65, 105), (272, 355, 180, 220), (272, 585, P['WD3_Z0'], P['WD3_Z0'] + 40)):
        x = x0 + 8
        while x < x1 - 8:
            slots.append(box(x, PL_Y - 41, z0 - 0.5, x + 4, PL_Y - 8, z0 + 8))
            slots.append(box(x, PL_Y - 41, z1 - 8, x + 4, PL_Y - 8, z1 + 0.5))
            x += 12
    duct = cut_all(fuse_all(ducts), [comp(slots)])
    b.add(duct, "Wiring ducts 40x40", g, C['DUCT'], local=True, tag="EB2",
          desc="Slotted PVC wiring duct 40x40 with cover")

    rails = comp([din_rail(275, 585, 140), din_rail(275, 585, 300), din_rail(275, 585, P['ZA'])])
    b.add(rails, "DIN rails TS35 (3x)", g, C['DIN'], local=True, tag="EB3",
          desc="Top-hat rail 35x7.5 perforated, galvanised, 310 long, fixed to plate with M5 @ 100 c/c")

    def end_stop(x, zc):
        """screw-clamp end stop for TS35, 9 mm wide"""
        return comp([box(x, YR - 30, zc - 17, x + 9, YR, zc + 17), cyly(2.2, x + 4.5, zc + 10, YR - 32, YR - 30)])

    # ---------- Rail A (top): 230 V protection & services + Ethernet switch ----------
    zc = P['ZA']
    stops_a = [end_stop(278, zc)]
    b.add(modular(288, 36, zc), "Q1 MCB 2P C10A iC60N", g, C['MOD'], local=True, tag="Q1",
          desc="Schneider Acti9 iC60N 2P C10 (A9F74210) - incoming isolator / protection")
    b.add(box(297, YR - 79, zc - 2, 319, YR - 70, zc + 12), "Q1 toggle", g, C['BLACK'], local=True, tag="Q1")
    b.add(modular(325, 36, zc, depth=72), "F1 SPD Type 2 iPRD20r 1P+N", g, C['MOD'], local=True, tag="F1",
          desc="Schneider Acti9 iPRD20r 1P+N (A9L20501) surge protection, remote signalling")
    b.add(comp([box(330, YR - 73, zc - 8, 340, YR - 72, zc + 8), box(346, YR - 73, zc - 8, 356, YR - 72, zc + 8)]),
          "F1 cartridge indicators", g, C['GREEN'], local=True, tag="F1")
    b.add(terminal(362, 6.2, zc), "F1 PE terminal (rail-bonded)", g, C['TERM_PE'], local=True, tag="F1",
          desc="Linergy NSYTRV42PE earth terminal next to F1 - shortest SPD earth lead, bonds to rail/plate")
    b.add(modular(370, 36, zc), "Q2 RCBO 1P+N 10A 30mA", g, C['MOD'], local=True, tag="Q2",
          desc="Schneider Acti9 iDPN N Vigi 1P+N C10 30 mA - service socket")
    b.add(box(379, YR - 79, zc - 2, 401, YR - 70, zc + 12), "Q2 toggle", g, C['BLACK'], local=True, tag="Q2")
    b.add(modular(408, 45, zc, depth=66), "XS1 DIN socket 2P+E 16A", g, C['MOD'], local=True, tag="XS1",
          desc="Schneider Acti9 iPC modular socket (service laptop)")
    b.add(cyly(14, 430.5, zc, YR - 67, YR - 66), "XS1 socket face", g, C['DARK'], local=True, tag="XS1")
    stops_a.append(end_stop(454, zc))
    b.add(box(466, YR - 75, zc - 42, 496, YR, zc + 42), "N1 Ethernet switch 5-port", g, C['DARK'], local=True,
          tag="N1", desc="Unmanaged DIN-rail Ethernet switch 5 x RJ45, 24 VDC (e.g. Schneider ConneXium TCSESU053FN0)")
    b.add(comp([box(470, YR - 77, zc - 35 + i * 15, 492, YR - 75, zc - 25 + i * 15) for i in range(5)]),
          "N1 RJ45 ports", g, C['ZINC'], local=True, tag="N1")
    stops_a.append(end_stop(498, zc))
    b.add(box(512, YR - 2, zc - 40, 582, YR, zc + 40), "Reserved: IS barrier / 4G router", g, C['YEL'],
          transp=80, local=True, tag="RES", desc="Reserved 70 mm of rail A for IS barrier / LTE router")

    # ---------- Rail P (z=300, middle): U1 PSU + PTS-2 BOX (SELV / data zone) ----------
    zc = 300.0
    stops_p = [end_stop(279, zc)]
    gx0 = 291.0
    psu = box(gx0, YR - 125, zc - 71.5, gx0 + 56, YR, zc + 71.5)
    psu = psu.cut(box(gx0 + 3, YR - 126, zc + 50, gx0 + 53, YR - 118, zc + 66))
    psu = psu.cut(box(gx0 + 3, YR - 126, zc - 66, gx0 + 53, YR - 118, zc - 50))
    b.add(psu, "U1 PSU ABL8RPS24050 24VDC 5A", g, C['PSU'], local=True, tag="U1",
          desc="Schneider Phaseo ABL8RPS24050, 100-500 VAC in, 24 VDC 5 A (120 W), 56x143x125")
    b.add(comp([box(gx0 + 4, YR - 121, zc + 51, gx0 + 52, YR - 118, zc + 65),
                box(gx0 + 4, YR - 121, zc - 65, gx0 + 52, YR - 118, zc - 51)]),
          "U1 terminals", g, C['DARK'], local=True, tag="U1")
    b.add(comp([cyly(2.0, gx0 + 45, zc + 30, YR - 126, YR - 124), cyly(3.0, gx0 + 45, zc + 15, YR - 126, YR - 124)]),
          "U1 LED + Vadj", g, C['GREEN'], local=True, tag="U1")
    tl = text_solid("ABL8RPS24050", 4.0, gx0 + 28, YR - 125.1, zc - 20, depth=0.2, center=True)
    if tl is not None:
        b.add(tl, "U1 label", g, C['DARK'], local=True, tag="U1")
    stops_p.append(end_stop(gx0 + 60, zc))

    # PTS-2 BOX: Technotrade IP junction box 160 x 110 x 45 (black base, clear lid, own side glands)
    # mounted on rail P with 2 screw-locking DIN-rail adaptor clips; lid faces the door
    x0 = P['PTS_X0']
    x1 = x0 + P['PTS_W']
    z0, z1 = zc - P['PTS_H'] / 2, zc + P['PTS_H'] / 2
    yb = YR - P['PTS_ADP']                       # back of box (on the adaptor clips)
    ybf = yb - (P['PTS_D'] - 7.0)                # front of base / lid joint
    yf = yb - P['PTS_D']                         # front of clear lid
    base = rbox(x0, ybf, z0, x1, yb, z1, 6.0, 'y').cut(rbox(x0 + 3, ybf - 1, z0 + 3, x1 - 3, yb - 3, z1 - 3, 4.0, 'y'))
    b.add(base, "PTS-2 BOX base 160x110x45 (IP box)", g, C['BLACK'], local=True, tag="A1",
          desc="Technotrade PTS-2 forecourt controller in IP junction box 160 W x 110 H x 45 D, clear lid, side glands")
    lid = rbox(x0, yf, z0, x1, ybf, z1, 6.0, 'y')
    b.add(lid, "PTS-2 BOX clear lid", g, (0.70, 0.80, 0.88), transp=60, local=True, tag="A1",
          desc="Transparent polycarbonate lid - status LEDs visible from the door")
    pcb = comp([box(x0 + 12, yb - 16, z0 + 12, x1 - 12, yb - 14.4, z1 - 12)] +
               [cyly(2.0, x_, z_, yb - 14.4, yb - 3) for x_ in (x0 + 18, x1 - 18) for z_ in (z0 + 18, z1 - 18)])
    b.add(pcb, "PTS-2 PCB", g, C['GREEN'], local=True, tag="A1")
    parts_ = comp([box(x0 + 28, yb - 21, z0 + 30, x0 + 58, yb - 16, z0 + 60),
                   box(x0 + 70, yb - 24, z1 - 32, x1 - 22, yb - 16, z1 - 20),
                   box(x0 + 24, yb - 24, z0 + 16, x0 + 80, yb - 16, z0 + 26)])
    b.add(parts_, "PTS-2 PCB components", g, C['DARK'], local=True, tag="A1")
    leds = comp([cyly(1.8, x1 - 30 - i * 8, z0 + 45, yb - 18, yb - 16) for i in range(4)])
    b.add(leds, "PTS-2 LEDs", g, C['GREEN'], local=True, tag="A1")
    screws_ = comp([cyly(2.6, x_, z_, yf - 1.0, yf) for x_ in (x0 + 8, x1 - 8) for z_ in (z0 + 8, z1 - 8)])
    b.add(screws_, "PTS-2 lid screws", g, C['ZINC'], local=True, tag="A1")
    tp = text_solid("PTS-2", 12, (x0 + x1) / 2, yf - 0.1, z0 + 70, depth=0.3, center=True)
    if tp is not None:
        b.add(tp, "PTS-2 label", g, C['WHITE'], local=True, tag="A1")

    # DIN-rail adaptor clips (screw-locking) between box base and rail
    adp = comp([box(x0 + 22, yb, zc - 25, x0 + 48, YR, zc + 25), box(x1 - 48, yb, zc - 25, x1 - 22, YR, zc + 25),
                cylz(2.5, x0 + 35, YR - 5, zc - 29, zc - 25), cylz(2.5, x1 - 35, YR - 5, zc - 29, zc - 25)])
    b.add(adp, "PTS-2 DIN-rail adaptor clips (2x)", g, C['DARK'], local=True, tag="A1a",
          desc="Screw-on TS35 adaptor clips with locking screw, fixed to box base with M4 + sealing washers")

    # PTS-2 own glands: 4 x M16 on each long side (top + bottom), as supplied
    gy = yb - 19.0
    gxs = [x0 + 25.0, x0 + 61.0, x0 + 99.0, x0 + 135.0]
    pg = []
    for gx in gxs:
        pg += [hexz(20, gx, gy, z0 - 6, z0), cylz(8.0, gx, gy, z0 - 22, z0 - 6)]          # bottom side, down
        pg += [hexz(20, gx, gy, z1, z1 + 6), cylz(8.0, gx, gy, z1 + 6, z1 + 22)]          # top side, up
    b.add(comp(pg), "PTS-2 box glands (4x M16 up, 4x M16 down)", g, C['GLAND'], local=True, tag="A1g",
          desc="PTS-2 box own cable glands, 4 on each long side - verify sizes on the delivered unit")
    try:
        cab = []
        for gx in gxs:
            cab.append(pipe_along([(gx, gy, z0 - 21), (gx, gy, z0 - 40), (gx + 3, gy + 3, z0 - 55),
                                   (gx + 4, gy + 4, 181.0)], 7.0))
            cab.append(pipe_along([(gx, gy, z1 + 21), (gx, gy, z1 + 32), (gx, gy, P['WD3_Z0'] - 2.0)], 7.0))
        b.add(comp(cab), "PTS-2 box cables (down to X3/F2x, up into duct WD3)", g, C['CAB_D'], local=True,
              tag="W2", desc="Data cables down to X3 / F21-F23; 24 V, LAN and printer cables up via duct WD3")
    except Exception as ex:
        App.Console.PrintWarning("PTS-2 cables skipped: %s\n" % ex)
    stops_p.append(end_stop(x1 + 1, zc))
    b.add(comp(stops_a + stops_p), "Rail end stops (6x)", g, C['DARK'], local=True, tag="EB5",
          desc="Screw-clamp end stops TS35 (e.g. NSYTRAABV35) - rail A, U1 and both sides of the PTS-2 box")

    # ---------- Rail T (z=140): terminal strip + data SPDs ----------
    zc = 140.0
    x = 278.0
    stops, std, blue, pe, fuse, seps, spd = [], [], [], [], [], [], []
    stops.append(box(x, YR - 32, zc - 20, x + 9, YR, zc + 20)); x += 9.5
    groups = [("X1", ["L", "N", "PE", "PE"]),
              ("X2", ["F", "F", "F", "F", "0V", "0V", "0V", "0V", "PE"]),
              ("X3", ["D", "D", "D", "D", "D", "D", "D", "D", "D", "D", "D", "D"])]
    for gname, terms in groups:
        for t in terms:
            if t == "F":
                fuse.append(terminal(x, 8.2, zc, "fuse")); x += 8.2
            elif t == "PE":
                pe.append(terminal(x, 6.2, zc)); x += 6.2
            elif t in ("N", "0V"):
                blue.append(terminal(x, 6.2, zc)); x += 6.2
            else:
                std.append(terminal(x, 6.2, zc)); x += 6.2
        seps.append(prism_yz([(YR, zc - 25), (YR, zc + 25), (YR - 46, zc + 25), (YR - 46, zc - 25)], x, x + 1.5)); x += 1.5
    stops.append(box(x, YR - 32, zc - 20, x + 9, YR, zc + 20)); x += 12
    for i in range(3):
        spd.append(modular(x, 17.5, zc, depth=64, head=45, full=70)); x += 18
    stops.append(box(x, YR - 32, zc - 20, x + 9, YR, zc + 20)); x += 9
    b.add(comp(std), "X1-X3 feed-through terminals", g, C['TERM'], local=True, tag="X",
          desc="Schneider Linergy NSYTRV42 4 mm² screw terminals")
    b.add(comp(blue), "X1/X2 N + 0V terminals (blue)", g, C['TERM_N'], local=True, tag="X",
          desc="Linergy NSYTRV42BL blue")
    b.add(comp(pe), "X1/X2 PE terminals", g, C['TERM_PE'], local=True, tag="X",
          desc="Linergy NSYTRV42PE earth terminals")
    b.add(comp(fuse), "X2 fuse terminals F11-F14", g, C['BLACK'], local=True, tag="X",
          desc="Linergy NSYTRV42SF5 fuse terminals 5x20 (F11 PTS-2 2A, F12 ATG 2A, F13 printer 4AT, F14 spare)")
    b.add(comp(seps + stops), "Terminal end plates / stops / separators", g, C['DARK'], local=True, tag="X",
          desc="End plates, end stops NSYTRAABV35")
    b.add(comp(spd), "F21-F23 RS-485 data line SPDs", g, C['ORANGE'], local=True, tag="F2x",
          desc="RS-485 / current-loop surge protectors (pump line 1, pump line 2, ATG data)")
    # marker strip
    b.add(box(278, YR - 42.6, zc + 7.8, x - 30, YR - 42, zc + 8.4), "Terminal markers", g, C['WHITE'],
          local=True, tag="X")
    App.Console.PrintMessage("Rail T occupied up to x=%.1f (rail ends 585)\n" % x)

    # earth bar + cable clamp rail
    eb = comp([box(450, PL_Y - 22, 30, 560, PL_Y - 16, 42),
               cyly(6, 460, 36, PL_Y - 16, PL_Y), cyly(6, 550, 36, PL_Y - 16, PL_Y)] +
              [cyly(3.5, x_, 36, PL_Y - 27, PL_Y - 22) for x_ in range(470, 545, 12)])
    b.add(eb, "PE earth bar 10 way", g, C['CU'], local=True, tag="PE",
          desc="Copper earth bar 12x6, 10 x M5, on insulators")
    cr = box(275, PL_Y - 10, 44, 430, PL_Y, 60).cut(box(274, PL_Y - 8, 47, 431, PL_Y - 1, 57)).cut(box(274, PL_Y - 11, 49, 431, PL_Y - 7, 55))
    b.add(cr, "Cable clamp C-rail", g, C['GALV'], local=True, tag="EB4",
          desc="C-profile rail for cable strain-relief clamps")


# --------------------------------------------------------------------------------------
# G : CABLE GLANDS + FIELD CABLES
# --------------------------------------------------------------------------------------
GLANDS = [
    # id, size, position on gland plate (local x,y), thread, hex AF, dome Ø, cable Ø, colour, service,
    # conduit index (0=C1 mains, 1=C2 pumps+LAN, 2=C3 ATG), cable routing points (window x, column x/y, conduit offset)
    dict(id="G1", size="M25", x=300.0, y=48.0, thread=25.0, af=33.0, dome=31.0, cab=14.0, col='CAB_P',
         svc="Mains 230 VAC supply 3G2.5 (cable Ø11-17)", conduit=0, ex=250, pc=(240, 175), off=(0, 0)),
    dict(id="G2", size="M20", x=352.0, y=48.0, thread=20.0, af=27.0, dome=25.0, cab=8.0, col='CAB_D',
         svc="Pump communication line 1 (RS-485/current loop)", conduit=1, ex=270, pc=(275, 210), off=(-10, 8)),
    dict(id="G3", size="M20", x=402.0, y=48.0, thread=20.0, af=27.0, dome=25.0, cab=8.0, col='CAB_D',
         svc="Pump communication line 2 (RS-485/current loop)", conduit=1, ex=290, pc=(300, 170), off=(0, -10)),
    dict(id="G4", size="M20", x=452.0, y=48.0, thread=20.0, af=27.0, dome=25.0, cab=6.5, col='CAB_LAN',
         svc="LAN / Ethernet Cat6 to POS / back office", conduit=1, ex=310, pc=(320, 210), off=(10, 8)),
    dict(id="G5", size="M20", x=502.0, y=48.0, thread=20.0, af=27.0, dome=25.0, cab=8.0, col='CAB_IS',
         svc="ATG power 24 VDC (to probe interface / IS barrier)", conduit=2, ex=330, pc=(345, 175), off=(-8, 0)),
    dict(id="G6", size="M20", x=548.0, y=48.0, thread=20.0, af=27.0, dome=25.0, cab=7.5, col='CAB_IS',
         svc="ATG data RS-485 (probes / ATG console)", conduit=2, ex=350, pc=(370, 205), off=(8, 0)),
    dict(id="G7", size="M20", x=402.0, y=95.0, thread=20.0, af=27.0, dome=25.0, cab=0, col='CAB_D',
         svc="Spare (blanking plug fitted)", conduit=None),
    dict(id="G8", size="M25", x=300.0, y=95.0, thread=25.0, af=33.0, dome=31.0, cab=0, col='CAB_D',
         svc="Spare (blanking plug fitted)", conduit=None),
    dict(id="G9", size="M12", x=548.0, y=95.0, thread=12.0, af=15.0, dome=14.0, cab=0, col='CAB_D',
         svc="Pressure-compensation breather vent (anti-condensation)", conduit=None),
]


def build_glands(b, st):
    g = b.group("G_Cable_Entry")
    T = P['T']
    zp0, zp1 = T + 2, T + 4                     # gland plate underside / top
    for gd in GLANDS:
        x, y = gd['x'], gd['y']
        parts = [hexz(gd['af'], x, y, zp0 - 9, zp0),
                 cylz(gd['dome'] / 2, x, y, zp0 - 22, zp0 - 9),
                 cylz(gd['thread'] / 2, x, y, zp1, zp1 + 9),
                 hexz(gd['af'] - 2, x, y, zp1, zp1 + 5)]
        if gd['cab'] == 0 and gd['size'] != "M12":
            parts.append(cylz(gd['dome'] / 2 - 2, x, y, zp0 - 25, zp0 - 22))
        if gd['size'] == "M12":
            parts = [hexz(gd['af'], x, y, zp0 - 6, zp0), cylz(9, x, y, zp0 - 16, zp0 - 6),
                     cylz(gd['thread'] / 2, x, y, zp1, zp1 + 8), hexz(gd['af'], x, y, zp1, zp1 + 4)]
        b.add(comp(parts), "%s %s gland - %s" % (gd['id'], gd['size'], gd['svc'][:28]), g, C['GLAND'],
              local=True, tag=gd['id'], desc="%s polyamide IP68 cable gland - %s" % (gd['size'], gd['svc']))
        lb = box(x - 14, y + gd['af'] / 2 + 2, zp0 - 0.6, x + 14, y + gd['af'] / 2 + 10, zp0)
        b.add(lb, "%s tag plate" % gd['id'], g, C['WHITE'], local=True, tag=gd['id'])

    # cable shroud below enclosure (removable, protects glands and cable loop)
    sh = box(190, 10, -170, 575, 140, 0).cut(box(191.5, 11.5, -168.5, 573.5, 138.5, 1))
    sh = sh.cut(box(235, 137, -155, 365, 141, -45))
    sh = cut_all(sh, [cylz(4, x, 75, -171, -167) for x in (260, 400, 520)])
    sh = fuse_all([sh, box(170, 10, -1.5, 190, 140, 0), box(575, 10, -1.5, 595, 140, 0), box(191.5, -10, -1.5, 573.5, 10, 0)])
    sh = cut_all(sh, [cylz(3.3, x, y, -2, 1) for x in (178, 587) for y in (40, 110)])
    b.add(sh, "Cable shroud 385x130x170", g, C['SS'], local=True, tag="CS1",
          desc="Removable cable shroud 1.5 SS, 4 x M6 tamper screws, drain holes", mat="AISI 304")

    # field cables: gland -> shroud -> column cable window -> down inside column to conduits
    conduit_lx = [240.0, 300.0, 360.0]
    for gd in GLANDS:
        if not gd['cab']:
            continue
        x, y, ex = gd['x'], gd['y'], float(gd['ex'])
        px, py = gd['pc']
        cx, cy = conduit_lx[gd['conduit']] + gd['off'][0], 190.0 + gd['off'][1]
        i = int(gd['id'][1:]) - 1
        zl = -72.0 - 13.0 * i                     # each cable runs at its own level inside the shroud
        pts = [(x, y, -22.0), (x, y, zl + 18.0), (x - (x - ex) * 0.35, y + (125 - y) * 0.35, zl),
               ((x + ex) / 2, (y + 125) / 2, zl), (ex, 125.0, zl), (ex, 150.0, zl - 6.0), (px, py, zl - 70.0)]
        pts += [(px, py, z_) for z_ in (zl - 160.0, -400.0, -550.0, -700.0, -850.0)]
        pts += [(cx, cy, -1080.0), (cx, cy, -1150.0)]
        try:
            cab = pipe_along(pts, gd['cab'])
            b.add(cab, "Cable %s - %s" % (gd['id'], gd['svc'][:30]), g, C[gd['col']], local=True,
                  tag="W-" + gd['id'], desc=gd['svc'])
        except Exception as ex_:
            App.Console.PrintWarning("cable %s skipped: %s\n" % (gd['id'], ex_))


# --------------------------------------------------------------------------------------
# PARAMETER SHEET + MAIN
# --------------------------------------------------------------------------------------

def add_param_sheet(doc):
    try:
        sh = doc.addObject("Spreadsheet::Sheet", "Parameters")
        sh.set("A1", "Parameter"); sh.set("B1", "Value [mm]")
        for i, (k, v) in enumerate(sorted(P.items())):
            sh.set("A%d" % (i + 2), k)
            sh.set("B%d" % (i + 2), str(v))
        r = len(P) + 3
        sh.set("A%d" % r, "Gland"); sh.set("B%d" % r, "Size"); sh.set("C%d" % r, "Service")
        for j, gd in enumerate(GLANDS):
            sh.set("A%d" % (r + j + 1), gd['id']); sh.set("B%d" % (r + j + 1), gd['size'])
            sh.set("C%d" % (r + j + 1), gd['svc'])
        return sh
    except Exception as ex:
        App.Console.PrintWarning("spreadsheet skipped: %s\n" % ex)


FILE_BASE = "Zambia_Fuel_Monitoring_System"                   # file / document base name for all model outputs


def build(doc_name=FILE_BASE, state=None):
    st = dict(STATE_CLOSED)
    if state:
        st.update(state)
    doc = App.newDocument(doc_name)
    b = Builder(doc)
    b.group(FILE_BASE)
    build_foundation(b, st)
    build_support(b, st)
    build_body(b, st)
    build_doors(b, st)
    build_printer_bay(b, st)
    build_electrical(b, st)
    build_glands(b, st)
    for k in ("A_Foundation", "B_Support_Column", "C_Enclosure_Body", "D_Doors", "E_Printer_Bay",
              "F_Electrical_Bay", "G_Cable_Entry"):
        b.groups[FILE_BASE].addObject(b.groups[k])
    add_param_sheet(doc)
    doc.recompute()
    return doc, b


def explode_offset(label, group, tag=""):
    """Exploded-view offset (dx, dy, dz) in mm for a part, or None to hide it (cables, references).
    Parts move along their assembly direction: doors and internal equipment out of the front,
    cable entry and column downwards, louvres sideways; welded parts stay with the body."""
    if tag in ("W1", "W2", "REF", "CON2") or tag.startswith("W-"):
        return None
    lab = label
    if group == "A_Foundation":
        if lab.startswith("Anchor nuts"):
            return (0, 0, -860)
        if lab.startswith("Non-shrink grout"):
            return (0, 0, -1010)
        return (0, 0, -1180)
    if group == "B_Support_Column":
        if lab.startswith("Enclosure fixing"):
            return (0, 0, -230)
        if lab.startswith("Hand-hole cover"):
            return (0, 170, -720)
        return (0, 0, -720)
    if group == "C_Enclosure_Body":
        if lab.startswith(("Louvre IP54 1", "Filter mat 1")):
            return (-120, 0, 0) if lab.startswith("Louvre") else (-60, 0, 0)
        if lab.startswith(("Louvre IP54", "Filter mat")):
            return (120, 0, 0) if lab.startswith("Louvre") else (60, 0, 0)
        if lab.startswith("Removable gland plate"):
            return (0, 0, 110)
        if lab.startswith("Gland plate gasket"):
            return (0, 0, 60)
        if lab.startswith("External earth stud"):
            return (70, 0, 0)
        return (0, 0, 0)
    if group == "D_Doors":
        if lab.endswith("hinge body leaves"):
            return (0, 0, 0)
        if lab.startswith(("DR4 receipt bezel", "DR4 embossed")):
            return (0, -1140, 0)
        if lab.startswith("DR4 gasket"):
            return (0, -1075, 0)
        if lab.startswith("DR6"):
            return (0, -910, 0)
        if lab.startswith(("Padlock", "Seal")):
            return (0, -1110, 0)
        return (0, -1000, 0)
    if group == "E_Printer_Bay":
        if lab.startswith("Drawer slides - fixed"):
            return (0, 0, 0)
        if lab.startswith("Drawer slides - intermediate"):
            return (0, -190, 0)
        if lab.startswith(("Drawer slides - inner", "Printer drawer tray")):
            return (0, -380, 0)
        if lab.startswith("WH-10 standoffs"):
            return (0, -420, 0)
        if lab.startswith("Epson WH-10"):
            return (0, -460, 0)
        if lab.startswith("Paper roll"):
            return (0, -560, 230)
        return (0, -560, 0)                                   # printer body, cover, bezel, buttons, LEDs, logo
    if group == "F_Electrical_Bay":
        if lab.startswith("Mounting plate studs"):
            return (0, 0, 0)
        if lab.startswith(("PTS-2 BOX clear lid", "PTS-2 lid screws", "PTS-2 label")):
            return (0, -440, 0)
        return (0, -380, 0)
    if group == "G_Cable_Entry":
        if lab.startswith("Cable shroud"):
            return (0, 0, -380)
        return (0, 0, -170)                                   # glands + tag plates
    return (0, 0, 0)


def export(doc, b, out_dir, base):
    fc = os.path.join(out_dir, base + ".FCStd")
    doc.saveAs(fc)
    try:
        import Import
        Import.export([o for o in b.objs], os.path.join(out_dir, base + ".step"))
    except Exception as ex:
        App.Console.PrintWarning("STEP export failed: %s\n" % ex)
    return fc


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
    d, bb = build()
    export(d, bb, here, FILE_BASE)
    print("OBJECTS", len(bb.objs))
