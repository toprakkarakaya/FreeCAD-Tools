# Simple Assembly (FreeCAD workbench)

Assembly joints that only relate the **origin coordinate systems** of the
components, so editing the features of a part never breaks them.

## Idea

Each joint stores two placements:

* `Offset1`: the joint frame relative to component 1's origin
* `Offset2`: the joint frame relative to component 2's origin

and solves purely with origins:

```
P2.Placement = P1.Placement * Offset1 * Offset * Motion * Flip * Offset2^-1
```

The faces, edges and vertices you pick are used **only to compute** `Offset1`
and `Offset2`. The solver never looks at them. If a feature change renames or
removes the picked face, the joint keeps working with the offsets it already
has.

## Workflow

1. **Create Simple Assembly**: makes an `App::Part` (with its own Origin) and a
   `Joints` group.
2. **Insert component**: select bodies or parts (they can be in other open
   documents) and insert them as links. You can also drag objects into the
   assembly.
3. **Toggle grounded**: fix one component. The solver never moves grounded
   components.
4. **Joint** (Fixed / Revolute / Cylindrical / Slider / Ball / Planar):
   * Pick the geometry of **component 1** in the 3D view. You can pick one or
     several faces, edges, vertices, datums or origin axes. Each pick shows up
     in the component's list; click a picked element again (or use Remove) to
     take it out. The **Pick:** filter (Any / Faces / Edges / Vertices) limits
     what can be picked and highlighted.
   * Press **Lock component 1**, then pick on **component 2** the same way and
     lock it. The joint is solved as soon as both sides are locked. Use
     **Edit picks** to change a locked side.
   * Several picks are combined:
     * Position: mean of the picked vertices; if there are none, of the edges
       (midpoints / circle centers); otherwise of the faces. 4 edges of a
       square → its center. 2 opposite faces → the middle between them. A
       face plus a vertex → the vertex.
     * Direction: the normal of the first picked face; else the plane through
       the picked edges / vertices (pointing out of the face they bound), the
       common axis of picked circles, or the line through 2 points.
   * One picked face gives its center, so two faces attach center to center;
     then fine-tune with the additional offset.
   * Revolute and the other axis joints also accept straight lines: model
     edges, sketch lines, datum lines or a body's origin axes. The line
     becomes the shared axis.
   * You can also pre-select geometry on both components before starting the
     command.
   * By default the frames are *mated* (Z axes opposed, face against face).
     **Reversed** aligns them instead.
   * **Slider** keeps the components on one axis through the center of the
     picks, along their normal (a square face, or its 4 edges, on each side)
     and only lets them translate. Its rotation is fixed once, when the joint
     is defined: the current angle is kept, turned by the least amount that
     lines up the straight sides of the two picks (square or rectangular
     faces / edge loops). It is stored as the yaw of the additional offset.
   * **Additional offset**: gap or rotation in the joint frame of component 1.
   * **Motion**: angle and distance values for joints that are not Fixed.
     They are driven values, not solved ones.
   * **Constraints** (Distance / Parallel / Perpendicular / Angle) are picked
     the same way and work on faces (their normal) and edges, lines or axes
     (their direction), in any combination:
     * Parallel / Perpendicular / Angle: angle between two planes, two lines,
       or a line and a plane (a line parallel to a plane lies along it; a line
       perpendicular to a plane is normal to it).
     * Distance: two planes parallel at the distance (along the normal of
       component 1), two lines parallel at the distance, or a line parallel to
       a plane at the distance from it.
     * The remaining freedoms are shown under Motion (rotation about Z, spin,
       X / Y / Z). They start from the current positions, so the part moves as
       little as possible, and Drag (obey mode) changes them.
     * Joints and constraints can be combined on the same component, e.g. a
       Planar on the XY faces plus a Distance on the XZ faces, or three
       Distances on three perpendicular face pairs.
5. **Update offsets**: recomputes `Offset1` and `Offset2` from the picked
   geometry after you edit parts. Select joints first to update only those;
   with nothing selected it updates every joint in the assembly.
6. **Drag components**: click a component to grab it, move the mouse, click
   again to drop it (Esc cancels; each drop is one undo step).
   * *Obey joints*: the part only moves the way its joint allows and the
     joint values change. Revolute rotates about the axis, Slider slides,
     Cylindrical rotates (Shift slides), Planar moves in the plane (Shift
     rotates), Ball rotates. Fixed joints are locked.
   * *Free*: the part goes where you drag it and the joint's additional
     offset changes to hold it there. Drag slides along the joint face, Ctrl
     moves along the joint normal (gap), Shift rotates about the normal.
   * Components without a joint move in the screen plane. Grounded
     components never move.
7. **Gear couples** (Spur, Internal, Bevel, Worm, Rack & pinion, Belt / chain):
   a couple links the motion values of two existing joints, for example the
   revolute joints holding two gears on their shafts:
   `driven = Phase + k × driver`.
   * Click the driving gear, then the driven one (any face or edge). Their
     revolute / cylindrical / slider joints are found automatically. You can
     also click the joints in the tree.
   * Clicking a circle or cylinder fills its radius as the size. Tooth counts
     work just as well (k = −Size1/Size2 for spur gears). Worm: starts / wheel
     teeth. Rack & pinion: pinion pitch radius in mm (rack travel = r × angle).
   * Phase is chosen on creation so the gears don't jump. Use "Keep current
     positions" after aligning the teeth by hand. "Reverse direction" flips
     the sense of rotation.
   * Gear trains chain (A drives B drives C). Dragging or editing a driven
     gear turns its drivers accordingly.
8. **Solve**: re-places all components. Runs automatically after every
   recompute while the assembly's `AutoSolve` property is on.

## Updating offsets safely

Offsets change in two ways only:

* when you run **Update offsets**, or
* on recompute, for joints whose `AutoUpdate` property is on (off by default)

Each picked element has a signature (type, direction in the part frame, size,
position). On update:

* The element still exists, and has the same type and direction → offsets
  follow it. Size and position may change; that is what feature edits do.
* The element was renamed or lost, or now points to a different kind of
  geometry → the workbench searches for the best matching element. If it
  finds one, it re-links the reference. Status shows *"re-matched"*; please
  verify the result.
* Nothing matches → the previous offsets are **kept**. The joint icon shows
  a warning and `Status` explains why. Edit the joint and pick new geometry.

## Solver

The solver walks a tree outward from the grounded components. When a joint
closes a loop (a second joint on the same component, a four-bar linkage...),
the motion values of the joints on that loop are adjusted, by as little as
possible, until every joint fits. Values of joints linked by gear couples are
not adjusted. If the loop cannot be closed (over-constrained), the values are
left alone and the joint is flagged *Conflict*.

* Joints that move fewer components are changed first: a constraint on the
  last part of a chain does not move the parts before it.
* The joint being edited or dragged keeps its values when the loop can close
  without them (drive the crank of a four-bar and the rest follows).
* In a loop, a joint or constraint takes whichever orientation (mated or
  aligned) the other joints give it and updates its Reversed flag, so the
  order in which joints were created does not matter.
* Holes lined up like a bolt (e.g. a block sliding in a tube, holes in both):
  use **Cylindrical** on the two hole faces (or circle edges). It makes the
  axes coincide and leaves the depth along the hole free. **Revolute** also
  fixes that depth (the picked circles touch), so on hole *faces* of
  different depth it conflicts; on the two circle edges where the parts
  touch it works. **Parallel** only lines up directions, not positions.
* `tests/` holds checks to run with `freecadcmd tests/<file>.py`.
If a cluster has no ground, the first component of its oldest joint stays
where it is.

## Files

* `SimpleAssemblyLib/geometry.py`: frames from elements, signatures,
  re-matching
* `SimpleAssemblyLib/model.py`: assembly, joint, ground and gear couple objects
* `SimpleAssemblyLib/solver.py`: origin-only solver
* `SimpleAssemblyLib/drag.py`: drag math
* `SimpleAssemblyLib/gui_*.py`: commands, task panels (joints, gears, drag), view providers,
  auto-solve observer
