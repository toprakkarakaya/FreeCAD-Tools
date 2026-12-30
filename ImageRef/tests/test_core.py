# Run: freecadcmd -c "exec(open('tests/test_core.py').read())"   (from the ImageRef folder)
import os, sys
sys.path.insert(0, os.getcwd())
import FreeCAD as App
import Part
from ImageRefLib import core

V = App.Vector


def close(a, b, tol=1e-6):
    return (a - b).Length < tol if isinstance(a, App.Vector) else abs(a - b) < tol


# face_frame: top face of a box rotated about Z, centred, normal +Z, extent = face size
box = Part.makeBox(40, 20, 5)
box.Placement = App.Placement(V(10, 0, 0), App.Rotation(V(0, 0, 1), 30))
top = [f for f in box.Faces if close(f.normalAt(0, 0), V(0, 0, 1))][0]
gpl, w, h = core.face_frame(top)
assert close(gpl.Base, top.CenterOfMass), gpl
assert close(gpl.Rotation.multVec(V(0, 0, 1)), V(0, 0, 1))
assert sorted((round(w, 6), round(h, 6))) == [20, 40], (w, h)
# reversed (bottom) face points down
bottom = [f for f in box.Faces if close(f.normalAt(0, 0), V(0, 0, -1))][0]
assert close(core.face_frame(bottom)[0].Rotation.multVec(V(0, 0, 1)), V(0, 0, -1))
# curved face: image sits tangent on the outside of a cylinder
cyl = Part.makeCylinder(10, 30).Faces[0]
gpl, w, h = core.face_frame(cyl)
n = gpl.Rotation.multVec(V(0, 0, 1))
radial = V(gpl.Base.x, gpl.Base.y, 0)
assert close(radial.Length, 10, 1e-3) and n.dot(radial) > 0, (gpl, n)

# fit keeps ratio and the limiting side
assert core.fit(0.5, 100, 100) == (100, 50)
assert core.fit(2.0, 100, 100) == (50, 100)

# lift moves along local normal
pl = App.Placement(V(1, 2, 3), App.Rotation(V(1, 0, 0), 90))
assert close(core.lift(pl, 2).Base, V(1, 0, 3))

# scale_about keeps the anchor fixed in image coordinates
pl = App.Placement(V(10, 10, 0), App.Rotation(V(0, 0, 1), 45))
anchor = V(0, 0, 0)
local_before = pl.inverse().multVec(anchor)
new, x, y = core.scale_about(pl, 100, 50, anchor, 2.0)
assert (x, y) == (200, 100)
assert close(new.inverse().multVec(anchor), local_before * 2)  # same relative spot, scaled
assert close(core.scale_about(pl, 100, 50, pl.Base, 3.0)[0].Base, pl.Base)

# ray_plane
pl = App.Placement(V(0, 0, 5), App.Rotation())
assert close(core.ray_plane(V(1, 2, 10), V(0, 0, -1), pl), V(1, 2, 5))
assert core.ray_plane(V(0, 0, 10), V(1, 0, 0), pl) is None

# keep_aspect: right edge tab dragged out -> width drives, height grows about the centre
t, s = core.keep_aspect((0, 0, 0), (10, 5, 1), (5, 0, 0), (15, 5, 1), 0.5)
assert close(s[0], 15) and close(s[1], 7.5) and close(t[0], 5) and close(t[1], 0), (t, s)
# top-right corner dragged out non-uniformly -> bottom-left corner stays fixed
t, s = core.keep_aspect((0, 0, 0), (10, 5, 1), (4, 1, 0), (14, 6, 1), 0.5)
assert close(s[0], 14) and close(s[1], 7), s
assert close(t[0] - s[0], -10) and close(t[1] - s[1], -5), (t, s)
# bottom-left corner dragged in -> top-right corner stays fixed
t, s = core.keep_aspect((0, 0, 0), (10, 5, 1), (2, 1, 0), (8, 4, 1), 0.5)
assert close(t[0] + s[0], 10) and close(t[1] + s[1], 5) and close(s[1] / s[0], 0.5), (t, s)

# plane_axes: level plane -> X/Y; upright front plane -> X/Z; any plane -> right-handed with n
assert close(core.plane_axes(V(0, 0, 1))[0], V(1, 0, 0)) and close(core.plane_axes(V(0, 0, 1))[1], V(0, 1, 0))
h, v = core.plane_axes(V(0, -1, 0))
assert close(h, V(1, 0, 0)) and close(v, V(0, 0, 1)), (h, v)
for n in (V(1, 0, 0), V(1, 2, 3), V(0, 0, -1)):
    h, v = core.plane_axes(n)
    assert close(h.cross(v), V(n).normalize()) and close(h.Length, 1) and close(v.Length, 1), n

# line_angle: smallest turn, either direction of the line
pl = App.Placement(V(0, 0, 0), App.Rotation())
assert close(core.line_angle(pl, V(0, 0, 0), V(10, 1, 0), V(1, 0, 0)), -5.710593137499643)
assert close(core.line_angle(pl, V(10, 1, 0), V(0, 0, 0), V(1, 0, 0)), -5.710593137499643)
assert close(core.line_angle(pl, V(0, 0, 0), V(1, 10, 0), V(0, 1, 0)), 5.710593137499643)
assert core.line_angle(pl, V(1, 1, 0), V(1, 1, 5), V(1, 0, 0)) is None  # along the normal

# rotate_about + line_angle: tilted image on a tilted plane, picked edge ends up on the axis
pl = App.Placement(V(5, 5, 5), App.Rotation(V(1, 1, 0), 30).multiply(App.Rotation(V(0, 0, 1), 17)))
p1 = pl.multVec(V(-3, 2, 0))
p2 = pl.multVec(V(6, 4, 0))
h, v = core.plane_axes(pl.Rotation.multVec(V(0, 0, 1)))
for axis in (h, v):
    new = core.rotate_about(pl, p1, core.line_angle(pl, p1, p2, axis))
    q1, q2 = new.multVec(pl.inverse().multVec(p1)), new.multVec(pl.inverse().multVec(p2))
    assert close(q1, p1), "first point stays put"
    assert close(abs((q2 - q1).normalize().dot(axis)), 1), "edge parallel to the axis"
    assert close(new.Rotation.multVec(V(0, 0, 1)), pl.Rotation.multVec(V(0, 0, 1))), "same plane"

# set_global_placement through a container
doc = App.newDocument()
part = doc.addObject("App::Part", "Part")
part.Placement = App.Placement(V(100, 0, 0), App.Rotation(V(0, 0, 1), 90))
img = doc.addObject("Image::ImagePlane", "Img")
part.addObject(img)
target = App.Placement(V(1, 2, 3), App.Rotation(V(1, 1, 0), 20))
core.set_global_placement(img, target)
assert img.getGlobalPlacement().isSame(target, 1e-9), img.getGlobalPlacement()
App.closeDocument(doc.Name)
print("test_core: all passed")
