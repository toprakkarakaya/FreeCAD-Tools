# Run: freecadcmd tests/test_constraints.py
import sys, math, random
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD as App, Part
from SimpleAssemblyLib import model, solver, geometry, drag
V = App.Vector

def setup():
    doc = App.newDocument()
    b1 = doc.addObject("Part::Box", "B1"); b2 = doc.addObject("Part::Box", "B2")
    b1.Length, b1.Width, b1.Height = 20, 30, 40
    b2.Length, b2.Width, b2.Height = 10, 15, 25
    doc.recompute()
    asm = model.make_assembly(doc)
    c1, c2 = model.add_component(asm, b1), model.add_component(asm, b2)
    c2.Placement = App.Placement(V(60, 25, 13), App.Rotation(V(1, 2, 3), 37))
    model.make_ground(asm, c1)
    doc.recompute()
    return doc, asm, c1, c2

def world_dir(comp, sub):
    e = geometry.element_shape(comp, sub)
    o, z = geometry.element_frame(e)
    p = comp.Placement
    z = p.Rotation.multVec(z); z.normalize()
    return e, p.multVec(o), z

def make(asm, c1, s1, c2, s2, jtype, **kw):
    j = model.make_joint(asm, jtype)
    for k, v in kw.items(): setattr(j, k, v)
    j.Reference1 = (c1, [s1]); j.Reference2 = (c2, [s2])
    assert j.Proxy.update_offsets(j, force=True)
    before = c2.Placement
    drag.apply_obey(j, True, c2.Placement)   # what the task panel does on lock
    res = solver.solve(asm)
    assert not res.conflicts
    return j, before

def ang(a, b):  # angle between lines (0..90)
    return math.degrees(math.acos(min(1, abs(a.dot(b)))))

def line_dist(p1, d1, p2):
    w = p2 - p1
    return (w - d1 * w.dot(d1)).Length

FACE_Z, FACE_X = "Face6", "Face1"
def zedge(comp):  # an edge parallel to box Z
    sh = geometry.parent_shape(comp, "")
    for i, e in enumerate(sh.Edges, 1):
        d = e.Vertexes[1].Point - e.Vertexes[0].Point
        if abs(d.x) < 1e-9 and abs(d.y) < 1e-9: return "Edge%d" % i
def xedge(comp):
    sh = geometry.parent_shape(comp, "")
    for i, e in enumerate(sh.Edges, 1):
        d = e.Vertexes[1].Point - e.Vertexes[0].Point
        if abs(d.y) < 1e-9 and abs(d.z) < 1e-9: return "Edge%d" % i

def case(name, s1f, s2f, jtype, test, **kw):
    doc, asm, c1, c2 = setup()
    s1, s2 = s1f(c1), s2f(c2)
    j, before = make(asm, c1, s1, c2, s2, jtype, **kw)
    _, o1, z1 = world_dir(c1, s1); _, o2, z2 = world_dir(c2, s2)
    test(o1, z1, o2, z2)
    # idempotent fit: refitting from the solved pose must not move anything
    drag.apply_obey(j, True, c2.Placement)
    assert not solver.solve(asm).moved, name + ": refit moved"
    # fit is an exact inverse on the constraint manifold
    used = model.joint_params(j)
    for p in used: setattr(j, p, getattr(j, p).Value + random.uniform(-40, 40))
    solver.solve(asm); target = c2.Placement
    for p in used: setattr(j, p, 0)
    drag.apply_obey(j, True, target); solver.solve(asm)
    assert c2.Placement.isSame(target, 1e-6), name + ": fit not exact"
    print("OK  %-34s kinds=%s params=%s moved %.2f mm" % (name, model.dir_kinds(j), used,
          (c2.Placement.Base - before.Base).Length))
    App.closeDocument(doc.Name)

F = lambda s: (lambda c: s)
def near(a, b, what=""):
    assert abs(a - b) < 1e-6, "%s: %r != %r" % (what, a, b)

case("Parallel face-face", F(FACE_Z), F(FACE_X), "Parallel", lambda o1, z1, o2, z2: near(ang(z1, z2), 0))
case("Perpendicular face-face", F(FACE_Z), F(FACE_X), "Perpendicular", lambda o1, z1, o2, z2: near(ang(z1, z2), 90))
case("Angle 30 face-face", F(FACE_Z), F(FACE_X), "Angle", lambda o1, z1, o2, z2: near(ang(z1, z2), 30), ConstraintAngle=30)
case("Distance 5 face-face", F(FACE_Z), F(FACE_X), "Distance",
     lambda o1, z1, o2, z2: (near(ang(z1, z2), 0), near((o2 - o1).dot(z1), 5), near(z1.dot(z2), -1)), ConstraintDistance=5)
case("Distance 5 face-face reversed", F(FACE_Z), F(FACE_X), "Distance",
     lambda o1, z1, o2, z2: (near((o2 - o1).dot(z1), 5), near(z1.dot(z2), 1)), ConstraintDistance=5, Reversed=True)
case("Parallel edge-edge", zedge, xedge, "Parallel", lambda o1, z1, o2, z2: near(ang(z1, z2), 0))
case("Perpendicular edge-edge", zedge, xedge, "Perpendicular", lambda o1, z1, o2, z2: near(ang(z1, z2), 90))
case("Angle 40 edge-edge", zedge, xedge, "Angle", lambda o1, z1, o2, z2: near(ang(z1, z2), 40), ConstraintAngle=40)
case("Distance 7 edge-edge", zedge, xedge, "Distance",
     lambda o1, z1, o2, z2: (near(ang(z1, z2), 0), near(line_dist(o1, z1, o2), 7)), ConstraintDistance=7)
case("Parallel face-edge", F(FACE_Z), xedge, "Parallel", lambda o1, z1, o2, z2: near(ang(z1, z2), 90))
case("Parallel edge-face", zedge, F(FACE_X), "Parallel", lambda o1, z1, o2, z2: near(ang(z1, z2), 90))
case("Perpendicular face-edge", F(FACE_Z), xedge, "Perpendicular", lambda o1, z1, o2, z2: near(ang(z1, z2), 0))
case("Angle 25 face-edge (plane-line)", F(FACE_Z), xedge, "Angle", lambda o1, z1, o2, z2: near(ang(z1, z2), 65), ConstraintAngle=25)
case("Distance 4 face-edge", F(FACE_Z), xedge, "Distance",
     lambda o1, z1, o2, z2: (near(ang(z1, z2), 90), near((o2 - o1).dot(z1), 4)), ConstraintDistance=4)
case("Distance 4 edge-face", zedge, F(FACE_X), "Distance",
     lambda o1, z1, o2, z2: (near(ang(z1, z2), 90), near((o1 - o2).dot(z2), 4)), ConstraintDistance=4)
case("Distance 4 edge-face reversed", zedge, F(FACE_X), "Distance",
     lambda o1, z1, o2, z2: near((o1 - o2).dot(z2), 4), ConstraintDistance=4, Reversed=True)
print("ALL OK")
