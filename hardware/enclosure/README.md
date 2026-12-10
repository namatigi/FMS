# Zambia Fuel Monitoring System

*Pole-mounted forecourt enclosure: automatic receipt printer, PTS-2 forecourt controller and ATG interface.*

This is a FreeCAD design for a pole-mounted enclosure at a fuel station. It holds:

- a **Technotrade PTS-2 BOX** forecourt controller;
- an **Epson TM-T88VI** receipt printer, which prints automatically at the end of each fill;
- a **Schneider Phaseo ABL8RPS24050** 24 V power supply;
- power distribution terminals;
- connections for the ATG (automatic tank gauging) power and data cables and the pump communication lines.

## Deliverables

| File | Content |
|---|---|
| `Zambia_Fuel_Monitoring_System.FCStd` | FreeCAD 1.1 assembly, doors closed (146 coloured parts in groups A–G and a `Parameters` spreadsheet) |
| `Zambia_Fuel_Monitoring_System.step` | STEP export of the same assembly, for other CAD tools and fabricators |
| `Zambia_Fuel_Monitoring_System_SERVICE_open.FCStd/.step` | Service state: doors open, printer drawer out 170 mm, roll cover open |
| `Zambia_Fuel_Monitoring_System_EXPLODED.FCStd` | Exploded assembly: every part moved along its assembly direction (doors and equipment forward, cable entry, column and foundation down, louvres sideways); cables hidden |
| `drawings/Zambia_Fuel_Monitoring_System_Drawings.pdf` | A3 drawing set, 11 sheets (PNG previews alongside) |
| `fabrication/Zambia_Fuel_Monitoring_System_Fabrication.pdf` | **Sheet-metal fabrication set**, 8 A3 sheets: exploded fabrication arrangement, cut list, flat patterns with bend lines and hole tables, nesting arrangement |
| `fabrication/dxf/*.dxf` | Flat pattern of every sheet / plate part for laser cutting (layers CUT, BEND, ETCH, TEXT) |
| `fabrication/Zambia_Fuel_Monitoring_System_cut_list.csv` | Cut list: part, material, thickness, quantity, flat size, bends, mass |
| `print_parts/DR4_*.stl/.step`, `print_parts/DR6_*.stl/.step` | 3D-printable receipt outlet parts, already in print orientation |
| `renders/*.png` | 25 shaded views (23-25 exploded): overall, interior, cable entry, foundation, roll change, printer mounting, printed outlet parts, door locks and seal |
| `kiosk_model.py` | **Parametric source**: every part is generated from the `P{}` block |
| `render_kiosk.py` | GUI runner: applies colours, saves FCStd/STEP, renders the PNG views |
| `make_drawings.py` | Drawing generator: true hidden-line projections (TechDraw/OCC), dimensions, BOM |
| `fabrication.py` | Fabrication generator: flat patterns (bend allowance), DXF, cut list, folded-part check against the model, FB sheets |
| `export_print_parts.py` | Exports DR4/DR6 STL + STEP in print orientation and reports size, mass and overhangs |

### Drawing set
1. KSK-GA-001 General arrangement (front, side, plan, iso) – 1:10
2. KSK-EN-002 Enclosure external views (front, right, top) – 1:5
3. KSK-EN-003 Internal arrangement (doors removed) and Section A-A through the printer bay – 1:4
4. KSK-CE-004 Cable entry: view from below, gland plate detail 1:2, cable route, gland schedule
5. KSK-ST-005 Support column, base plate, head plate, foundation – 1:10 / 1:5
6. KSK-EL-006 Power distribution and communication schematic, terminal schedule, 24 V power budget
7. KSK-BM-007 Bill of materials (44 lines) and paper-roll change procedure
8. KSK-PR-008 Printer mounting & door interface: section through the paper path 1:2, plan section at exit height 1:2, receipt outlet detail 1:1
9. KSK-PR-009 3D-printed receipt outlet DR4/DR6: sections 1:1, snap tongue detail 3:1, door cutout, print settings, assembly
10. KSK-LK-010 Door locking & sealing: electrical door handle with padlock + seal hasp (front/side 1:2, detail E and section F-F 2:1), printer door key lock (front and section G-G 2:1), procedure
11. KSK-EX-011 Exploded assembly: complete unit and enclosure exploded, item callouts keyed to the BOM tags

### Fabrication set (KSK-FB)
1. KSK-FB-101 Fabrication arrangement: exploded view with part numbers, assembly and weld sequence
2. KSK-FB-102 Cut list, bend table (K = 0.44, R = t), fabrication notes, bought-in hardware, model check
3. KSK-FB-103 P01 body wrapper flat pattern 1:6 (back + 4 walls in one blank, 1138.8 x 1138.8)
4. KSK-FB-104 P02 door-stop frame, P03 divider, P04 floor doubler, P05 gland plate
5. KSK-FB-105 P06 / P07 door flat patterns 1:4
6. KSK-FB-106 Slide brackets, spare-roll shelf, printer tray, carrier plate, mounting plate
7. KSK-FB-107 P13 cable shroud and column steelwork (base plate, gussets, head plate, cover, RHS)
8. KSK-FB-108 Nesting: all 1.5 mm stainless parts on one 2500 x 1250 sheet, all 2 mm on one 1250 x 1000

## Regenerating

```bash
cd hardware/enclosure      # this folder, from the FMS repository root
/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd kiosk_model.py       # FCStd + STEP (no colours)
KVAR=closed  /Applications/FreeCAD.app/Contents/MacOS/FreeCAD render_kiosk.py     # coloured FCStd/STEP + renders
KVAR=service /Applications/FreeCAD.app/Contents/MacOS/FreeCAD render_kiosk.py
KVAR=printer /Applications/FreeCAD.app/Contents/MacOS/FreeCAD render_kiosk.py     # printer/outlet close-ups 12-18
KVAR=locks   /Applications/FreeCAD.app/Contents/MacOS/FreeCAD render_kiosk.py     # lock/seal close-ups 19-22
KVAR=exploded /Applications/FreeCAD.app/Contents/MacOS/FreeCAD render_kiosk.py   # exploded FCStd + renders 23-25
/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd make_drawings.py     # PDF drawing set
/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd export_print_parts.py   # DR4/DR6 STL + STEP
/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd fabrication.py       # sheet-metal flats, DXF, cut list, FB sheets
```
To change a dimension, edit `P` in `kiosk_model.py` (for example `ENC_Z`, `W/H/D`, the printer size, or the PTS-2 size `PTS_W/H/D`) and re-run the commands above.

## Key design points

- **Height:** the underside of the enclosure is at **+1200 mm** above finished ground. The receipt outlet centre is at **+1435 mm**, and the top of the enclosure, the highest point, at +1800 mm.
- **Enclosure:** AISI 304 stainless steel, 600 W × 600 H × 272 D, 1.5 mm body, 2 mm doors, IP55. Both doors sit **flush** with the body: the walls run 22 mm forward to the door face and the doors fit inside with 2 mm gaps. They swing on flush-door lift-off hinges that pivot at the door's front corner. There is **no canopy**: the top is a flat, unpierced panel whose front edge lies in the same plane as the doors, so the front is flush all round. There are IP54 louvres with filters on both sides for cross-ventilation.
- **Two compartments:**
  - **LH printer bay:** 24 V only (SELV). The attendant's door has a **key lock only**: a quarter-turn cam lock with its own key (key A), no handle, padlock or seal, so changing the paper is quick and never exposes 230 V.
  - **RH electrical bay:** 230 V. Technician's door with a swing handle (key B) and a **padlock + seal hasp**: two 3 mm stainless tabs under the lever (one on the lever, one fixed to the housing), drilled with an Ø8.5 hole for a 40 mm padlock and an Ø5 hole for a numbered tamper-evident seal. With either fitted the lever cannot be pulled out (sheet 10). It carries the name plate **ZAMBIA FUEL MONITORING SYSTEM** at the top, the 230 V warning label and, in its lower half, the **OXO AFRICA ZAMBIA brand plate** (DR13): 245 × 45 mm, black traffolyte with white lettering, bonded with 3M VHB so the door has no extra holes.
- **Printer:** the TM-T88VI is mounted upright, with the paper coming out of the front, on an Epson WH-10 bracket. Its back is stepped: the lower part sticks out about 20 mm and the step is 90 mm high (both measured on the unit). So the WH-10 bracket sits on the flat upper back and reaches the carrier plate on 4 × M4 × 17 standoffs, keeping the plate 5 mm clear of the step. It sits on a full-extension drawer (165 × 220 mm tray on 200 mm slides). The printer face sits 34 mm behind the door face, so the paper runs straight out.
- **Receipt outlet (DR4/DR6), 3D-printed:**
  - **DR4 (outside, ASA):** the bezel with "RECEIPT" lettering, the 42 mm rain hood (drip lip 6 mm above the slot), the catch lip, and a neck carrying the 92 × 8 slot. The neck passes through a 100 × 16 mm R2 cutout in the door, and a 1.5 mm EPDM foam gasket seals the bezel.
  - **DR6 (inside, PETG):** the funnel (110 × 25 → 92 × 8). Its socket slides over DR4's neck, and four snap tongues (16 × 1.6 × 10 mm, 1 mm barbs) click into grooves on the neck. That clamps the door skin between DR4 and DR6.
  - **Fixing:** no screws. The latches release only from inside, with the door open.
  - **Printing:** DR4 prints standing on its end, with support under one neck end only. DR6 prints flange-down with no supports.
- **Changing the paper roll:** open the LH door, press the printer's cover-open button, and the roll cover swings toward you. Drop in a new roll and close the cover. Pull the drawer out if you need more room or have a paper jam. Two spare rolls are stored on a shelf.
- **Electrical bay layout** (three 35 mm DIN rails on a galvanised mounting plate, ducts between them):
  - **Top rail (230 V):** Q1 MCB 2P C10 (incoming), F1 SPD Type 2 with its own PE terminal beside it, Q2 RCBO, XS1 service socket, then the N1 Ethernet switch and 70 mm of rail reserved for an IS barrier or a 4G router.
  - **Middle rail (24 V / data):** U1 ABL8RPS24050 power supply (24 V, 5 A), then the **PTS-2 BOX on DIN-rail adaptor clips**. Screw end stops sit on each side of the power supply and of the PTS-2 box.
  - **Bottom rail:** X1 mains terminals, X2 fused 24 V distribution (F11 PTS-2, F12 ATG, F13 printer, F14 switch), X3 RS-485 data terminals, and F21–F23 data-line SPDs; earth bar below.
- **PTS-2 mounting** (sheet 3, Detail B). The PTS-2 BOX is a sealed IP junction box (black base, clear lid, its own cable glands):
  - It is fixed with **two screw-locking DIN-rail adaptor clips** on its base (M4 with sealing washers through the box's base holes), clipped onto the middle rail next to the power supply. The locking screws stop it sliding.
  - The **clear lid faces the door**, so status LEDs can be seen without opening anything.
  - It has **4 glands on each long side**. The box sits horizontally, so 4 point up and 4 point down.
  - **Down:** the wiring duct below stops at the power supply, leaving 70 mm for the pump and ATG data cables to drop straight to the X3 terminals and surge protectors.
  - **Up:** there is 50 mm to the duct above, so the 24 V, LAN and printer cables go straight up into it. The enclosure was raised from 520 to 600 mm to make this room.
  - Leave a drip loop below the bottom glands.
- **Cable entry** (all glands on a removable bottom gland plate):
  - G1 M25: mains;
  - G2 and G3 M20: pump lines 1 and 2;
  - G4 M20: LAN;
  - G5 and G6 M20: ATG power and data (intrinsically safe, kept segregated);
  - G7 and G8: spares with blanking plugs;
  - G9 M12: pressure-compensation vent.

  Cables come up through three Ø50 conduits into the column, out through a 120×100 cable window, and up into the glands. A removable shroud under the enclosure covers that section.
- **Support:** RHS 200×100×5 column, hot-dip galvanised and powder coated. The 300×300×12 base plate has **4 × Ø18 holes on a 250×250 grid** for M16 J-bolts. It sits on a 500×500 concrete plinth (600 mm below ground, 75 mm above). The 280×110 head plate is bolted to a 3 mm doubler plate in the enclosure floor with 4 × M10 bolts.

- **Sheet-metal construction (production):**
  - **P01 body wrapper:** back panel and 4 walls from one 1.5 mm blank. Walls fold forward 272 mm; the side walls run full height and the floor and top fit between them. The 4 corner seams are TIG welded and ground flush.
  - **P02 door-stop frame:** 1.5 mm, with 20 mm returns (12 mm at the bottom), fitted 22 mm behind the front edge so the doors close flush. Its returns are stitch welded and sealed to the walls.
  - **Internal weld-in parts:** P03 divider (notched over the frame returns, grommet Ø32 7.5 mm from its back edge), P04 floor doubler, P08 slide brackets (from y = 21 to clear the frame return) and P09 shelf.
  - **Doors P06 / P07:** 2 mm with 20 mm returns, corners welded.
  - **Removable parts:** P05 gland plate, P12 galvanised mounting plate on 4 x M6 weld studs, P13 cable shroud (385 x 130 x 170, fixing flanges, 4 x M6 tamper screws).
  - **Flat patterns:** 90° air bends, inside radius = t, K = 0.44 (BD 2.607 for 1.5 mm, 3.476 for 2 mm). The fabricator should confirm BD with a test bend before cutting.
  - **Model check:** every folded part matches the 3D model within 0.4 mm.

## Assumptions / open points (confirm before manufacture)

- **PTS-2 BOX glands:** 4 on each long side (your information), modelled as M16. Check the gland sizes on the delivered unit.
- **TM-T88VI:** 145 W × 195 H × 148 D mm when upright. The paper exit is assumed to be 45 mm below the top; check this on the actual unit.
- **Part numbers:** Schneider and other part numbers are indicative; check them against the current catalogues.
- **Power budget:** the 24 V budget uses a 1 A allowance for the ATG and 1.8 A for the printer while printing. Check both against the actual equipment.
- **Hazardous area:** the enclosure is **not Ex-certified**. It must stand in a non-hazardous area, as confirmed by the site's hazardous-area classification. The ATG probes in the tanks need a certified intrinsically safe interface.
- **Drawings:** the drawings were generated with AI assistance. A qualified engineer must check them before fabrication or installation.
