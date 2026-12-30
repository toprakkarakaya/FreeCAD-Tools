# Automated Part Design

FreeCAD workbench for automated PartDesign operations.

## Tools

### Flush pocket
Pockets circle, square, hexagon or rectangle profiles (bolt heads, nuts, washers) so they sit flush.

1. Start the tool, then pick positions:
   - on the body: click a planar face (exact click point), a circular edge or hole wall
     (center of the hole), a vertex, or a straight edge near one of its ends (that end);
     holes through an inclined face work too (their rim is an ellipse, see step 3);
     clicking the rim at the other end of the hole moves the pocket there;
   - on a sketch: click points, circles/arcs (center) or lines near an end, or select the
     whole sketch to use all its points and full circles.
   Positions picked on vertices, line ends and circles stay linked: the pocket follows them
   when the hole or sketch changes. Vertices/holes off the pocket face are projected onto it.
2. Choose the profile type and size (e.g. *Hex nut (ISO 4032)* / *M3*).
3. Set the size offset (clearance), depth, depth offset, **depth other side** (extends the pocket
   out of the surface too, e.g. to clear a ledge above the point) and entry chamfer (45° lead-in
   around the pocket rim, 0 = none).
   Under **Offset and angle**: offset X/Y (along the face) and Z (along the pocket axis) from the
   picked points, angle X/Y (tilt of the pocket axis around the point) and angle Z (rotation of
   square/hexagon/rectangle profiles). Tilted pockets at several points must lie in one tilted
   plane (a row along the tilt axis); make separate pockets otherwise.
   For a hole that goes through the face at an angle, **Along the hole axis** (on by default)
   fills in angle X/Y so the head seats square to the screw, and the depth on the other side so
   the face around it is cleared. The depth is measured along the hole, from where its axis meets
   the face; on the downhill side the head stands out of the face unless you add depth. Untick it
   for a pocket square to the face. The first hole sets the direction for all pockets of one run.
4. Optionally tick **Hole** to also cut a round hole at each position: diameter (filled in from
   the profile, ISO 273 medium clearance), depth below the pocket bottom, or through all.
5. Press OK. This creates `FlushPoints` (only for face clicks), `FlushProfile` and `FlushPocket`,
   plus `FlushHoleProfile`/`FlushHole` and `FlushChamferProfile`/`FlushChamfer` when enabled.

To edit a flush pocket, double-click `FlushPocket`, `FlushHole` or `FlushChamfer` (or select one in the tree
and run the tool). The same task panel opens with the current settings and positions; OK updates
the objects in place (names stay the same, so later features keep working), adding or removing
the hole/chamfer as needed. **Open standard Pocket dialog** in that panel gives the PartDesign
Pocket dialog instead.

The pockets also stay parametric through their properties:
- Move points in `FlushPoints` (or your own sketch) to move the pockets; points linked to a
  hole/vertex follow it automatically.
- `FlushProfile` properties `APD_NominalSize`, `APD_SizeOffset`, `APD_Rotation` (and `APD_NominalLength`
  for rectangles) drive the size and rotation.
- `FlushPocket` properties `APD_Depth`, `APD_DepthOffset` drive the depth, `APD_BackDepth` the
  other side.
- `FlushProfile.APD_OffsetX`/`APD_OffsetY` move the pockets from their points. Offset Z and the
  angles are fixed when built; change them in the panel. (If a hole's own angle changes, edit
  the pocket and press OK to tilt it along again; when the hole only moves, it follows.)
- `FlushHoleProfile.APD_HoleDiameter` and `FlushHole.APD_HoleDepth` drive the hole; set
  `FlushHole.Type` to `ThroughAll` or `Length` to switch modes.
- `FlushChamferProfile.APD_Chamfer` drives the chamfer size.

### Thread
Cuts a standard thread into a cylindrical face (PartDesign Subtractive Helix of the basic profile;
ISO/UN roots rounded per ISO 68-1, round and pipe threads with rounded crests and roots).

1. Start the tool and click a cylindrical face. A shaft gets an external thread, a hole an internal
   one. The face may have any diameter: its diameter only picks the default size. When it does
   not match the thread (minor diameter of holes, major of shafts), a `ThreadSizing` feature first
   adds material (Revolution) or removes it (Groove) along the thread length, so the thread is
   always complete. Whether the wall can take it is up to you.
2. Choose the standard (ISO metric coarse/fine = DIN 13, UNC, UNF, metric trapezoidal = DIN 103,
   round thread Rd DIN 405, pipe thread G ISO 228-1) and size. Diameter
   and pitch are filled in and can be overridden for non-standard threads.
3. Set the clearance (extra gap on the diameter, e.g. 0.2–0.4 mm for 3D printing) and the
   direction (right/left-hand).
4. Choose the start end (the preview dot marks it; **Flip** swaps), the offset from it and the
   length or **To the other end**. With **Run out through open ends** the groove runs one pitch
   past an open end (rod tip, through hole) so it cuts cleanly through the end face; ends at a
   shoulder, a hole bottom or a junction hub are never overshot. An open end is the default start.
5. Press OK. This creates `ThreadProfile` (attached to the start end's circular edge) and `Thread`,
   plus `ThreadSizing` (sketch and feature) when the face is off-size.

Works on junctions (and other Part objects outside a Body) too: click an arm or socket wall. On OK
the object becomes the base feature of a new Body (named `<label> body`, its Placement follows the
object), or of the Body it already is the base of. An arm is threaded only up to where it merges
into the hub; where two arms form one straight face, the arm you clicked is threaded.

Double-click `Thread` (or select it in the tree and run the tool) to edit it. The settings are stored as
read-only `APD_` properties on `Thread`; change them through the panel.
Run `FreeCADCmd tests/test_flush_pocket.py` to check pocket offsets, tilt and depth.
Run `FreeCADCmd tests/test_thread.py` to check the thread geometry.

### Pipe junction
Creates a connector for pipes or rods with up to 6 arms along ±X, ±Y, ±Z: end cap, straight
coupling, L corner, T junction, 3-way corner, cross, 4-way side outlet T, 4-way corner, 5-way,
6-way, or any custom combination (tick the arms).

The outside is not cut from a cube: every arm runs from the center to its tip and the center is
filled with the intersection of the arms' own prisms, so the arms meet like mitered pipes and no
corner sticks out past them (round arms meet in a Steinmetz-solid corner, square arms flush).

1. Pick the junction or tick the arms, and a profile (type and size, e.g. *Round tube* / *Ø16*)
   per arm. Arms can use different profiles; **Same profile for all arms** copies the first
   one, **90°** turns a rectangular arm around its axis.
2. Choose the inside:
   - **Hollow**: each socket continues as a passage to the center, all passages connect. The
     pipe stops against the *stop lip* (passage = socket shrunk by the lip). Untick **Stop lip**
     to make the passages as wide as the sockets (pipes can slide through); a profile with
     stop lip 0 never gets one. The lip offset only changes arms that have a lip.
   - **Solid**: only the sockets; inserted rods stop at the socket floor and never meet. The
     panel warns when sockets of two arms would overlap.
3. Structure:
   - **Center zone**: untick to remove the filled center where the arms meet; each arm is
     then only its sleeve, starting at the edge of the center zone (half the largest outside
     size off the center). The panel refuses arms that end inside that zone, and sockets whose
     floor (or stop lip) would lie in it.
   - **Ribs between arms**: triangular ribs of the given thickness between every two
     perpendicular arms, in the plane of their axes, filling the corner between the arms' facing
     walls out to *rib end distance* before both tips (0 = at the tips; ribs that would not
     reach past the center zone are refused). Without
     the center zone they hold the sleeves together and leave the center zone empty; the panel warns when the junction would
     fall apart into separate pieces (e.g. a straight coupling has no perpendicular arms).
4. Set the offsets, added to every arm's profile for this junction only (negative values
   reduce): clearance (socket diameter/width/height, e.g. 0.2–0.4 mm for 3D printing), wall
   thickness, stop distance, length and stop lip. Totals that make no sense (a size or
   thickness of 0 or less, a lip offset taking a lip below 0, a stop as long as the arm, a
   lip closing the passage) are listed in the panel and the junction is not generated until
   they are fixed. The offsets are also `APD_...Offset` properties of the `Junction`, the
   stop lip switch is `APD_StopLip`, the structure options `APD_CenterZone`, `APD_Ribs`,
   `APD_RibThickness` and `APD_RibEndDistance`.
5. **Manage profiles...** (also the **Junction profiles...** toolbar button) opens the profile
   table, like the pocket profiles: socket shape (circle, square, rectangle) and size, outside
   shape (chosen separately), wall thickness, stop distance (socket depth from the tip), length
   (center to tip) and stop lip. Profiles are saved to
   `<FreeCAD user data>/AutomatedPartDesign/junction_profiles.json`. When editing a junction
   whose profile is no longer in the list, it shows up under *(This junction)*.
6. Press OK. This creates a `Junction`. With **Make it a PartDesign body** (default) it becomes
   the base feature of a new `Junction body`, which is made the active body: attach sketches
   to its faces and add pockets, fillets, chamfers, flush pockets, threads... They follow when
   the junction is edited. Move the body (not the junction) to place it. Without it, the
   junction is a plain Part object; editing it later with the box ticked puts it in a body.
   To edit, double-click the body's `BaseFeature` or the `Junction` (or select either, or the
   body, and run the tool).

Run `FreeCADCmd tests/test_junction.py` to check the junction geometry.

### Gear
Creates a gear: a stack of **layers** on one shaft, each its own gear, so a big gear with a
smaller one on top (a compound gear for gearboxes) is one part.

- **Layers** (bottom first): Add (copies the selected layer on top), Remove, Up, Down. Select
  one to edit it:
  - **Kind**: Spur, Helical, Double helical (herringbone), Worm, Worm wheel.
  - **Teeth** (worm: starts), **Module** or **Circular pitch** (π × module; normal
    module for spur/helical, axial module for worms and worm wheels), **Pressure angle**,
    **Helix angle** and **Hand**, **Width** (worm: length), **Gap below** (spacer to the
    layer underneath), **Root clearance** (dedendum = (1 + this) × module), **Backlash**
    (tooth thinning on the pitch circle), **Rotation** of the teeth, **Worm pitch Ø**.
  - The panel shows pitch/tip/root diameters (worm: lead and lead angle) and warns below the
    tooth count where the mating tips may touch the roots (no undercut is cut).
- **Hub, bore, set screws** (whole gear, like the Belts & Pulleys pulleys):
  - **Hub** (round) on the bottom, top or both.
  - **Bore**: one hole through the gear and hubs, Round, D-Flat, Double-D, Hexagon, Square,
    Keyway or Key, with clearance and chamfer.
  - **Split bore** (toggle): divides that hole into two sections with their own shapes and
    sizes; the second section is **Bore2Length** long from the bottom or top end, the first
    takes the rest (e.g. round for a bearing, D-Flat for the shaft). A section shaped None stays
    closed. Each section is checked against the walls it passes (tooth roots, hub surface).
  - 0-2 radial set screws through the first hub with optional captive nut traps, each centered
    in the hub wall along its screw, between the bore section there (its flat or corner where
    there is one) and the hub surface; the panel says when the wall is too thin.
- **Make PartDesign Body**: the gear becomes the base feature of a Body for further PartDesign
  features (move the Body to place it).

Changes show in the 3D view right away; Cancel undoes them. Double-click a gear to edit it.

### Mesh gear
Select a gear (or its Body) and run **Mesh gear** to generate what meshes with one of its layers:

- **Generate**: a gear (same kind, opposite hand) or a **rack** for spur/helical/double helical
  layers; a **worm wheel** for a worm; a **worm** for a worm wheel.
- **Size by**: Teeth, Ratio (new teeth / this layer's teeth) or Center distance (shaft
  distance; teeth are rounded, the actual distance is shown). For helical layers, **Fit exactly
  by changing the helix angle** makes the distance exact (both gears get the new angle).
- **Angle**: where around the gear the new one sits, so several shafts can be laid out around
  it. Racks: **Rack offset** along the rack and **Rack height**.

The new gear gets the module, pressure angle and helix of the layer, its mesh distance and the
tooth phase so the teeth sit in each other's gaps, and follows the gear when it is moved
(Placement expression, on the Body when there is one). It copies the hub and bore settings.
Double-click it to add layers, then mesh further gears with those to build a gear train or a
whole gearbox.

Editing a gear updates the train: the gears and racks meshing with it get its module, pressure
angle and helix angle (the worm sets the worm wheel's helix angle) and are re-placed. Their
`MateLayer`, `OwnLayer`, `MateAngle` (and a rack's `Offset`, `Teeth`...) can also be changed in
the property editor.
Run `FreeCADCmd tests/test_gear.py` to check the gears and their meshing.

### Align
Moves an object so one of its faces, edges or vertices lies on another, by changing its placement
only (no joint or constraint), and as little as possible: the shortest turn that lines up the
directions, and a move only along the constrained direction. Aligning, say, three faces one after
the other therefore places a part exactly; each step keeps the earlier ones (for perpendicular
faces).

1. Start the tool, click the element to move, then the target (it stays put). **Pick** re-picks
   one, **Swap** moves the other object instead. What goes onto what:
   - planar face or circle onto planar face or circle: the planes coincide;
   - straight edge, circular edge (its axis) or cylinder/cone (its axis) onto any of these: the
     lines coincide;
   - vertex or circle center onto vertex or circle center: the points meet;
   - mixed: a vertex onto a face or line, a line into a plane, a plane through a line or vertex,
     a line through a vertex.
2. **Move** chooses which object changes: by default the outermost one holding the element (an
   App::Part, a Body, a top-level binder, a Link); inner ones are listed too. Nothing behind a Link
   is offered, since that would move every link of it. Attached objects get their
   AttachmentOffset changed instead.
3. **Facing**: Auto (faces end up opposed so they touch; edges, circles and axes take the smaller
   turn), Opposite or Same direction. **Gap** along the target normal or line, **Rotation** about
   it, **Align centers** to also slide the centers onto each other (off by default, as it moves
   the part in the other directions too). The preview shows the moved element.
4. Press OK (one undo step).

Sub-shape binders: a top-level binder is moved through its own Placement. Binders inside a moved
Body/Part that copy something outside it (Synchronized or Frozen, Relative) normally stay with
their source and would leave the body's features built on them behind; their Placement is
corrected so they move along with the body. Faces picked on such a binder move the body (or just
the binder, if chosen under **Move**).
Run `FreeCADCmd tests/test_align.py` to check it.

### Pocket profiles / Junction profiles
Create, edit and remove profiles of the Flush pocket and Pipe junction tools. Also available from
the **Manage profiles...** button in their task panels. Profiles are saved to
`<FreeCAD user data>/AutomatedPartDesign/profiles.json` and `junction_profiles.json`.

## Adding tools
Put new tools in the `APD` package. Each tool module registers its command with
`Gui.addCommand`. Import the module and add the command name to `self.tools` in `InitGui.py`.
