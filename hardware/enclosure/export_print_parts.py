# -*- coding: utf-8 -*-
"""
Exports the 3D-printed receipt-outlet parts DR4 and DR6 as STL + STEP, already in print orientation,
and reports size, volume, mass and unsupported overhang area.
Run:  freecadcmd export_print_parts.py
"""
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
OUT = os.path.join(HERE, "print_parts")

if not getattr(sys, "_kiosk_print_ran", False):      # FreeCAD may execute a script file twice
    sys._kiosk_print_ran = True
    import FreeCAD as App
    import Part
    import Mesh
    import MeshPart
    import kiosk_model as km
    V = App.Vector
    os.makedirs(OUT, exist_ok=True)

    dr4, txt = km.dr4_shapes()
    if txt is not None:
        dr4 = km.fuse_all([dr4] + list(txt.Solids))
    dr6 = km.dr6_shape()

    # print orientation
    p4 = dr4.copy()
    p4.rotate(V(0, 0, 0), V(0, 1, 0), -90)        # DR4 stands on its end: bezel/hood/lip profiles become vertical walls
    p6 = dr6.copy()
    p6.rotate(V(0, 0, 0), V(1, 0, 0), 90)         # DR6 flange down on the bed, funnel mouth up
    parts = [("DR4_receipt_bezel_hood_ASA", p4, 1.07, "ASA"), ("DR6_receipt_funnel_PETG", p6, 1.27, "PETG")]
    report = []
    for name, sh, rho, mat in parts:
        bb = sh.BoundBox
        sh.translate(V(-bb.XMin - bb.XLength / 2, -bb.YMin - bb.YLength / 2, -bb.ZMin))
        bb = sh.BoundBox
        mesh = MeshPart.meshFromShape(Shape=sh, LinearDeflection=0.02, AngularDeflection=0.12, Relative=False)
        mesh.write(os.path.join(OUT, name + ".stl"))
        sh.exportStep(os.path.join(OUT, name + ".step"))
        # overhang check: downward faces steeper than 45 deg that are not on the bed
        over, zs = 0.0, []
        for f in mesh.Facets:
            n = f.Normal
            zmin = min(p[2] for p in f.Points)
            if n.z < -0.7072 and zmin > 0.3:
                over += f.Area
                zs.append(round(zmin, 1))
        vol = sh.Volume / 1000.0
        line = ("%s: %.1f x %.1f x %.1f mm (print height %.1f), %.1f cm3 solid, ~%.0f g %s at 100%%, "
                "valid=%s, triangles=%d, overhang %.0f mm2 at z=%s"
                % (name, bb.XLength, bb.YLength, bb.ZLength, bb.ZLength, vol, vol * rho, mat, sh.isValid(),
                   mesh.CountFacets, over, sorted(set(zs))[:6]))
        report.append(line)
        print(line)
    open(os.path.join(OUT, "_print_report.txt"), "w").write("\n".join(report) + "\n")
