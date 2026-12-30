# Run: freecadcmd tests/test_audit.py
"""Audit of multi-joint assemblies: joints that close loops, in every order."""
import itertools
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD as App
from SimpleAssemblyLib import drag, geometry, model, solver

V = App.Vector
FAILS = []


def check(cond, what):
    if not cond:
        FAILS.append(what)
        print("FAIL", what)


def near(a, b, what, tol=1e-6):
    check(abs(a - b) < tol, "{}: {:.6f} != {:.6f}".format(what, a, b))


def new_doc(*sizes):
    doc = App.newDocument()
    asm = model.make_assembly(doc)
    comps = []
    for i, (l, w, h) in enumerate(sizes):
        b = doc.addObject("Part::Box", "B%d" % i)
        b.Length, b.Width, b.Height = l, w, h
        doc.recompute()
        c = model.add_component(asm, b)
        c.Placement = App.Placement(V(37 * i, 23 * i, 41 * i), App.Rotation(V(1, 2, 3), 13 * i))
        comps.append(c)
    return doc, asm, comps


def joint(asm, c1, s1, c2, s2, jtype, **kw):
    j = model.make_joint(asm, jtype)
    for k, v in kw.items():
        setattr(j, k, v)
    j.Reference1, j.Reference2 = (c1, [s1]), (c2, [s2])
    check(j.Proxy.update_offsets(j, force=True), "offsets of " + j.Label)
    drag.apply_obey(j, True, c2.Placement)  # constraints start from the current positions
    return j


def bbox(comp):
    sh = geometry.parent_shape(comp, "").copy()
    sh.Placement = comp.Placement
    return sh.BoundBox


def stable(asm, what):
    vals = {j.Name: [getattr(j, p).Value for p in model.ALL_PARAMS] for j in model.joints(asm)}
    res = solver.solve(asm)
    check(not res.moved, what + ": second solve moved " + str([c.Label for c in res.moved]))
    for j in model.joints(asm):
        check(vals[j.Name] == [getattr(j, p).Value for p in model.ALL_PARAMS], what + ": values drift " + j.Label)


def edge_at(comp, x, y):
    """Vertical box edge at local (x, y)."""
    for i, e in enumerate(geometry.parent_shape(comp, "").Edges, 1):
        a, b = e.Vertexes[0].Point, e.Vertexes[1].Point
        if abs(a.x - x) + abs(a.y - y) + abs(b.x - x) + abs(b.y - y) < 1e-9:
            return "Edge%d" % i


# 1. Planar + two Distances, every creation order, loop Distances created with the wrong Reversed
SPECS = [("Planar", "Face6", "Face5", {}), ("Distance", "Face3", "Face3", {"ConstraintDistance": 4}),
         ("Distance", "Face1", "Face1", {"ConstraintDistance": 6})]
for order in itertools.permutations(range(3)):
    doc, asm, (b1, b2) = new_doc((50, 40, 10), (10, 15, 25))
    model.make_ground(asm, b1)
    for k, i in enumerate(order):
        jtype, s1, s2, kw = SPECS[i]
        if jtype == "Distance":
            kw = dict(kw, Reversed=(k == 0))  # the first joint places the part: it decides the side
        joint(asm, b1, s1, b2, s2, jtype, **kw)
        solver.solve(asm)
    res = solver.solve(asm)
    tag = "order " + str(order)
    check(not res.conflicts, tag + ": conflicts " + str([j.Label for j in res.conflicts]))
    bb = bbox(b2)
    near(bb.ZMin, 10, tag + " on top")
    near(bb.YMin, -4, tag + " y distance")
    near(bb.XMin, -6, tag + " x distance")
    stable(asm, tag)
    if order == (0, 1, 2):
        # 2. a consistent redundant constraint is fine, an inconsistent one is a conflict
        joint(asm, b1, "Face3", b2, "Face3", "Parallel")
        check(not solver.solve(asm).conflicts, "redundant Parallel conflicts")
        p0 = b2.Placement
        bad = joint(asm, b1, "Face3", b2, "Face3", "Distance", ConstraintDistance=9, Reversed=True)
        res = solver.solve(asm)
        check(res.conflicts == [bad], "inconsistent Distance not flagged")
        check(b2.Placement.isSame(p0, 1e-9), "inconsistent Distance moved the part")
        doc.removeObject(bad.Name)
        # 3. drag a fully constrained part: it cannot move
        drag.apply_obey(model.joints(asm)[0], True, App.Placement(p0.Base + V(5, 5, 5), p0.Rotation))
        solver.solve(asm, moved_joint=model.joints(asm)[0])
        check(b2.Placement.isSame(p0, 1e-6), "fully constrained part moved by drag")
        # 4. save and reopen: nothing moves
        path = os.path.join(tempfile.mkdtemp(), "audit.FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        doc = App.openDocument(path)
        asm = model.assemblies(doc)[0]
        stable(asm, "reopened")
    App.closeDocument(doc.Name)
print("\nchecked 1-4: orders, redundancy, conflicts, drag, reopen")

# 5. Chain: a constraint on the last part does not move the middle one
doc, asm, (b1, b2, b3) = new_doc((50, 40, 10), (30, 30, 10), (10, 10, 10))
model.make_ground(asm, b1)
joint(asm, b1, "Face6", b2, "Face5", "Planar")
joint(asm, b2, "Face6", b3, "Face5", "Planar")
solver.solve(asm)
p2 = b2.Placement
joint(asm, b1, "Face3", b3, "Face3", "Distance", ConstraintDistance=2, Reversed=True)
res = solver.solve(asm)
check(not res.conflicts, "chain conflicts")
near(bbox(b3).YMin, -2, "chain distance")
check(b2.Placement.isSame(p2, 1e-6), "chain moved the middle part")
stable(asm, "chain")
App.closeDocument(doc.Name)
print("checked 5: chain")

# 6. Revolute + Angle, Slider + Distance
doc, asm, (b1, b2) = new_doc((50, 40, 10), (20, 5, 10))
model.make_ground(asm, b1)
joint(asm, b1, edge_at(b1, 0, 0), b2, edge_at(b2, 0, 0), "Revolute")
solver.solve(asm)
joint(asm, b1, "Face3", b2, "Face3", "Angle", ConstraintAngle=30)
res = solver.solve(asm)
check(not res.conflicts, "revolute + angle conflicts")
n1 = b1.Placement.Rotation.multVec(V(0, -1, 0))
n2 = b2.Placement.Rotation.multVec(V(0, -1, 0))
import math
near(math.degrees(math.acos(min(1, abs(n1.dot(n2))))), 30, "revolute + angle")
stable(asm, "revolute + angle")
App.closeDocument(doc.Name)

doc, asm, (b1, b2) = new_doc((50, 40, 10), (10, 10, 10))
model.make_ground(asm, b1)
edges = geometry.parent_shape(b1, "").Edges
xe = next("Edge%d" % i for i, e in enumerate(edges, 1)
          if abs((e.Vertexes[1].Point - e.Vertexes[0].Point).normalize().x) > 0.99)
xe2 = next("Edge%d" % i for i, e in enumerate(geometry.parent_shape(b2, "").Edges, 1)
           if abs((e.Vertexes[1].Point - e.Vertexes[0].Point).normalize().x) > 0.99)
joint(asm, b1, xe, b2, xe2, "Slider")
solver.solve(asm)
p0 = b2.Placement
joint(asm, b1, "Face1", b2, "Face1", "Distance", ConstraintDistance=7, Reversed=True)
res = solver.solve(asm)
check(not res.conflicts, "slider + distance conflicts")
face1 = b2.Placement.multVec(geometry.element_frame(geometry.element_shape(b2, "Face1"))[0])
near(face1.x, -7, "slider + distance")
check(b2.Placement.Rotation.isSame(p0.Rotation, 1e-6), "slider + distance turned the part")
stable(asm, "slider + distance")
App.closeDocument(doc.Name)
print("checked 6: revolute + angle, slider + distance")

# 7. Four-bar linkage of revolute joints; driving the crank keeps the crank value
doc, asm, (g, crank, coupler, rocker) = new_doc((100, 10, 5), (30, 2, 5), (100, 2, 5), (40, 2, 5))
model.make_ground(asm, g)
j1 = joint(asm, g, edge_at(g, 0, 0), crank, edge_at(crank, 0, 0), "Revolute", Reversed=True)
j2 = joint(asm, crank, edge_at(crank, 30, 0), coupler, edge_at(coupler, 0, 0), "Revolute", Reversed=True)
j3 = joint(asm, coupler, edge_at(coupler, 100, 0), rocker, edge_at(rocker, 40, 0), "Revolute", Reversed=True)
j4 = joint(asm, rocker, edge_at(rocker, 0, 0), g, edge_at(g, 100, 0), "Revolute", Reversed=True)
j1.Angle = 60
res = solver.solve(asm)
check(not res.conflicts, "four-bar does not close")
for angle in (60, 90, 135, 200, 300):
    j1.Angle = angle
    res = solver.solve(asm, moved_joint=j1)
    check(not res.conflicts, "four-bar conflicts at crank %d" % angle)
    near(j1.Angle.Value, angle, "crank value kept at %d" % angle)
    tip = crank.Placement.multVec(V(30, 0, 0))
    near((coupler.Placement.multVec(V(0, 0, 0)) - tip).Length, 0, "crank-coupler pin at %d" % angle, 1e-4)
    near((rocker.Placement.multVec(V(40, 0, 0)) - coupler.Placement.multVec(V(100, 0, 0))).Length, 0,
         "coupler-rocker pin at %d" % angle, 1e-4)
stable(asm, "four-bar")
App.closeDocument(doc.Name)
print("checked 7: four-bar")

# 8. No ground: the first component of the oldest joint stays
doc, asm, (b1, b2) = new_doc((50, 40, 10), (10, 15, 25))
p1 = b1.Placement
joint(asm, b1, "Face6", b2, "Face5", "Planar")
joint(asm, b1, "Face3", b2, "Face3", "Distance", ConstraintDistance=3)
res = solver.solve(asm)
check(not res.conflicts and b1.Placement.isSame(p1, 1e-12), "floating cluster")
stable(asm, "floating")
App.closeDocument(doc.Name)
print("checked 8: no ground")

# 9. Speed: a stack of 8 parts, each on Planar + Distance to the base
sizes = [(200, 200, 10)] + [(10, 10, 10)] * 8
doc, asm, comps = new_doc(*sizes)
model.make_ground(asm, comps[0])
for k, c in enumerate(comps[1:]):
    joint(asm, comps[0], "Face6", c, "Face5", "Planar")
    joint(asm, comps[0], "Face3", c, "Face3", "Distance", ConstraintDistance=-20 * k - 5, Reversed=True)
t = time.time()
res = solver.solve(asm)
dt = time.time() - t
check(not res.conflicts, "stack conflicts")
check(dt < 2.0, "stack solve took %.2f s" % dt)
t = time.time()
solver.solve(asm)
print("checked 9: 8-part stack solves in %.3f s, re-solve %.3f s" % (dt, time.time() - t))
App.closeDocument(doc.Name)

# 10. Slider on square faces: rotation fixed at definition, straight sides lined up
for turn, want in ((7, 0), (50, 90), (-100, -90)):
    doc, asm, (b1, b2) = new_doc((20, 20, 5), (10, 10, 50))
    model.make_ground(asm, b1)
    b2.Placement = App.Placement(V(30, 12, 40), App.Rotation(V(0, 0, 1), turn))
    j = model.make_joint(asm, "Slider")
    j.Reference1, j.Reference2 = (b1, ["Face6"]), (b2, ["Face5"])
    j.Proxy.update_offsets(j, force=True)
    model.define_rotation(j)  # as the task panel does when both sides are locked
    drag.apply_obey(j, True, b2.Placement)
    res = solver.solve(asm)
    x = b2.Placement.Rotation.multVec(V(1, 0, 0))
    check(not res.conflicts, "slider conflicts")
    near(math.degrees(math.atan2(x.y, x.x)), want, "slider sides lined up from %d" % turn)
    c = b2.Placement.multVec(V(5, 5, 0))
    near(c.x, 10, "slider centered x"); near(c.y, 10, "slider centered y"); near(c.z, 40, "slider height kept")
    stable(asm, "slider")
    App.closeDocument(doc.Name)
print("checked 10: slider rotation")

# 11. Bolted block in a square tube: Slider + Cylindrical / Revolute on holes whose axes point the same way
import Part
for jtype, pick in (("Cylindrical", "faces"), ("Cylindrical", "edges"), ("Revolute", "edges")):
    doc = App.newDocument()
    asm = model.make_assembly(doc)
    tube = Part.makeBox(200, 20, 20).cut(Part.makeBox(200, 16, 16, V(0, 2, 2)))
    block = Part.makeBox(80, 16, 16)
    for x in (10, 30, 50, 70):
        tube = tube.cut(Part.makeCylinder(2.5, 30, V(100 + x, 10, -5)))
        block = block.cut(Part.makeCylinder(2.5, 6, V(x, 8, 10)))
    comps = []
    for name, sh in (("Bar", tube), ("Block", block)):
        f = doc.addObject("Part::Feature", name)
        f.Shape = sh.removeSplitter()
        comps.append(model.add_component(asm, f))
    bar, blk = comps
    blk.Placement = App.Placement(V(20, 60, 30), App.Rotation(V(0, 0, 1), 4))
    model.make_ground(asm, bar)
    doc.recompute()

    def faces(c, kind, pred):
        return ["Face%d" % i for i, f in enumerate(geometry.parent_shape(c, "").Faces, 1)
                if f.Surface.TypeId == kind and pred(f)]

    def circle(c, x, z):
        return ["Edge%d" % i for i, e in enumerate(geometry.parent_shape(c, "").Edges, 1)
                if e.Curve.TypeId == "Part::GeomCircle" and abs(e.Curve.Center.x - x) < 1e-6
                and abs(e.Curve.Center.z - z) < 1e-6]

    end = lambda c: faces(c, "Part::GeomPlane", lambda f: abs(f.CenterOfMass.x) < 1e-9)[0]
    s = model.make_joint(asm, "Slider")
    s.Reversed = True
    s.Reference1, s.Reference2 = (bar, [end(bar)]), (blk, [end(blk)])
    s.Proxy.update_offsets(s, force=True)
    model.define_rotation(s)
    drag.apply_obey(s, True, blk.Placement)
    solver.solve(asm)
    if pick == "faces":
        hb = faces(bar, "Part::GeomCylinder", lambda f: abs(f.Surface.Center.x - 130) < 1e-6 and f.CenterOfMass.z > 10)[0]
        hk = faces(blk, "Part::GeomCylinder", lambda f: abs(f.Surface.Center.x - 30) < 1e-6)[0]
    else:
        hb, hk = circle(bar, 130, 18)[0], circle(blk, 30, 16)[0]
    j = joint(asm, bar, hb, blk, hk, jtype)
    res = solver.solve(asm, moved_joint=j)
    tag = "bolted block %s on hole %s" % (jtype, pick)
    check(not res.conflicts, tag + ": conflict")
    c = blk.Placement.multVec(V(30, 8, 16))
    near(c.x, 130, tag + " x"); near(c.y, 10, tag + " y"); near(c.z, 18, tag + " z")
    stable(asm, tag)
    App.closeDocument(doc.Name)
print("checked 11: bolted block in tube")

print("ALL OK" if not FAILS else "{} FAILURES".format(len(FAILS)))
