# -*- coding: utf-8 -*-
"""
Sheet-metal fabrication package - Zambia Fuel Monitoring System enclosure.

Every sheet-metal and plate part is defined here from the same numbers as kiosk_model.py: outside (OML)
dimensions, flanges, and each hole / cutout / weld stud at its 3D position in the enclosure.  From that the
script produces, per part: the flat pattern (bend-allowance method), a DXF for laser cutting, and the folded
3D part, which is checked against the 3D model.  It then draws the fabrication set:

  FB-101  fabrication arrangement (exploded) + assembly / weld sequence
  FB-102  cut list, bend table, fabrication notes
  FB-103..FB-107  flat patterns with bend lines and hole tables
  FB-108  nesting arrangement on standard sheets

Run:  /Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd fabrication.py
"""
import csv
import datetime
import math
import os
import sys

def _find_here():
    """folder holding kiosk_model.py: $KSK_HERE, this script's folder, or the current directory"""
    cands = [os.environ.get("KSK_HERE")]
    if "__file__" in globals():
        cands.append(os.path.dirname(os.path.abspath(__file__)))
    cands.append(os.getcwd())
    for d in cands:
        if d and os.path.exists(os.path.join(d, "kiosk_model.py")):
            return d
    return os.getcwd()


HERE = _find_here()
sys.path.insert(0, HERE)
if getattr(sys, "_fab_ran", False):          # FreeCAD may execute a script file twice
    RUN = False
else:
    sys._fab_ran = True
    RUN = True
sys._kiosk_dwg_ran = True                    # import make_drawings for its drafting helpers, without its build

import FreeCAD as App  # noqa: E402
import Part  # noqa: E402
import kiosk_model as km  # noqa: E402
import make_drawings as md  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

V = App.Vector
P = km.P
OUT = os.path.join(HERE, "fabrication")
DXF_DIR = os.path.join(OUT, "dxf")
OUT_PDF = os.environ.get("FAB_PDF", os.path.join(OUT, km.FILE_BASE + "_Fabrication.pdf"))
OUT_PNG = os.environ.get("FAB_PNG_DIR", OUT)
PNG_DPI = int(os.environ.get("FAB_PNG_DPI", "110"))
K_FACTOR = 0.44
RHO = {"AISI 304": 7.93e-6, "S275JR": 7.85e-6, "DX51D+Z275": 7.85e-6}          # kg / mm3
STOCK = {"AISI 304": (2500.0, 1250.0), "DX51D+Z275": (2500.0, 1250.0), "S275JR": (2000.0, 1000.0)}
STOCK_SIZES = [(1250.0, 1000.0), (2000.0, 1000.0), (2500.0, 1250.0), (3000.0, 1500.0)]
NSHEETS = 8
SIDES = ("L", "R", "B", "T")


def bend(t):
    """90 deg air bend, inside radius = t"""
    r = t
    ba = math.pi / 2.0 * (r + K_FACTOR * t)
    ossb = r + t
    return dict(t=t, R=r, BA=ba, OSSB=ossb, BD=2.0 * ossb - ba)


# =====================================================================================================
#  2D helpers
# =====================================================================================================
def _face_poly(pts):
    pts = [V(x, y, 0) for x, y in pts]
    return Part.Face(Part.makePolygon(pts + [pts[0]]))


def _face_rect(x0, y0, x1, y1):
    x0, x1 = min(x0, x1), max(x0, x1)
    y0, y1 = min(y0, y1), max(y0, y1)
    return _face_poly([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])


def _arc(cx, cy, r, a0, a1):
    am = (a0 + a1) / 2.0
    p = lambda a: V(cx + r * math.cos(a), cy + r * math.sin(a), 0)
    return Part.Arc(p(a0), p(am), p(a1)).toShape()


def _face_rrect(x0, y0, x1, y1, r):
    x0, x1 = min(x0, x1), max(x0, x1)
    y0, y1 = min(y0, y1), max(y0, y1)
    r = min(r, (x1 - x0) / 2.0 - 1e-3, (y1 - y0) / 2.0 - 1e-3)
    if r <= 0.05:
        return _face_rect(x0, y0, x1, y1)
    L = lambda a, b: Part.LineSegment(V(a[0], a[1], 0), V(b[0], b[1], 0)).toShape()
    h = math.pi / 2.0
    e = [L((x0 + r, y0), (x1 - r, y0)), _arc(x1 - r, y0 + r, r, -h, 0),
         L((x1, y0 + r), (x1, y1 - r)), _arc(x1 - r, y1 - r, r, 0, h),
         L((x1 - r, y1), (x0 + r, y1)), _arc(x0 + r, y1 - r, r, h, 2 * h),
         L((x0, y1 - r), (x0, y0 + r)), _arc(x0 + r, y0 + r, r, 2 * h, 3 * h)]
    return Part.Face(Part.Wire(e))


def _face_circle(cx, cy, d):
    return Part.Face(Part.Wire(Part.makeCircle(d / 2.0, V(cx, cy, 0))))


def _box3(u0, u1, v0, v1, n0, n1):
    u0, u1 = min(u0, u1), max(u0, u1)
    v0, v1 = min(v0, v1), max(v0, v1)
    n0, n1 = min(n0, n1), max(n0, n1)
    return Part.makeBox(u1 - u0, v1 - v0, n1 - n0, V(u0, v0, n0))


def _cyl3(d, c, axis, a0, a1):
    """cylinder of diameter d, axis 'u'|'v'|'n', centre c = (u, v, n), from a0 to a1 along the axis"""
    u, v, n = c
    if axis == 'u':
        return Part.makeCylinder(d / 2.0, a1 - a0, V(a0, v, n), V(1, 0, 0))
    if axis == 'v':
        return Part.makeCylinder(d / 2.0, a1 - a0, V(u, a0, n), V(0, 1, 0))
    return Part.makeCylinder(d / 2.0, a1 - a0, V(u, v, a0), V(0, 0, 1))


# =====================================================================================================
#  sheet-metal part
# =====================================================================================================
class SheetPart(object):
    """
    Base panel X x Y (outside dims) in the part frame (u, v, n); the base occupies n in [0, t].
    sides: {'L'|'R'|'B'|'T': [outer lengths]}  L at u=0, R at u=X, B at v=0, T at v=Y.
      segment 0 folds toward +n (sign +1) or -n (sign -1); segment 1 folds outward again (hat / Z flange).
      Outer lengths are measured to the outside of the adjacent bends (OML).
    Corner convention: L/R flanges run the full length (v 0..Y); B/T flanges fit between them.
    frame = (origin, eu, ev): enclosure-local placement; en = eu x ev.  The flat pattern is drawn with u to
    the right and v up, i.e. viewed from the +n side: bends toward +n are 'UP' (toward the viewer).
    feats: dicts with kind 'hole' (d), 'rect' (p0, p1, r) or 'stud' (marking only), on face 'base', 'L', 'R',
    'B', 'T' (segment 0) or 'L1', 'R1', 'B1' ... (segment 1); positions 'p' in enclosure-local 3D, or 'uv'
    (base 2D) for parts without a frame.
    """

    def __init__(self, pid, name, mat, t, qty, X, Y, frame=None, sides=None, signs=None, feats=None,
                 outline=None, corner_r=0.0, view="", note="", model=None, extra_frames=None, finish=""):
        self.pid, self.name, self.mat, self.t, self.qty = pid, name, mat, float(t), qty
        self.X, self.Y = float(X), float(Y)
        self.sides = sides or {}
        self.signs = signs or {}
        self.feats = feats or []
        self.outline = outline
        self.corner_r = corner_r
        self.view = view
        self.note = note
        self.model = model or []
        self.finish = finish
        self.extra_frames = extra_frames or []
        self.b = bend(self.t)
        self.frame = frame
        if frame:
            o, eu, ev = frame
            self.o, self.eu, self.ev = V(*o), V(*eu), V(*ev)
            self.en = self.eu.cross(self.ev)
        self.nbends = sum(len(s) for s in self.sides.values())
        self._layout()
        self._build_flat()

    # ---------------- flat layout ----------------
    def off(self, side):
        return self.b['OSSB'] if side in self.sides else 0.0

    def seg_flat(self, side, i):
        segs = self.sides[side]
        return segs[i] - self.b['OSSB'] - (self.b['OSSB'] if i < len(segs) - 1 else 0.0)

    def ext(self, side):
        if side not in self.sides:
            return 0.0
        return sum(self.b['BA'] + self.seg_flat(side, i) for i in range(len(self.sides[side])))

    def span(self, side):
        t = self.t
        if side in ("L", "R"):
            return 0.0, self.Y
        return (t if "L" in self.sides else 0.0), (self.X - t if "R" in self.sides else self.X)

    def sign(self, side):
        return self.signs.get(side, 1)

    def _layout(self):
        self.FX0, self.FY0 = self.ext("L"), self.ext("B")
        self.bfx = self.X - self.off("L") - self.off("R")
        self.bfy = self.Y - self.off("B") - self.off("T")
        self.FW = self.FX0 + self.bfx + self.ext("R")
        self.FH = self.FY0 + self.bfy + self.ext("T")
        if self.outline:
            xs = [p[0] for p in self.outline]
            ys = [p[1] for p in self.outline]
            self.FW, self.FH = max(xs) - min(xs), max(ys) - min(ys)

    def seg_start(self, side, i):
        return sum(self.b['BA'] + self.seg_flat(side, j) for j in range(i)) + self.b['BA']

    def base_xy(self, u, v):
        return self.FX0 + u - self.off("L"), self.FY0 + v - self.off("B")

    def side_xy(self, side, i, s, w):
        d = self.seg_start(side, i) + (s - self.b['OSSB'])
        if side == "L":
            return self.FX0 - d, self.FY0 + w - self.off("B")
        if side == "R":
            return self.FX0 + self.bfx + d, self.FY0 + w - self.off("B")
        if side == "B":
            return self.FX0 + w - self.off("L"), self.FY0 - d
        return self.FX0 + w - self.off("L"), self.FY0 + self.bfy + d

    def uvn(self, p):
        d = V(*p) - self.o
        return d.dot(self.eu), d.dot(self.ev), d.dot(self.en)

    def face_sw(self, face, u, v, n):
        side, i = face[0], (int(face[1:]) if len(face) > 1 else 0)
        t, X, Y = self.t, self.X, self.Y
        if i == 0:
            s = n if self.sign(side) > 0 else t - n
            w = v if side in ("L", "R") else u
        else:
            s = {"L": t - u, "R": u - (X - t), "B": t - v, "T": v - (Y - t)}[side]
            w = v if side in ("L", "R") else u
        return side, i, s, w

    def to_flat(self, face, p=None, uv=None):
        if uv is not None:
            return self.base_xy(*uv) if not self.outline else uv
        u, v, n = self.uvn(p)
        if face == "base":
            return self.base_xy(u, v)
        side, i, s, w = self.face_sw(face, u, v, n)
        return self.side_xy(side, i, s, w)

    def _build_flat(self):
        b = self.b
        if self.outline:
            f = _face_poly(self.outline)
        elif self.corner_r > 0 and not self.sides:
            f = _face_rrect(0, 0, self.X, self.Y, self.corner_r)
        else:
            rects = [_face_rect(self.FX0, self.FY0, self.FX0 + self.bfx, self.FY0 + self.bfy)]
            for side in self.sides:
                w0, w1 = self.span(side)
                e = self.ext(side)
                if side == "L":
                    rects.append(_face_rect(self.FX0 - e, self.FY0 + w0 - self.off("B"), self.FX0, self.FY0 + w1 - self.off("B")))
                elif side == "R":
                    x = self.FX0 + self.bfx
                    rects.append(_face_rect(x, self.FY0 + w0 - self.off("B"), x + e, self.FY0 + w1 - self.off("B")))
                elif side == "B":
                    rects.append(_face_rect(self.FX0 + w0 - self.off("L"), self.FY0 - e, self.FX0 + w1 - self.off("L"), self.FY0))
                else:
                    y = self.FY0 + self.bfy
                    rects.append(_face_rect(self.FX0 + w0 - self.off("L"), y, self.FX0 + w1 - self.off("L"), y + e))
            f = rects[0]
            for r in rects[1:]:
                f = f.fuse(r)
            f = f.removeSplitter()
            # corner reliefs where two bends meet
            ba = b['BA']
            for (sa, sb, cx, cy) in (("L", "B", self.FX0 - ba / 2, self.FY0 - ba / 2),
                                     ("R", "B", self.FX0 + self.bfx + ba / 2, self.FY0 - ba / 2),
                                     ("L", "T", self.FX0 - ba / 2, self.FY0 + self.bfy + ba / 2),
                                     ("R", "T", self.FX0 + self.bfx + ba / 2, self.FY0 + self.bfy + ba / 2)):
                if sa in self.sides and sb in self.sides:
                    f = f.cut(_face_circle(cx, cy, 1.5 * ba))
        # features
        self.rows = []
        nh = nc = ns = 0
        for ft in self.feats:
            k = ft['kind']
            if k == 'hole':
                x, y = self.to_flat(ft.get('face', 'base'), ft.get('p'), ft.get('uv'))
                f = f.cut(_face_circle(x, y, ft['d']))
                nh += 1
                ft['id'], ft['xy'] = "H%d" % nh, (x, y)
                self.rows.append((ft['id'], x, y, "Ø%g" % ft['d'], ft.get('note', '')))
            elif k == 'rect':
                if 'uv0' in ft:
                    (x0, y0), (x1, y1) = self.base_xy(*ft['uv0']), self.base_xy(*ft['uv1'])
                else:
                    x0, y0 = self.to_flat(ft.get('face', 'base'), ft['p0'])
                    x1, y1 = self.to_flat(ft.get('face', 'base'), ft['p1'])
                x0, x1, y0, y1 = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
                f = f.cut(_face_rrect(x0, y0, x1, y1, ft.get('r', 0.0)))
                nc += 1
                ft['id'], ft['xy'] = "C%d" % nc, (x0, y0, x1, y1)
                size = "%.1f x %.1f%s" % (x1 - x0, y1 - y0, (" R%g" % ft['r']) if ft.get('r') else "")
                self.rows.append((ft['id'], x0, y0, size, ft.get('note', '')))
            elif k == 'stud':
                x, y = self.to_flat(ft.get('face', 'base'), ft.get('p'), ft.get('uv'))
                ns += 1
                ft['id'], ft['xy'] = "S%d" % ns, (x, y)
                self.rows.append((ft['id'], x, y, ft.get('size', 'M6'), ft.get('note', '')))
        self.face = f.removeSplitter() if hasattr(f, 'removeSplitter') else f
        bb = self.face.BoundBox
        self.FW, self.FH = bb.XMax, bb.YMax
        self.area = self.face.Area
        self.mass = self.area * self.t * RHO[self.mat]
        # bend lines (centre of each bend zone)
        self.bends = []
        n = 0
        for side in SIDES:
            if side not in self.sides:
                continue
            w0, w1 = self.span(side)
            for i in range(len(self.sides[side])):
                n += 1
                dc = self.seg_start(side, i) - b['BA'] / 2.0
                if side == "L":
                    a, c = (self.FX0 - dc, self.FY0 + w0 - self.off("B")), (self.FX0 - dc, self.FY0 + w1 - self.off("B"))
                elif side == "R":
                    x = self.FX0 + self.bfx + dc
                    a, c = (x, self.FY0 + w0 - self.off("B")), (x, self.FY0 + w1 - self.off("B"))
                elif side == "B":
                    a, c = (self.FX0 + w0 - self.off("L"), self.FY0 - dc), (self.FX0 + w1 - self.off("L"), self.FY0 - dc)
                else:
                    y = self.FY0 + self.bfy + dc
                    a, c = (self.FX0 + w0 - self.off("L"), y), (self.FX0 + w1 - self.off("L"), y)
                up = (self.sign(side) > 0) if i == 0 else (self.sign(side) < 0)
                self.bends.append(dict(id="B%d" % n, side=side, seg=i, a=a, c=c, dir="UP" if up else "DN",
                                       vertical=side in ("L", "R")))

    # ---------------- folded 3D ----------------
    def solid3d(self):
        if not self.frame:
            return None
        t, X, Y = self.t, self.X, self.Y
        if self.outline:
            poly = [V(x, y, 0) for x, y in self.outline]
            sol = Part.Face(Part.makePolygon(poly + [poly[0]])).extrude(V(0, 0, t))
        else:
            parts = [_box3(0, X, 0, Y, 0, t)]
            for side, segs in self.sides.items():
                sg = self.sign(side)
                w0, w1 = self.span(side)
                L0 = segs[0]
                n0, n1 = (0.0, L0) if sg > 0 else (t - L0, t)
                if side == "L":
                    parts.append(_box3(0, t, w0, w1, n0, n1))
                elif side == "R":
                    parts.append(_box3(X - t, X, w0, w1, n0, n1))
                elif side == "B":
                    parts.append(_box3(w0, w1, 0, t, n0, n1))
                else:
                    parts.append(_box3(w0, w1, Y - t, Y, n0, n1))
                if len(segs) > 1:
                    L1 = segs[1]
                    m0, m1 = L0 - t, L0
                    if side == "L":
                        parts.append(_box3(t - L1, t, w0, w1, m0, m1))
                    elif side == "R":
                        parts.append(_box3(X - t, X - t + L1, w0, w1, m0, m1))
                    elif side == "B":
                        parts.append(_box3(w0, w1, t - L1, t, m0, m1))
                    else:
                        parts.append(_box3(w0, w1, Y - t, Y - t + L1, m0, m1))
            sol = parts[0]
            for p_ in parts[1:]:
                sol = sol.fuse(p_)
            sol = sol.removeSplitter()
        for ft in self.feats:
            face = ft.get('face', 'base')
            if ft['kind'] == 'hole' and 'p' in ft:
                u, v, n = self.uvn(ft['p'])
                if face == "base" or face[1:] == "1":
                    c = _cyl3(ft['d'], (u, v, n), 'n', min(-1, n - 30), max(t + 1, n + 30))
                elif face in ("L", "R"):
                    c = _cyl3(ft['d'], (u, v, n), 'u', u - 5, u + 5)
                else:
                    c = _cyl3(ft['d'], (u, v, n), 'v', v - 5, v + 5)
                sol = sol.cut(c)
            elif ft['kind'] == 'rect' and 'p0' in ft:
                a, c = self.uvn(ft['p0']), self.uvn(ft['p1'])
                if face == "base":
                    sol = sol.cut(_box3(a[0], c[0], a[1], c[1], -1, t + 1))
                elif face in ("L", "R"):
                    sol = sol.cut(_box3(a[0] - 3, a[0] + 3, a[1], c[1], a[2], c[2]))
                else:
                    sol = sol.cut(_box3(a[0], c[0], a[1] - 3, a[1] + 3, a[2], c[2]))
        out = []
        for (o, eu, ev) in [(self.o, self.eu, self.ev)] + [(V(*f[0]), V(*f[1]), V(*f[2])) for f in self.extra_frames]:
            en = eu.cross(ev)
            m = App.Matrix(eu.x, ev.x, en.x, o.x, eu.y, ev.y, en.y, o.y, eu.z, ev.z, en.z, o.z, 0, 0, 0, 1)
            s = sol.copy()
            s.transformShape(m)
            out.append(s)
        return out

    # ---------------- DXF ----------------
    def write_dxf(self, path):
        ents = []

        def line(a, c, layer):
            ents.append("0\nLINE\n8\n%s\n10\n%.4f\n20\n%.4f\n30\n0.0\n11\n%.4f\n21\n%.4f\n31\n0.0\n" % (layer, a[0], a[1], c[0], c[1]))

        def circle(c, r, layer):
            ents.append("0\nCIRCLE\n8\n%s\n10\n%.4f\n20\n%.4f\n30\n0.0\n40\n%.4f\n" % (layer, c[0], c[1], r))

        def arc(c, r, a0, a1, layer):
            ents.append("0\nARC\n8\n%s\n10\n%.4f\n20\n%.4f\n30\n0.0\n40\n%.4f\n50\n%.4f\n51\n%.4f\n" % (layer, c[0], c[1], r, a0, a1))

        def text(p, h, s, layer, rot=0.0):
            ents.append("0\nTEXT\n8\n%s\n10\n%.4f\n20\n%.4f\n30\n0.0\n40\n%.3f\n1\n%s\n50\n%.1f\n" % (layer, p[0], p[1], h, s, rot))

        for e in self.face.Edges:
            cname = type(e.Curve).__name__
            if cname in ("Line", "LineSegment"):
                a, c = e.Vertexes[0].Point, e.Vertexes[-1].Point
                line((a.x, a.y), (c.x, c.y), "CUT")
            elif cname == "Circle":
                cc, r = e.Curve.Center, e.Curve.Radius
                if e.isClosed():
                    circle((cc.x, cc.y), r, "CUT")
                else:
                    p0, p1 = e.valueAt(e.FirstParameter), e.valueAt(e.LastParameter)
                    a0 = math.degrees(math.atan2(p0.y - cc.y, p0.x - cc.x))
                    a1 = math.degrees(math.atan2(p1.y - cc.y, p1.x - cc.x))
                    if e.Curve.Axis.z < 0:
                        a0, a1 = a1, a0
                    arc((cc.x, cc.y), r, a0 % 360.0, a1 % 360.0, "CUT")
            else:
                pts = e.discretize(Deflection=0.05)
                for i in range(len(pts) - 1):
                    line((pts[i].x, pts[i].y), (pts[i + 1].x, pts[i + 1].y), "CUT")
        for bd in self.bends:
            line(bd['a'], bd['c'], "BEND")
            mx, my = (bd['a'][0] + bd['c'][0]) / 2.0, (bd['a'][1] + bd['c'][1]) / 2.0
            text((mx + 1.5, my + 1.5), 3.0, "%s %s 90 R%g" % (bd['id'], bd['dir'], self.b['R']), "TEXT",
                 90.0 if bd['vertical'] else 0.0)
        for ft in self.feats:
            if ft['kind'] == 'stud':
                x, y = ft['xy']
                circle((x, y), 3.0, "ETCH")
                line((x - 4, y), (x + 4, y), "ETCH")
                line((x, y - 4), (x, y + 4), "ETCH")
        cx, cy = self.base_xy(self.X / 2.0, self.Y / 2.0) if not self.outline else (self.FW / 3.0, self.FH / 3.0)
        text((cx - 20, cy), 5.0, "%s %s t%g" % (self.pid, self.mat.replace(" ", ""), self.t), "TEXT")
        head = ("0\nSECTION\n2\nHEADER\n9\n$ACADVER\n1\nAC1009\n9\n$INSUNITS\n70\n4\n0\nENDSEC\n"
                "0\nSECTION\n2\nTABLES\n0\nTABLE\n2\nLTYPE\n70\n2\n"
                "0\nLTYPE\n2\nCONTINUOUS\n70\n0\n3\nSolid line\n72\n65\n73\n0\n40\n0.0\n"
                "0\nLTYPE\n2\nDASHED\n70\n0\n3\n__ __ __\n72\n65\n73\n2\n40\n9.0\n49\n6.0\n49\n-3.0\n"
                "0\nENDTAB\n0\nTABLE\n2\nLAYER\n70\n4\n"
                "0\nLAYER\n2\nCUT\n70\n0\n62\n7\n6\nCONTINUOUS\n"
                "0\nLAYER\n2\nBEND\n70\n0\n62\n1\n6\nDASHED\n"
                "0\nLAYER\n2\nETCH\n70\n0\n62\n3\n6\nCONTINUOUS\n"
                "0\nLAYER\n2\nTEXT\n70\n0\n62\n2\n6\nCONTINUOUS\n"
                "0\nENDTAB\n0\nENDSEC\n0\nSECTION\n2\nENTITIES\n")
        with open(path, "w") as fh:
            fh.write(head + "".join(ents) + "0\nENDSEC\n0\nEOF\n")


# =====================================================================================================
#  the parts
# =====================================================================================================
def parts_list():
    T = P['T']
    gl_d = {"M25": 25.5, "M20": 20.5, "M12": 12.5}
    hinge_z = (86.0, 114.0, 486.0, 514.0)
    SS, ST, GV = "AISI 304", "S275JR", "DX51D+Z275"
    L = []

    # P01 body wrapper: back panel + 4 walls folded forward, corner seams TIG welded
    f = [dict(kind='stud', face='base', p=(x, 248.5, z), size="M6x20 CD", note="mounting-plate stud, inside")
         for x in (255.0, 580.0) for z in (18.0, 582.0)]
    f += [dict(kind='rect', face='L', p0=(0, 70, 490), p1=(0, 180, 570), r=3, note="louvre LV1 cutout (left)")]
    f += [dict(kind='hole', face='L', p=(0, 12, z), d=5.5, note="LH hinge M5") for z in hinge_z]
    f += [dict(kind='stud', face='L', p=(0, 30, 100), size="M6x16 CD", note="earth braid LH door, inside")]
    f += [dict(kind='rect', face='R', p0=(600, 60, z0), p1=(600, 190, z0 + 90), r=3, note="louvre cutout (right)")
          for z0 in (80.0, 470.0)]
    f += [dict(kind='hole', face='R', p=(600, 12, z), d=5.5, note="RH hinge M5") for z in hinge_z]
    f += [dict(kind='stud', face='R', p=(600, 30, 100), size="M6x16 CD", note="earth braid RH door, inside"),
          dict(kind='stud', face='R', p=(600, 225, 40), size="M8x25 CD", note="external earth stud, OUTSIDE")]
    f += [dict(kind='rect', face='B', p0=(270, 25, 0), p1=(565, 115, 0), r=3, note="gland window")]
    f += [dict(kind='hole', face='B', p=(x, y, 0), d=11.0, note="M10 column fixing")
          for x in (178.0, 422.0) for y in (165.0, 225.0)]
    f += [dict(kind='hole', face='B', p=(x, y, 0), d=7.1, note="M5 rivet nut, gland plate")
          for x in (267.0, 417.0, 568.0) for y in (20.0, 120.0)]
    f += [dict(kind='hole', face='B', p=(x, y, 0), d=9.1, note="M6 rivet nut, cable shroud")
          for x in (178.0, 587.0) for y in (40.0, 110.0)]
    L.append(SheetPart("P01", "Body wrapper (back + 4 walls)", SS, 1.5, 1, 600, 600,
                       frame=((0, 250, 0), (1, 0, 0), (0, 0, 1)),
                       sides={"L": [272.0], "R": [272.0], "B": [272.0], "T": [272.0]}, feats=f,
                       view="viewed from inside (front)", model=["Enclosure body"],
                       note="4 corner seams TIG welded full length, ground flush"))

    # P02 door-stop frame: 22 mm behind the front edge, returns welded to the walls
    f = [dict(kind='rect', p0=(21.5, 0, 21.5), p1=(225, 0, 578.5), r=3, note="LH door opening"),
         dict(kind='rect', p0=(245, 0, 21.5), p1=(578.5, 0, 578.5), r=3, note="RH door opening")]
    f += [dict(kind='hole', face='L', p=(598.5, 12, z), d=5.5, note="RH hinge M5 (through wall)") for z in hinge_z]
    f += [dict(kind='hole', face='R', p=(1.5, 12, z), d=5.5, note="LH hinge M5 (through wall)") for z in hinge_z]
    L.append(SheetPart("P02", "Door-stop frame", SS, 1.5, 1, 597, 597,
                       frame=((598.5, 0, 1.5), (-1, 0, 0), (0, 0, 1)),
                       sides={"L": [20.0], "R": [20.0], "B": [12.0], "T": [20.0]}, feats=f,
                       view="viewed from inside (back)", model=["Enclosure body"],
                       note="fit 22 mm behind front edge, stitch weld returns 25/100, seal"))

    # P03 compartment divider
    f = [dict(kind='rect', p0=(234.25, 140, 0.5), p1=(234.25, 249.5, 4.5), note="notch over floor doubler"),
         dict(kind='rect', p0=(234.25, 0.5, 0.5), p1=(234.25, 12, 3), note="notch over frame return"),
         dict(kind='rect', p0=(234.25, 0.5, 597), p1=(234.25, 20, 599.5), note="notch over frame return"),
         dict(kind='hole', p=(234.25, 225, 60), d=32.0, note="grommet Ø32 (printer cables)")]
    L.append(SheetPart("P03", "Compartment divider", SS, 1.5, 1, 247, 597,
                       frame=((234.25, 1.5, 1.5), (0, 1, 0), (0, 0, 1)), feats=f,
                       view="viewed from the 230 V side", model=["Compartment divider"],
                       note="stitch weld 20/100 both sides to frame, back, top, bottom"))

    # P04 floor doubler
    f = [dict(kind='hole', p=(x, y, 1.5), d=11.0, note="M10 column fixing") for x in (178.0, 422.0) for y in (165.0, 225.0)]
    L.append(SheetPart("P04", "Floor doubler plate", SS, 3.0, 1, 280, 108.5,
                       frame=((160, 140, 1.5), (1, 0, 0), (0, 1, 0)), feats=f, model=["Floor reinforcement"],
                       note="plug / stitch weld to floor, holes aligned"))

    # P05 removable gland plate
    f = [dict(kind='hole', p=(g['x'], g['y'], 3.5), d=gl_d[g['size']], note="%s %s" % (g['id'], g['size']))
         for g in km.GLANDS]
    f += [dict(kind='hole', p=(x, y, 3.5), d=5.5, note="M5 fixing") for x in (267.0, 417.0, 568.0) for y in (20.0, 120.0)]
    L.append(SheetPart("P05", "Removable gland plate", SS, 2.0, 1, 315, 110,
                       frame=((260, 15, 3.5), (1, 0, 0), (0, 1, 0)), feats=f, model=["Removable gland plate"],
                       note="with 2 mm EPDM gasket, 6 x M5 A2 screws"))

    # P06 / P07 doors: skin + 20 mm returns, viewed from inside
    f = [dict(kind='rect', p0=(78.75, -22, 227), p1=(178.75, -22, 243), r=2, note="DR4 receipt outlet cutout"),
         dict(kind='hole', p=(210, -22, 330), d=19.2, note="cam lock key A (D-cut per lock)")]
    f += [dict(kind='hole', p=(16.5, -22, z), d=5.5, note="hinge leaf M5") for z in hinge_z]
    f += [dict(kind='stud', p=(33.5, -20, 45), size="M6x16 CD", note="earth braid, inside")]
    L.append(SheetPart("P06", "LH printer door", SS, 2.0, 1, 229.5, 593,
                       frame=((233, -22, 3.5), (-1, 0, 0), (0, 0, 1)),
                       sides={"L": [20.0], "R": [20.0], "B": [20.0], "T": [20.0]}, feats=f,
                       view="viewed from inside (return side)", model=["LH printer door"],
                       note="corners TIG welded + ground; hinges, cam lock, DR4/DR6, gasket"))
    f = [dict(kind='rect', p0=(255, -22, 190), p1=(279, -22, 330), r=2, note="swing handle cutout (check EMKA 1150)")]
    f += [dict(kind='hole', p=(583.5, -22, z), d=5.5, note="hinge leaf M5") for z in hinge_z]
    f += [dict(kind='stud', p=(566.5, -20, 45), size="M6x16 CD", note="earth braid, inside")]
    L.append(SheetPart("P07", "RH electrical door", SS, 2.0, 1, 359.5, 593,
                       frame=((596.5, -22, 3.5), (-1, 0, 0), (0, 0, 1)),
                       sides={"L": [20.0], "R": [20.0], "B": [20.0], "T": [20.0]}, feats=f,
                       view="viewed from inside (return side)", model=["RH electrical door"],
                       note="corners TIG welded + ground; hinges, swing handle + hasp, gasket, plates"))

    # P08 slide brackets (C channel)
    f = [dict(kind='hole', p=(28.05, y, 50), d=4.5, note="slide M4 (confirm with slide)") for y in (40.0, 105.0, 170.0)]
    L.append(SheetPart("P08A", "Slide bracket, left", SS, 2.0, 1, 189, 64,
                       frame=((28.05, 210, 18), (0, -1, 0), (0, 0, 1)), sides={"B": [26.55], "T": [26.55]},
                       feats=f, model=["Drawer slide brackets"], note="weld flange tips to left wall"))
    f = [dict(kind='hole', p=(218.45, y, 50), d=4.5, note="slide M4 (confirm with slide)") for y in (40.0, 105.0, 170.0)]
    L.append(SheetPart("P08B", "Slide bracket, right", SS, 2.0, 1, 189, 64,
                       frame=((218.45, 21, 18), (0, 1, 0), (0, 0, 1)), sides={"B": [15.8], "T": [15.8]},
                       feats=f, model=["Drawer slide brackets"], note="weld flange tips to divider"))

    # P09 spare-roll shelf: front lip up, rear flange down
    L.append(SheetPart("P09", "Spare-roll shelf", SS, 1.5, 1, 232, 188.5,
                       frame=((1.875, 60, 330), (1, 0, 0), (0, 1, 0)), sides={"B": [15.0], "T": [31.5]},
                       signs={"B": 1, "T": -1}, model=["Spare roll shelf"],
                       note="weld to left wall, divider and back"))

    # P10 printer drawer tray
    f = [dict(kind='rect', face='T', p0=(160.75, 225, 38), p1=(207, 225, 71), note="cable notch 45 x 32"),
         dict(kind='rect', face='B', p0=(98.25, 5, 35), p1=(148.25, 5, 45), r=4, note="finger pull 50 x 10")]
    f += [dict(kind='hole', face=fc, p=(x, y, 50), d=4.5, note="slide M4 (confirm with slide)")
          for fc, x in (("L", 40.75), ("R", 205.75)) for y in (40.0, 110.0, 180.0)]
    L.append(SheetPart("P10", "Printer drawer tray", SS, 1.5, 1, 165, 220,
                       frame=((40.75, 5, 30), (1, 0, 0), (0, 1, 0)),
                       sides={"L": [40.0], "R": [40.0], "B": [20.0], "T": [40.0]}, feats=f,
                       model=["Printer drawer tray"], note="corners may stay open (relief)"))

    # P11 carrier plate + gussets
    f = [dict(kind='rect', p0=(80.75, 187, 30), p1=(165.75, 187, 60), r=6, note="cable cut-out"),
         ] + [dict(kind='hole', p=(x, 187, z), d=4.5, note="WH-10 standoff M4") for x in (75.75, 170.75) for z in (195.0, 250.0)]
    L.append(SheetPart("P11", "Printer carrier plate", SS, 2.0, 1, 155, 238.5,
                       frame=((45.75, 187, 31.5), (1, 0, 0), (0, 0, 1)), feats=f, model=["Printer drawer tray"],
                       note="weld square to tray, 2 x P11G gussets"))
    L.append(SheetPart("P11G", "Carrier gusset", SS, 2.0, 2, 30, 58.5,
                       frame=((45.75, 187, 31.5), (0, 1, 0), (0, 0, 1)),
                       extra_frames=[((198.75, 187, 31.5), (0, 1, 0), (0, 0, 1))],
                       outline=[(0, 0), (30, 0), (0, 58.5)], model=["Printer drawer tray"]))

    # P12 mounting plate
    f = [dict(kind='hole', p=(x, 238.5, z), d=7.0, note="M6 stud") for x in (255.0, 580.0) for z in (18.0, 582.0)]
    L.append(SheetPart("P12", "Electrical mounting plate", GV, 2.5, 1, 345, 584,
                       frame=((245, 238.5, 8), (1, 0, 0), (0, 0, 1)), feats=f, model=["Mounting plate"],
                       note="rail / duct holes drilled on assembly"))

    # P13 cable shroud: open-top box, outward fixing flanges L/R/front
    f = [dict(kind='hole', p=(x, 75, -170), d=8.0, note="drain") for x in (260.0, 400.0, 520.0)]
    f += [dict(kind='rect', face='T', p0=(235, 140, -155), p1=(365, 140, -45), r=10, note="column cable window")]
    f += [dict(kind='hole', face=fc, p=(x, y, 0), d=6.6, note="M6 tamper screw") for fc, x in (("L1", 178.0), ("R1", 587.0))
          for y in (40.0, 110.0)]
    L.append(SheetPart("P13", "Cable shroud", SS, 1.5, 1, 385, 130,
                       frame=((190, 10, -170), (1, 0, 0), (0, 1, 0)),
                       sides={"L": [170.0, 21.5], "R": [170.0, 21.5], "B": [170.0, 21.5], "T": [170.0]}, feats=f,
                       model=["Cable shroud"], note="corner seams welded; 4 x M6 tamper screws"))

    # steel plate parts (column)
    L.append(SheetPart("S01", "Base plate", ST, 12, 1, 300, 300, corner_r=10.0,
                       feats=[dict(kind='hole', uv=(x, y), d=18.0, note="M16 anchor") for x in (25.0, 275.0) for y in (25.0, 275.0)]
                       + [dict(kind='hole', uv=(x, 150.0), d=56.0, note="cable conduit") for x in (90.0, 150.0, 210.0)],
                       finish="HDG + powder coat", note="weld to column all round"))
    L.append(SheetPart("S02", "Gusset A", ST, 10, 2, 50, 150, outline=[(15, 0), (50, 0), (0, 150), (0, 15)],
                       finish="HDG + powder coat", note="15 x 15 weld relief"))
    L.append(SheetPart("S03", "Gusset B", ST, 10, 2, 95, 150, outline=[(15, 0), (95, 0), (0, 150), (0, 15)],
                       finish="HDG + powder coat", note="15 x 15 weld relief"))
    L.append(SheetPart("S04", "Head plate", ST, 10, 1, 280, 110,
                       feats=[dict(kind='hole', uv=(x, y), d=11.0, note="M10 enclosure fixing") for x in (18.0, 262.0) for y in (25.0, 85.0)],
                       finish="HDG + powder coat", note="weld to column top"))
    L.append(SheetPart("S05", "Hand-hole cover", ST, 3, 1, 110, 230, corner_r=8.0,
                       feats=[dict(kind='hole', uv=(55.0, y), d=6.6, note="M6 tamper screw") for y in (15.0, 215.0)],
                       finish="HDG + powder coat"))
    return L


COLUMN = dict(pid="S06", name="Column RHS 200x100x5", mat="S275JR / S355J2H", L=1078.0, mass=22.6 * 1.078,
              note="exit window 120x100 R15 front at 938-1038; hand-hole 80x200 R15 rear at 238-438 (from bottom)")


# =====================================================================================================
#  checks against the 3D model
# =====================================================================================================
def check_against_model(parts):
    doc, b = km.build("FABCHK", km.STATE_CLOSED)
    o0 = V(P['EX0'], P['EY0'], P['ENC_Z'])
    lines = []
    groups = [("P01+P02", ["P01", "P02"], "Enclosure body"), ("P03", ["P03"], "Compartment divider"),
              ("P04", ["P04"], "Floor reinforcement"), ("P05", ["P05"], "Removable gland plate"),
              ("P06", ["P06"], "LH printer door"), ("P07", ["P07"], "RH electrical door"),
              ("P08A+B", ["P08A", "P08B"], "Drawer slide brackets"), ("P09", ["P09"], "Spare roll shelf"),
              ("P10+P11", ["P10", "P11", "P11G"], "Printer drawer tray"), ("P12", ["P12"], "Mounting plate"),
              ("P13", ["P13"], "Cable shroud")]
    byid = {p.pid: p for p in parts}
    worst = 0.0
    for gid, ids, label in groups:
        mo = [o for o in b.objs if o.Label.startswith(label)]
        if not mo:
            lines.append("%-8s model part '%s' not found" % (gid, label))
            continue
        mb = mo[0].Shape.BoundBox
        mbb = (mb.XMin - o0.x, mb.YMin - o0.y, mb.ZMin - o0.z, mb.XMax - o0.x, mb.YMax - o0.y, mb.ZMax - o0.z)
        sols = []
        for i in ids:
            sols += byid[i].solid3d()
        pb = Part.makeCompound(sols).BoundBox
        pbb = (pb.XMin, pb.YMin, pb.ZMin, pb.XMax, pb.YMax, pb.ZMax)
        if label == "Removable gland plate":             # model compound includes the screws
            idx = (0, 1, 3, 4)
        else:
            idx = range(6)
        dev = max(abs(mbb[k] - pbb[k]) for k in idx)
        worst = max(worst, dev)
        lines.append("%-8s vs %-24s max bbox deviation %.2f mm  %s" % (gid, label, dev, "OK" if dev <= 0.6 else "CHECK"))
    App.closeDocument(doc.Name)
    return lines, worst


# =====================================================================================================
#  drawing helpers
# =====================================================================================================
def draw_flat(sh, part, origin, k, title, dims=True, labels=True, fs_lbl=3.4, info=True):
    ax = sh.ax
    P_ = lambda x, y: (origin[0] + x * k, origin[1] + y * k)
    for w in part.face.Wires:
        pts = [P_(p.x, p.y) for p in w.discretize(Deflection=0.1)]
        ax.plot([p[0] for p in pts], [p[1] for p in pts], lw=0.5, color='k')
    for bd in part.bends:
        a, c = P_(*bd['a']), P_(*bd['c'])
        ax.plot([a[0], c[0]], [a[1], c[1]], lw=0.35, color='#c0392b', ls=(0, (5, 1.5, 1, 1.5)))
        if bd['vertical']:
            ax.text(c[0] + 0.4, c[1] - 1.0, "%s %s" % (bd['id'], bd['dir']), fontsize=3.4, color='#c0392b',
                    rotation=90, ha='left', va='top')
        else:
            ax.text(c[0] - 1.0, c[1] + 0.4, "%s %s" % (bd['id'], bd['dir']), fontsize=3.4, color='#c0392b',
                    ha='right', va='bottom')
    for ft in part.feats:
        if 'xy' not in ft:
            continue
        if ft['kind'] == 'stud':
            x, y = P_(*ft['xy'])
            ax.plot([x - 1.6, x + 1.6], [y, y], lw=0.35, color='#1f6f3f')
            ax.plot([x, x], [y - 1.6, y + 1.6], lw=0.35, color='#1f6f3f')
        if labels:
            if ft['kind'] == 'rect':
                x0, y0, x1, y1 = ft['xy']
                x, y = P_((x0 + x1) / 2.0, (y0 + y1) / 2.0)
            else:
                x, y = P_(*ft['xy'])
                x += 1.4
                y += 1.0
            ax.text(x, y, ft['id'], fontsize=fs_lbl, ha='left' if ft['kind'] != 'rect' else 'center', va='bottom'
                    if ft['kind'] != 'rect' else 'center', color='#1f6f3f' if ft['kind'] == 'stud' else '0.15')
    o = P_(0, 0)
    ax.plot([o[0], o[0] + 4], [o[1], o[1]], lw=0.6, color='k')
    ax.plot([o[0], o[0]], [o[1], o[1] + 4], lw=0.6, color='k')
    ax.text(o[0] - 0.5, o[1] - 0.5, "0", fontsize=3.6, ha='right', va='top')
    if dims:
        md.dim_h(ax, P_(0, 0), P_(part.FW, 0), o[1] - 5.5, "%.1f" % part.FW, fs=4.6)
        md.dim_v(ax, P_(0, 0), P_(0, part.FH), o[0] - 5.5, "%.1f" % part.FH, fs=4.6)
        vx = sorted(set(round(bd['a'][0], 2) for bd in part.bends if bd['vertical']))
        hy = sorted(set(round(bd['a'][1], 2) for bd in part.bends if not bd['vertical']))
        top = P_(0, part.FH)[1]
        for i, x in enumerate(vx):
            md.dim_h(ax, P_(0, part.FH), P_(x, part.FH), top + 3.5 + 3.6 * i, "%.2f" % x, fs=3.9)
        right = P_(part.FW, 0)[0]
        for i, y in enumerate(hy):
            md.dim_v(ax, P_(part.FW, 0), P_(part.FW, y), right + 3.5 + 3.6 * i, "%.2f" % y, fs=3.9, left=False)
    ax.text(o[0], o[1] - 11.5, title, fontsize=6.2, weight='bold', va='top')
    if info:
        ax.text(o[0], o[1] - 15.5, "%s %g mm, qty %d, flat %.1f x %.1f, %.2f kg%s" % (
            part.mat, part.t, part.qty, part.FW, part.FH, part.mass, (", " + part.view) if part.view else ""),
            fontsize=4.4, va='top')


def feature_table(ax, part, x, y, fs=4.0, rh=3.1, title=None, note_w=56):
    if title:
        ax.text(x, y + 1.0, title, fontsize=5.0, weight='bold', va='bottom')
    rows = [(r[0], "%.1f" % r[1], "%.1f" % r[2], r[3], r[4][:44]) for r in part.rows]
    rows += [(bd['id'], "%.2f" % (bd['a'][0] if bd['vertical'] else bd['a'][1]), "x" if bd['vertical'] else "y",
              "%s 90° R%g" % (bd['dir'], part.b['R']), "bend line, %s side" % bd['side']) for bd in part.bends]
    return md.table(ax, x, y, [("ID", 8), ("X", 13), ("Y", 13), ("SIZE", 26), ("NOTE", note_w)], rows, rh=rh, fs=fs)


def sheet(n, title, scale, dwg):
    md.NSHEETS = NSHEETS
    return md.Sheet(n, title, scale, "KSK-FB-%03d" % (100 + n))


# =====================================================================================================
#  nesting
# =====================================================================================================
def nest(items, W, H, gap=8.0, margin=10.0):
    """MaxRects (best short side fit) with 90 deg rotation. items: (key, w, h). returns list of sheets"""
    remaining = sorted(items, key=lambda it: -(it[1] * it[2]))
    sheets = []
    while remaining:
        free = [(margin, margin, W - 2 * margin, H - 2 * margin)]
        placed, left = [], []
        for it in remaining:
            key, w, h = it
            best = None
            for rot, (ww, hh) in ((0, (w, h)), (1, (h, w))):
                for fr in free:
                    if ww <= fr[2] + 1e-6 and hh <= fr[3] + 1e-6:
                        ss = min(fr[2] - ww, fr[3] - hh)
                        if best is None or ss < best[0]:
                            best = (ss, fr, rot, ww, hh)
            if best is None:
                left.append(it)
                continue
            _, fr, rot, ww, hh = best
            x, y = fr[0], fr[1]
            placed.append((key, x, y, rot, ww, hh))
            rx0, ry0, rx1, ry1 = x - gap, y - gap, x + ww + gap, y + hh + gap
            nf = []
            for f in free:
                fx0, fy0, fx1, fy1 = f[0], f[1], f[0] + f[2], f[1] + f[3]
                if rx0 >= fx1 or rx1 <= fx0 or ry0 >= fy1 or ry1 <= fy0:
                    nf.append(f)
                    continue
                if rx0 > fx0:
                    nf.append((fx0, fy0, rx0 - fx0, f[3]))
                if rx1 < fx1:
                    nf.append((rx1, fy0, fx1 - rx1, f[3]))
                if ry0 > fy0:
                    nf.append((fx0, fy0, f[2], ry0 - fy0))
                if ry1 < fy1:
                    nf.append((fx0, ry1, f[2], fy1 - ry1))
            nf = list(set((round(a, 3), round(b, 3), round(c, 3), round(d, 3)) for a, b, c, d in nf if c > 1 and d > 1))
            free = [a for i, a in enumerate(nf) if not any(
                i != j and a[0] >= c[0] and a[1] >= c[1] and a[0] + a[2] <= c[0] + c[2] and a[1] + a[3] <= c[1] + c[3]
                for j, c in enumerate(nf))]
        if not placed:
            break
        sheets.append(placed)
        remaining = left
    return sheets


# =====================================================================================================
#  sheets
# =====================================================================================================
def fb101_arrangement(pdf, parts):
    sh = sheet(1, "FABRICATION ARRANGEMENT (EXPLODED)", "NTS", "")
    ax = sh.ax
    up, tray, aside, down = (0, 0, 760), (-700, -300, 0), (820, 0, 0), (0, 0, -360)
    off = {"P01": (0, 0, 0), "P02": (0, -230, 0), "P06": (0, -520, 0), "P07": (0, -520, 0),
           "P03": up, "P04": up, "P08A": up, "P08B": up, "P09": up, "P05": up,
           "P12": aside, "P13": down, "P10": tray, "P11": tray, "P11G": tray}
    # visible anchor point of each part (enclosure-local, before the explode offset) and balloon offset (paper mm)
    anchor = {"P01": ((0, 150, 250), (-16, 6)), "P02": ((12, 0, 330), (-14, 10)),
              "P06": ((118, -22, 420), (-12, 14)), "P07": ((430, -22, 470), (14, 10)),
              "P03": ((235, 60, 520), (-12, 12)), "P09": ((60, 90, 345), (-16, 6)),
              "P08A": ((15, 40, 82), (-16, -4)), "P08B": ((226, 40, 82), (-8, -12)),
              "P04": ((400, 160, 4.5), (14, -8)), "P05": ((500, 30, 5.5), (14, 4)),
              "P12": ((300, 237, 450), (14, 8)), "P13": ((380, 10, -60), (16, -6)),
              "P10": ((60, 30, 50), (-12, -10)), "P11": ((120, 186, 230), (-12, 10)),
              "P11G": ((46, 200, 50), (14, -12))}
    sols = []
    for p in parts:
        if p.pid not in off:
            continue
        ss = p.solid3d()
        for s_ in ss:
            s_.translate(V(*off[p.pid]))
        sols += ss
    comp = Part.makeCompound(sols)
    r, u = (0.7071, -0.7071, 0.0), (0.4082, 0.4082, 0.8165)
    pr = md.Proj(comp, r, u, defl=0.3)
    bx = pr.box
    k = min(224.0 / (bx[2] - bx[0]), 224.0 / (bx[3] - bx[1]))
    v = md.View(sh, pr, k, (26, 58), ref=(bx[0], bx[1]))
    for pid, (pt, (dx, dy)) in anchor.items():
        o_ = off[pid]
        a = v.M((pt[0] + o_[0], pt[1] + o_[1], pt[2] + o_[2]))
        at = (min(max(a[0] + dx, 26), 246), min(max(a[1] + dy, 58), 283))
        md.balloon(ax, a, pid, at, r=3.0, fs=4.6, model=False)
    md.note(ax, 256, 282, [
        "ASSEMBLY / WELD SEQUENCE",
        "1. Laser cut all parts (FB-103..107); deburr; keep film on",
        "   outside faces. Fit CD weld studs (S marks) before bending.",
        "2. P01: fold L/R walls, then floor and top (box tooling).",
        "   TIG the 4 corner seams full length, grind flush.",
        "   Check: diagonals of the front opening within 1.5 mm.",
        "3. P02: fold returns, insert 22 mm behind the front edge",
        "   (spacer jig = door depth). Stitch weld returns to walls",
        "   25/100, seal inside with PU sealant (IP55).",
        "4. P03 divider: stitch weld 20/100 both sides to the frame",
        "   mullion, back, floor and top.",
        "5. P04 doubler: plug / stitch weld inside the floor,",
        "   holes aligned with the floor holes (M10 column bolts).",
        "6. P08A/B slide brackets (left wall, divider) and P09 shelf",
        "   (wall, divider, back). Brackets parallel within 0.5 mm.",
        "7. Pickle + passivate welds (ASTM A380), restore #4 brush.",
        "   Fit rivet nuts: 6 x M5 + 4 x M6 in the floor.",
        "8. P06/P07 doors: fold returns, TIG corners, grind; fit",
        "   hinges, cam lock (P06), swing handle + hasp (P07),",
        "   DR4/DR6 outlet, gaskets, name and brand plates.",
        "9. Drawer: weld P11 carrier + 2 x P11G gussets square to",
        "   P10 tray; fit slides; trial-fit the printer.",
        "10. Bolt P12 plate on its 4 x M6 studs; P05 gland plate +",
        "    gasket on 6 x M5; P13 shroud on 4 x M6 after cabling.",
        "11. Earth: braids door studs to body studs; external M8",
        "    stud to the column earth boss.",
        "",
        "Exploded view: body weldment (P01-P04, P08, P09), doors",
        "and frame pulled forward; internal parts lifted above the",
        "body in their relative positions; tray, plate and shroud",
        "moved aside. Part numbers = cut list FB-102.",
    ], fs=4.6, lh=2.95)
    sh.save(pdf, "KSK-FB-101_fabrication_arrangement")


def fb102_cutlist(pdf, parts, check_lines):
    sh = sheet(2, "CUT LIST, BEND TABLE & FABRICATION NOTES", "-", "")
    ax = sh.ax
    rows = []
    for p in parts:
        rows.append((p.pid, p.name, p.mat, "%g" % p.t, p.qty, "%.1f x %.1f" % (p.FW, p.FH), p.nbends or "-",
                     "%.2f" % p.mass, "laser + brake" if p.nbends else "laser / plasma" if p.mat == "S275JR" else "laser",
                     "%s.dxf" % p.pid))
    rows.append((COLUMN['pid'], COLUMN['name'], COLUMN['mat'], "5", 1, "L = %.0f" % COLUMN['L'], "-",
                 "%.1f" % COLUMN['mass'], "saw + plasma", "-"))
    y = md.table(ax, 24, 281, [("ID", 11), ("PART", 50), ("MATERIAL", 26), ("t", 7), ("QTY", 9), ("FLAT SIZE (mm)", 31),
                               ("BENDS", 11), ("kg ea.", 12), ("PROCESS", 24), ("DXF", 18)], rows, rh=4.15, fs=4.5)
    tot = sum(p.mass * p.qty for p in parts if p.mat == "AISI 304")
    ax.text(24, y - 3, "Stainless total (net, flat) %.1f kg; steel %.1f kg; galvanised %.1f kg." % (
        tot, sum(p.mass * p.qty for p in parts if p.mat == "S275JR") + COLUMN['mass'],
        sum(p.mass * p.qty for p in parts if p.mat == "DX51D+Z275")), fontsize=4.6)
    b15, b20 = bend(1.5), bend(2.0)
    yb = md.table(ax, 24, y - 9, [("t", 10), ("R inside", 15), ("K", 10), ("BA 90°", 15), ("BD 90°", 15), ("OSSB", 13)],
                  [("%g" % b['t'], "%g" % b['R'], "%.2f" % K_FACTOR, "%.3f" % b['BA'], "%.3f" % b['BD'], "%.2f" % b['OSSB'])
                   for b in (b15, b20)], rh=4.0, fs=4.5)
    ax.text(24, yb - 2.5, "BA = π/2 (R + K t); BD = 2 (R + t) - BA. Flat = Σ outside flange lengths - n BD.",
            fontsize=4.4, va='top')
    md.note(ax, 24, yb - 9, ["MODEL CHECK (folded parts vs 3D model, bounding box)"] + check_lines, fs=4.2, lh=2.7)
    md.note(ax, 236, 166, [
        "FABRICATION NOTES",
        "1. Stainless AISI 304 (1.4301), 2B / No.4 brushed one side, PE film.",
        "   Galvanised DX51D+Z275. Steel S275JR, HDG + powder coat.",
        "2. Flat sizes for 90° air bends, inside radius R = t, K = 0.44.",
        "   Fabricator: confirm BD with a test bend on own tooling and",
        "   adjust the DXF before cutting. Folded dims are the target.",
        "3. Dimensions in mm, OML (outside) on folded parts. Tolerances",
        "   ISO 2768-mK; bends ±0.5°, flange length ±0.3.",
        "4. DXF layers: CUT (profile), BEND (bend lines, info only),",
        "   ETCH (weld-stud marks), TEXT (labels - do not cut).",
        "5. Welding TIG (GTAW), filler ER308L; corners full length,",
        "   visible seams ground flush; internal stitch 20/100.",
        "6. Pickle + passivate (ASTM A380 / A967) after welding.",
        "7. CD weld studs A2 before bending; rivet nuts A2 after finish.",
        "8. Cutouts for bought-in parts (louvres, swing handle, cam",
        "   lock, hinges) per supplier datasheets: confirm before cut.",
        "9. IP55: frame seam sealed, door gaskets, gland plate gasket.",
    ], fs=4.5, lh=2.9)
    md.table(ax, 236, 106, [("BOUGHT-IN / HARDWARE", 70), ("QTY", 12), ("WHERE", 52)], [
        ("CD weld stud M6x20 A2", 4, "P01 back - mounting plate"),
        ("CD weld stud M6x16 A2", 4, "P01 walls + P06/P07 - earth braids"),
        ("CD weld stud M8x25 A2", 1, "P01 right wall - external earth"),
        ("Rivet nut M5 A2 (Ø7.1 hole)", 6, "P01 floor - gland plate"),
        ("Rivet nut M6 A2 (Ø9.1 hole)", 4, "P01 floor - cable shroud"),
        ("Flush lift-off hinge (e.g. EMKA 1040)", 4, "P01/P02 + P06/P07"),
        ("Screw M5x12 A2 + nyloc nut", 16, "hinges (wall + frame, door)"),
        ("Quarter-turn cam lock, key A", 1, "P06"),
        ("Swing handle key B, padlock hasp", 1, "P07 (EMKA 1150 type)"),
        ("IP54 louvre + G3 filter", 3, "P01 walls"),
        ("Screw M5x12 A2 / M6x12 tamper", "6 / 4", "P05 / P13"),
        ("Earth braid 6 mm², 300 mm", 2, "doors to body"),
    ], rh=3.3, fs=4.1)
    sh.save(pdf, "KSK-FB-102_cut_list")


def fb103_wrapper(pdf, parts):
    p = [q for q in parts if q.pid == "P01"][0]
    sh = sheet(3, "P01 BODY WRAPPER - FLAT PATTERN", "1:6", "")
    draw_flat(sh, p, (34, 72), 1.0 / 6.0, "P01 BODY WRAPPER - FLAT PATTERN  1:6", fs_lbl=3.1)
    feature_table(sh.ax, p, 236, 282, fs=3.8, rh=2.95, note_w=96, title=None)
    md.note(sh.ax, 34, 50, [
        "Viewed from inside (front). All bends 90° UP (toward viewer), R1.5. Side walls run full height;",
        "floor and top fit between them. 4 corner reliefs Ø%.1f. Corner seams TIG welded, ground flush." % (1.5 * p.b['BA']),
        "X / Y from origin 0 (lower-left of the blank). C = cutout (lower-left corner given), H = hole, S = CD stud.",
    ], fs=4.4, lh=2.9)
    sh.save(pdf, "KSK-FB-103_wrapper_flat")


def fb104_frame_parts(pdf, parts):
    pp = {q.pid: q for q in parts}
    sh = sheet(4, "P02 FRAME, P03 DIVIDER, P04 DOUBLER, P05 GLAND PLATE", "1:6 / 1:4 / 1:3", "")
    draw_flat(sh, pp["P02"], (32, 160), 1.0 / 6.0, "P02 DOOR-STOP FRAME  1:6")
    draw_flat(sh, pp["P03"], (176, 160), 1.0 / 6.0, "P03 DIVIDER  1:6")
    draw_flat(sh, pp["P04"], (32, 76), 0.25, "P04 FLOOR DOUBLER  1:4")
    draw_flat(sh, pp["P05"], (120, 76), 1.0 / 3.0, "P05 GLAND PLATE  1:3", fs_lbl=3.0)
    y = feature_table(sh.ax, pp["P02"], 236, 282, title="P02", note_w=60)
    y = feature_table(sh.ax, pp["P03"], 236, y - 5, title="P03", note_w=60)
    y = feature_table(sh.ax, pp["P04"], 236, y - 5, title="P04", note_w=60)
    feature_table(sh.ax, pp["P05"], 236, y - 5, title="P05", note_w=60)
    sh.save(pdf, "KSK-FB-104_frame_divider_plates")


def fb105_doors(pdf, parts):
    pp = {q.pid: q for q in parts}
    sh = sheet(5, "P06 / P07 DOORS - FLAT PATTERNS", "1:4", "")
    draw_flat(sh, pp["P06"], (36, 96), 0.25, "P06 LH PRINTER DOOR  1:4")
    draw_flat(sh, pp["P07"], (128, 96), 0.25, "P07 RH ELECTRICAL DOOR  1:4")
    y = feature_table(sh.ax, pp["P06"], 252, 282, title="P06", note_w=52)
    feature_table(sh.ax, pp["P07"], 252, y - 6, title="P07", note_w=52)
    md.note(sh.ax, 36, 50, [
        "Viewed from inside (return side): all bends 90° UP, R2. Hinge side: P06 right, P07 left in this view.",
        "Returns 20 mm (OML) all round; side returns full height, top/bottom fit between; corners TIG welded + ground.",
        "Cam lock and swing-handle cutouts: confirm with the supplier datasheet (EMKA 1000 / 1150) before cutting.",
    ], fs=4.4, lh=2.9)
    sh.save(pdf, "KSK-FB-105_doors_flat")


def fb106_internal(pdf, parts):
    pp = {q.pid: q for q in parts}
    sh = sheet(6, "INTERNAL PARTS: BRACKETS, SHELF, TRAY, CARRIER, MOUNTING PLATE", "1:3 / 1:4 / 1:8", "")
    draw_flat(sh, pp["P08A"], (30, 214), 1.0 / 3.0, "P08A SLIDE BRACKET L  1:3")
    draw_flat(sh, pp["P08B"], (106, 214), 1.0 / 3.0, "P08B SLIDE BRACKET R  1:3")
    draw_flat(sh, pp["P09"], (192, 214), 0.25, "P09 SHELF  1:4")
    draw_flat(sh, pp["P10"], (30, 118), 0.25, "P10 TRAY  1:4")
    draw_flat(sh, pp["P11"], (108, 118), 0.25, "P11 CARRIER  1:4")
    draw_flat(sh, pp["P12"], (178, 118), 0.125, "P12 MOUNTING PLATE  1:8")
    draw_flat(sh, pp["P11G"], (30, 72), 0.25, "P11G CARRIER GUSSET x2  1:4", info=False)
    y = 282
    for pid in ("P08A", "P08B", "P09", "P10", "P11", "P12"):
        y = feature_table(sh.ax, pp[pid], 262, y, title=pid, fs=3.7, rh=2.8, note_w=46) - 4.5
    sh.save(pdf, "KSK-FB-106_internal_parts_flat")


def fb107_shroud_steel(pdf, parts):
    pp = {q.pid: q for q in parts}
    sh = sheet(7, "P13 CABLE SHROUD & COLUMN STEELWORK", "1:5 / 1:10", "")
    draw_flat(sh, pp["P13"], (32, 166), 0.2, "P13 CABLE SHROUD  1:5")
    draw_flat(sh, pp["S01"], (32, 76), 0.2, "S01 BASE PLATE t12  1:5", labels=True)
    draw_flat(sh, pp["S04"], (110, 76), 0.2, "S04 HEAD PLATE t10  1:5")
    draw_flat(sh, pp["S02"], (110, 118), 0.2, "S02 GUSSET A t10 x2", dims=True, info=False)
    draw_flat(sh, pp["S03"], (145, 118), 0.2, "S03 GUSSET B t10 x2", dims=True, info=False)
    draw_flat(sh, pp["S05"], (176, 76), 0.2, "S05 COVER t3  1:5")
    # S06 column: elevation of the front and rear faces, 1:10
    ax = sh.ax
    k = 0.1
    x0, y0 = 212, 78
    for i, (lab, w, cut) in enumerate((("FRONT FACE (200)", 200, (120, 100, 938, 15)),
                                       ("REAR FACE (200)", 200, (80, 200, 238, 15)))):
        xx = x0 + i * 26
        ax.add_patch(Rectangle((xx, y0), w * k, COLUMN['L'] * k, fill=False, lw=0.5))
        cw, chh, cz, cr = cut
        ax.add_patch(Rectangle((xx + (w - cw) / 2 * k, y0 + cz * k), cw * k, chh * k, fill=False, lw=0.4))
        ax.text(xx + w * k / 2, y0 - 2, lab, fontsize=3.6, ha='center', va='top')
        md.dim_v(ax, (xx, y0), (xx, y0 + cz * k), xx - 2.5, "%d" % cz, fs=3.6)
        md.dim_v(ax, (xx + w * k, y0 + cz * k), (xx + w * k, y0 + (cz + chh) * k), xx + w * k + 2.5,
                 "%d" % chh, fs=3.6, left=False)
    md.dim_v(ax, (x0 + 46, y0), (x0 + 46, y0 + COLUMN['L'] * k), x0 + 52, "%d" % COLUMN['L'], fs=4.0, left=False)
    ax.text(x0, y0 - 6, "S06 COLUMN RHS 200x100x5  1:10", fontsize=6.2, weight='bold', va='top')
    ax.text(x0, y0 - 10, "S355J2H, cut square; exit window 120x100 R15 (front), hand-hole 80x200 R15 (rear)",
            fontsize=4.2, va='top')
    y = feature_table(ax, pp["P13"], 270, 282, title="P13", fs=3.8, rh=2.85, note_w=40)
    for pid in ("S01", "S04", "S05"):
        y = feature_table(ax, pp[pid], 270, y - 4.5, title=pid, fs=3.8, rh=2.85, note_w=40)
    sh.save(pdf, "KSK-FB-107_shroud_steelwork")


def fb108_nesting(pdf, parts, nests):
    sh = sheet(8, "NESTING ARRANGEMENT ON STANDARD SHEETS", "1:12", "")
    ax = sh.ax
    k = 1.0 / 12.0
    byid = {p.pid: p for p in parts}
    summary = []
    slot_y = [172.0, 64.0]
    i = 0
    for (mat, t, W, H), sheets_ in nests:
        for si, placed in enumerate(sheets_):
            used = sum(byid[key[0]].area for key, *_ in placed)
            util = used / (W * H) * 100.0
            ids = sorted(set(key[0] for key, *_ in placed))
            small = util < 20.0 and not (mat == "AISI 304" and t <= 2.0)
            summary.append((len(summary) + 1, "%s %g" % (mat, t), "offcut / plate" if small else "%d x %d" % (W, H),
                            " ".join(ids), "-" if small else "%.0f %%" % util))
            if mat != "AISI 304" or t > 2.0 or i >= len(slot_y):
                continue
            ox, oy = 24.0, slot_y[i]
            i += 1
            ax.add_patch(Rectangle((ox, oy), W * k, H * k, fill=False, lw=0.6))
            for key, x, y, rot, ww, hh in placed:
                p = byid[key[0]]
                for w in p.face.Wires:
                    pts = w.discretize(Deflection=0.5)
                    if rot:
                        xy = [(ox + (x + (p.FH - q.y)) * k, oy + (y + q.x) * k) for q in pts]
                    else:
                        xy = [(ox + (x + q.x) * k, oy + (y + q.y) * k) for q in pts]
                    ax.plot([a for a, _ in xy], [b for _, b in xy], lw=0.3, color='k')
                ax.text(ox + (x + ww / 2) * k, oy + (y + hh / 2) * k, key[0], fontsize=4.6, ha='center',
                        va='center', color='#1f4e79', weight='bold')
            ax.text(ox, oy + H * k + 1.5, "SHEET %d: %s %g mm, %d x %d mm, utilisation %.0f %%" % (
                len(summary), mat, t, W, H, util), fontsize=5.6, weight='bold')
    md.table(ax, 240, 282, [("#", 7), ("MATERIAL", 30), ("STOCK", 22), ("PARTS", 74), ("USE", 12)], summary,
             rh=3.6, fs=4.2)
    md.note(ax, 240, 230, [
        "NESTING NOTES",
        "Parts spaced 8 mm, 10 mm edge margin, 90° rotation allowed.",
        "Smallest standard sheet that holds all parts of a gauge is",
        "used. Stainless 1.5 / 2 mm drawn at 1:12. Galvanised, 3 mm",
        "stainless and steel plates: cut from offcuts or plate stock.",
        "Keep the PE film side up (outside face) when nesting; flat",
        "patterns P01, P02, P06, P07, P10 and P13 are drawn viewed",
        "from inside, so the film must be on the underside of the",
        "DXF for those parts (or mirror the DXF).",
        "Grain / brush direction: along the 600 mm height of P01,",
        "P06 and P07 so the brushed finish runs vertically.",
    ], fs=4.4, lh=2.9)
    sh.save(pdf, "KSK-FB-108_nesting")


# =====================================================================================================
def main():
    os.makedirs(DXF_DIR, exist_ok=True)
    md.OUT_PNG = OUT_PNG
    md.PNG_DPI = PNG_DPI
    md.DATE = datetime.date.today().isoformat()
    parts = parts_list()
    for p in parts:
        p.write_dxf(os.path.join(DXF_DIR, "%s.dxf" % p.pid))
    check_lines, worst = check_against_model(parts)
    for ln in check_lines:
        App.Console.PrintMessage("CHECK " + ln + "\n")
    with open(os.path.join(OUT, km.FILE_BASE + "_cut_list.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["ID", "Part", "Material", "t_mm", "Qty", "Flat_W_mm", "Flat_H_mm", "Bends", "Mass_kg_each",
                    "Finish", "Note", "DXF"])
        for p in parts:
            w.writerow([p.pid, p.name, p.mat, p.t, p.qty, "%.1f" % p.FW, "%.1f" % p.FH, p.nbends, "%.2f" % p.mass,
                        p.finish or ("No.4 brushed" if p.mat == "AISI 304" else "galvanised"), p.note,
                        "dxf/%s.dxf" % p.pid])
        w.writerow([COLUMN['pid'], COLUMN['name'], COLUMN['mat'], 5, 1, "", "L=%d" % COLUMN['L'], 0,
                    "%.1f" % COLUMN['mass'], "HDG + powder coat", COLUMN['note'], ""])
    groups = {}
    for p in parts:
        groups.setdefault((p.mat, p.t), []).extend([((p.pid, i), p.FW, p.FH) for i in range(p.qty)])
    order = sorted(groups, key=lambda k: (k[0] != "AISI 304", k[0], k[1]))
    nests = []
    for (m, t) in order:
        best = None
        for (W, H) in STOCK_SIZES:
            ns = nest(groups[(m, t)], W, H)
            if len(ns) == 1 and sum(len(x) for x in ns) == len(groups[(m, t)]):
                best = (W, H, ns)
                break
        if best is None:
            W, H = STOCK_SIZES[-2]
            best = (W, H, nest(groups[(m, t)], W, H))
        nests.append(((m, t, best[0], best[1]), best[2]))
    with PdfPages(OUT_PDF) as pdf:
        for fn, args in ((fb101_arrangement, (parts,)), (fb102_cutlist, (parts, check_lines)),
                         (fb103_wrapper, (parts,)), (fb104_frame_parts, (parts,)), (fb105_doors, (parts,)),
                         (fb106_internal, (parts,)), (fb107_shroud_steel, (parts,)), (fb108_nesting, (parts, nests))):
            try:
                fn(pdf, *args)
                App.Console.PrintMessage("sheet ok %s\n" % fn.__name__)
            except Exception:
                import traceback
                App.Console.PrintError("SHEET FAIL %s\n%s\n" % (fn.__name__, traceback.format_exc()))
        d = pdf.infodict()
        d['Title'] = md.PROJECT + " - sheet-metal fabrication"
    for p in parts:
        App.Console.PrintMessage("PART %-5s flat %7.1f x %7.1f  bends %d  %.2f kg  rows %d\n" % (
            p.pid, p.FW, p.FH, p.nbends, p.mass, len(p.rows)))
    App.Console.PrintMessage("NEST %s\n" % ["%s %g on %dx%d: %d sheet(s)" % (m, t, W, H, len(s)) for (m, t, W, H), s in nests])
    App.Console.PrintMessage("PDF %s  worst model deviation %.2f mm\n" % (OUT_PDF, worst))


if RUN:
    main()
