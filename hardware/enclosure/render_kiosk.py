# -*- coding: utf-8 -*-
"""
GUI runner: builds the closed + service variants with colours, saves FCStd/STEP and renders PNG views.
Launch:  /Applications/FreeCAD.app/Contents/MacOS/FreeCAD render_kiosk.py
"""
import os
import sys
import time
import traceback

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
OUT = os.path.join(HERE, "renders")
LOG = os.path.join(OUT, "render_log.txt")
sys.path.insert(0, HERE)
os.makedirs(OUT, exist_ok=True)


def L(msg):
    with open(LOG, "a") as f:
        f.write("%s [%d] %s\n" % (time.strftime("%H:%M:%S"), os.getpid(), msg))


def main():
    import FreeCAD as App
    import FreeCADGui as Gui
    import kiosk_model as km

    App.ParamGet("User parameter:BaseApp/Preferences/Document").SetBool("CreateBackupFiles", False)
    App.ParamGet("User parameter:BaseApp/Preferences/View").SetBool("UseNavigationAnimations", False)

    def gui_doc(doc):
        Gui.updateGui()
        for o in doc.Objects:
            if hasattr(o, "Colour"):
                km.apply_colour(o)

    def view(doc):
        Gui.setActiveDocument(doc.Name)
        Gui.updateGui()
        return Gui.getDocument(doc.Name).ActiveView

    def shot(v, name, w=2400, h=1800):
        Gui.updateGui()
        p = os.path.join(OUT, name + ".png")
        v.saveImage(p, w, h, "White")
        L("saved " + name)

    def grp(o):
        for g in o.InList:
            if g.TypeId == "App::DocumentObjectGroup":
                return g.Label
        return ""

    def show_only(doc, pred):
        for o in doc.Objects:
            if hasattr(o, "Colour"):
                o.ViewObject.Visibility = bool(pred(o))

    def show_all(doc):
        for o in doc.Objects:
            if hasattr(o, "Colour"):
                o.ViewObject.Visibility = True

    def setdir(v, d, up=(0, 0, 1)):
        """camera looks along d, world 'up' kept vertical"""
        dv = App.Vector(*d)
        dv.normalize()
        z = dv * -1.0
        u = App.Vector(*up)
        y = u - z * u.dot(z)
        y.normalize()
        x = y.cross(z)
        x.normalize()
        v.setCameraOrientation(App.Rotation(x, y, z, "ZYX"))

    encl = ("C_Enclosure_Body", "D_Doors", "E_Printer_Bay", "F_Electrical_Bay")

    def enclosure_pred(o):
        return grp(o) in encl or "shroud" in o.Label or "gland" in o.Label.lower() or "Head plate" in o.Label

    def warmup(v):
        import tempfile
        for _ in range(2):
            setdir(v, (-0.5, 0.85, -0.4))
            v.fitAll()
            Gui.updateGui()
            v.saveImage(os.path.join(tempfile.gettempdir(), "kiosk_warmup.png"), 400, 300, "White")

    var = os.environ.get("KVAR", "closed")
    L("variant " + var)
    if var == "closed":
        doc, b = km.build(km.FILE_BASE, km.STATE_CLOSED)
        gui_doc(doc)
        v = view(doc)
        km.export(doc, b, HERE, km.FILE_BASE)
        L("exported FCStd/STEP")
        v.setCameraType("Perspective")
        warmup(v)
        show_all(doc)
        setdir(v, (-0.55, 0.85, -0.42)); v.fitAll(); shot(v, "01_overall_iso_front")
        setdir(v, (0.55, -0.85, -0.42)); v.fitAll(); shot(v, "02_overall_iso_rear")
        show_only(doc, enclosure_pred)
        setdir(v, (-0.50, 0.85, -0.30)); v.fitAll(); shot(v, "03_enclosure_closed_iso")
        v.setCameraType("Orthographic")
        setdir(v, (0, 1, 0)); v.fitAll(); v.fitAll(); shot(v, "04_enclosure_front")
        show_only(doc, lambda o: grp(o) in ("C_Enclosure_Body", "E_Printer_Bay", "F_Electrical_Bay"))
        setdir(v, (0, 1, 0)); v.fitAll(); v.fitAll(); shot(v, "05_interior_front_doors_removed")
        v.setCameraType("Perspective")
        setdir(v, (-0.40, 0.88, -0.28)); v.fitAll(); shot(v, "06_interior_iso")
        show_only(doc, lambda o: (grp(o) in ("C_Enclosure_Body", "G_Cable_Entry") and "shroud" not in o.Label)
                  or any(k in o.Label for k in ("RHS column", "Head plate", "Edge protection", "Enclosure fixing")))
        setdir(v, (-0.40, 0.55, 0.73)); v.fitAll(); shot(v, "07_cable_entry_glands_from_below")
        show_only(doc, lambda o: grp(o) in ("A_Foundation", "B_Support_Column") and "paving" not in o.Label)
        setdir(v, (-0.55, 0.75, -0.38)); v.fitAll(); shot(v, "08_foundation_column")
        show_all(doc)
        doc.save()
    elif var == "printer":
        run_printer_views(App, Gui, km, grp, gui_doc, view, shot, show_only, setdir, warmup)
    elif var == "locks":
        run_lock_views(App, Gui, km, gui_doc, view, shot, setdir, warmup)
    elif var == "exploded":
        # exploded assembly: every part moved along its assembly direction (km.explode_offset); cables hidden
        doc, b = km.build(km.FILE_BASE + "_EXPLODED", km.STATE_CLOSED)
        gui_doc(doc)
        shown = set()
        for o in b.objs:
            off = km.explode_offset(o.Label, grp(o), getattr(o, "Tag", ""))
            if off is None:
                continue
            o.Placement = App.Placement(o.Placement.Base + App.Vector(*off), o.Placement.Rotation)
            shown.add(o.Name)
        doc.recompute()
        v = view(doc)
        v.setCameraType("Perspective")
        warmup(v)
        show_only(doc, lambda o: o.Name in shown)
        setdir(v, (0.72, 0.58, -0.38)); v.fitAll(); shot(v, "23_exploded_overall")
        show_only(doc, lambda o: o.Name in shown and grp(o) not in ("A_Foundation",) and
                  not (grp(o) == "B_Support_Column" and not o.Label.startswith(("Head plate", "Enclosure fixing"))))
        setdir(v, (0.80, 0.50, -0.33)); v.fitAll(); shot(v, "24_exploded_enclosure_front_left")
        setdir(v, (-0.55, 0.78, -0.30)); v.fitAll(); shot(v, "25_exploded_enclosure_front_right")
        show_only(doc, lambda o: o.Name in shown)
        setdir(v, (0.72, 0.58, -0.38)); v.fitAll()
        doc.saveAs(os.path.join(HERE, km.FILE_BASE + "_EXPLODED.FCStd"))
        L("exported exploded FCStd")
    else:
        doc, b = km.build(km.FILE_BASE + "_SERVICE", km.STATE_SERVICE)
        gui_doc(doc)
        v = view(doc)
        km.export(doc, b, HERE, km.FILE_BASE + "_SERVICE_open")
        L("exported FCStd/STEP")
        v.setCameraType("Perspective")
        warmup(v)
        show_only(doc, enclosure_pred)
        setdir(v, (-0.50, 0.85, -0.35)); v.fitAll(); shot(v, "09_service_doors_open_drawer_out")
        setdir(v, (0.30, 0.90, -0.35)); v.fitAll(); shot(v, "10_service_iso_right")
        show_only(doc, lambda o: grp(o) == "E_Printer_Bay" and "cables" not in o.Label)
        setdir(v, (-0.55, 0.72, -0.42)); v.fitAll(); shot(v, "11_roll_change_drawer_cover_open")
        show_all(doc)
        doc.save()
    L("DONE " + var)


def run_printer_views(App, Gui, km, grp, gui_doc, view, shot, show_only, setdir, warmup):
    """close-up renders of the printer mounting and its interface to the LH door"""
    import Part
    P = km.P
    ex0, ey0, ez = P['EX0'], P['EY0'], P['ENC_Z']
    pr_x0, sxc, szc = km.slot_geom()

    def in_bay(o):
        g = grp(o)
        if g not in ("C_Enclosure_Body", "D_Doors", "E_Printer_Bay"):
            return False
        lab = o.Label
        if g == "D_Doors" and (lab.startswith("RH ") or lab.startswith(("Document pocket", "Name plate", "Warning",
                                                                       "Text name", "Text 230",
                                                                       "Brand plate", "Text brand", "Padlock", "Seal"))):
            return False
        return not any(k in lab for k in ("earth stud", "gland plate",
                                          "Gland plate", "Floor reinforcement"))

    def clone(doc, o, shape, prefix):
        n = doc.addObject("Part::Feature", prefix + o.Name)
        n.Shape = shape
        n.ViewObject.ShapeColor = tuple(o.Colour)[:3]
        n.ViewObject.Transparency = int(o.Transp)
        return n

    # --- closed state: cutaway along the paper path + receipt outlet close-up
    doc, b = km.build("Kiosk_Printer_Detail", km.STATE_CLOSED)
    gui_doc(doc)
    v = view(doc)
    v.setCameraType("Perspective")
    warmup(v)
    xcut = ex0 + sxc
    half = Part.makeBox(4000, 4000, 1000 + ez + 330, App.Vector(xcut - 4000, -2000, -1000))   # x < slot centre, z < +330
    cut = []
    for o in [o for o in doc.Objects if hasattr(o, "Colour") and in_bay(o)]:
        try:
            sh = o.Shape.common(half)
            if sh.isNull() or sh.Volume < 1e-3:
                continue
        except Exception:
            continue
        cut.append(clone(doc, o, sh, "CUT_"))
    Gui.updateGui()
    names = set(c.Name for c in cut)
    for o in doc.Objects:
        if hasattr(o, "ViewObject") and o.ViewObject is not None and o.TypeId == "Part::Feature":
            o.ViewObject.Visibility = o.Name in names
    setdir(v, (-0.80, 0.45, -0.30)); v.fitAll(); shot(v, "12_printer_section_paper_path")
    setdir(v, (-0.97, 0.05, -0.12)); v.fitAll(); shot(v, "13_printer_section_side")

    # receipt outlet close-up (door cropped around the slot)
    crop = Part.makeBox(190, 150, 150, App.Vector(ex0 + sxc - 95, ey0 - 90, ez + szc - 65))
    keep = ("LH printer door", "DR4 receipt bezel + hood (3D printed)", "DR4 embossed text RECEIPT",
            "DR4 gasket EPDM foam 1.5", "Printed receipt (illustrative)", "DR6 receipt funnel (3D printed)")
    det = []
    for o in [o for o in doc.Objects if hasattr(o, "Colour") and o.Label in keep]:
        try:
            det.append(clone(doc, o, o.Shape.common(crop), "DET_"))
        except Exception:
            pass
    Gui.updateGui()
    names = set(c.Name for c in det)
    for o in doc.Objects:
        if hasattr(o, "ViewObject") and o.ViewObject is not None and o.TypeId == "Part::Feature":
            o.ViewObject.Visibility = o.Name in names
    setdir(v, (-0.45, 0.86, 0.18)); v.fitAll(); shot(v, "14_receipt_outlet_detail")

    # --- printed outlet parts DR4 / DR6: exploded and inside views (door skin cropped around the cutout)
    crop2 = Part.makeBox(200, 140, 140, App.Vector(ex0 + sxc - 100, ey0 - 90, ez + szc - 60))
    ex = []
    for o in [o for o in doc.Objects if hasattr(o, "Colour") and (o.Label.startswith(("DR4", "DR6"))
                                                                    or o.Label == "LH printer door")]:
        sh = o.Shape.common(crop2) if o.Label == "LH printer door" else o.Shape.copy()
        dy = {"DR4 r": -70.0, "DR4 e": -70.0, "DR4 g": -35.0, "DR6 r": 45.0}.get(o.Label[:5], 0.0)
        sh.translate(App.Vector(0, dy, 0))
        ex.append(clone(doc, o, sh, "EXP_"))
    Gui.updateGui()
    names = set(c.Name for c in ex)
    for o in doc.Objects:
        if hasattr(o, "ViewObject") and o.ViewObject is not None and o.TypeId == "Part::Feature":
            o.ViewObject.Visibility = o.Name in names
    setdir(v, (-0.62, 0.62, -0.48)); v.fitAll(); shot(v, "17_printed_outlet_exploded")
    setdir(v, (0.55, -0.62, -0.55)); v.fitAll(); shot(v, "18_printed_outlet_inside")

    # --- door open: funnel on the door's inner face and the printer exit it lines up with
    doc2, b2 = km.build("Kiosk_Printer_DoorOpen", dict(km.STATE_CLOSED, door_l=-110.0, receipt=False))
    gui_doc(doc2)
    v2 = view(doc2)
    v2.setCameraType("Perspective")
    warmup(v2)
    show_only(doc2, lambda o: grp(o) == "E_Printer_Bay" or (grp(o) == "D_Doors" and in_bay(o))
              or o.Label in ("Drawer slide brackets (2x)",))
    setdir(v2, (-0.70, 0.62, -0.35)); v2.fitAll(); shot(v2, "15_door_open_funnel_and_printer_exit")

    # --- drawer assembly (drawer out), seen from the rear: WH-10 bracket, carrier plate, slides
    doc3, b3 = km.build("Kiosk_Printer_Drawer", dict(km.STATE_CLOSED, door_l=-110.0, drawer=170.0, receipt=False))
    gui_doc(doc3)
    v3 = view(doc3)
    v3.setCameraType("Perspective")
    warmup(v3)
    show_only(doc3, lambda o: grp(o) == "E_Printer_Bay")
    setdir(v3, (0.55, -0.72, -0.42)); v3.fitAll(); shot(v3, "16_printer_drawer_assembly_rear")


def run_lock_views(App, Gui, km, gui_doc, view, shot, setdir, warmup):
    """close-ups of the door locking: RH swing handle with padlock + seal hasp, LH printer door key lock"""
    import Part
    P = km.P
    o0 = App.Vector(P['EX0'], P['EY0'], P['ENC_Z'])
    doc, b = km.build("Kiosk_Locks", km.STATE_CLOSED)
    gui_doc(doc)
    v = view(doc)
    v.setCameraType("Perspective")
    warmup(v)

    def isolate(crop_lo, crop_hi, pred, prefix):
        lo = o0 + App.Vector(*crop_lo)
        crop = Part.makeBox(crop_hi[0] - crop_lo[0], crop_hi[1] - crop_lo[1], crop_hi[2] - crop_lo[2], lo)
        made = []
        for o in [o for o in doc.Objects if hasattr(o, "Colour") and pred(o)]:
            try:
                sh = o.Shape.common(crop)
                if sh.isNull() or sh.Volume < 1e-3:
                    continue
            except Exception:
                continue
            n = doc.addObject("Part::Feature", prefix + o.Name)
            n.Shape = sh
            n.ViewObject.ShapeColor = tuple(o.Colour)[:3]
            n.ViewObject.Transparency = int(o.Transp)
            made.append(n)
        Gui.updateGui()
        names = set(c.Name for c in made)
        for o in doc.Objects:
            if hasattr(o, "ViewObject") and o.ViewObject is not None and o.TypeId == "Part::Feature":
                o.ViewObject.Visibility = o.Name in names

    rh = ("RH electrical door", "RH door gasket", "RH swing", "Padlock", "Seal", "Brand plate", "Text brand",
          "LH printer door", "LH door gasket")
    win_rh = ((222, -90, 100), (312, 12, 350))
    isolate(win_rh[0], win_rh[1], lambda o: o.Label.startswith(rh), "LK1_")
    setdir(v, (0.55, 0.75, -0.30)); v.fitAll(); shot(v, "19_rh_handle_padlock_and_seal")
    isolate(win_rh[0], win_rh[1], lambda o: o.Label.startswith(rh) and not o.Label.startswith(("Padlock", "Seal")),
            "LK2_")
    setdir(v, (0.80, 0.50, -0.25)); v.fitAll(); shot(v, "20_rh_handle_hasp_holes")

    lh = ("LH printer door", "LH door gasket", "LH cam lock", "LH lock keyway", "Enclosure body",
          "Compartment divider", "RH electrical door")
    win_lh = ((170, -60, 290), (262, 14, 372))
    isolate(win_lh[0], win_lh[1], lambda o: o.Label.startswith(lh), "LK3_")
    setdir(v, (0.40, 0.85, -0.30)); v.fitAll(); shot(v, "21_lh_printer_door_key_lock")
    setdir(v, (-0.45, -0.80, -0.35)); v.fitAll(); shot(v, "22_lh_key_lock_inside_cam")


if not getattr(sys, "_kiosk_render_ran", False):      # FreeCAD may execute the file twice
    sys._kiosk_render_ran = True
    try:
        main()
    except Exception:
        L(traceback.format_exc())
    finally:
        os._exit(0)
