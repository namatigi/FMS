# -*- coding: utf-8 -*-
"""
Generates the A3 drawing set (PDF + PNG previews) from the FreeCAD model.
Run headless:   freecadcmd make_drawings.py
Projections are true hidden-line projections computed by FreeCAD/OCC (TechDraw.projectEx);
dimensions, tables and title blocks are drawn with matplotlib.
"""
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

if not getattr(sys, "_kiosk_dwg_ran", False):       # FreeCAD may execute a script file twice
    sys._kiosk_dwg_ran = True
    RUN = True
else:
    RUN = False

import FreeCAD as App  # noqa: E402
import Part  # noqa: E402
import TechDraw  # noqa: E402
import kiosk_model as km  # noqa: E402

import matplotlib  # noqa: E402
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402
from matplotlib.collections import LineCollection  # noqa: E402
from matplotlib.patches import PathPatch, Rectangle, Circle, Polygon  # noqa: E402
from matplotlib.path import Path  # noqa: E402

V = App.Vector
P = km.P
OUT_PDF = os.environ.get("KSK_PDF", os.path.join(HERE, "drawings", "Zambia_Fuel_Monitoring_System_Drawings.pdf"))
OUT_PNG = os.environ.get("KSK_PNG_DIR", os.path.join(HERE, "drawings"))
PNG_DPI = int(os.environ.get("KSK_PNG_DPI", "110"))
os.makedirs(OUT_PNG, exist_ok=True)
DATE = "2026-12-06"
PROJECT = "ZAMBIA FUEL MONITORING SYSTEM"
DRAWN_BY = "ENG. LEONARD MANGU"
COMPANY = "OXOAFRICA ZAMBIA LIMITED"
NSHEETS = 11

EX0, EY0, EZ = P['EX0'], P['EY0'], P['ENC_Z']
PL_Y_ = km.PL_Y
FR = P['FRONT']                              # flush door face / body front (local y)
DEPTH = P['D'] - FR
RX = km.RX
PR_X0, SXC, SZC = km.slot_geom()            # local printer x0, slot centre x / z


def G(x, y, z):
    """enclosure-local -> global"""
    return (EX0 + x, EY0 + y, EZ + z)


# =====================================================================================
#  MODEL + PROJECTION
# =====================================================================================

def group_of(o):
    for g in o.InList:
        if g.TypeId == "App::DocumentObjectGroup":
            return g.Label
    return ""


class Model(object):
    def __init__(self, state=None):
        self.doc, self.b = km.build("DWG_%s" % ("closed" if not state else "svc"), state)
        self.objs = self.b.objs
        self.grp = {o.Name: group_of(o) for o in self.objs}

    def sel(self, pred):
        return [o for o in self.objs if pred(o, self.grp[o.Name])]

    def comp(self, pred):
        return Part.makeCompound([o.Shape for o in self.sel(pred)])


def _mat(right, up):
    r, u = V(*right), V(*up)
    t = r.cross(u)
    return App.Matrix(r.x, r.y, r.z, 0, u.x, u.y, u.z, 0, t.x, t.y, t.z, 0, 0, 0, 0, 1), r, u


def _polys(c, defl):
    out = []
    if c is None:
        return out
    for e in c.Edges:
        try:
            pts = e.discretize(Deflection=defl)
        except Exception:
            try:
                pts = e.discretize(20)
            except Exception:
                continue
        if len(pts) >= 2:
            out.append([(p.x, p.y) for p in pts])
    return out


class Proj(object):
    """hidden-line projection of a shape; coordinates (u,v) in model mm"""

    def __init__(self, shape, right, up, hidden=False, defl=0.4):
        m, self.r, self.u = _mat(right, up)
        s = shape.copy()
        s.transformShape(m)
        res = TechDraw.projectEx(s, V(0, 0, 1))
        self.vis = _polys(res[0], defl) + _polys(res[3], defl)
        self.smooth = _polys(res[1], defl)
        self.hid = (_polys(res[5], defl) + _polys(res[8], defl)) if hidden else []
        self.cut = []                         # section polygons [(outer, [holes])]
        bb = s.BoundBox
        self.box = (bb.XMin, bb.YMin, bb.XMax, bb.YMax)

    def uv(self, p):
        p = V(*p)
        return (self.r.dot(p), self.u.dot(p))


def section_proj(model_objs, plane_axis, plane_val, keep_less, right, up, defl=0.4):
    """section: keep material on one side of an axis-aligned plane, project, collect cut faces"""
    BIG = 5000.0
    idx = 'xyz'.index(plane_axis)
    lo = [-BIG, -BIG, -BIG]
    hi = [BIG, BIG, BIG]
    if keep_less:
        hi[idx] = plane_val
    else:
        lo[idx] = plane_val
    half = Part.makeBox(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], V(*lo))
    kept, cuts = [], []
    nrm = V(0, 0, 0)
    nrm[idx] = 1.0
    for o in model_objs:
        for so in (o.Shape.Solids or []):
            bb = so.BoundBox
            mn = (bb.XMin, bb.YMin, bb.ZMin)[idx]
            mx = (bb.XMax, bb.YMax, bb.ZMax)[idx]
            if keep_less and mn >= plane_val:
                continue
            if (not keep_less) and mx <= plane_val:
                continue
            if mn < plane_val < mx:
                try:
                    c = so.common(half)
                    if c.Volume > 1e-6:
                        kept.append(c)
                    for w in so.slice(nrm, plane_val):
                        cuts.append(w)
                except Exception:
                    pass
            else:
                kept.append(so)
    pr = Proj(Part.makeCompound(kept), right, up, hidden=False, defl=defl)
    polys = []
    for w in cuts:
        try:
            pts = w.discretize(Deflection=defl)
            polys.append([pr.uv((p.x, p.y, p.z)) for p in pts])
        except Exception:
            pass
    pr.cut = polys
    return pr


# =====================================================================================
#  DRAFTING HELPERS (paper units = mm, A3 landscape)
# =====================================================================================
LW_VIS, LW_THIN, LW_HID, LW_DIM = 0.55, 0.25, 0.3, 0.25
FS_DIM, FS_NOTE, FS_LBL = 5.6, 5.8, 7.5
MM = 72.0 / 25.4


class Sheet(object):
    def __init__(self, num, title, scale_txt, dwg_no):
        self.fig = plt.figure(figsize=(420 / 25.4, 297 / 25.4))
        self.ax = self.fig.add_axes([0, 0, 1, 1])
        ax = self.ax
        ax.set_xlim(0, 420)
        ax.set_ylim(0, 297)
        ax.set_aspect('equal')
        ax.axis('off')
        ax.add_patch(Rectangle((20, 10), 390, 277, fill=False, lw=0.8))
        ax.add_patch(Rectangle((5, 5), 410, 287, fill=False, lw=0.2))
        for i in range(1, 8):          # zone marks
            ax.text(20 + i * 390 / 8 - 390 / 16, 7.5, str(i), ha='center', va='center', fontsize=5)
        self.title_block(num, title, scale_txt, dwg_no)

    def title_block(self, num, title, scale_txt, dwg_no):
        ax = self.ax
        x0, y0, w, h = 250, 10, 160, 42
        ax.add_patch(Rectangle((x0, y0), w, h, fill=False, lw=0.8))
        rows = [(y0 + 34, 8), (y0 + 22, 12), (y0 + 14, 8), (y0 + 7, 7), (y0, 7)]
        for yy, hh in rows[1:]:
            ax.plot([x0, x0 + w], [yy + hh, yy + hh], lw=0.4, color='k')
        ax.text(x0 + 2, y0 + 38, PROJECT, fontsize=6.6, weight='bold', va='center')
        ax.text(x0 + 2, y0 + 28, title, fontsize=9.5, weight='bold', va='center')
        cells = [("DWG No.", dwg_no, 0, 55), ("SHEET", "%d / %d" % (num, NSHEETS), 55, 30),
                 ("SCALE (A3)", scale_txt, 85, 40), ("REV", "A", 125, 35)]
        for lab, val, dx, ww in cells:
            ax.plot([x0 + dx, x0 + dx], [y0 + 14, y0 + 22], lw=0.4, color='k')
            ax.text(x0 + dx + 1.5, y0 + 20.3, lab, fontsize=4.2, color='0.3')
            ax.text(x0 + dx + 1.5, y0 + 16.2, val, fontsize=7.2, weight='bold')
        cells2 = [("DRAWN", DRAWN_BY, 0, 48), ("COMPANY", COMPANY, 48, 70),
                  ("DATE", DATE, 118, 26), ("UNITS", "mm", 144, 16)]
        for lab, val, dx, ww in cells2:
            ax.plot([x0 + dx, x0 + dx], [y0 + 7, y0 + 14], lw=0.4, color='k')
            ax.text(x0 + dx + 1.5, y0 + 12.6, lab, fontsize=4.2, color='0.3')
            ax.text(x0 + dx + 1.5, y0 + 8.6, val, fontsize=5.6)
        ax.text(x0 + 1.5, y0 + 3.5, "General tolerances ISO 2768-mK  |  Sheet metal AISI 304, edges deburred  |  "
                "Do not scale - work to figured dimensions", fontsize=4.4, va='center')

    def save(self, pdf, name):
        pdf.savefig(self.fig)
        self.fig.savefig(os.path.join(OUT_PNG, name + ".png"), dpi=PNG_DPI)
        plt.close(self.fig)


class View(object):
    """places a Proj on the sheet: paper = origin + (uv - ref) * scale"""

    def __init__(self, sheet, proj, scale, origin, ref=None, title=None, title_dy=-8, hatch=True,
                 lw=LW_VIS, clip=None):
        self.s, self.p, self.k = sheet, proj, scale
        bx = proj.box
        self.ref = ref if ref is not None else (bx[0], bx[1])
        self.o = origin
        ax = sheet.ax

        def tr(poly):
            return [self.P(u, v) for (u, v) in poly]

        def keep(poly):
            return True

        def clipped(polys):
            if clip is None:
                return polys
            out = []
            for pl in polys:
                out.extend(clip_polyline(pl, clip))
            return out
        if proj.cut:
            for poly in proj.cut:
                if len(poly) < 3:
                    continue
                if clip is not None:
                    poly = clip_polygon(poly, clip)
                    if len(poly) < 3:
                        continue
                pp = tr(poly)
                ax.add_patch(Polygon(pp, closed=True, facecolor='0.82', edgecolor='k', lw=0.35,
                                     hatch='////' if hatch else None))
        ax.add_collection(LineCollection([tr(p) for p in clipped(proj.smooth)], linewidths=LW_THIN, colors='0.35'))
        ax.add_collection(LineCollection([tr(p) for p in clipped(proj.vis)], linewidths=lw, colors='k'))
        if proj.hid:
            ax.add_collection(LineCollection([tr(p) for p in clipped(proj.hid)], linewidths=LW_HID, colors='0.25',
                                             linestyles=(0, (2.5, 1.5))))
        if title:
            (u0, v0, u1, v1) = bx if clip is None else clip
            cx = (self.P(u0, v0)[0] + self.P(u1, v0)[0]) / 2
            yy = self.P(u0, v0)[1] + title_dy
            ax.text(cx, yy, title, ha='center', va='top', fontsize=7.5, weight='bold')

    def P(self, u, v):
        return (self.o[0] + (u - self.ref[0]) * self.k, self.o[1] + (v - self.ref[1]) * self.k)

    def M(self, p3):
        """model 3D point -> paper"""
        u, v = self.p.uv(p3)
        return self.P(u, v)


def _clip_seg(p, q, r):
    """Liang-Barsky segment clip to rect r=(xmin,ymin,xmax,ymax); returns (p',q') or None"""
    x0, y0 = p
    dx, dy = q[0] - x0, q[1] - y0
    t0, t1 = 0.0, 1.0
    for pp, qq in ((-dx, x0 - r[0]), (dx, r[2] - x0), (-dy, y0 - r[1]), (dy, r[3] - y0)):
        if pp == 0:
            if qq < 0:
                return None
        else:
            t = qq / pp
            if pp < 0:
                if t > t1:
                    return None
                t0 = max(t0, t)
            else:
                if t < t0:
                    return None
                t1 = min(t1, t)
    return (x0 + t0 * dx, y0 + t0 * dy), (x0 + t1 * dx, y0 + t1 * dy)


def clip_polygon(poly, r):
    """Sutherland-Hodgman polygon clip to rect r=(xmin,ymin,xmax,ymax)"""
    def inside(p, k):
        return (p[0] >= r[0], p[0] <= r[2], p[1] >= r[1], p[1] <= r[3])[k]

    def inter(p, q, k):
        (x1, y1), (x2, y2) = p, q
        if k < 2:
            xe = r[0] if k == 0 else r[2]
            t = (xe - x1) / (x2 - x1) if x2 != x1 else 0.0
            return (xe, y1 + t * (y2 - y1))
        ye = r[1] if k == 2 else r[3]
        t = (ye - y1) / (y2 - y1) if y2 != y1 else 0.0
        return (x1 + t * (x2 - x1), ye)
    out = list(poly)
    for k in range(4):
        inp, out = out, []
        if not inp:
            break
        sp = inp[-1]
        for e in inp:
            if inside(e, k):
                if not inside(sp, k):
                    out.append(inter(sp, e, k))
                out.append(e)
            elif inside(sp, k):
                out.append(inter(sp, e, k))
            sp = e
    return out


def clip_polyline(pl, r):
    out, cur = [], []
    for p, q in zip(pl[:-1], pl[1:]):
        c = _clip_seg(p, q, r)
        if c is None:
            if len(cur) > 1:
                out.append(cur)
            cur = []
            continue
        a, b = c
        if not cur:
            cur = [a, b]
        elif abs(cur[-1][0] - a[0]) < 1e-9 and abs(cur[-1][1] - a[1]) < 1e-9:
            cur.append(b)
        else:
            if len(cur) > 1:
                out.append(cur)
            cur = [a, b]
    if len(cur) > 1:
        out.append(cur)
    return out


def _arrow(ax, a, b):
    ax.annotate('', xy=b, xytext=a, arrowprops=dict(arrowstyle='<|-|>', lw=LW_DIM, color='k',
                                                    shrinkA=0, shrinkB=0, mutation_scale=4.2))


def dim_h(ax, a, b, y, text=None, fs=FS_DIM, ext=True, above=True):
    """horizontal dimension between paper points a,b at paper height y"""
    if ext:
        for p in (a, b):
            ax.plot([p[0], p[0]], [p[1] + (0.8 if y > p[1] else -0.8), y + (1.2 if y > p[1] else -1.2)],
                    lw=LW_DIM, color='k')
    _arrow(ax, (a[0], y), (b[0], y))
    if text is None:
        text = "%g" % round(abs(b[0] - a[0]), 1)
    ax.text((a[0] + b[0]) / 2, y + (0.6 if above else -0.6), text, ha='center', va='bottom' if above else 'top',
            fontsize=fs, bbox=dict(fc='white', ec='none', pad=0.2))


def dim_v(ax, a, b, x, text=None, fs=FS_DIM, ext=True, left=True):
    if ext:
        for p in (a, b):
            ax.plot([p[0] + (0.8 if x > p[0] else -0.8), x + (1.2 if x > p[0] else -1.2)], [p[1], p[1]],
                    lw=LW_DIM, color='k')
    _arrow(ax, (x, a[1]), (x, b[1]))
    ax.text(x + (-0.7 if left else 0.7), (a[1] + b[1]) / 2, text, ha='right' if left else 'left', va='center',
            rotation=90, fontsize=fs, bbox=dict(fc='white', ec='none', pad=0.2))


def mdim_h(view, p1, p2, dy, text=None, **kw):
    """model points (3D) -> horizontal dimension, value in model mm; dy paper offset from p1"""
    a, b = view.M(p1), view.M(p2)
    if text is None:
        text = "%g" % round(abs(view.p.uv(p2)[0] - view.p.uv(p1)[0]), 1)
    dim_h(view.s.ax, a, b, a[1] + dy, text, **kw)


def mdim_v(view, p1, p2, dx, text=None, **kw):
    a, b = view.M(p1), view.M(p2)
    if text is None:
        text = "%g" % round(abs(view.p.uv(p2)[1] - view.p.uv(p1)[1]), 1)
    dim_v(view.s.ax, a, b, a[0] + dx, text, **kw)


def level(view, p3, x_paper, text, left=True):
    """elevation level marker (triangle + text)"""
    ax = view.s.ax
    a = view.M(p3)
    ax.plot([a[0], x_paper], [a[1], a[1]], lw=LW_DIM, color='k', ls=(0, (4, 1, 1, 1)))
    tri = [(x_paper, a[1]), (x_paper - 1.6, a[1] + 2.4), (x_paper + 1.6, a[1] + 2.4)]
    ax.add_patch(Polygon(tri, closed=True, fc='white', ec='k', lw=0.4))
    ax.text(x_paper + (-2.5 if left else 2.5), a[1] + 1.2, text, ha='right' if left else 'left', va='bottom',
            fontsize=FS_DIM)


def balloon(view_or_ax, p, txt, at, r=2.6, fs=5.2, model=True):
    ax = view_or_ax.s.ax if hasattr(view_or_ax, 's') else view_or_ax
    a = view_or_ax.M(p) if model else p
    ax.annotate('', xy=a, xytext=at, arrowprops=dict(arrowstyle='-|>', lw=0.3, color='k', shrinkA=r * MM * 0.95,
                                                     shrinkB=0, mutation_scale=3.5))
    ax.add_patch(Circle(at, r, fc='white', ec='k', lw=0.4, zorder=5))
    ax.text(at[0], at[1], txt, ha='center', va='center', fontsize=fs if len(txt) < 4 else fs * 0.8, zorder=6,
            weight='bold')


def note(ax, x, y, lines, fs=FS_NOTE, title=None, lh=None):
    lh = lh or fs * 0.52
    if title:
        ax.text(x, y, title, fontsize=fs + 1.2, weight='bold', va='top')
        y -= lh * 1.5
    for ln in lines:
        ax.text(x, y, ln, fontsize=fs, va='top')
        y -= lh
    return y


def table(ax, x, y, cols, rows, rh=4.2, fs=5.0, header=True, wrap=None):
    """cols: list of (title, width); rows: list of tuples. returns bottom y"""
    tw = sum(w for _, w in cols)
    yy = y
    if header:
        ax.add_patch(Rectangle((x, yy - rh), tw, rh, fc='0.88', ec='k', lw=0.4))
        xx = x
        for t, w in cols:
            ax.text(xx + 1, yy - rh / 2, t, fontsize=fs, va='center', weight='bold')
            xx += w
        yy -= rh
    for r in rows:
        ax.add_patch(Rectangle((x, yy - rh), tw, rh, fc='none', ec='k', lw=0.25))
        xx = x
        for (t, w), val in zip(cols, r):
            ax.text(xx + 1, yy - rh / 2, str(val), fontsize=fs, va='center')
            xx += w
        yy -= rh
    xx = x
    for _, w in cols[:-1]:
        xx += w
        ax.plot([xx, xx], [y, yy], lw=0.25, color='k')
    return yy


def ground(view, u0, u1, z=0.0, depth=6.0):
    ax = view.s.ax
    a = view.P(u0, z)
    b = view.P(u1, z)
    ax.plot([a[0], b[0]], [a[1], a[1]], lw=0.8, color='k')
    for i in range(int((b[0] - a[0]) / 2.0)):
        x = a[0] + i * 2.0
        ax.plot([x, x - 1.5], [a[1], a[1] - 1.5], lw=0.25, color='k')


def image(ax, path, x, y, w, h=None, border=True):
    if not os.path.exists(path):
        return
    img = plt.imread(path)
    # crop white margins
    try:
        import numpy as np
        m = (img[:, :, :3].sum(axis=2) < 2.95)
        rows = np.where(m.any(axis=1))[0]
        cols = np.where(m.any(axis=0))[0]
        if len(rows) and len(cols):
            pad = 10
            img = img[max(rows[0] - pad, 0):rows[-1] + pad, max(cols[0] - pad, 0):cols[-1] + pad]
    except Exception:
        pass
    ih, iw = img.shape[0], img.shape[1]
    if h is None:
        h = w * ih / iw
    else:
        sc = min(w / iw, h / ih)
        w2, h2 = iw * sc, ih * sc
        x += (w - w2) / 2
        y += (h - h2) / 2
        w, h = w2, h2
    ax.imshow(img, extent=(x, x + w, y, y + h), zorder=1)
    if border:
        ax.add_patch(Rectangle((x, y), w, h, fill=False, lw=0.3, ec='0.5'))


# =====================================================================================
#  SHEETS
# =====================================================================================

def not_ref(o, g):
    return "paving" not in o.Label and not o.Label.startswith("Cable G")


def sheet1_ga(pdf, M):
    sh = Sheet(1, "GENERAL ARRANGEMENT", "1:10", "KSK-GA-001")
    ax = sh.ax
    allc = M.comp(not_ref)
    found = M.comp(lambda o, g: g in ("A_Foundation",) and "paving" not in o.Label or "Base plate" in o.Label
                   or "Anchor" in o.Label)
    k = 0.1
    # FRONT VIEW
    pf = Proj(allc, (1, 0, 0), (0, 0, 1))
    vf = View(sh, pf, k, (60, 26), ref=(-350, -605), title="FRONT ELEVATION  1:10", title_dy=-9)
    pfh = Proj(found, (1, 0, 0), (0, 0, 1), hidden=True)
    pfh.vis, pfh.smooth = [], []
    View(sh, pfh, k, (60, 26), ref=(-350, -605))
    ground(vf, -700, 700)
    ax.text(vf.P(420, 0)[0], vf.P(420, 0)[1] + 1, "FGL ±0.000", fontsize=FS_DIM)
    # dims
    x_l = vf.P(-350, 0)[0]
    level(vf, (-300, 0, P['ENC_Z'] + P['H']), x_l - 2, "+%d TOP OF ENCLOSURE" % (P['ENC_Z'] + P['H']))
    level(vf, (-300, 0, P['ENC_Z'] + SZC), x_l - 2, "+1435 RECEIPT OUTLET")
    level(vf, (-300, 0, P['ENC_Z']), x_l - 2, "+1200 U/S ENCLOSURE")
    level(vf, (-250, 0, P['PLINTH_UP']), x_l - 2, "+75 TOP OF PLINTH")
    level(vf, (-250, 0, -P['PLINTH_DN']), x_l - 2, "-600 U/S FOUNDATION")
    mdim_v(vf, (300, 0, 0), (300, 0, P['ENC_Z']), 22, "1200")
    mdim_v(vf, (300, 0, P['ENC_Z']), (300, 0, P['ENC_Z'] + P['H']), 22, "%d" % P['H'])
    mdim_h(vf, (-300, 0, P['ENC_Z'] + P['H']), (300, 0, P['ENC_Z'] + P['H']), 8, "600")
    mdim_h(vf, (-250, 0, -600), (250, 0, -600), -5, "500")
    mdim_h(vf, (-100, 0, 700), (100, 0, 700), 0, "RHS 200x100x5")

    # SIDE VIEW (from right)
    ps = Proj(allc, (0, 1, 0), (0, 0, 1))
    vs = View(sh, ps, k, (150, 26), ref=(-470, -605), title="SIDE ELEVATION (FROM RIGHT)  1:10", title_dy=-9)
    psh = Proj(found, (0, 1, 0), (0, 0, 1), hidden=True)
    psh.vis, psh.smooth = [], []
    View(sh, psh, k, (150, 26), ref=(-470, -605))
    ground(vs, -700, 400)
    mdim_h(vs, (0, EY0 + FR, P['ENC_Z'] - 175), (0, EY0 + P['D'], P['ENC_Z'] - 175), -2, "%g" % DEPTH)
    mdim_h(vs, (0, -50, 600), (0, 50, 600), 0, "100")
    mdim_h(vs, (0, -150, 100), (0, 150, 100), -9, "300 BASE PL.")
    ax.text(vs.P(-460, -560)[0], vs.P(-460, -560)[1] + 2, "3x PVC Ø50 CONDUITS\nTO PUMPS / TANKS / SUPPLY",
            fontsize=4.8)

    # TOP VIEW
    pt = Proj(M.comp(lambda o, g: not_ref(o, g) and not o.Label.startswith("Conduit")), (1, 0, 0), (0, 1, 0))
    vt = View(sh, pt, k, (228, 165), ref=(-350, -300), title="PLAN  1:10  (OPERATOR SIDE AT BOTTOM)", title_dy=-4)
    mdim_h(vt, (-300, EY0 + P['D'], 0), (300, EY0 + P['D'], 0), 22, "600")   # clear of base plate + plinth
    mdim_v(vt, (300, EY0 + FR, 0), (300, EY0 + P['D'], 0), 6, "%g" % DEPTH, left=False)

    # ISO image
    image(ax, os.path.join(HERE, "renders", "01_overall_iso_front.png"), 300, 112, 105, 170)
    ax.text(352, 112, "ISOMETRIC (REFERENCE)", ha='center', fontsize=6.5, weight='bold')

    note(ax, 228, 108, [
        "1. Enclosure: AISI 304 stainless steel, 1.5 mm body / 2 mm doors, IP55, two compartments:",
        "   LH = printer bay (SELV 24 V only, attendant key A), RH = 230 V electrical bay (technician key B).",
        "2. Receipt outlet centre at +1435 above FGL; paper roll changed from the front (drawer + front cover).",
        "3. Support: RHS 200x100x5 column, base plate 300x300x12 with 4 x M16 anchors on 250x250 PCD,",
        "   on 500x500 concrete plinth (C25/30) with 3 x Ø50 cable conduits entering inside the column.",
        "4. Install outside hazardous zones (dispensers, vents, fill points) per IEC 60079-10-1 / local code.",
        "5. Bond column earth boss, enclosure earth stud and doors to the site equipotential earth.",
        "6. Provide impact protection (bollards) where the unit is exposed to vehicles.",
        "7. Indicative masses: enclosure c/w equipment %s kg, column assembly %s kg." % (MASS['enc'], MASS['col']),
    ], fs=5.2, title="GENERAL NOTES", lh=3.3)
    sh.save(pdf, "KSK-GA-001_general_arrangement")


def sheet2_external(pdf, M):
    sh = Sheet(2, "ENCLOSURE - EXTERNAL VIEWS", "1:5", "KSK-EN-002")
    ax = sh.ax
    k = 0.2
    pred = lambda o, g: (g in ("C_Enclosure_Body", "D_Doors", "E_Printer_Bay", "F_Electrical_Bay")
                         or "shroud" in o.Label or "gland" in o.Label.lower()
                         ) and "paving" not in o.Label
    c = M.comp(pred)
    pf = Proj(c, (1, 0, 0), (0, 0, 1))
    zb = P['ENC_Z']
    vf = View(sh, pf, k, (45, 26), ref=(-330, zb - 175), title="FRONT VIEW  1:5", title_dy=-11)
    # dims front
    mdim_h(vf, G(0, 0, P['H']), G(P['W'], 0, P['H']), 14, "600")
    lw_ = P['DIV_X'] - P['GAP'] - P['T'] - P['GAP']
    rw_ = P['W'] - P['T'] - P['GAP'] - P['DIV_X'] - P['GAP']
    mdim_h(vf, G(P['T'] + P['GAP'], 0, P['H']), G(P['DIV_X'] - P['GAP'], 0, P['H']), 7, "%g DOOR" % lw_)
    mdim_h(vf, G(P['DIV_X'] + P['GAP'], 0, P['H']), G(P['W'] - P['T'] - P['GAP'], 0, P['H']), 7, "%g DOOR" % rw_)
    mdim_v(vf, G(0, 0, 0), G(0, 0, P['H']), -12, "%d" % P['H'])
    mdim_v(vf, G(0, 0, 0), G(0, 0, SZC), -20, "235")
    mdim_h(vf, G(0, 0, SZC - 4), G(SXC - 46, 0, SZC - 4), -22, "%g" % round(SXC - 46, 1))
    mdim_h(vf, G(SXC - 46, 0, SZC - 4), G(SXC + 46, 0, SZC - 4), -22, "92 SLOT")
    mdim_v(vf, G(SXC + 57, 0, SZC - 4), G(SXC + 57, 0, SZC + 4), 9, "8", left=False)
    mdim_h(vf, G(190, 0, -170), G(575, 0, -170), -6, "385 CABLE SHROUD")
    mdim_v(vf, G(575, 0, -170), G(575, 0, 0), 10, "170", left=False)
    balloon(vf, G(SXC, -60, SZC + 14), "DR4", vf.P(-300, zb + 300 - 30))
    balloon(vf, G(P['DIV_X'] - 25, -25, 330), "DR7", vf.P(-60, zb + 460))
    balloon(vf, G(P['DIV_X'] + 32, -40, 250), "DR9", vf.P(30, zb + 390))
    balloon(vf, G(P['W'] - 80, -23, 380), "DR12", vf.P(330, zb + 330))
    balloon(vf, G(400, -23, P['H'] - 52), "DR11", vf.P(330, zb + 470))
    balloon(vf, G(530, -23, 150), "DR13", vf.P(330, zb + 190))

    # RIGHT SIDE
    ps = Proj(c, (0, 1, 0), (0, 0, 1))
    vs = View(sh, ps, k, (190, 26), ref=(EY0 - 90, zb - 175), title="RIGHT SIDE VIEW  1:5", title_dy=-11)
    mdim_h(vs, G(0, FR, P['H']), G(0, P['D'], P['H']), 18, "%g" % DEPTH)
    mdim_h(vs, G(0, -64, SZC - 22), G(0, -22, SZC - 22), -14, "42 HOOD")
    balloon(vs, G(P['W'] + 3, 125, 125), "ENC7", vs.P(EY0 + 330, zb + 120))
    balloon(vs, G(P['W'] + 3, 225, 40), "ENC11", vs.P(EY0 + 330, zb + 20))

    # TOP VIEW
    pt = Proj(M.comp(lambda o, g: g in ("C_Enclosure_Body", "D_Doors") and "paving" not in o.Label),
              (1, 0, 0), (0, 1, 0))
    vt = View(sh, pt, k, (45, 207), ref=(-330, EY0 - 85))
    ax.text(110, 282, "TOP VIEW - FLAT TOP, FLUSH WITH DOORS  1:5", ha='center', va='top', fontsize=7.5,
            weight='bold')
    mdim_v(vt, G(0, FR, 0), G(0, P['D'], 0), -10, "%g" % DEPTH)
    mdim_v(vt, G(0, -64, 0), G(0, FR, 0), -10, "42")
    mdim_h(vt, G(0, P['D'], 0), G(P['W'], P['D'], 0), 3, "600")

    note(ax, 300, 282, [
        "Body:  AISI 304 #4 brushed, 1.5 mm, TIG welded, ground flush.",
        "Doors: 2.0 mm, flush with the body (22 mm front frame),",
        "  2 mm gaps, 20 mm returns, EPDM sponge gasket 12x4.",
        "Hinges: flush-door lift-off, pivot at front corner, 120°.",
        "LH door (printer bay): key lock only - cam lock, key A.",
        "RH door (electrical bay): swing handle key B with",
        "  padlock hole 8.5 + seal hole 5 (sheet 10).",
        "Brand plate DR13: OXO AFRICA ZAMBIA, 245x45 on RH door,",
        "  traffolyte black/white, bonded 3M VHB (no holes).",
        "Receipt outlet DR4/DR6: 3D-printed snap-in parts in a",
        "  100x16 door cutout (sheet 9); hood 42 mm, catch lip.",
        "Top: flat, unpierced, flush with the door faces (no canopy).",
        "Louvres: IP54 rain-proof with insect mesh + G3 filter mats",
        "  (1 x LH upper, 2 x RH low/high = cross-ventilation).",
        "Cable shroud: removable, 4 x M6 tamper screws,",
        "  3 x Ø8 drain holes.",
        "Degree of protection: IP55 (doors closed).",
        "Finish: brushed SS; labels engraved traffolyte / ISO 7010.",
    ], fs=5.4, title="CONSTRUCTION", lh=3.4)
    image(ax, os.path.join(HERE, "renders", "03_enclosure_closed_iso.png"), 300, 58, 105, 120)
    sh.save(pdf, "KSK-EN-002_external_views")


def sheet3_internal(pdf, M):
    sh = Sheet(3, "INTERNAL ARRANGEMENT & SECTION A-A", "1:4", "KSK-EN-003")
    ax = sh.ax
    k = 0.25
    pred = lambda o, g: g in ("C_Enclosure_Body", "E_Printer_Bay", "F_Electrical_Bay") and \
        "Louvre" not in o.Label
    c = M.comp(pred)
    pf = Proj(c, (1, 0, 0), (0, 0, 1))
    zb = P['ENC_Z']
    vf = View(sh, pf, k, (40, 78), ref=(EX0 - 10, zb - 10), title="FRONT VIEW - DOORS REMOVED  1:4", title_dy=-14)
    # balloons
    ZA_ = km.P['ZA']
    TOP1, TOP2 = P['H'] + 50, P['H'] + 90
    B = [
        ((306, 150, ZA_), "Q1"), ((343, 150, ZA_), "F1"), ((319, 110, 330), "U1"),
        ((500, km.YR - km.P['PTS_ADP'] - km.P['PTS_D'], 300), "A1"), ((388, 150, ZA_), "Q2"), ((430, 150, ZA_), "XS1"), ((481, 150, ZA_), "N1"),
        ((527, 200, 312), "EB5"),
        ((300, 190, 140), "X1"), ((350, 190, 140), "X2"), ((420, 190, 140), "X3"), ((505, 170, 140), "F2x"),
        ((500, 216, 36), "PE"), ((350, 226, 52), "EB4"), ((420, 200, 85), "EB2"), ((570, 228, 300), "EB1"),
        ((SXC, P['PR_Y'], 160), "PR1"), ((60, 5, 40), "PB2"), ((30, 30, 50), "PB1"), ((90, 150, 372), "CON1"),
        ((P['DIV_X'], 232, 60), "ENC3"), ((P['DIV_X'], 100, 420), "ENC2"),
    ]
    bpos = {
        "Q1": (290, TOP2), "F1": (335, TOP2), "U1": (320, TOP1), "A1": (520, TOP1), "Q2": (385, TOP2),
        "XS1": (430, TOP2), "N1": (480, TOP2), "EB5": (630, 380), "X1": (300, -40), "X2": (360, -40), "X3": (440, -40),
        "F2x": (520, -40), "PE": (560, -40), "EB4": (240, -40), "EB2": (630, 85), "EB1": (630, 300),
        "PR1": (-60, 200), "PB2": (-60, 40), "PB1": (-60, 100), "CON1": (-60, 372), "ENC3": (200, -40),
        "ENC2": (200, TOP2),
    }
    for p, t in B:
        bx, bz = bpos[t]
        balloon(vf, G(*p), t, vf.P(EX0 + bx, zb + bz))
    zd = P['H'] + 15
    mdim_h(vf, G(P['T'], 0, zd), G(P['DIV_X'], 0, zd), 0, "%g" % (P['DIV_X'] - P['T']))
    mdim_h(vf, G(P['DIV_X'], 0, zd), G(P['W'] - P['T'], 0, zd), 0, "%g" % (P['W'] - P['T'] - P['DIV_X']))
    mdim_v(vf, G(0, 0, 0), G(0, 0, P['PR_Z']), -16, "%g" % P['PR_Z'])
    mdim_v(vf, G(0, 0, P['PR_Z']), G(0, 0, P['PR_Z'] + P['PR_H']), -16, "195 TM-T88VI")
    mdim_v(vf, G(P['W'], 0, 140), G(P['W'], 0, 300), 10, "160", left=False)
    mdim_v(vf, G(P['W'], 0, 300), G(P['W'], 0, ZA_), 10, "%d" % (ZA_ - 300), left=False)
    ax.text(vf.P(EX0 + 620, zb + 140)[0] + 13, vf.P(0, zb + 140)[1], "RAIL T", fontsize=4.6, va='center')
    ax.text(vf.P(EX0 + 620, zb + 300)[0] + 13, vf.P(0, zb + 300)[1], "RAIL P", fontsize=4.6, va='center')
    ax.text(vf.P(EX0 + 620, zb + ZA_)[0] + 13, vf.P(0, zb + ZA_)[1], "RAIL A", fontsize=4.6, va='center')
    # section line A-A
    xa = EX0 + SXC
    for zz, lab in ((zb + P['H'] + 40, "A"), (zb - 35, "A")):
        a = vf.P(xa, zz)
        ax.plot([a[0], a[0]], [a[1] - 4, a[1] + 4], lw=1.0, color='k')
        ax.annotate('', xy=(a[0] + 5, a[1]), xytext=(a[0], a[1]), arrowprops=dict(arrowstyle='-|>', lw=0.8,
                                                                                   mutation_scale=6))
        ax.text(a[0] + 6.5, a[1], lab, fontsize=8, weight='bold', va='center')
    ax.plot([vf.P(xa, 0)[0]] * 2, [vf.P(0, zb - 35)[1], vf.P(0, zb + P['H'] + 40)[1]], lw=0.3, color='k',
            ls=(0, (8, 2, 1, 2)))

    # SECTION A-A  (cut at slot centre, look from +X, keep x < cut)
    sec_objs = M.sel(lambda o, g: g in ("C_Enclosure_Body", "D_Doors", "E_Printer_Bay") and "paving" not in o.Label
                     and not o.Label.startswith("Text") and "cables" not in o.Label)
    psec = section_proj(sec_objs, 'x', xa, True, (0, 1, 0), (0, 0, 1))
    vs = View(sh, psec, k, (218, 78), ref=(EY0 - 90, zb - 10), title="SECTION A-A  (PRINTER BAY)  1:4", title_dy=-16)
    mdim_v(vs, G(SXC, -64, 0), G(SXC, -64, SZC), -16, "235")
    mdim_h(vs, G(SXC, -22, SZC - 30), G(SXC, P['PR_Y'], SZC - 30), -10, "34")
    mdim_h(vs, G(SXC, P['PR_Y'], P['PR_Z'] + 10), G(SXC, P['PR_Y'] + P['PR_D'], P['PR_Z'] + 10), 0, "148")
    mdim_h(vs, G(SXC, 5, 25), G(SXC, 205, 25), -9, "SLIDES 200 / TRAVEL 200")
    mdim_v(vs, G(SXC, P['D'], P['PR_Z']), G(SXC, P['D'], P['PR_Z'] + P['PR_H']), 12, "195", left=False)
    mdim_v(vs, G(SXC, P['D'], P['PR_Z'] + P['PR_H'] - 45), G(SXC, P['D'], P['PR_Z'] + P['PR_H']), 22, "45",
           left=False)
    balloon(vs, G(SXC, -10, SZC + 6), "DR6", vs.P(EY0 - 60, zb + 330))
    balloon(vs, G(SXC, -50, SZC + 18), "DR4", vs.P(EY0 - 80, zb + 280))
    balloon(vs, G(SXC, 160, 160), "PB3", vs.P(EY0 + 300, zb + 230))
    balloon(vs, G(SXC, 80, 160), "PR1", vs.P(EY0 + 300, zb + 160))
    balloon(vs, G(SXC, 100, 31), "PB2", vs.P(EY0 + 300, zb + 60))
    balloon(vs, G(SXC, 150, 372), "CON1", vs.P(EY0 + 300, zb + 400))
    ax.text(vs.P(EY0 - 85, zb + SZC)[0], vs.P(0, zb + SZC)[1] - 7, "RECEIPT\n+1435 FGL", fontsize=4.8, ha='left')

    note(ax, 322, 282, [
        "PR1  Epson TM-T88VI, vertical (front-exit) orientation on",
        "     Epson WH-10 bracket; paper exit 45 below printer top.",
        "DR6  Printed funnel 110x25 -> 92x8 snapped to DR4 on the",
        "     door aligns printer exit with the slot (34 mm path).",
        "PB1  Full-extension ball-bearing slides 200 mm, lock-in/out.",
        "PB2  Drawer tray with carrier plate + finger pull.",
        "CON1 Spare thermal rolls 80 x Ø80 on shelf.",
        "Paper roll change (attendant, key A):",
        "  1 open LH door  2 press printer cover-open button,",
        "  cover swings forward  3 drop in new roll, leave 5 cm out",
        "  4 close cover (auto-cut)  5 close door.",
        "  Drawer can be pulled out 200 mm for jams / cleaning.",
        "LH bay contains SELV 24 V only - no 230 V exposed to",
        "  the attendant.  Divider grommet ENC3 for printer cables.",
    ], fs=5.2, title="PRINTER BAY", lh=3.3)
    rows = [("Q1", "MCB 2P C10 (incoming)"), ("F1", "SPD Type 2 1P+N"), ("U1", "PSU 24 VDC 5 A ABL8RPS24050"),
            ("A1", "PTS-2 IP box on DIN adaptors"), ("Q2", "RCBO 1P+N C10 30 mA"), ("XS1", "Service socket 2P+E"),
            ("N1", "Ethernet switch 5-port"), ("X1", "Mains terminals L/N/PE"), ("X2", "24 V distribution (fused)"),
            ("X3", "Data terminals RS-485"), ("F2x", "RS-485 surge protectors x3"), ("PE", "Earth bar"),
            ("EB1", "Mounting plate 2.5 galv."), ("EB2", "Wiring duct 40x40"), ("EB4", "Cable clamp rail"),
            ("EB5", "Rail end stops (6x)")]
    table(ax, 322, 228, [("TAG", 12), ("ELECTRICAL BAY", 74)], rows, rh=3.9, fs=4.8)

    # DETAIL B - PTS-2 IP box on DIN adaptor clips (section through the box, looking from the right)
    xl = P['PTS_X0'] + 80.0
    det = M.sel(lambda o, g: (g == "F_Electrical_Bay" and any(t in o.Label for t in (
        "PTS-2", "Mounting plate", "DIN rails", "Wiring ducts", "end stops", "X1-X3", "F21-F23"))) or
        "Enclosure body" in o.Label)
    pdb = section_proj(det, 'x', EX0 + xl, True, (0, 1, 0), (0, 0, 1), defl=0.1)
    win = (EY0 + 150, EZ + 160, EY0 + P['D'] + 2, EZ + P['WD3_Z0'] + 45)
    kd = 1.0 / 3.0
    vd = View(sh, pdb, kd, (334, 62), ref=(win[0], win[1]), clip=win, title="DETAIL B - PTS-2 BOX MOUNTING  1:3",
              title_dy=-3)
    yr = km.YR
    yb = yr - P['PTS_ADP']
    yfr = yb - P['PTS_D']
    mdim_h(vd, G(xl, yfr, 372), G(xl, yb, 372), 0, "45", fs=4.2)
    mdim_h(vd, G(xl, yb, 340), G(xl, yr, 340), 0, "10", fs=3.6)
    mdim_v(vd, G(xl, yfr, 245), G(xl, yfr, 355), -5, "110", fs=4.2)
    mdim_v(vd, G(xl, yfr, 355), G(xl, yfr, P['WD3_Z0']), -5, "%d" % (P['WD3_Z0'] - 355), fs=3.8)
    mdim_v(vd, G(xl, yfr, 175), G(xl, yfr, 245), -5, "70", fs=3.8)
    a, bq = vd.M(G(xl, 152, 300)), vd.M(G(xl, P['D'], 300))
    ax.plot([a[0], bq[0]], [a[1], a[1]], lw=0.3, color='k', ls=(0, (8, 2, 1, 2)))
    ax.text(bq[0] + 0.5, a[1], "CL RAIL P", fontsize=3.6, va='center')
    for txt, pt in (("A1a", (yb + 3, 318)), ("GLANDS", (yb - 30, 228)), ("GLANDS", (yb - 30, 372)),
                    ("WD3", (yb - 30, P['WD3_Z0'] + 20)), ("X3", (yb - 30, 165))):
        q = vd.M(G(xl, pt[0], pt[1]))
        ax.text(q[0] + 1.0, q[1], txt, fontsize=3.6, va='center')
    note(ax, 375, 157, [
        "PTS-2 BOX MOUNTING (A1)",
        "- IP box 160x110x45, clear",
        "  lid faces door: LEDs seen",
        "  without opening anything.",
        "- 2 DIN adaptor clips (A1a):",
        "  M4 + sealing washers via",
        "  box base holes; hook on",
        "  rail P, tighten lock screw.",
        "- End stops both sides.",
        "- 4 glands DOWN: duct WD2",
        "  stops at U1, 70 mm free,",
        "  cables drop to X3 / F2x.",
        "- 4 glands UP: 50 mm, cables",
        "  straight into duct WD3",
        "  (24 V, LAN, printer).",
        "- Drip loop below glands;",
        "  screens to earth bar.",
    ], fs=4.3, lh=2.75)
    sh.save(pdf, "KSK-EN-003_internal_arrangement")


def sheet4_cable_entry(pdf, M):
    sh = Sheet(4, "CABLE ENTRY - GLANDS, SHROUD & ROUTING", "1:4 / 1:2", "KSK-CE-004")
    ax = sh.ax
    zb = P['ENC_Z']
    # bottom view (from below), shroud removed
    c = M.comp(lambda o, g: g in ("C_Enclosure_Body",)
               or (g == "G_Cable_Entry" and "shroud" not in o.Label
                                                and not o.Label.startswith("Cable"))
               or "Head plate" in o.Label or "Enclosure fixing" in o.Label)
    pb = Proj(c, (1, 0, 0), (0, -1, 0))
    k = 0.25
    vb = View(sh, pb, k, (35, 165), ref=(EX0 - 30, -(EY0 + 290)), title="VIEW FROM BELOW (SHROUD REMOVED)  1:4",
              title_dy=-13)
    for gd in km.GLANDS:
        p = G(gd['x'], gd['y'], -25)
        balloon(vb, p, gd['id'], vb.P(EX0 + gd['x'] + (0 if gd['y'] < 70 else 0),
                                       -(EY0 + gd['y']) + (-95 if gd['y'] < 70 else 95)) if False else
                (vb.M(p)[0], vb.M(p)[1] + (11 if gd['y'] < 70 else -11)))
    mdim_h(vb, G(0, 0, 0), G(P['W'], 0, 0), 9, "600")
    mdim_v(vb, G(0, FR, 0), G(0, P['D'], 0), -8, "%g" % DEPTH)
    mdim_h(vb, G(160, P['D'], 0), G(440, P['D'], 0), -9, "280 HEAD PLATE")

    # gland plate detail 1:2
    gp = M.comp(lambda o, g: "Removable gland plate" in o.Label)
    pg = Proj(gp, (1, 0, 0), (0, -1, 0), defl=0.05)
    k2 = 0.5
    vg = View(sh, pg, k2, (35, 56), ref=(EX0 + 255, -(EY0 + 128)), title="GLAND PLATE DETAIL  1:2  (2 mm AISI 304)",
              title_dy=-14)
    mdim_h(vg, G(260, 125, 4), G(575, 125, 4), -8, "315")
    mdim_v(vg, G(575, 15, 4), G(575, 125, 4), 7, "110", left=False)
    xs = sorted(set(g['x'] for g in km.GLANDS))
    prev = 260.0
    for x in xs:
        mdim_h(vg, G(prev, 15, 4), G(x, 15, 4), 5, "%g" % round(x - prev, 1), fs=4.6)
        prev = x
    mdim_v(vg, G(260, 15, 4), G(260, 48, 4), -6, "33", fs=4.6)
    mdim_v(vg, G(260, 48, 4), G(260, 95, 4), -6, "47", fs=4.6)
    for gd in km.GLANDS:
        a = vg.M(G(gd['x'], gd['y'], 4))
        ax.text(a[0], a[1] + (gd['thread'] / 2 + 2.5) * k2, "%s Ø%.1f" % (gd['id'], gd['thread'] + 0.6),
                ha='center', fontsize=4.4)

    rows = []
    cab = {"G1": "NYY-J / SWA 3G2.5 (Ø11-17)", "G2": "LiYCY 2x2x0.75 shielded", "G3": "LiYCY 2x2x0.75 shielded",
           "G4": "Cat6 S/FTP outdoor PE", "G5": "2x1.5 shielded (blue sheath if IS)",
           "G6": "1x2x0.75 RS-485 shielded (blue, IS)", "G7": "- blanking plug -", "G8": "- blanking plug -",
           "G9": "PA vent, IP68 membrane"}
    cnd = {0: "C1", 1: "C2", 2: "C3", None: "-"}
    rng = {"M25": "13-18", "M20": "6-12", "M12": "vent"}
    for gd in km.GLANDS:
        rows.append((gd['id'], gd['size'], rng[gd['size']], gd['svc'][:46], cab[gd['id']], cnd[gd['conduit']]))
    y = table(ax, 195, 282, [("ID", 9), ("SIZE", 11), ("Ø mm", 11), ("SERVICE", 70), ("RECOMMENDED CABLE", 52),
                             ("CND", 9)], rows, rh=4.4, fs=4.8)
    note(ax, 195, y - 3, [
        "Glands: polyamide 6 (UL94 V-2) IP68, with locknut + sealing washer, torque per maker.",
        "Spare entries G7/G8 closed with IP68 blanking plugs; G9 pressure-compensation vent.",
        "Conduits: C1 = 230 V supply only;  C2 = pump comms + LAN;  C3 = ATG (intrinsically safe) only.",
        "IS circuits (ATG) kept segregated: own conduit, own glands (G5/G6), light-blue sheath, >=50 mm",
        "  separation from non-IS cables inside the enclosure (EN/IEC 60079-14).",
        "Cable route: conduits -> base plate Ø56 holes -> inside RHS column -> cable window 120x100",
        "  (EPDM edge trim) -> under-enclosure shroud -> glands.  Shroud protects loops & glands from",
        "  UV, impact and tampering; removable for installation (4 x M6 tamper screws).",
        "Bond cable screens 360° at the PTS-2 end only (pump/ATG data) unless the ATG maker specifies.",
    ], fs=5.0, title="CABLE ENTRY NOTES", lh=3.2)
    # cable route elevation (shroud removed)
    cr = M.comp(lambda o, g: (g == "G_Cable_Entry" and "shroud" not in o.Label) or any(
        t in o.Label for t in ("RHS column", "Head plate", "Edge protection", "Enclosure fixing", "Enclosure body",
                               "Removable gland plate", "Gland plate gasket")))
    pc = Proj(cr, (1, 0, 0), (0, 0, 1), defl=0.3)
    clip = (EX0 + 150, EZ - 330, EX0 + 620, EZ + 25)
    vc = View(sh, pc, 0.25, (205, 70), ref=(EX0 + 150, EZ - 330), clip=clip,
              title="CABLE ROUTE - FRONT, SHROUD REMOVED  1:4", title_dy=-5)
    ax.text(vc.P(EX0 + 410, EZ - 320)[0], vc.P(0, EZ - 320)[1], "inside column to\nconduits C1 / C2 / C3", fontsize=4.6,
            va='bottom')
    sh_ = vc.M(G(190, 0, -170))
    sh2 = vc.M(G(580, 0, 0))
    ax.add_patch(Rectangle(sh_, sh2[0] - sh_[0], sh2[1] - sh_[1], fill=False, lw=0.35, ls=(0, (6, 1.5, 1, 1.5))))
    ax.text(sh2[0] - 1, sh_[1] + 1, "CS1 shroud (phantom)", fontsize=4.4, ha='right', va='bottom')
    mdim_v(vc, G(580, 0, -150), G(580, 0, -50), 6, "100 WINDOW", left=False, fs=4.4)
    image(ax, os.path.join(HERE, "renders", "07_cable_entry_glands_from_below.png"), 335, 58, 70, 115)
    sh.save(pdf, "KSK-CE-004_cable_entry")


def sheet5_support(pdf, M):
    sh = Sheet(5, "SUPPORT COLUMN, BASE PLATE & FOUNDATION", "1:10 / 1:5", "KSK-ST-005")
    ax = sh.ax
    col = M.comp(lambda o, g: g in ("B_Support_Column",))
    fnd = M.comp(lambda o, g: g in ("A_Foundation", "B_Support_Column") and "paving" not in o.Label)
    k = 0.1
    pf = Proj(fnd, (1, 0, 0), (0, 0, 1), hidden=True)
    vf = View(sh, pf, k, (55, 40), ref=(-300, -620), title="FRONT ELEVATION  1:10", title_dy=-11)
    ground(vf, -400, 400)
    mdim_v(vf, (-250, 0, -600), (-250, 0, 75), -10, "675")
    mdim_v(vf, (-250, 0, 0), (-250, 0, 75), -4, "75", fs=4.6)
    mdim_v(vf, (150, 0, 100), (150, 0, 1200), 12, "1100 (U/S BASE PL. - T.O. HEAD PL.)", left=False)
    mdim_h(vf, (-250, 0, -600), (250, 0, -600), -5, "500")
    mdim_h(vf, (-100, 0, 1210), (100, 0, 1210), 4, "200")
    mdim_h(vf, (-60, 0, 1150), (60, 0, 1150), -16, "120 CABLE WINDOW", fs=4.6)
    level(vf, (-100, 0, 1200), vf.P(-280, 0)[0], "+1200")
    level(vf, (-150, 0, 112), vf.P(-280, 0)[0], "+112 T.O. BASE PL.")
    level(vf, (-250, 0, 75), vf.P(-280, 0)[0] - 8, "+75")
    ps = Proj(fnd, (0, 1, 0), (0, 0, 1), hidden=True)
    vs = View(sh, ps, k, (125, 40), ref=(-470, -620), title="SIDE ELEVATION  1:10", title_dy=-11)
    ground(vs, -500, 400)
    mdim_h(vs, (0, -50, 1210), (0, 50, 1210), 4, "100")
    mdim_v(vs, (0, 50, 350), (0, 50, 550), 10, "200 HAND-HOLE", left=False, fs=4.6)
    mdim_v(vs, (0, -150, -380), (0, -150, 75), -6, "455", fs=4.6)

    # base plate plan 1:5
    bp = M.comp(lambda o, g: "Base plate" in o.Label or "Gussets" in o.Label or "RHS column" in o.Label
                or "Anchor nuts" in o.Label)
    pb = Proj(bp, (1, 0, 0), (0, 1, 0))
    k2 = 0.2
    vb = View(sh, pb, k2, (195, 178), ref=(-160, -160), title="BASE PLATE PLAN  1:5", title_dy=-12)
    bpo = M.comp(lambda o, g: "Base plate" in o.Label)
    pbo = Proj(bpo, (1, 0, 0), (0, 1, 0), hidden=False)
    mdim_h(vb, (-150, 150, 0), (150, 150, 0), 6, "300")
    mdim_v(vb, (150, -150, 0), (150, 150, 0), 6, "300", left=False)
    mdim_h(vb, (-125, -150, 0), (125, -150, 0), -6, "250 (4 x Ø18)")
    mdim_v(vb, (-150, -125, 0), (-150, 125, 0), -6, "250")
    mdim_h(vb, (-60, 0, 0), (0, 0, 0), -2, "60", fs=4.4)
    mdim_h(vb, (0, 0, 0), (60, 0, 0), -2, "60", fs=4.4)
    ax.text(vb.P(0, -40)[0], vb.P(0, -40)[1], "3 x Ø56 CABLE HOLES", ha='center', fontsize=4.6)

    # head plate plan 1:5
    hp = M.comp(lambda o, g: "Head plate" in o.Label or "RHS column" in o.Label)
    ph = Proj(hp, (1, 0, 0), (0, 1, 0))
    vh = View(sh, ph, k2, (195, 100), ref=(-160, -70), title="HEAD PLATE PLAN  1:5", title_dy=-12)
    mdim_h(vh, (-140, 60, 0), (140, 60, 0), 6, "280")
    mdim_v(vh, (140, -50, 0), (140, 60, 0), 6, "110", left=False)
    mdim_h(vh, (-122, -50, 0), (122, -50, 0), -6, "244 (4 x Ø11)")
    mdim_v(vh, (-140, -25, 0), (-140, 35, 0), -6, "60")
    # detail cable window / hand hole
    note(ax, 282, 282, [
        "COLUMN:  RHS 200x100x5 S355J2H, L = 1078, hot-dip galvanised",
        "  (ISO 1461) + polyester powder coat RAL 7016.",
        "BASE PLATE: 300x300x12 S275JR, 4 x Ø18 on 250x250,",
        "  3 x Ø56 cable holes; 4 gussets 10 mm (150 high).",
        "HEAD PLATE: 280x110x10, 4 x Ø11 for M10 A4 bolts into",
        "  enclosure floor doubler (3 mm).",
        "WELDS: fillet 6 mm all round (column-plates), 6 mm gussets.",
        "CABLE WINDOW 120x100 R15 front face, EPDM edge trim.",
        "HAND-HOLE 80x200 R15 rear face, bolted cover, M6 tamper.",
        "EARTH: M10 boss on RH face at +300 to earth electrode.",
        "",
        "FOUNDATION: plinth 500x500, 600 below FGL, 75 above FGL,",
        "  C25/30, T10 cage, 50 cover, 15 chamfer.",
        "ANCHORS: 4 x M16 J-bolts HDG, embedment 520, projection",
        "  ~70; levelling nuts + 25 non-shrink grout; nut + locknut.",
        "CONDUITS: 3 x PVC Ø50 HD, long-radius 90° bends",
        "  (R150), extend 200 beyond plinth to draw pits.",
        "",
        "DESIGN CHECK (indicative): wind 0.31 kN on enclosure +",
        "  0.26 kN on column -> M_base ~0.6 kNm; RHS W_el ~120 cm³",
        "  -> σ < 10 MPa. Vehicle impact governs: install bollards.",
    ], fs=5.0, title="STRUCTURAL NOTES", lh=3.2)
    image(ax, os.path.join(HERE, "renders", "08_foundation_column.png"), 300, 58, 105, 120)
    sh.save(pdf, "KSK-ST-005_support_foundation")


def box_(ax, x, y, w, h, txt, fs=5.0, fc='white', lw=0.5, bold=False):
    ax.add_patch(Rectangle((x, y), w, h, fc=fc, ec='k', lw=lw))
    ax.text(x + w / 2, y + h / 2, txt, ha='center', va='center', fontsize=fs, weight='bold' if bold else 'normal')


def wire(ax, pts, color='k', lw=0.6, ls='-'):
    xs, ys = zip(*pts)
    ax.plot(xs, ys, color=color, lw=lw, ls=ls, solid_capstyle='butt')


def sheet6_electrical(pdf, M):
    sh = Sheet(6, "POWER DISTRIBUTION & COMMUNICATION SCHEMATIC", "NTS", "KSK-EL-006")
    ax = sh.ax
    ax.text(25, 281, "POWER DISTRIBUTION  (230 V AC / 24 V DC)", fontsize=8, weight='bold')
    # mains
    box_(ax, 25, 240, 22, 26, "MAINS\n230 VAC\n50 Hz\n(G1/C1)", fs=4.8, fc='0.93')
    box_(ax, 55, 240, 16, 26, "X1\n1 L\n2 N\n3 PE", fs=4.6)
    box_(ax, 80, 244, 20, 18, "Q1\nMCB 2P\nC10A", fs=4.8)
    box_(ax, 80, 216, 20, 18, "F1\nSPD T2\n1P+N", fs=4.8)
    box_(ax, 110, 244, 26, 18, "U1 PSU\nABL8RPS24050\n24V 5A", fs=4.4)
    box_(ax, 110, 266, 26, 12, "Q2 RCBO\nC10 30mA", fs=4.4)
    box_(ax, 145, 266, 22, 12, "XS1\nsocket 2P+E", fs=4.4)
    wire(ax, [(47, 253), (55, 253)])
    wire(ax, [(71, 253), (80, 253)])
    wire(ax, [(100, 253), (110, 253)])
    wire(ax, [(104, 253), (104, 272), (110, 272)])
    wire(ax, [(136, 272), (145, 272)])
    wire(ax, [(90, 244), (90, 234)])
    wire(ax, [(90, 216), (90, 210), (63, 210), (63, 240)], color='g', lw=0.5)
    ax.text(64, 211, "PE", fontsize=4.2, color='g')
    # 24 V distribution
    ax.text(140, 256.5, "+24V", fontsize=4.4)
    ax.text(140, 247.5, "0V", fontsize=4.4)
    wire(ax, [(136, 255), (150, 255)], color='r')
    wire(ax, [(136, 249), (150, 249)], color='b')
    box_(ax, 150, 238, 16, 22, "X2\n+24 V\nbus", fs=4.4)
    outs = [("F11 2AT", "A1 PTS-2 BOX\n24 VDC (~0.2 A)"), ("F12 2AT", "ATG probes / console\n24 VDC (G5 / C3)"),
            ("F13 4AT", "PR1 Epson TM-T88VI\n24 VDC (Epson plug)"), ("F14 1AT", "N1 Ethernet switch\n24 VDC")]
    for i, (f, dst) in enumerate(outs):
        y = 262 - i * 11
        wire(ax, [(166, 249), (172, 249), (172, y), (178, y)], color='r')
        box_(ax, 178, y - 3.5, 15, 7, f, fs=4.2)
        wire(ax, [(193, y), (203, y)], color='r')
        box_(ax, 203, y - 4.5, 40, 9, dst, fs=4.2)
    ax.text(178, 216, "0 V returns via X2 0V terminals (blue); PE via X1:3/X2:PE to earth bar", fontsize=4.4)

    # power budget
    rows = [("A1", "PTS-2 controller", "0.20", "4.8"), ("ATG", "ATG probes / interface (allowance)", "1.00", "24.0"),
            ("PR1", "Epson TM-T88VI (avg printing)", "1.80", "43.2"), ("N1", "Ethernet switch", "0.15", "3.6"),
            ("", "TOTAL (U1 rating 5.0 A / 120 W)", "3.15", "75.6  (63 %)")]
    table(ax, 252, 282, [("TAG", 12), ("LOAD @ 24 VDC", 64), ("A", 14), ("W", 22)], rows, rh=4.2, fs=4.8)
    ax.text(252, 255, "Verify ATG & PTS-2 consumption with manufacturer data. ABL8RPS24050\n"
            "derates above 50 °C ambient - keep louvres/filters clean.", fontsize=4.6, va='top')

    # communications
    ax.text(25, 198, "COMMUNICATION  (field -> SPD -> PTS-2 / LAN)", fontsize=8, weight='bold')
    fields = [("PUMP LINE 1\n(dispensers)\nG2 / C2", "X3:1-3", "F21", "PTS-2\nPUMP PORT 1"),
              ("PUMP LINE 2\n(dispensers)\nG3 / C2", "X3:4-6", "F22", "PTS-2\nPUMP PORT 2"),
              ("ATG PROBES /\nCONSOLE (IS)\nG6 / C3", "X3:7-10", "F23", "PTS-2\nPROBE/ATG PORT")]
    for i, (f, x3, spd, dst) in enumerate(fields):
        y = 176 - i * 20
        box_(ax, 25, y, 26, 15, f, fs=4.3, fc='0.93' if i < 2 else '#d6e9fb')
        wire(ax, [(51, y + 7.5), (62, y + 7.5)], color='0.3')
        box_(ax, 62, y + 2, 18, 11, x3, fs=4.4)
        wire(ax, [(80, y + 7.5), (90, y + 7.5)], color='0.3')
        box_(ax, 90, y + 2, 16, 11, spd + "\nRS-485 SPD", fs=4.0)
        wire(ax, [(106, y + 7.5), (122, y + 7.5)], color='0.3')
        box_(ax, 122, y + 1, 26, 13, dst, fs=4.3)
    box_(ax, 160, 116, 34, 74, "A1\nTechnotrade\nPTS-2 BOX\nforecourt\ncontroller\n\n(pump + probe\nports, LAN)",
         fs=4.8, fc='#dfe6f2', bold=False)
    for i in range(3):
        y = 176 - i * 20 + 7.5
        wire(ax, [(148, y), (160, y)], color='0.3')
    box_(ax, 210, 150, 30, 20, "N1 ETHERNET\nSWITCH 5-port", fs=4.6)
    wire(ax, [(194, 160), (210, 160)], color=(0.2, 0.55, 0.3))
    ax.text(196, 161, "LAN", fontsize=4.2)
    box_(ax, 210, 120, 30, 20, "PR1 EPSON\nTM-T88VI\n(receipt printer)", fs=4.6)
    wire(ax, [(225, 150), (225, 140)], color=(0.2, 0.55, 0.3))
    box_(ax, 255, 150, 40, 20, "SITE LAN / FMS SERVER\n/ 4G ROUTER\n(G4 / C2, Cat6)", fs=4.4, fc='0.93')
    wire(ax, [(240, 160), (255, 160)], color=(0.2, 0.55, 0.3))
    note(ax, 255, 142, [
        "Receipt flow: dispenser end-of-transaction is reported to the",
        "PTS-2 (pump port); the PTS-2 / FMS server formats the fiscal",
        "receipt and sends it to the TM-T88VI over LAN (ESC/POS or ePOS).",
        "Alternative: TM-T88VI USB/RS-232 direct to PTS-2 if supported",
        "by the PTS-2 firmware - route cable via divider grommet ENC3.",
    ], fs=4.8, lh=3.0)

    # terminal schedule
    ax.text(25, 104, "TERMINAL SCHEDULE", fontsize=8, weight='bold')
    rows1 = [("X1", "1", "L", "Mains L in (G1)", "Q1-1", "2.5"), ("X1", "2", "N", "Mains N in", "Q1-3", "2.5"),
             ("X1", "3", "PE", "Mains PE", "Earth bar", "2.5"), ("X1", "4", "PE", "Column / body bond", "Earth bar", "6"),
             ("X2", "F11", "+24", "PTS-2 supply (2 AT)", "A1 +V", "1.0"),
             ("X2", "F12", "+24", "ATG supply (2 AT)", "G5 field", "1.5"),
             ("X2", "F13", "+24", "Printer supply (4 AT)", "PR1 DC plug", "1.5"),
             ("X2", "F14", "+24", "Switch supply (1 AT)", "N1 +V", "0.75")]
    rows2 = [("X2", "5-8", "0V", "0 V returns", "A1/ATG/PR1/N1", "1.0-1.5"), ("X2", "9", "PE", "Screen / PE", "Earth bar", "2.5"),
             ("X3", "1-3", "A/B/SH", "Pump line 1", "F21 -> A1", "0.75"), ("X3", "4-6", "A/B/SH", "Pump line 2", "F22 -> A1", "0.75"),
             ("X3", "7-10", "A/B/G/SH", "ATG RS-485 (IS side)", "F23 -> A1", "0.75"),
             ("X3", "11-12", "-", "Spare", "-", "-"), ("F2x", "-", "PE", "SPD earth", "Earth bar", "2.5"),
             ("U1", "+/-", "24V", "PSU output", "X2 bus", "2.5")]
    cols = [("STRIP", 11), ("TERM", 11), ("SIG", 13), ("FUNCTION", 36), ("TO", 25), ("mm²", 12)]
    table(ax, 25, 98, cols, rows1, rh=4.2, fs=4.7)
    table(ax, 140, 98, cols, rows2, rh=4.2, fs=4.7)
    note(ax, 258, 104, [
        "Wire colours: L brown, N blue, PE green/yellow, +24 V red,",
        "0 V dark blue, data per cable cores; IS circuits light blue.",
        "Ferrules on all stranded conductors; label both ends.",
        "Q1 is the local isolator (lockable); upstream feeder breaker",
        "and RCD per site distribution board.",
        "SPD earth conductor <= 0.5 m, straight to earth bar.",
        "Max. 1 conductor per terminal side (use bridges for buses).",
    ], fs=4.8, title="WIRING NOTES", lh=3.1)
    sh.save(pdf, "KSK-EL-006_electrical_schematic")


BOM = [
    ("1", "ENC1", "Enclosure body 600x600x272, flush-door front frame, IP55", "AISI 304 1.5 mm", "1"),
    ("2", "ENC2/3", "Compartment divider + rubber grommet Ø32", "AISI 304 1.5 / EPDM", "1"),
    ("3", "ENC4", "Floor doubler plate 280x108 (column fixing)", "AISI 304 3 mm", "1"),
    ("4", "ENC5/6", "Removable gland plate 315x110 + EPDM gasket", "AISI 304 2 mm", "1"),
    ("5", "ENC7/8", "IP54 louvre with insect mesh + G3 filter mat", "AISI 304", "3"),
    ("6", "ENC12/13", "Slide brackets (2) + spare-roll shelf", "AISI 304 2 mm", "1 set"),
    ("7", "DR1", "LH printer door 229.5x593 flush, cutout 100x16 R2", "AISI 304 2 mm", "1"),
    ("8", "DR8", "RH electrical door 359.5x593 flush", "AISI 304 2 mm", "1"),
    ("9", "DR2/3", "EPDM gasket 12x4 (3.6 m) + flush lift-off hinges", "EPDM / SS", "4 hinges"),
    ("10", "DR4", "Receipt bezel + hood + catch lip, 3D printed, snap-in", "ASA black", "1"),
    ("10a", "DR6", "Receipt funnel with 4 snap tongues, 3D printed", "PETG / ASA", "1"),
    ("10b", "DR4g", "Foam gasket 116x80x1.5 under DR4 bezel", "EPDM, self-adh.", "1"),
    ("11", "DR7", "Printer door key lock: cam lock 19 mm, key A (key only)", "e.g. EMKA 1000 series", "1"),
    ("12", "DR9", "Swing handle key B + padlock/seal hasp (holes 8.5 / 5)", "e.g. EMKA 1150 + hasp", "1"),
    ("12a", "DR9a", "Padlock 40 mm, 6 mm hardened shackle (by site owner)", "Brass / steel", "1"),
    ("12b", "DR9b", "Tamper-evident numbered seal, wire or plastic (by owner)", "-", "1 + spares"),
    ("13", "DR10-13", "Document pocket, name plate, brand plate OXO AFRICA ZAMBIA, ISO 7010 labels", "-", "1 set"),
    ("14", "PB1", "Full-extension ball-bearing slides 200 mm, lock-in/out", "e.g. Accuride 3832", "1 pair"),
    ("15", "PB2", "Drawer tray 165x220 + carrier plate (clears stepped printer back)", "AISI 304 1.5 mm", "1"),
    ("16", "PB3/4", "Epson WH-10 wall-hanging bracket + 4 x M4 x 17 standoffs", "Epson / A2", "1 set"),
    ("17", "PR1", "Epson TM-T88VI receipt printer (customer supply)", "Epson", "1"),
    ("18", "CS1", "Cable shroud 385x130x170, fixing flanges, 4 x M6 tamper screws", "AISI 304 1.5 mm", "1"),
    ("19", "G1/G8", "Cable gland M25 IP68 (13-18) / M25 blanking plug", "PA6", "1 / 1"),
    ("20", "G2-G7", "Cable gland M20 IP68 (6-12) / M20 blanking plug", "PA6", "5 / 1"),
    ("21", "G9", "M12 pressure-compensation vent", "PA + ePTFE", "1"),
    ("22", "A1", "Technotrade PTS-2 BOX: IP box 160x110x45, own glands (cust. supply)", "Technotrade", "1"),
    ("22a", "A1a", "DIN-rail adaptor clips with locking screw + M4/sealing washers", "e.g. Fibox/Spelsberg", "2"),
    ("23", "U1", "Phaseo ABL8RPS24050 24 VDC 5 A", "Schneider Electric", "1"),
    ("24", "Q1", "Acti9 iC60N MCB 2P C10A", "Schneider Electric", "1"),
    ("25", "F1", "Acti9 iPRD20r SPD Type 2, 1P+N", "Schneider Electric", "1"),
    ("26", "Q2", "Acti9 iDPN N Vigi RCBO 1P+N C10 30 mA", "Schneider Electric", "1"),
    ("27", "XS1", "Modular socket 2P+E 16 A (local standard)", "Schneider Acti9 iPC", "1"),
    ("28", "N1", "Unmanaged Ethernet switch 5-port, 24 VDC (optional)", "e.g. ConneXium", "1"),
    ("29", "X1-X3", "Linergy TR screw terminals 4 mm² (grey/blue/PE) + end stops", "NSYTRV42.. series", "21 + stops"),
    ("30", "F11-14", "Fuse terminals 5x20 + fuses 2AT/2AT/4AT/1AT", "NSYTRV42SF5", "4"),
    ("31", "F21-23", "RS-485 data-line surge protectors, 17.5 mm DIN", "Uc >= 28 V", "3"),
    ("32", "EB1-4", "Mounting plate 2.5 galv., 3 x TS35 rail 310, duct 40x40, C-rail", "-", "1 set"),
    ("32a", "EB5", "Screw-clamp end stops for TS35 (rail A / rail P)", "NSYTRAABV35 or eq.", "6"),
    ("33", "PE", "Copper earth bar 10-way on insulators", "Cu", "1"),
    ("34", "SUP1-4", "Column RHS 200x100x5 L1078 + base/head plates + gussets", "S355/S275 HDG+PC", "1"),
    ("35", "SUP5-8", "M10 A4 fixings, hand-hole cover, edge trim, earth boss", "-", "1 set"),
    ("36", "FND1-4", "Plinth 500x500x675 C25/30, 4 x M16 J-bolts, grout", "-", "1"),
    ("37", "C1-C3", "PVC Ø50 HD conduit with R150 bends", "PVC", "3"),
    ("38", "CON1", "Thermal paper roll 80 mm x Ø80 (spares)", "-", "2"),
]


def lead(view, p3, text, at, fs=4.8, ha='left'):
    """leader line from a model point to a text label at paper position 'at'"""
    ax = view.s.ax
    a = view.M(p3)
    ax.annotate(text, xy=a, xytext=at, fontsize=fs, ha=ha, va='center',
                arrowprops=dict(arrowstyle='-|>', lw=0.3, color='k', shrinkA=1.0, shrinkB=0, mutation_scale=3.5),
                bbox=dict(fc='white', ec='none', pad=0.3))


def sheet8_printer(pdf, M):
    sh = Sheet(8, "PRINTER MOUNTING & DOOR INTERFACE", "1:2 / 1:1", "KSK-PR-008")
    ax = sh.ax
    zb = P['ENC_Z']
    T = P['T']
    yr0 = P['PR_Y']                                   # printer front face (local y)
    pz0, pz1 = P['PR_Z'], P['PR_Z'] + P['PR_H']
    py1 = yr0 + P['PR_D']

    def in_bay(o, g):
        if g == "E_Printer_Bay":
            return "cables" not in o.Label
        if g == "D_Doors":
            return not (o.Label.startswith("RH ") or o.Label.startswith(("Document pocket", "Name plate", "Warning",
                                                                        "Text name", "Text 230",
                                                                        "Brand plate", "Text brand", "Padlock", "Seal")))
        return o.Label.startswith(("Enclosure body", "Compartment divider", "Drawer slide brackets"))
    objs = M.sel(in_bay)

    # ---- V1: section A-A through slot centre, 1:2 ----
    pa = section_proj(objs, 'x', EX0 + SXC, True, (0, 1, 0), (0, 0, 1), defl=0.15)
    w1 = (EY0 - 75, zb + 15, EY0 + 232, zb + 300)
    k1 = 0.5
    v1 = View(sh, pa, k1, (30, 112), ref=(w1[0], w1[1]), clip=w1, title="SECTION A-A  THROUGH PAPER PATH  1:2",
              title_dy=-6)
    gx = SXC
    mdim_h(v1, G(gx, -22, 292), G(gx, yr0, 292), 0, "34")
    mdim_h(v1, G(gx, yr0, 292), G(gx, py1, 292), 0, "148 PRINTER")
    cyf = py1 + 8 + P['STANDOFF']                    # carrier plate front face
    mdim_h(v1, G(gx, py1, 292), G(gx, cyf, 292), 7, "%g" % (cyf - py1), fs=4.2)
    mdim_h(v1, G(gx, py1, pz0), G(gx, py1 + P['PR_STEP'], pz0), -5, "%g STEP" % P['PR_STEP'], fs=4.2)
    mdim_v(v1, G(gx, py1 + P['PR_STEP'], pz0), G(gx, py1 + P['PR_STEP'], pz0 + P['PR_STEP_H']), 4,
           "%g" % P['PR_STEP_H'], left=False, fs=4.0)
    mdim_h(v1, G(gx, 5, 22), G(gx, 205, 22), 0, "SLIDES 200 / TRAVEL 200")
    mdim_h(v1, G(gx, 5, 8), G(gx, 225, 8), 0, "TRAY 220", fs=4.4)
    mdim_v(v1, G(gx, 214, 0), G(gx, 214, pz0), 9, "%g" % pz0, left=False)
    mdim_v(v1, G(gx, 214, pz0), G(gx, 214, pz1), 9, "195 TM-T88VI", left=False)
    mdim_v(v1, G(gx, -70, 0), G(gx, -70, SZC), -4, "%g  (+%g FGL)" % (SZC, P['ENC_Z'] + SZC))
    mdim_v(v1, G(gx, 196, SZC), G(gx, 196, pz1), 6, "45", left=False, fs=4.2)
    lead(v1, G(gx, yr0 + 2, SZC), "printer exit", v1.P(EY0 + 70, zb + 268))
    lead(v1, G(gx, 2, SZC + 9), "DR6 printed funnel", v1.P(EY0 - 60, zb + 205), fs=4.6)
    lead(v1, G(gx, 80, 150), "paper roll 80 x \u00d883", v1.P(EY0 + 110, zb + 105))
    lead(v1, G(gx, py1 + 4, 200), "Epson WH-10 bracket", v1.P(EY0 + 205, zb + 250), ha='right')
    lead(v1, G(gx, cyf + 1, 120), "carrier plate 2 mm", v1.P(EY0 + 215, zb + 140), ha='right')
    lead(v1, G(PR_X0 + 25, py1 + 15, pz0 + P['PR_STEP_H'] + 20), "M4 x %g standoffs" % P['STANDOFF'],
         v1.P(EY0 + 228, zb + 205), ha='right', fs=4.4)
    lead(v1, G(gx, py1 + 10, pz0 + 40), "stepped lower back", v1.P(EY0 + 150, zb + 128), ha='right', fs=4.4)
    lead(v1, G(gx, 120, P['TRAY_Z'] + 1), "drawer tray", v1.P(EY0 + 150, zb + 55))
    lead(v1, G(gx, 12, 95), "roll cover - opens forward", v1.P(EY0 + 70, zb + 70))

    # ---- V2: section B-B horizontal at exit height, looking down, 1:2 ----
    pb = section_proj([o for o in objs if not o.Label.startswith("Printed receipt")], 'z', zb + SZC, True,
                      (1, 0, 0), (0, 1, 0), defl=0.15)
    w2 = (EX0 - 12, EY0 - 75, EX0 + 246, EY0 + 205)
    v2 = View(sh, pb, k1, (195, 112), ref=(w2[0], w2[1]), clip=w2,
              title="SECTION B-B  AT EXIT HEIGHT (+%g)  1:2" % SZC, title_dy=-6)
    mdim_h(v2, G(SXC - 55, 8, SZC), G(SXC + 55, 8, SZC), 0, "110 MOUTH", fs=4.4)
    mdim_h(v2, G(SXC - 46, -22, SZC), G(SXC + 46, -22, SZC), -9, "92 SLOT")
    mdim_h(v2, G(PR_X0, py1, SZC), G(PR_X0 + P['PR_W'], py1, SZC), 8, "145 TM-T88VI")
    mdim_h(v2, G(PR_X0 + P['PR_W'] / 2, py1 + 22, SZC), G(SXC, py1 + 22, SZC), 0, "5.5 EXIT OFFSET", fs=4.0)
    mdim_h(v2, G(T, 200, SZC), G(P['DIV_X'] - T / 2, 200, SZC), 20, "%g BAY" % (P['DIV_X'] - T / 2 - T))
    lead(v2, G(SXC, -40, SZC), "catch lip", v2.P(EX0 + 200, EY0 - 62))
    lead(v2, G(PR_X0 - 4, 100, SZC), "slides 200", v2.P(EX0 + 2, EY0 + 150))

    # ---- V3: detail C at the outlet, 1:1 ----
    w3 = (EY0 - 70, zb + SZC - 22, EY0 + 16, zb + SZC + 36)
    v3 = View(sh, pa, 1.0, (318, 182), ref=(w3[0], w3[1]), clip=w3, title="DETAIL C  RECEIPT OUTLET  1:1",
              title_dy=-5)
    mdim_v(v3, G(gx, -20, SZC - 4), G(gx, -20, SZC + 4), -1, "8", left=True, fs=4.4)
    mdim_v(v3, G(gx, -64, SZC + 4), G(gx, -64, SZC + 10), -2, "6", fs=4.2)
    mdim_h(v3, G(gx, -64, SZC + 30), G(gx, -22, SZC + 30), 0, "42 HOOD", fs=4.4)
    mdim_h(v3, G(gx, -56, SZC - 19), G(gx, -26.5, SZC - 19), 0, "29.5 LIP", fs=4.4)
    mdim_h(v3, G(gx, -20, SZC + 21), G(gx, 8, SZC + 21), 0, "28", fs=4.4)
    mdim_v(v3, G(gx, 12, SZC - RX['MOUTH_HZ']), G(gx, 12, SZC + RX['MOUTH_HZ']), 3, "%g" % (2 * RX['MOUTH_HZ']),
           left=False, fs=4.4)

    # ---- render inset + notes ----
    image(ax, os.path.join(HERE, "renders", "12_printer_section_paper_path.png"), 318, 58, 90, 110)
    note(ax, 25, 98, [
        "MOUNTING",
        "1. TM-T88VI stands upright (front exit). Its back is stepped: the lower part sticks out 20 mm",
        "   and is 90 mm high (measured). The Epson WH-10 bracket sits on the flat upper back.",
        "2. WH-10 is held on 4 x M4 x 17 standoffs to a 2 mm SS carrier plate 25 mm behind the upper back,",
        "   leaving 5 mm clear of the step. Plate welded to the tray with two gussets.",
        "3. Tray 165 x 220 on full-extension slides (200 mm, lock-in / lock-out) on U-channel brackets; the",
        "   cables leave the printer's underside through a plate cut-out and a notch in the tray's rear lip.",
        "DOOR INTERFACE",
        "4. Closed drawer stops on the slide lock-in: printer face 4 mm behind the funnel mouth and",
        "   34 mm behind the door face. Paper runs straight out; no rollers or moving parts.",
        "5. DR4 (outside) and DR6 (inside) are 3D-printed and snap together through a 100 x 16 door cutout",
        "   (sheet 9). DR6 funnel 110 x 25 tapers to the 92 x 8 slot: paper caught within about \u00b115 / \u00b110 mm.",
        "6. Rain hood projects 42 mm with its drip lip 6 mm above the slot; the catch lip holds the receipt.",
        "   The slot is the only opening in the printer bay; its protection is lower than the IP55 bay.",
        "7. Roll change: open door A, press the cover button (cover swings forward), or pull the drawer.",
    ], fs=4.7, lh=2.9)
    sh.save(pdf, "KSK-PR-008_printer_door_interface")


def sheet9_printed_parts(pdf, M):
    sh = Sheet(9, "3D-PRINTED RECEIPT OUTLET DR4 / DR6", "1:1 / 3:1", "KSK-PR-009")
    ax = sh.ax
    zb = P['ENC_Z']
    ox, oz = EX0 + SXC, zb + SZC                 # slot centre (global x, z)
    objs = M.sel(lambda o, g: o.Label.startswith(("DR4", "DR6")) or o.Label == "LH printer door")
    nhx = RX['NECK_HX']

    # V1 section through slot centre 1:1
    pa = section_proj(objs, 'x', ox, True, (0, 1, 0), (0, 0, 1), defl=0.05)
    w1 = (EY0 - 68, oz - 30, EY0 + 12, oz + 60)
    v1 = View(sh, pa, 1.0, (30, 172), ref=(w1[0], w1[1]), clip=w1, title="SECTION A  THROUGH SLOT  1:1", title_dy=-6)
    gx = SXC
    mdim_v(v1, G(gx, -66, SZC - 4), G(gx, -66, SZC + 4), 2, "8 SLOT", left=False, fs=4.2)
    mdim_h(v1, G(gx, -26.5, SZC + 62), G(gx, -22, SZC + 62), 4, "3+1.5", fs=3.8)
    mdim_h(v1, G(gx, -22, SZC + 62), G(gx, -20, SZC + 62), 4, "2", fs=3.8)
    mdim_h(v1, G(gx, -20, SZC - 26), G(gx, RX['MOUTH_Y'], SZC - 26), -4, "28 DR6", fs=4.2)
    mdim_h(v1, G(gx, -23.5, SZC - 30), G(gx, RX['NECK_END'], SZC - 30), -4, "19.5 NECK", fs=4.2)
    lead(v1, G(gx, -40, SZC + 30), "DR4 (ASA)", v1.P(EY0 - 62, zb + SZC + 52), fs=4.6)
    lead(v1, G(gx, 4, SZC + 9), "DR6 (PETG)", v1.P(EY0 + 2, zb + SZC + 45), fs=4.6)
    lead(v1, G(gx, -21, SZC + 30), "door 2 mm", v1.P(EY0 - 12, zb + SZC + 56), fs=4.6)

    # V2 snap detail 3:1 (section through a tongue)
    xt = SXC + RX['TONGUE_X'][1] + RX['TONGUE_W'] / 2
    pb = section_proj(objs, 'x', EX0 + xt, True, (0, 1, 0), (0, 0, 1), defl=0.02)
    w2 = (EY0 - 22, oz + 3, EY0 - 2, oz + 12)
    v2 = View(sh, pb, 3.0, (122, 222), ref=(w2[0], w2[1]), clip=w2, title="DETAIL B  SNAP TONGUE  3:1", title_dy=-5)
    mdim_h(v2, G(xt, -16, SZC + 9.0), G(xt, -6, SZC + 9.0), 4, "10 TONGUE", fs=4.2)
    mdim_v(v2, G(xt, -13.5, SZC + 6.4), G(xt, -13.5, SZC + 7.4), 3, "1.0", left=False, fs=3.8)
    mdim_v(v2, G(xt, -6, SZC + 7.4), G(xt, -6, SZC + 9.0), 5, "1.6", left=False, fs=3.8)

    # V3 plan section through the tongues
    pc = section_proj(objs, 'z', oz + 8.2, True, (1, 0, 0), (0, 1, 0), defl=0.05)
    w3 = (ox - 64, EY0 - 30, ox + 64, EY0 + 12)
    v3 = View(sh, pc, 1.0, (30, 100), ref=(w3[0], w3[1]), clip=w3, title="SECTION C  THROUGH TONGUES (+8.2)  1:1",
              title_dy=-5)
    for x0 in RX['TONGUE_X']:
        mdim_h(v3, G(SXC + x0, -6, SZC), G(SXC + x0 + RX['TONGUE_W'], -6, SZC), 9, "16", fs=3.8)
    mdim_h(v3, G(SXC - RX['SOCK_HX'], -17, SZC), G(SXC + RX['SOCK_HX'], -17, SZC), -16, "%g" % (2 * RX['SOCK_HX']), fs=4.2)

    # V4 DR4 front elevation with door cutout (phantom)
    d4 = M.comp(lambda o, g: o.Label.startswith("DR4"))
    pd = Proj(d4, (1, 0, 0), (0, 0, 1), defl=0.05)
    v4 = View(sh, pd, 1.0, (172, 172), ref=(ox - 64, oz - 30), title="DR4 FRONT  1:1  (door cutout phantom)",
              title_dy=-6)
    c0, c1 = v4.P(ox - RX['CUT_HX'], oz - RX['CUT_HZ']), v4.P(ox + RX['CUT_HX'], oz + RX['CUT_HZ'])
    ax.add_patch(Rectangle(c0, c1[0] - c0[0], c1[1] - c0[1], fill=False, lw=0.4, ls=(0, (6, 1.5, 1, 1.5))))
    mdim_h(v4, G(SXC - RX['BEZ_W'] / 2, -26, SZC + RX['BEZ_Z1']), G(SXC + RX['BEZ_W'] / 2, -26, SZC + RX['BEZ_Z1']),
           5, "%g" % RX['BEZ_W'])
    mdim_v(v4, G(SXC + RX['BEZ_W'] / 2, -26, SZC + RX['BEZ_Z0']), G(SXC + RX['BEZ_W'] / 2, -26, SZC + RX['BEZ_Z1']),
           6, "%g" % (RX['BEZ_Z1'] - RX['BEZ_Z0']), left=False)
    mdim_h(v4, G(SXC - RX['CUT_HX'], -26, SZC - RX['CUT_HZ']), G(SXC + RX['CUT_HX'], -26, SZC - RX['CUT_HZ']),
           -12, "CUTOUT %g x %g R2" % (2 * RX['CUT_HX'], 2 * RX['CUT_HZ']), fs=4.4)
    mdim_h(v4, G(SXC - 46, -26, SZC + 4), G(SXC + 46, -26, SZC + 4), 0, "92", fs=4.0)

    image(ax, os.path.join(HERE, "renders", "17_printed_outlet_exploded.png"), 305, 172, 103, 108)
    image(ax, os.path.join(HERE, "renders", "18_printed_outlet_inside.png"), 305, 58, 103, 105)
    rows = [("Material", "ASA, black (UV-stable)", "PETG (or ASA)"),
            ("Orientation", "on its end, 116 mm tall", "flange down, 29 mm tall"),
            ("Supports", "lower neck end only (9 mm)", "none"),
            ("Layer / walls", "0.2 mm / 4 walls", "0.2 mm / 4 walls"),
            ("Infill", "40 % gyroid", "40 % gyroid"),
            ("Bed adhesion", "5 mm brim", "-"),
            ("Approx. mass", "45 g", "20 g"),
            ("Files", "print_parts/DR4_*.stl/.step", "print_parts/DR6_*.stl/.step")]
    table(ax, 175, 150, [("PRINT", 24), ("DR4 OUTER", 50), ("DR6 INNER", 50)], rows, rh=4.3, fs=4.6)
    note(ax, 25, 62, [
        "ASSEMBLY (no tools, no screws)",
        "1. Laser-cut the door: 100 x 16 mm, R2 corners, centred %.2f mm from the hinge edge" % (SXC - P['T'] - P['GAP']),
        "   and %.1f mm above the bottom edge of the LH door; deburr." % (SZC - P['T'] - P['GAP']),
        "2. Stick the 1.5 mm EPDM foam gasket to the back of the DR4 bezel.",
        "3. From outside, pass the DR4 neck through the cutout (it only fits one way up).",
        "4. From inside, push DR6 over the neck until all four tongues click (about 30 N).",
        "   The door skin is now clamped between the DR4 bezel and the DR6 flange.",
        "Removal: door open, lift the four tongue tips with a small screwdriver, pull DR6 back.",
        "SNAP DATA: tongue 16 x 1.6 x 10 mm, barb 1.0 mm into a 1.2 mm groove; bending strain about",
        "2.4 % (PETG / ASA allow about 4 %). Clearance neck-socket 0.4 mm. The outlet cannot be removed",
        "from outside.",
    ], fs=4.6, lh=2.85)
    sh.save(pdf, "KSK-PR-009_printed_outlet_parts")


def sheet10_locks(pdf, M):
    sh = Sheet(10, "DOOR LOCKING & SEALING", "1:2 / 2:1", "KSK-LK-010")
    ax = sh.ax
    hx = P['DIV_X'] + P['GAP'] + 30                 # RH swing handle centre (local x)
    lkx, lkz = P['DIV_X'] - P['GAP'] - 23, 330.0    # LH cam lock centre (local x, z)
    hd = lambda o, g: o.Label.startswith(("RH swing", "Padlock", "Seal", "RH electrical door"))
    hd_bare = lambda o, g: o.Label.startswith(("RH swing", "RH electrical door"))

    ax.text(25, 281, "ELECTRICAL DOOR (230 V BAY) - SWING HANDLE KEY B WITH PADLOCK + SEAL HASP", fontsize=8,
            weight='bold')
    # V1 front 1:2 (padlock + seal fitted)
    p1 = Proj(M.comp(hd), (1, 0, 0), (0, 0, 1), defl=0.1)
    w1 = (EX0 + hx - 31, EZ + 115, EX0 + hx + 33, EZ + 342)
    v1 = View(sh, p1, 0.5, (30, 158), ref=(w1[0], w1[1]), clip=w1, title="FRONT  1:2", title_dy=-4)
    mdim_h(v1, G(hx - 15, -26, 335), G(hx + 15, -26, 335), 4, "30", fs=4.2)
    mdim_v(v1, G(hx - 15, -26, 172), G(hx - 15, -26, 335), -4, "163", fs=4.2)
    lead(v1, G(hx, -30, 318), "key B cylinder (technician)", v1.P(EX0 + hx + 44, EZ + 330), fs=4.4)
    lead(v1, G(hx + 6, -42, 260), "lever: pull out, turn 90° to open", v1.P(EX0 + hx + 44, EZ + 280), fs=4.4)
    lead(v1, G(hx + 4, -40, 195), "hasp tabs (detail E)", v1.P(EX0 + hx + 44, EZ + 215), fs=4.4)
    lead(v1, G(hx + 5, -45, 158), "numbered seal DR9b", v1.P(EX0 + hx + 44, EZ + 178), fs=4.4)
    lead(v1, G(hx + 18, -40, 130), "padlock 40 mm DR9a", v1.P(EX0 + hx + 44, EZ + 140), fs=4.4)

    # V2 side 1:2 (from the right)
    p2 = Proj(M.comp(hd), (0, 1, 0), (0, 0, 1), defl=0.1)
    w2 = (EY0 - 64, EZ + 115, EY0 + 8, EZ + 342)
    v2 = View(sh, p2, 0.5, (122, 158), ref=(w2[0], w2[1]), clip=w2, title="SIDE  1:2", title_dy=-4)
    mdim_h(v2, G(hx, -50, 342), G(hx, -22, 342), 2, "28", fs=4.2)
    lead(v2, G(hx, -21, 300), "door 2 mm", v2.P(EY0 + 14, EZ + 300), fs=4.2)

    # V3 detail E: hasp tabs 2:1, side view without padlock/seal
    p3 = Proj(M.comp(hd_bare), (0, 1, 0), (0, 0, 1), defl=0.02)
    w3 = (EY0 - 56, EZ + 168, EY0 - 18, EZ + 206)
    v3 = View(sh, p3, 2.0, (172, 196), ref=(w3[0], w3[1]), clip=w3, title="DETAIL E  HASP TABS  2:1",
              title_dy=-4)
    mdim_h(v3, G(hx + 4, -50, 200), G(hx + 4, -26, 200), 6, "24", fs=4.2)
    mdim_v(v3, G(hx + 4, -50, 176), G(hx + 4, -50, 200), -5, "24", fs=4.2)
    mdim_h(v3, G(hx + 4, -33, 196), G(hx + 4, -26, 196), 2, "7", fs=3.8)
    mdim_v(v3, G(hx + 4, -22, 191), G(hx + 4, -22, 200), 3, "9", left=False, fs=3.8)
    mdim_h(v3, G(hx + 4, -50, 172), G(hx + 4, -44, 172), -1, "6", fs=3.8)
    mdim_v(v3, G(hx + 4, -54, 176), G(hx + 4, -54, 181), -2, "5", fs=3.8)
    lead(v3, G(hx + 4, -33 + 3.0, 191 + 3.0), "Ø8.5 PADLOCK", v3.P(EY0 - 20, EZ + 209), fs=4.4)
    lead(v3, G(hx + 4, -44 - 1.8, 181 - 1.8), "Ø5 SEAL", v3.P(EY0 - 62, EZ + 172), fs=4.4, ha='right')

    # V4 section F-F through the padlock hole (z = +191), from above, padlock fitted
    objs4 = M.sel(lambda o, g: o.Label.startswith(("RH swing", "Padlock", "RH electrical door")))
    p4 = section_proj(objs4, 'z', EZ + 191.0, True, (1, 0, 0), (0, 1, 0), defl=0.05)
    w4 = (EX0 + hx - 14, EY0 - 56, EX0 + hx + 14, EY0 - 18)
    v4 = View(sh, p4, 2.0, (262, 196), ref=(w4[0], w4[1]), clip=w4, title="SECTION F-F  (+191)  2:1",
              title_dy=-4)
    mdim_h(v4, G(hx - 4, -50, 191), G(hx - 1, -50, 191), -4, "3", fs=3.8)
    mdim_h(v4, G(hx - 1, -50, 191), G(hx + 1, -50, 191), -4, "2", fs=3.8)
    mdim_h(v4, G(hx + 1, -50, 191), G(hx + 4, -50, 191), -4, "3", fs=3.8)
    lead(v4, G(hx - 3, -45, 191), "lever tab", v4.P(EX0 + hx - 13, EY0 - 60), fs=4.2)
    lead(v4, G(hx + 3, -45, 191), "fixed tab", v4.P(EX0 + hx + 4, EY0 - 60), fs=4.2)
    lead(v4, G(hx + 7, -33, 191), "shackle Ø6", v4.P(EX0 + hx + 7, EY0 - 14), fs=4.2)
    image(ax, os.path.join(HERE, "renders", "19_rh_handle_padlock_and_seal.png"), 334, 194, 66, 88)

    # ---- printer door: key lock only
    ax.text(25, 143, "PRINTER DOOR - KEY LOCK ONLY (KEY A, NO HANDLE / PADLOCK / SEAL)", fontsize=8, weight='bold')
    p5 = Proj(M.comp(lambda o, g: o.Label.startswith(("LH cam lock", "LH lock keyway", "LH printer door"))),
              (1, 0, 0), (0, 0, 1), defl=0.02)
    w5 = (EX0 + lkx - 16, EZ + lkz - 16, EX0 + lkx + 16, EZ + lkz + 16)
    v5 = View(sh, p5, 2.0, (30, 66), ref=(w5[0], w5[1]), clip=w5, title="KEY LOCK FRONT  2:1", title_dy=-4)
    mdim_h(v5, G(lkx - 12, -25, lkz - 14), G(lkx + 12, -25, lkz - 14), 0, "Ø24", fs=4.2)
    lead(v5, G(lkx, -26, lkz + 3), "keyway, key A", v5.P(EX0 + lkx + 19, EZ + lkz + 12), fs=4.4)

    objs6 = M.sel(lambda o, g: o.Label.startswith(("LH cam lock", "LH lock keyway", "LH printer door", "LH door gasket",
                                                    "Enclosure body", "Compartment divider")))
    p6 = section_proj(objs6, 'x', EX0 + lkx, False, (0, -1, 0), (0, 0, 1), defl=0.05)
    w6 = (-(EY0 + 10), EZ + lkz - 16, -(EY0 - 28), EZ + lkz + 16)
    v6 = View(sh, p6, 2.0, (118, 66), ref=(w6[0], w6[1]), clip=w6, title="SECTION G-G THROUGH LOCK  2:1",
              title_dy=-4)
    mdim_h(v6, G(lkx, -25, lkz + 15), G(lkx, -22, lkz + 15), 2, "3", fs=3.8)
    mdim_h(v6, G(lkx, -22, lkz + 15), G(lkx, -20, lkz + 15), 2, "2", fs=3.8)
    mdim_v(v6, G(lkx, 7, lkz - 5), G(lkx, 7, lkz + 5), 2, "10", left=False, fs=3.8)
    lead(v6, G(lkx, -18.5, lkz + 10), "nut", v6.P(-(EY0 - 8), EZ + lkz + 19), fs=4.2)
    lead(v6, G(lkx, 3.5, lkz - 5), "cam behind\ndivider flange", v6.P(-(EY0 + 13), EZ + lkz - 10), fs=4.2, ha='right')
    image(ax, os.path.join(HERE, "renders", "22_lh_key_lock_inside_cam.png"), 200, 62, 80, 60)
    ax.text(240, 59, "key lock from inside (cam + nut)", ha='center', fontsize=5)

    note(ax, 288, 180, [
        "ELECTRICAL DOOR (DR9)",
        "1. Swing handle with key B cylinder (technician), IP65,",
        "   e.g. EMKA 1150 with padlock option.",
        "2. Hasp: two 3 mm SS tabs below the lever, one on the lever,",
        "   one fixed to the housing, side by side (2 mm gap) when",
        "   the lever is home. Both are drilled through:",
        "   - Ø8.5 padlock hole: padlock with 6-8 mm shackle",
        "     (40 mm, hardened shackle, keyed alike per site).",
        "   - Ø5 seal hole: numbered tamper-evident wire seal",
        "     (wire 1-1.5 mm) or plastic padlock seal.",
        "3. With the padlock or the seal fitted the lever cannot be",
        "   pulled out: the door cannot open without breaking the seal.",
        "4. Open: record + cut seal, remove padlock, unlock key B,",
        "   pull the lever out, turn 90°.",
        "5. Close: lever home, lock key B, fit padlock, fit a new",
        "   numbered seal, record its number in the site log.",
        "PRINTER DOOR (DR7)",
        "6. Key lock only: quarter-turn cam lock, Ø24 flange,",
        "   Ø19 body, fixing nut, key A (attendant). No handle,",
        "   padlock or seal, so paper rolls change quickly.",
        "7. Turn key A 90°: the cam clears the divider flange.",
        "8. Key A and key B are different; key A opens only the",
        "   printer door (24 V side), never the 230 V bay.",
    ], fs=4.7, title="LOCKING & SEALING", lh=3.0)
    sh.save(pdf, "KSK-LK-010_door_locking_sealing")


def sheet7_bom(pdf, M):
    sh = Sheet(7, "BILL OF MATERIALS & PAPER-ROLL CHANGE", "NTS", "KSK-BM-007")
    ax = sh.ax
    ax.text(25, 282, "BILL OF MATERIALS", fontsize=8, weight='bold')
    cols = [("ITEM", 9), ("TAG", 17), ("DESCRIPTION", 92), ("MATERIAL / MAKE", 40), ("QTY", 14)]
    table(ax, 25, 278, cols, BOM, rh=min(6.4, 264.0 / (len(BOM) + 1)), fs=4.9)   # stay inside the frame
    ax.text(205, 282, "PAPER-ROLL CHANGE (FRONT ACCESS)", fontsize=8, weight='bold')
    image(ax, os.path.join(HERE, "renders", "09_service_doors_open_drawer_out.png"), 200, 168, 105, 110)
    image(ax, os.path.join(HERE, "renders", "11_roll_change_drawer_cover_open.png"), 305, 168, 100, 110)
    ax.text(252, 166, "Doors open, drawer extended 170 mm", fontsize=5, ha='center')
    ax.text(355, 166, "TM-T88VI roll cover open (front)", fontsize=5, ha='center')
    note(ax, 205, 160, [
        "1. Unlock LH door with key A, open (120° hinges).",
        "2. Press the printer cover-open button - the roll cover swings forward.",
        "   (Optional) pull the drawer out on its slides for more room / jam clearing.",
        "3. Remove the empty core, drop in a new 80 mm roll (max Ø83), paper",
        "   leading edge from the bottom of the roll towards the user, 5 cm out.",
        "4. Close the cover until it clicks - the printer feeds & cuts automatically.",
        "5. Push the drawer home until the slide lock engages, close & lock the door.",
        "   The funnel on the door re-aligns the paper with the receipt slot.",
        "Spare rolls are stored on the shelf above the printer.",
    ], fs=5.2, title="PROCEDURE", lh=3.3)
    note(ax, 205, 118, [
        "• PTS-2 BOX = IP box 160x110x45 (photo) on 2 DIN adaptor clips, rail P;",
        "   own glands 4 per long side: 4 up into duct WD3, 4 down to X3 (det. B).",
        "• TM-T88VI 145 W x 195 H x 148 D (vertical), back step 20 x 90 (measured),",
        "   paper exit 45 mm below top (to verify on the unit).",
        "• All Schneider part numbers to be confirmed against current catalogue.",
        "• Hazardous-area classification of the site must be confirmed by the client;",
        "   the enclosure is not Ex-certified and must stand in a safe area.",
        "• 3D model: Zambia_Fuel_Monitoring_System.FCStd / .step (parametric source",
        "   kiosk_model.py - edit P{} and re-run to regenerate).",
    ], fs=5.0, title="ASSUMPTIONS / OPEN POINTS", lh=3.2)
    sh.save(pdf, "KSK-BM-007_bom_roll_change")


MASS = {}


def _axo(d):
    """right / up vectors for an axonometric view looking along d"""
    dv = V(*d)
    dv.normalize()
    r = dv.cross(V(0, 0, 1))
    r.normalize()
    u = r.cross(dv)
    u.normalize()
    return (r.x, r.y, r.z), (u.x, u.y, u.z)


def _callouts(ax, items, xl, xr, ymin, ymax, xmid, gap=6.6):
    """balloons in two columns (left / right of the view), leaders to the anchor points"""
    for side, xs in (("L", xl), ("R", xr)):
        its = sorted([it for it in items if (it[1][0] < xmid) == (side == "L")], key=lambda it: -it[1][1])
        ys, prev = [], ymax + gap
        for txt, a in its:
            y = min(a[1], prev - gap)
            ys.append(y)
            prev = y
        if ys and ys[-1] < ymin:                          # compress from the bottom if needed
            shift = ymin - ys[-1]
            ys = [min(ymax, y + shift) for y in ys]
            for i in range(1, len(ys)):
                ys[i] = min(ys[i], ys[i - 1] - gap)
        for (txt, a), y in zip(its, ys):
            balloon(ax, a, txt, (xs, y), r=2.9, fs=4.4, model=False)


EXPLODE_HIDE = ("Text ", "DR4 embossed", "Printer logo", "Terminal markers", "U1 label", "PTS-2 label",
                "TM-T88VI status LEDs", "TM-T88VI power", "N1 RJ45", "F1 cartridge", "Q1 toggle", "Q2 toggle",
                "U1 LED", "PTS-2 PCB components", "PTS-2 LEDs", "XS1 socket face")


def sheet11_exploded(pdf, M):
    sh = Sheet(11, "EXPLODED ASSEMBLY", "NTS", "KSK-EX-011")
    ax = sh.ax
    parts = {}
    for o in M.objs:
        off = km.explode_offset(o.Label, M.grp[o.Name], getattr(o, "Tag", ""))
        if off is None or o.Label.startswith(EXPLODE_HIDE):
            continue
        s_ = o.Shape.copy()
        s_.translate(V(*off))
        parts[o.Name] = (o, s_)

    def anchor(view, s_, d):
        bb = s_.BoundBox
        c = bb.Center
        corner = V(bb.XMax if d[0] < 0 else bb.XMin, bb.YMin, bb.ZMax)
        p = c + (corner - c) * 0.35
        return view.M((p.x, p.y, p.z))

    # ---- full stack (small), left
    d1 = (0.72, 0.58, -0.38)
    r1, u1 = _axo(d1)
    p1 = Proj(Part.makeCompound([s_ for _, s_ in parts.values()]), r1, u1, defl=0.6)
    bx = p1.box
    k1 = min(84.0 / (bx[2] - bx[0]), 214.0 / (bx[3] - bx[1]))
    v1 = View(sh, p1, k1, (30, 64), ref=(bx[0], bx[1]), lw=0.4)
    ax.text(30 + (bx[2] - bx[0]) * k1 / 2, 60, "COMPLETE UNIT (EXPLODED)", ha='center', va='top', fontsize=6.8,
            weight='bold')
    items = []
    for tag, lab in (("SUP2", "RHS column"), ("SUP1", "Base plate"), ("SUP7", "Hand-hole cover"),
                     ("FND4", "Anchor nuts+washer 1"), ("FND2", "Non-shrink grout"), ("FND1", "Concrete plinth"),
                     ("FND3", "Anchor bolt M16 J-type 1"), ("C1", "Conduit C1"), ("CS1", "Cable shroud"),
                     ("PR1", "Epson TM-T88VI printer body"), ("PB2", "Printer drawer tray"), ("PB3", "Epson WH-10")):
        hit = [s_ for o, s_ in parts.values() if o.Label.startswith(lab)]
        if hit:
            items.append((tag, anchor(v1, hit[0], d1)))
    xr1 = 30 + (bx[2] - bx[0]) * k1
    _callouts(ax, items, 24.5, xr1 + 6, 66, 276, 30 + (bx[2] - bx[0]) * k1 * 0.5)

    # ---- enclosure exploded (large), front-right
    d2 = (-0.55, 0.78, -0.30)
    r2, u2 = _axo(d2)
    sel = [s_ for o, s_ in parts.values() if M.grp[o.Name] not in ("A_Foundation",) and not (
        M.grp[o.Name] == "B_Support_Column" and not o.Label.startswith(("Head plate", "Enclosure fixing")))]
    p2 = Proj(Part.makeCompound(sel), r2, u2, defl=0.4)
    bx = p2.box
    x0, x1, y0, y1 = 140.0, 292.0, 60.0, 280.0
    k2 = min((x1 - x0) / (bx[2] - bx[0]), (y1 - y0) / (bx[3] - bx[1]))
    w2, h2 = (bx[2] - bx[0]) * k2, (bx[3] - bx[1]) * k2
    ox, oy = x0 + ((x1 - x0) - w2) / 2.0, y0 + ((y1 - y0) - h2) / 2.0
    v2 = View(sh, p2, k2, (ox, oy), ref=(bx[0], bx[1]), lw=0.45)
    ax.text(ox + w2 / 2, oy - 3, "ENCLOSURE (EXPLODED), VIEW FROM FRONT RIGHT", ha='center', va='top', fontsize=6.8,
            weight='bold')
    items = []
    for tag, lab in (("ENC1", "Enclosure body"), ("ENC7", "Louvre IP54 2"), ("ENC6", "Removable gland plate"),
                     ("DR1", "LH printer door"), ("DR8", "RH electrical door"), ("DR4", "DR4 receipt bezel"),
                     ("DR7", "LH cam lock"), ("DR9", "RH swing handle"),
                     ("DR9a", "Padlock body"), ("DR11", "Name plate"), ("DR13", "Brand plate"),
                     ("EB1", "Mounting plate 345"), ("U1", "U1 PSU"), ("A1", "PTS-2 BOX base"), ("Q1", "Q1 MCB"),
                     ("X", "X1-X3 feed-through"), ("G1", "G1 M25 gland"), ("CS1", "Cable shroud"),
                     ("SUP4", "Head plate"), ("SUP5", "Enclosure fixing")):
        hit = [s_ for o, s_ in parts.values() if o.Label.startswith(lab)]
        if hit:
            items.append((tag, anchor(v2, hit[0], d2)))
    _callouts(ax, items, x0 - 4, x1 + 6, 62, 280, ox + w2 / 2)

    rows = [("ENC1", "Enclosure body weldment (P01-P04, P08, P09)"), ("ENC5/6", "Gland plate + EPDM gasket"),
            ("ENC7/8", "IP54 louvre + G3 filter mat (3x)"), ("DR1", "LH printer door (key lock A)"),
            ("DR8", "RH electrical door"), ("DR3", "Flush lift-off hinges (4x)"), ("DR4", "Receipt bezel + hood (ASA)"),
            ("DR6", "Receipt funnel (PETG)"), ("DR7", "Cam lock, key A"), ("DR9", "Swing handle key B + hasp"),
            ("DR9a/b", "Padlock 40 mm + numbered seal"), ("DR11", "Name plate ZAMBIA FUEL MONITORING SYSTEM"),
            ("DR13", "Brand plate OXO AFRICA ZAMBIA"), ("PR1", "Epson TM-T88VI receipt printer"),
            ("PB1/2", "Drawer slides + tray / carrier"), ("PB3", "Epson WH-10 bracket + standoffs"),
            ("EB1", "Mounting plate, rails, ducts"), ("Q1/Q2/F1", "MCB, RCBO, SPD (230 V)"),
            ("U1", "PSU 24 V DC 5 A"), ("A1", "PTS-2 BOX forecourt controller"), ("X", "Terminals X1-X3, F21-F23"),
            ("G1-G9", "Cable glands"), ("CS1", "Cable shroud"), ("SUP4/5", "Head plate + M10 fixing bolts"),
            ("SUP1-3", "Base plate, RHS column, gussets"), ("SUP7", "Hand-hole cover"),
            ("FND1-4", "Plinth, grout, J-anchors, nuts"), ("C1-C3", "PVC conduits Ø50")]
    y = table(ax, 304, 282, [("ITEM", 15), ("DESCRIPTION", 89)], rows, rh=3.35, fs=4.2)
    note(ax, 304, y - 4, [
        "Parts moved along their assembly direction:",
        "doors and internal equipment out of the front,",
        "glands, shroud, column and foundation downwards,",
        "louvres sideways. Welded parts stay with the body;",
        "cables omitted. Item = BOM tag (sheet 7).",
    ], fs=4.3, lh=2.8)
    sh.save(pdf, "KSK-EX-011_exploded_assembly")


def compute_mass(M):
    dens = {"SS": 7.93e-6, "STEEL": 7.85e-6}
    enc, colm = 0.0, 0.0
    for o in M.objs:
        g = M.grp[o.Name]
        v = o.Shape.Volume
        if g in ("C_Enclosure_Body", "D_Doors") or "shroud" in o.Label:
            if "roll" in o.Label.lower() or "Filter" in o.Label or "Text" in o.Label:
                continue
            enc += v * dens["SS"]
        elif g == "B_Support_Column":
            colm += v * dens["STEEL"]
    enc += 1.6 + 0.9 + 1.0 + 2.5 + 3.0        # printer, PSU, PTS-2, DIN devices, plate/rails/ducts
    MASS['enc'] = "%d" % round(enc)
    MASS['col'] = "%d" % round(colm)


def main():
    M = Model()
    compute_mass(M)
    App.Console.PrintMessage("MASS %s\n" % MASS)
    with PdfPages(OUT_PDF) as pdf:
        for f in (sheet1_ga, sheet2_external, sheet3_internal, sheet4_cable_entry, sheet5_support,
                  sheet6_electrical, sheet7_bom, sheet8_printer, sheet9_printed_parts, sheet10_locks,
                  sheet11_exploded):
            try:
                f(pdf, M)
                App.Console.PrintMessage("sheet ok %s\n" % f.__name__)
            except Exception:
                import traceback
                App.Console.PrintError("SHEET FAIL %s\n%s\n" % (f.__name__, traceback.format_exc()))
        d = pdf.infodict()
        d['Title'] = PROJECT
        d['Subject'] = 'Drawing set KSK-001..011'
    print("PDF", OUT_PDF)


if RUN:
    main()
