"""Headless check of the align tool: FreeCADCmd tests/test_align.py"""

import os
import sys

import FreeCAD as App

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from APD import align as A  # noqa: E402
from APD.align import _perp  # noqa: E402
import Part  # noqa: E402

V = App.Vector


def box_body(doc, name, size, pl):
    body = doc.addObject("PartDesign::Body", name)
    box = body.newObject("PartDesign::AdditiveBox", name + "Box")
    box.Length = box.Width = box.Height = size
    body.Placement = pl
    return body, box


def face_by_normal(root, sub_prefix, shape, n):
    for i, f in enumerate(shape.Faces):
        if f.Surface.TypeId == "Part::GeomPlane" and (f.normalAt(0, 0) - n).Length < 1e-9:
            return sub_prefix + "Face%d" % (i + 1)
    raise AssertionError("no face with normal %s" % n)


def frame(root, sub):
    e = A.element(A.element_shape(root, sub))
    return e["point"], e["plane"] if e["plane"] is not None else e["line"]


def check_on(root1, sub1, root2, sub2, opposite=True, gap=0.0):
    p1, n1 = frame(root1, sub1)
    p2, n2 = frame(root2, sub2)
    assert (n1 + n2 if opposite else n1 - n2).Length < 1e-6, (n1, n2)
    assert (p1 - (p2 + n2 * gap)).Length < 1e-6, (p1, p2)


def align(doc, root1, sub1, root2, sub2, index=0, **kw):
    obj, path = A.candidates(root1, sub1)[index]
    kw.setdefault("centers", True)
    move = A.transform(A.element_shape(root1, sub1), A.element_shape(root2, sub2), **kw)
    binders = A.apply(root1, path, obj, move)
    doc.recompute()
    return obj, binders


doc = App.newDocument()
target, tbox = box_body(doc, "Target", 20, App.Placement(V(0, 0, 0), App.Rotation(10, 20, 30)))
doc.recompute()
t_top = face_by_normal(target, "TargetBox.", tbox.Shape, V(0, 0, 1))  # body-local normal

# 1. plain body, tilted target, opposed with gap and spin
mover, mbox = box_body(doc, "Mover", 10, App.Placement(V(50, 0, 0), App.Rotation()))
doc.recompute()
m_bottom = face_by_normal(mover, "MoverBox.", mbox.Shape, V(0, 0, -1))
obj, _ = align(doc, mover, m_bottom, target, t_top, gap=1.5, angle=30)
assert obj == mover
check_on(mover, m_bottom, target, t_top, gap=1.5)

# 2. top-level SubShapeBinder of the mover's side face, aligned flush with the target top
binder = doc.addObject("PartDesign::SubShapeBinder", "Binder")
binder.Support = [(mover, ("MoverBox.Face1",))]
doc.recompute()
assert [o for o, _ in A.candidates(binder, "Face1")] == [binder]
align(doc, binder, "Face1", target, t_top, facing="same")
check_on(binder, "Face1", target, t_top, opposite=False)

# 3. body holding a box and a binder of the target: moving the body moves the binder too
holder, hbox = box_body(doc, "Holder", 8, App.Placement(V(0, 80, 0), App.Rotation()))
hb = holder.newObject("PartDesign::SubShapeBinder", "HolderBinder")
hb.Support = [(target, (t_top,))]
doc.recompute()
h_bottom = face_by_normal(holder, "HolderBox.", hbox.Shape, V(0, 0, -1))


def relation():
    """Binder face center in the holder box frame (must not change)."""
    part = holder.getParentGeoFeatureGroup()
    root, sub = (part, "Holder.") if part else (holder, "")
    c = A.element_shape(root, sub + "HolderBinder.Face1").CenterOfMass
    return holder.getGlobalPlacement().inverse().multVec(c)


before = relation()
obj, binders = align(doc, holder, h_bottom, target, t_top, gap=3)
assert obj == holder and binders == [hb], binders
check_on(holder, h_bottom, target, t_top, gap=3)
assert (relation() - before).Length < 1e-6, (relation(), before)

# 4. same, but picking the binder's face inside the body: the body moves (outermost)
cands = [o for o, _ in A.candidates(holder, "HolderBinder.Face1")]
assert cands == [holder, hb], cands
before = relation()
align(doc, holder, "HolderBinder.Face1", target, t_top, angle=45)
check_on(holder, "HolderBinder.Face1", target, t_top)
assert (relation() - before).Length < 1e-6
# ... or only the binder
align(doc, holder, "HolderBinder.Face1", mover, m_bottom, index=1, facing="same")
check_on(holder, "HolderBinder.Face1", mover, m_bottom, opposite=False)

# 5. body inside an App::Part, frozen binder, moving the Part
part = doc.addObject("App::Part", "Assembly")
part.Placement = App.Placement(V(-40, 0, 5), App.Rotation(0, 0, 25))
part.addObject(holder)
hb.BindMode = "Frozen"
doc.recompute()
sub = "Holder." + h_bottom
assert [o for o, _ in A.candidates(part, sub)] == [part, holder]
before = relation()
obj, binders = align(doc, part, sub, target, t_top)
assert obj == part and binders == [hb]
check_on(part, sub, target, t_top)
assert (relation() - before).Length < 1e-6

# 6. cylinders: axis onto axis
shaft = doc.addObject("PartDesign::Body", "Shaft")
cyl = shaft.newObject("PartDesign::AdditiveCylinder", "Cyl")
cyl.Radius, cyl.Height = 3, 20
shaft.Placement = App.Placement(V(0, -50, 0), App.Rotation(0, 90, 0))
hole_body = doc.addObject("PartDesign::Body", "HoleBody")
hb_box = hole_body.newObject("PartDesign::AdditiveBox", "HB")
hb_box.Length = hb_box.Width = hb_box.Height = 20
hole = hole_body.newObject("PartDesign::SubtractiveCylinder", "Hole")
hole.Radius, hole.Height = 3, 20
hole.Placement.Base = V(10, 10, 0)
doc.recompute()


def cyl_face(body, feat):
    return "%s.Face%d" % (feat.Name, next(i + 1 for i, f in enumerate(feat.Shape.Faces)
                                          if f.Surface.TypeId == "Part::GeomCylinder"))


s_face, h_face = cyl_face(shaft, cyl), cyl_face(hole_body, hole)
align(doc, shaft, s_face, hole_body, h_face, facing="same")
p1, n1 = frame(shaft, s_face)
p2, n2 = frame(hole_body, h_face)
assert abs(abs(n1.dot(n2)) - 1) < 1e-9 and (p1 - p2).Length < 1e-6
App.closeDocument(doc.Name)


def global_vertex(box, local):
    i = next(i for i, v in enumerate(box.Shape.Vertexes) if (v.Point - local).Length < 1e-9)
    return "%s.Vertex%d" % (box.Name, i + 1)


def edge_along(box, a, b):
    i = next(i for i, e in enumerate(box.Shape.Edges)
             if {tuple(v.Point) for v in e.Vertexes} == {tuple(a), tuple(b)})
    return "%s.Edge%d" % (box.Name, i + 1)


def two_boxes():
    d = App.newDocument()
    c, cb = box_body(d, "C", 30, App.Placement(V(5, -7, 3), App.Rotation(15, -10, 20)))
    b, bb = box_body(d, "B", 10, App.Placement(V(60, 20, 10), App.Rotation(40, 25, -35)))
    d.recompute()
    return d, c, cb, b, bb


# 7. three plane alignments put a tilted box into place, each keeping the earlier ones
doc, corner, cbox, block, bbox = two_boxes()
pairs = [(face_by_normal(block, "BBox.", bbox.Shape, -n), face_by_normal(corner, "CBox.", cbox.Shape, n))
         for n in (V(0, 0, 1), V(1, 0, 0), V(0, 1, 0))]
for i, (bf, cf) in enumerate(pairs):
    move = A.transform(A.element_shape(block, bf), A.element_shape(corner, cf))
    A.apply(block, "", block, move)
    doc.recompute()
    for bf2, cf2 in pairs[:i + 1]:  # this and all earlier pairs are on each other
        p1, n1 = frame(block, bf2)
        p2, n2 = frame(corner, cf2)
        assert (n1 + n2).Length < 1e-6, (i, n1, n2)
        assert abs((p1 - p2).dot(n2)) < 1e-6, (i, (p1 - p2).dot(n2))
rel = corner.Placement.inverse().multiply(block.Placement)
assert rel.Rotation.isSame(App.Rotation(), 1e-9), rel
assert (rel.Base - V(30, 30, 30)).Length < 1e-6, rel.Base
App.closeDocument(doc.Name)


def moved(m, t, **kw):
    """Align element m of a fresh tilted box onto element t of another one."""
    d, c, cb, b, bb = two_boxes()
    m, t = m(b, bb), t(c, cb)
    move = A.transform(A.element_shape(b, m), A.element_shape(c, t), **kw)
    A.apply(b, "", b, move)
    d.recompute()
    out = move, A.element(A.element_shape(b, m)), A.element(A.element_shape(c, t))
    App.closeDocument(d.Name)
    return out


def no_turn(move):
    return move.Rotation.isSame(App.Rotation(), 1e-12)


# 8. vertex onto vertex: pure translation
move, m, t = moved(lambda b, bb: global_vertex(bb, V(0, 0, 0)), lambda c, cb: global_vertex(cb, V(30, 30, 30)))
assert no_turn(move) and (m["point"] - t["point"]).Length < 1e-6

# 9. vertex onto a face: moves only along the face normal (plus the gap)
move, m, t = moved(lambda b, bb: global_vertex(bb, V(0, 0, 0)),
                   lambda c, cb: face_by_normal(c, "CBox.", cb.Shape, V(0, 0, 1)), gap=2)
assert no_turn(move) and move.Base.cross(t["plane"]).Length < 1e-9
assert abs((m["point"] - t["point"]).dot(t["plane"]) - 2) < 1e-6

# 10. edge onto edge: shortest turn, moves only across the line; with centers, midpoints meet
for centers in (False, True):
    move, m, t = moved(lambda b, bb: edge_along(bb, V(0, 0, 0), V(10, 0, 0)),
                       lambda c, cb: edge_along(cb, V(0, 0, 30), V(0, 30, 30)), centers=centers)
    off = m["point"] - t["point"]
    assert m["line"].cross(t["line"]).Length < 1e-9 and off.cross(t["line"]).Length < 1e-6, off
    assert (off.Length < 1e-6) == centers, off

# 11. edge into a face; face through a vertex (no turn)
move, m, t = moved(lambda b, bb: edge_along(bb, V(0, 0, 0), V(0, 0, 10)),
                   lambda c, cb: face_by_normal(c, "CBox.", cb.Shape, V(1, 0, 0)))
assert abs(m["line"].dot(t["plane"])) < 1e-9 and abs((m["point"] - t["point"]).dot(t["plane"])) < 1e-6
move, m, t = moved(lambda b, bb: face_by_normal(b, "BBox.", bb.Shape, V(0, 1, 0)),
                   lambda c, cb: global_vertex(cb, V(30, 0, 0)))
assert no_turn(move) and abs((t["point"] - m["point"]).dot(m["plane"])) < 1e-6

# 12. circular edge onto a cylinder axis
doc = App.newDocument()
rod = doc.addObject("PartDesign::Body", "Rod")
rc = rod.newObject("PartDesign::AdditiveCylinder", "RC")
rc.Radius, rc.Height = 2, 8
rod.Placement = App.Placement(V(30, 5, 2), App.Rotation(30, 60, 0))
tube = doc.addObject("PartDesign::Body", "Tube")
tc = tube.newObject("PartDesign::AdditiveCylinder", "TC")
tc.Radius, tc.Height = 5, 20
doc.recompute()
circle = next("RC.Edge%d" % (i + 1) for i, e in enumerate(rc.Shape.Edges) if isinstance(e.Curve, Part.Circle))
move = A.transform(A.element_shape(rod, circle), A.element_shape(tube, cyl_face(tube, tc)))
A.apply(rod, "", rod, move)
doc.recompute()
m, t = A.element(A.element_shape(rod, circle)), A.element(A.element_shape(tube, cyl_face(tube, tc)))
assert m["line"].cross(t["line"]).Length < 1e-9 and _perp(m["point"] - t["point"], t["line"]).Length < 1e-6
App.closeDocument(doc.Name)

print("align tests passed")
