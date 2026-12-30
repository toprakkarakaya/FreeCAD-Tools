"""Headless check of flush pocket offsets, tilt and other-side depth:
FreeCADCmd tests/test_flush_pocket.py"""

import math
import os
import sys

import FreeCAD as App

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from APD import geometry as G  # noqa: E402

V = App.Vector


def spec(**kw):
    s = {"label": "M5 Test", "category": "Test", "profile_name": "M5", "shape": "circle",
         "size": 8.0, "length": 0.0, "size_offset": 0.0, "rotation": 0.0, "depth": 5.0,
         "depth_offset": 0.0, "reversed": False, "chamfer": 0.0, "hole": False,
         "hole_diameter": 5.5, "hole_depth": 5.0, "hole_through_all": True}
    s.update(kw)
    return s


def block(doc):
    """30 x 30 x 20 block with a raised 10 mm ledge over x > 10 (top at z = 30)."""
    body = doc.addObject("PartDesign::Body", "Body")
    box = body.newObject("PartDesign::AdditiveBox", "Block")
    box.Length, box.Width, box.Height = 30, 30, 20
    ledge = body.newObject("PartDesign::AdditiveBox", "Ledge")
    ledge.Length, ledge.Width, ledge.Height = 20, 30, 10
    ledge.Placement.Base = V(10, 0, 20)
    doc.recompute()
    top = next("Face%d" % (i + 1) for i, f in enumerate(ledge.Shape.Faces)
               if abs(f.CenterOfMass.z - 20) < 1e-6 and f.Surface.TypeId == "Part::GeomPlane"
               and abs(f.normalAt(0, 0).z - 1) < 1e-9)
    return body, ledge, top


def make(doc, picks, **kw):
    body, ledge, top = block(doc)
    pts = G.create_points_sketch(body, ledge, top, [(V(*p), None) for p in picks])
    created = G.create_flush_pocket(body, pts, G.sketch_points(pts), spec(**kw))
    doc.recompute()
    last = created[-1]
    assert all(o.isValid() for o in created), [o.getStatusString() for o in created]
    assert last.Shape.isValid()
    return body, created, last.Shape


def inside(shape, p):
    return shape.isInside(V(*p), 1e-7, True)


# plain pocket at (5, 15) on the z = 20 face (left of the ledge)
doc = App.newDocument()
_, created, s = make(doc, [(5, 15, 20)])
assert not inside(s, (5, 15, 18)) and inside(s, (5, 15, 14)) and inside(s, (5, 19.5, 18))
App.closeDocument(doc.Name)

# offset X/Y/Z: pocket moves to (7, 12) and starts 1 mm lower
doc = App.newDocument()
body, created, s = make(doc, [(5, 15, 20)], offset_x=2, offset_y=-3, offset_z=-1)
assert not inside(s, (7, 12, 14.5)) and inside(s, (7, 12, 13.5)), "depth along offset axis"
assert inside(s, (5, 16.5, 19.5)), "material left at the original spot"
assert inside(s, (7, 12, 19.5)), "Z offset leaves the top 1 mm"
# offsets stay parametric: change the property
prof = created[0]
prof.APD_OffsetX = 0
doc.recompute()
assert not inside(body.Shape, (5, 12, 15.5)) and inside(body.Shape, (9.5, 12, 15.5))
parts = G.find_parts(created[1])
r = G.read_spec(parts)
assert abs(r["offset_y"] + 3) < 1e-9 and abs(r["offset_z"] + 1) < 1e-9
App.closeDocument(doc.Name)

# other-side depth: pocket next to the ledge cuts up through the ledge
doc = App.newDocument()
_, created, s = make(doc, [(12, 15, 20)], back_depth=12)
assert not inside(s, (12, 15, 25)) and not inside(s, (12, 15, 17)) and inside(s, (12, 15, 14))
assert getattr(created[1], "SideType", created[1].Type) in ("Two sides", "TwoLengths")
App.closeDocument(doc.Name)

# tilt 30 deg about X: the axis leans, depth measured along it
doc = App.newDocument()
_, created, s = make(doc, [(5, 15, 20)], angle_x=30, depth=6, hole=True)
n = App.Rotation(0, 0, 30).multVec(V(0, 0, 1))
p = V(5, 15, 20) - n * 5  # on the tilted axis, 5 mm deep
assert not inside(s, tuple(p)), "tilted pocket missing on its axis"
q = V(5, 15, 20) - V(0, 0, 5)  # straight down 5 mm: off the tilted axis by 2.5 mm, still inside r=4
assert not inside(s, tuple(q))
assert inside(s, tuple(V(5, 15, 20) - n * 5 + App.Rotation(0, 0, 30).multVec(V(0, 4.5, 0))))
App.closeDocument(doc.Name)

# tilted pockets at several points must share one tilted plane
doc = App.newDocument()
make(doc, [(3, 10, 20), (7, 10, 20)], angle_x=20)   # row along X: same plane after tilt about X
App.closeDocument(doc.Name)
doc = App.newDocument()
try:
    make(doc, [(3, 10, 20), (3, 20, 20)], angle_x=20)
    raise AssertionError("no error for non-coplanar tilted points")
except G.FlushPocketError:
    pass
App.closeDocument(doc.Name)

# edit round trip keeps the unlinked point (no drift from the offset anchor)
doc = App.newDocument()
body, created, s = make(doc, [(5, 15, 20)], offset_x=2)
parts = G.find_parts(created[1])
pts = G.read_profile_points(parts["profile"], parts["source"])
assert len(pts) == 1, pts
App.closeDocument(doc.Name)

# hole through an inclined face: its rim is an ellipse
def inclined(doc, slope=45.0):
    """Block 40 x 30 x 30 whose top slopes down from x = 20, with a vertical hole r 2 at (30, 15)."""
    body = doc.addObject("PartDesign::Body", "Body")
    box = body.newObject("PartDesign::AdditiveBox", "Block")
    box.Length, box.Width, box.Height = 40, 30, 30
    cut = body.newObject("PartDesign::SubtractiveBox", "Slope")
    cut.Length, cut.Width, cut.Height = 80, 40, 40
    cut.Placement = App.Placement(V(20, -5, 30), App.Rotation(V(0, 1, 0), slope))
    hole = body.newObject("PartDesign::SubtractiveCylinder", "Drill")
    hole.Radius, hole.Height = 2, 60
    hole.Placement.Base = V(30, 15, -10)
    doc.recompute()
    faces = hole.Shape.Faces
    top = next("Face%d" % (i + 1) for i, f in enumerate(faces) if f.Surface.TypeId == "Part::GeomPlane"
               and 0.1 < f.normalAt(0, 0).x < 0.99)
    wall = next("Face%d" % (i + 1) for i, f in enumerate(faces) if f.Surface.TypeId == "Part::GeomCylinder")
    return body, hole, top, wall


for slope in (45.0, 26.565):
    doc = App.newDocument()
    body, drill, top, wall = inclined(doc, slope)
    tan = math.tan(math.radians(slope))
    z0 = 30 - 10 * tan  # the hole axis meets the face here
    shape = drill.Shape
    rim = G.snap_element(shape, wall, V(30, 15, z0))  # picking the wall near the top gives the rim
    assert shape.getElement(rim).Curve.TypeId == "Part::GeomEllipse"
    assert G.snap_element(shape, rim) == rim
    # the seam point of a rim stands for the rim, a real corner for itself
    seam = next("Vertex%d" % (i + 1) for i, v in enumerate(shape.Vertexes)
                if v.isSame(shape.getElement(rim).Vertexes[0]))
    assert G.snap_element(shape, seam) == rim
    corner = next("Vertex%d" % (i + 1) for i, v in enumerate(shape.Vertexes) if v.Point.Length < 1e-6)
    assert G.snap_element(shape, corner) == corner
    assert (G.element_position(shape, rim) - V(30, 15, z0)).Length < 1e-6
    far = G.snap_element(shape, wall, V(30, 15, 0))
    n = shape.getElement(top).normalAt(0, 0)
    assert far != rim and G.rim_in_plane(shape, far, V(30, 15, z0), n) == rim

    pl = G.face_placement(drill, top)
    axis = pl.Rotation.inverted().multVec(V(0, 0, 1))
    ax, ay = G.axis_angles(axis)
    n2 = App.Rotation(0, ay, ax).multVec(V(0, 0, 1))
    assert (n2 - axis).Length < 1e-9, (n2, axis)

    sp = spec(size=6.0, depth=3.0, chamfer=0.4, angle_x=round(ax, 4), angle_y=round(ay, 4), offset_x=0.0,
              offset_y=0.0, offset_z=0.0)
    sp["back_depth"] = G.uphill_depth(sp)
    pts = G.create_points_sketch(body, drill, top, [(V(30, 15, z0), (drill, rim))])
    created = G.create_flush_pocket(body, pts, G.sketch_points(pts), sp)
    doc.recompute()
    s = created[-1].Shape
    assert all(o.isValid() for o in created) and s.isValid(), [o.getStatusString() for o in created]
    for a in range(0, 360, 30):
        x, y = math.cos(math.radians(a)), math.sin(math.radians(a))
        seat = (30 + 2.9 * x, 15 + 2.9 * y)
        face_z = 30 - (seat[0] - 20) * tan
        assert not inside(s, (*seat, z0 - 2.9)), a          # head room down to the seat ...
        assert not inside(s, (*seat, face_z - 0.02)), a     # ... from the face, uphill too
        if z0 - 3.1 < face_z:
            assert inside(s, (*seat, z0 - 3.1)), a          # flat seat square to the hole
        wide = (30 + 3.3 * x, 15 + 3.3 * y)
        wide_z = 30 - (wide[0] - 20) * tan
        if wide_z > z0:  # uphill: the lead-in is open to the surface, no groove under it
            assert not inside(s, (*wide, (z0 + wide_z) / 2)), a
    drill.Placement.Base = V(32, 12, -10)  # the pocket follows the hole
    doc.recompute()
    z1 = 30 - 12 * tan
    assert not inside(body.Shape, (32 + 2.5, 12, z1 - 2.5)) and inside(body.Shape, (32 + 2.5, 12, z1 - 3.5))
    App.closeDocument(doc.Name)

# a chamfered pocket cut up through a ledge leaves no undercut in it either
doc = App.newDocument()
_, created, s = make(doc, [(12, 15, 20)], back_depth=12, chamfer=0.5)
assert not inside(s, (12 + 4.3, 15, 20.5)) and not inside(s, (12 + 4.3, 15, 28))
assert inside(s, (12 + 4.3, 15, 19)) and inside(s, (12 + 4.7, 15, 25))
App.closeDocument(doc.Name)

# an edited pocket moves to a face it does not cut, before it in the body
doc = App.newDocument()
body = doc.addObject("PartDesign::Body", "Body")
box = body.newObject("PartDesign::AdditiveBox", "Block")
box.Length, box.Width, box.Height = 40, 30, 20
doc.recompute()
spec = {"label": "", "shape": "hexagon", "size": 10.0, "size_offset": 0.0, "rotation": 0.0, "depth": 5.0,
        "depth_offset": 0.0, "hole": True, "hole_diameter": 6.0, "hole_depth": 5.0, "hole_through_all": True}
top = G.same_element(box.Shape, box.Shape, next(
    "Face%d" % (i + 1) for i, f in enumerate(box.Shape.Faces) if f.normalAt(0, 0).z > 0.9))
source = G.create_points_sketch(body, box, top, [(V(20, 15, 20), None)])
G.build_flush_pocket(body, source, G.sketch_points(source), spec)
doc.recompute()
made = body.Tip.Shape
low = next("Edge%d" % (i + 1) for i, e in enumerate(made.Edges)
           if e.Curve.TypeId == "Part::GeomCircle" and abs(e.Curve.Center.z) < 1e-6)
assert G.same_element(box.Shape, made, low) is None  # this pocket's own hole
under = next("Face%d" % (i + 1) for i, f in enumerate(made.Faces) if f.normalAt(0, 0).z < -0.9)
under = G.same_element(box.Shape, made, under, V(20, 15, 0) + V(8, 0, 0))
parts = G.find_parts(doc.FlushPocket)
source = G.create_points_sketch(body, box, under, [(V(20, 15, 0), None)], box)
G.build_flush_pocket(body, source, G.sketch_points(source), spec, parts)
doc.recompute()
assert all(o.isValid() for o in body.Group) and body.Tip.Shape.isValid()
assert not body.Tip.Shape.isInside(V(24, 15, 2), 1e-6, False)  # socket at the bottom now
assert body.Tip.Shape.isInside(V(24, 15, 18), 1e-6, False)

print("flush pocket tests passed")
