# Run: freecadcmd tests/test_loops.py
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD as App
from SimpleAssemblyLib import model, solver, geometry, drag
V = App.Vector


def setup():
    doc = App.newDocument()
    b1 = doc.addObject("Part::Box", "B1"); b2 = doc.addObject("Part::Box", "B2")
    b1.Length, b1.Width, b1.Height = 50, 40, 10
    doc.recompute()
    asm = model.make_assembly(doc)
    c1, c2 = model.add_component(asm, b1), model.add_component(asm, b2)
    c2.Placement = App.Placement(V(30, 25, 40), App.Rotation(V(1, 2, 3), 25))
    model.make_ground(asm, c1)
    return doc, asm, c1, c2


def joint(asm, c1, s1, c2, s2, jtype, **kw):
    j = model.make_joint(asm, jtype)
    for k, v in kw.items():
        setattr(j, k, v)
    j.Reference1, j.Reference2 = (c1, [s1]), (c2, [s2])
    assert j.Proxy.update_offsets(j, force=True)
    drag.apply_obey(j, True, c2.Placement)  # as the task panel does
    return j


def bb(c):
    return c.Shape.BoundBox if hasattr(c, "Shape") else None


def world_bb(comp):
    sh = geometry.parent_shape(comp, "").copy()
    sh.Placement = comp.Placement
    return sh.BoundBox


def near(a, b, what):
    assert abs(a - b) < 1e-6, "{}: {} != {}".format(what, a, b)


# Planar on the XY faces + Distance on the XZ faces (the reported case)
doc, asm, c1, c2 = setup()
pl = joint(asm, c1, "Face6", c2, "Face5", "Planar")       # B2 bottom on B1 top
res = solver.solve(asm)
d = joint(asm, c1, "Face3", c2, "Face3", "Distance", ConstraintDistance=5, Reversed=True)  # y=0 faces 5 apart
res = solver.solve(asm)
b = world_bb(c2)
assert not res.conflicts, res.conflicts
near(b.ZMin, 10, "planar keeps B2 on B1")
near(b.YMin, -5, "distance on the XZ faces")
x_before = b.XMin
d.ConstraintDistance = 12
res = solver.solve(asm)
b = world_bb(c2)
near(b.YMin, -12, "distance edited")
near(b.XMin, x_before, "X stays (minimal change)")
near(b.ZMin, 10, "still on top")
assert not solver.solve(asm).moved, "second solve must be stable"
print("OK planar + distance; planar values", [round(getattr(pl, p).Value, 4) for p in model.joint_params(pl)])

# Drag (obey) the part: it may only slide along X now
drag.apply_obey(pl, True, App.Placement(c2.Placement.Base + V(7, 9, 0), c2.Placement.Rotation))
solver.solve(asm, moved_joint=pl)
b = world_bb(c2)
near(b.YMin, -12, "drag keeps distance"); near(b.XMin, x_before + 7, "drag slides along X")
print("OK drag obeys both")
App.closeDocument(doc.Name)

# Same-direction faces left mated: the part has to turn half way round, and it does
doc, asm, c1, c2 = setup()
joint(asm, c1, "Face6", c2, "Face5", "Planar")
solver.solve(asm)
joint(asm, c1, "Face3", c2, "Face3", "Distance", ConstraintDistance=5)
res = solver.solve(asm)
assert not res.conflicts, res.conflicts
near(world_bb(c2).ZMin, 10, "turned part still on top")
print("OK mated same-direction faces")
App.closeDocument(doc.Name)

# Three distances fix the part completely
doc, asm, c1, c2 = setup()
joint(asm, c1, "Face6", c2, "Face5", "Distance", ConstraintDistance=2)
joint(asm, c1, "Face3", c2, "Face3", "Distance", ConstraintDistance=4, Reversed=True)
joint(asm, c1, "Face1", c2, "Face1", "Distance", ConstraintDistance=6, Reversed=True)
res = solver.solve(asm)
b = world_bb(c2)
assert not res.conflicts
near(b.ZMin, 12, "z"); near(b.YMin, -4, "y"); near(b.XMin, -6, "x")
print("OK three distances")
App.closeDocument(doc.Name)

# Over-constrained: Fixed + Distance that disagrees -> conflict, Fixed wins, values untouched
doc, asm, c1, c2 = setup()
joint(asm, c1, "Face6", c2, "Face5", "Fixed")
solver.solve(asm)
p0 = c2.Placement
d = joint(asm, c1, "Face6", c2, "Face5", "Distance", ConstraintDistance=3)
res = solver.solve(asm)
assert res.conflicts == [d] and c2.Placement.isSame(p0, 1e-9), res.conflicts
print("OK over-constrained conflict")
print("ALL OK")
