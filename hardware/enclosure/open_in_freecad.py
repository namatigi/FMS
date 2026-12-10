# -*- coding: utf-8 -*-
"""
Opens the enclosure model in the FreeCAD GUI with an isometric, fit-all view.
Launch:  /Applications/FreeCAD.app/Contents/MacOS/FreeCAD open_in_freecad.py
Set KIOSK_VARIANT=service to open the doors-open / drawer-out variant instead.
"""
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

if not getattr(sys, "_kiosk_open_ran", False):       # FreeCAD may execute a script file twice
    sys._kiosk_open_ran = True
    import FreeCAD as App
    import FreeCADGui as Gui

    name = "Zambia_Fuel_Monitoring_System_SERVICE_open.FCStd" if os.environ.get("KIOSK_VARIANT") == "service" \
        else "Zambia_Fuel_Monitoring_System.FCStd"
    doc = App.openDocument(os.path.join(HERE, name))
    Gui.activateWorkbench("PartWorkbench")
    Gui.updateGui()
    view = Gui.getDocument(doc.Name).ActiveView
    view.setCameraType("Perspective")
    view.viewIsometric()
    view.fitAll()
    try:
        Gui.getMainWindow().showMaximized()
    except Exception:
        pass
