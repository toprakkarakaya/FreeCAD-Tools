# Belts & Pulleys

FreeCAD workbench for parametric timing belts and pulleys, a belt drive calculator, and
compact belt layouts for 3D printing (TPU).

Profiles: **GT2-2M** (default), GT2-3M, GT2-5M, HTD-3M, HTD-5M, MXL, XL, T2.5, T5, T10, or
Custom. The dimensions are nominal approximations of the published profiles (GT2/HTD teeth
are modelled as rounded teeth). Every object has a *Tooth profile* property group you can
tune; editing a value there switches Profile to *Custom*, picking a profile again resets them.

Teeth are rigid: every tooth (and every pulley groove) has exactly the profile's shape,
placed square to the belt at its pitch position. Only the land between the teeth follows
the curve, so teeth look the same on straights, around pulleys and in tight turns.

## Tools

### Belt drive calculator
Pick the profile, the teeth of both pulleys and the center distance you want. The panel
shows the exact belt length, the belt it picks (nearest / shorter / longer whole number of
teeth, or a custom count), the center distance at which that belt fits, and the teeth in
mesh on the smaller pulley. It warns about fewer than 6 teeth in mesh, pulleys below the
profile's recommended minimum, and overlapping pulleys.

**OK** creates, in a group:

- **DriveBelt**: the closed belt wrapped around the pulleys (pulley 1 at the origin,
  pulley 2 on +X).
- **Pulley1 / Pulley2**: rotated so their grooves sit under the belt teeth.
- **PrintBelt**: the same closed belt, laid out for printing (Compact or Circle, see below).
- optionally an open belt of the same length, straight and/or laid out for printing.

The pulleys and printable belts are bound to DriveBelt with expressions: change
`DriveBelt.Teeth` (or its pulley teeth) and the center distance, pulley positions and the
printable belts follow.

### Timing belt
A parametric belt (`Teeth`, `Width`, `Type` Closed/Open, `Layout`):

- **Pulleys**: closed belt around two pulleys (`Pulley1Teeth`, `Pulley2Teeth`); outputs the
  `CenterDistance`, `TeethInMesh` and the pulley angles that mesh with the teeth.
- **Straight**: an open belt as a straight strip; a closed belt pressed flat into two strands.
- **Compact**: folded in S shapes so it fits a print bed. The belt lies on the bed with its
  width along Z. An open belt becomes an S meander; a closed belt is pressed flat into two
  strands and that double strand is meandered. Settings:
  - `MaxRowLength`: longest straight row, about your bed size minus a margin;
    `Rows` = 0 picks as few rows as fit. `Footprint` shows the resulting size.
  - `Gap`: space between neighbouring rows/strands, so they don't fuse while printing.
  - `MinBendRadius`: 0 = automatic: the tightest pitch radius at which teeth on the inside of
    a bend stay apart. Bends with the back inside are as tight as `Gap` allows, but keep the
    land radius at least one tooth width so the teeth stay seated on it.
- **Circle**: a closed belt becomes a ring (teeth inside); an open belt becomes a spiral
  coil from the inside out, its turns `Gap` apart, the smallest one at the bend radius above.
  `RowsUsed` shows the spiral's turns. `Gap`, `MinBendRadius` and `Prestretch` apply as for
  Compact.
- Compact and Circle share:
  - `Prestretch`: print the belt this many percent shorter so it is tensioned once
    stretched onto the pulleys (TPU stretches evenly, restoring the pitch).

Double-click a belt or pulley to edit it in a task panel with live preview.

### Timing pulley
`Teeth`, `Type` (Toothed or Smooth idler), `Width` of the toothed section and the groove
`Clearance` (printing tolerance, default 0.1 mm; it also gives the room straight belt teeth
need where they enter and leave the pulley). Options:

- **Flanges** (retainer walls): none / bottom / top / both, thickness and height above the teeth.
- **Hub**: none / bottom / top / both, diameter and length.
- **Bore**: Round, D-Flat, Double-D (`FlatDistance` = axis to flat), Hexagon, Square
  (`BoreDiameter` across flats), Keyway (slot for a shaft key), Key (key built into the bore
  for a slotted shaft); `BoreClearance` is added for printing.
- **Set screws**: 0–2 radial holes through the first hub (the first on the flat/key side,
  the second at 90°), optional captive **nut trap** slots.
- **Chamfers**: `EdgeChamfer` on flange, hub and flangeless tooth edges; `BoreChamfer`.

**Make it a PartDesign body** (in the pulley panel, on by default for new pulleys; tick it
on an existing pulley to convert it): the pulley becomes the base feature of a PartDesign
Body, so you can attach sketches and add pockets, fillets, chamfers... that follow when the
pulley is edited. Move the body to place it (it takes over the pulley's placement and its
expressions). The calculator has the same option for the pulleys it creates.

### Printable copy of belt
Select one or more belts and add a compact copy of each, bound to the original's teeth.

## Printing belts
Export the compact belt (File → Export → STL/3MF) and print it flat. TPU 95A or softer;
check `Footprint` against your bed. For closed belts, a few percent `Prestretch` gives
tension without an idler.

## Tests
`freecadcmd tests/test_belts.py`
