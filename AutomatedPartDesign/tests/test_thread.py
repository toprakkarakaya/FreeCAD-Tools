"""Headless check of the thread tool: FreeCADCmd tests/test_thread.py"""

import math
import os
import sys

import FreeCAD as App

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from APD import thread as T  # noqa: E402

V = App.Vector


def spec(**kw):
    s = {"standard": "ISO metric coarse (ISO 261)", "size": "M10", "form": "iso60",
         "internal": False, "diameter": 10.0, "pitch": 1.5, "clearance": 0.0, "start_end": 0,
         "offset": 0.0, "length": 10.0, "full_length": True, "run_out": True,
         "left_handed": False}
    s.update(kw)
    return s


def body_with(doc, kind, radius):
    body = doc.addObject("PartDesign::Body", "Body")
    if kind == "rod":
        f = body.newObject("PartDesign::AdditiveCylinder", "Rod")
        f.Radius, f.Height = radius, 20
    else:
        box = body.newObject("PartDesign::AdditiveBox", "Block")
        box.Length = box.Width = 30
        box.Height = 20
        box.Placement.Base = V(-15, -15, 0)
        f = body.newObject("PartDesign::SubtractiveCylinder", "Hole")
        f.Radius, f.Height = radius, 20
    doc.recompute()
    face = next("Face%d" % (i + 1) for i, fc in enumerate(f.Shape.Faces)
                if fc.Surface.TypeId == "Part::GeomCylinder" and abs(fc.Surface.Radius - radius) < 1e-9)
    return body, f, face


def in_groove(shape, r, angle, z):
    return not shape.isInside(V(r * math.cos(angle), r * math.sin(angle), z), 1e-7, True)


def groove_angle(shape, r, z):
    """Mean angle of the groove at height z (radians)."""
    hits = [math.radians(a) for a in range(0, 360, 2) if in_groove(shape, r, math.radians(a), z)]
    assert hits, "no groove at z=%.2f" % z
    return math.atan2(sum(map(math.sin, hits)), sum(map(math.cos, hits)))


def turn_direction(shape, r, z, pitch):
    """+1 if the groove turns counterclockwise (seen from +z) going up: right-hand."""
    d = groove_angle(shape, r, z + pitch / 4) - groove_angle(shape, r, z)
    d = (d + math.pi) % (2 * math.pi) - math.pi
    assert abs(abs(d) - math.pi / 2) < 0.3, d
    return 1 if d > 0 else -1


def grooved_z(shape, r):
    return [z / 10 for z in range(1, 200) if any(
        in_groove(shape, r, math.radians(a), z / 10) for a in range(0, 360, 15))]


def run(kind, radius, **kw):
    doc = App.newDocument()
    body, feature, face = body_with(doc, kind, radius)
    s = spec(**kw)
    before = feature.Shape.Volume
    sketch, helix = T.build_thread(feature, face, s)
    doc.recompute()
    assert helix.isValid() and helix.Shape.isValid(), helix.getStatusString()
    assert helix.Shape.Volume < before - 1, (helix.Shape.Volume, before)
    assert body.Tip == helix
    parts = T.find_thread(sketch)
    assert parts["helix"] == helix and parts["face"] == face
    read = T.read_spec(parts)
    assert read["internal"] == (kind == "nut") and abs(read["pitch"] - s["pitch"]) < 1e-9
    return doc, helix, parts


# external, right hand, full length
def runs_out(shape, r, z0, z1):
    """Every angle has groove somewhere between z0 and z1 (thread runs through)."""
    return all(any(in_groove(shape, r, math.radians(a), z0 + (z1 - z0) * k / 30) for k in range(31))
               for a in range(0, 360, 10))


depth = T.depth("iso60", 1.5)
doc, helix, _ = run("rod", 5.0)
r = 5.0 - depth / 2
assert turn_direction(helix.Shape, r, 10, 1.5) == 1
assert runs_out(helix.Shape, r, 0.01, 1.5) and runs_out(helix.Shape, r, 18.5, 19.99), "end not threaded"
# rounded root reaches d3 = d - 1.22687 P
d3 = 10.0 - 1.22687 * 1.5
assert any(in_groove(helix.Shape, d3 / 2 + 0.01, math.radians(a), 10) for a in range(0, 360, 1))
assert not any(in_groove(helix.Shape, d3 / 2 - 0.01, math.radians(a), 10) for a in range(0, 360, 1))
App.closeDocument(doc.Name)

# left hand, partial length from each end
for start_end in (0, 1):
    doc, helix, parts = run("rod", 5.0, left_handed=True, full_length=False, offset=3.0,
                            length=6.0, run_out=False, start_end=start_end)
    z = grooved_z(helix.Shape, r)
    span = (z[0], z[-1])
    mid = (z[0] + z[-1]) / 2
    assert turn_direction(helix.Shape, r, mid, 1.5) == -1
    assert min(abs(span[0] - 3) + abs(span[1] - 9), abs(span[0] - 11) + abs(span[1] - 17)) < 1.0, span
    ends = (span[0] < 10, )  # which end the thread starts from
    if start_end == 0:
        first = ends
    else:
        assert ends != first, "start end did not switch"
    # edit in place: switch to right hand, same objects
    s = T.read_spec(parts)
    s["left_handed"] = False
    T.build_thread(parts["feature"], parts["face"], s, parts)
    doc.recompute()
    assert helix.isValid() and turn_direction(helix.Shape, r, mid, 1.5) == 1
    App.closeDocument(doc.Name)

# internal M10 in a tapped hole (minor diameter)
minor = T.face_diameter("iso60", True, 10.0, 1.5)
doc, helix, _ = run("nut", minor / 2)
r = minor / 2 + T.depth("iso60", 1.5) / 2
assert turn_direction(helix.Shape, r, 10, 1.5) == 1
App.closeDocument(doc.Name)

# other forms, external and internal
for form, d, p in (("trapezoidal", 8.0, 1.5), ("round", 10.0, 2.54), ("whitworth", 20.955, 25.4 / 14)):
    for kind in ("rod", "nut"):
        radius = (d if kind == "rod" else T.face_diameter(form, True, d, p)) / 2
        doc, helix, _ = run(kind, radius, form=form, size=form, diameter=d, pitch=p)
        App.closeDocument(doc.Name)

# off-size faces: material is added/removed first, so the thread is always complete
def solid_at(shape, r, z):
    return [shape.isInside(V(r * math.cos(math.radians(a)), r * math.sin(math.radians(a)), z), 1e-7, True)
            for a in range(0, 360, 5)]


for kind, face_r, d, p, want in (("nut", 8.0, 16.0, 2.0, "PartDesign::Revolution"),   # Ø16 hole, M16
                                 ("nut", 3.5, 10.0, 1.5, "PartDesign::Groove"),       # Ø7 hole, M10
                                 ("rod", 7.0, 16.0, 2.0, "PartDesign::Revolution")):  # Ø14 shaft, M16
    doc = App.newDocument()
    body, feature, face = body_with(doc, kind, face_r)
    sketch, helix = T.build_thread(feature, face, spec(diameter=d, pitch=p))
    doc.recompute()
    parts = T.find_thread(helix)
    assert parts["sizing"].TypeId == want, parts["sizing"]
    assert helix.isValid() and helix.Shape.isValid() and body.Tip == helix, helix.getStatusString()
    assert [o.Name for o in body.Group].index(parts["sizing"].Name) < body.Group.index(helix)
    h = T.depth("iso60", p)
    inner, outer = (d / 2 - h, d / 2) if kind == "nut" else (d / 2 - 1.22687 * p / 2, d / 2)
    shape = helix.Shape
    for z in (5.0, 10.0, 15.0):
        mid = solid_at(shape, (inner + outer) / 2, z)
        assert any(mid) and not all(mid), "flanks missing at z=%g" % z  # teeth and grooves
        clear = solid_at(shape, inner - 0.05 if kind == "nut" else outer + 0.05, z)
        assert not any(clear), "bore/outside not clear at z=%g" % z
        assert all(solid_at(shape, outer + 0.15 if kind == "nut" else inner - 0.05, z))  # past the roots (sweep is approximated)
    # edit to a fitting diameter: the sizing feature goes away
    s = T.read_spec(parts)
    s["diameter"] = 2 * face_r + (2 * h if kind == "nut" else 0)
    T.build_thread(parts["feature"], parts["face"], s, parts)
    doc.recompute()
    assert T.find_thread(helix)["sizing"] is None and helix.isValid(), helix.getStatusString()
    assert [o for o in body.Group if getattr(o, "APD_Role", "").startswith("thread_sizing")] == []
    # and back to an off-size one
    s["diameter"] = d
    T.build_thread(parts["feature"], parts["face"], s, T.find_thread(helix))
    doc.recompute()
    assert T.find_thread(helix)["sizing"].TypeId == want and helix.isValid()
    App.closeDocument(doc.Name)

# junction (Part object outside a body), moved off the origin
from APD import junction as J  # noqa: E402

rod = next(p for p in J.default_profiles() if p["name"] == "Ø8")
doc = App.newDocument()
j = J.make_junction(doc, {"mode": "Solid", "clearance": 0.0, "arms": [
    dict(rod, rotate=False) if a[0] in ("+X", "-X", "+Y") else None for a in J.ARMS]})
j.Placement.Base = V(5, 0, 0)
doc.recompute()
R = rod["size"] / 2 + rod["wall"]  # outer arm radius 7, socket radius 4


def face_of(radius, inside):
    """Cylindrical junction face of this radius containing the (global) point."""
    for i, f in enumerate(j.Shape.Faces):
        if f.Surface.TypeId == "Part::GeomCylinder" and abs(f.Surface.Radius - radius) < 1e-9 \
                and f.distToShape(Part.Vertex(inside))[0] < 1e-6:
            return "Face%d" % (i + 1)


import Part  # noqa: E402

# +Y arm outside: only the part outside the hub, starting at the open tip
arm = face_of(R, V(5, 15, R))
info = T.cylinder_info(j, arm)
assert info["open"] == [True, False] and abs(info["length"] - (22 - R)) < 1e-6, info
assert abs(info["ends"][0].y - 22) < 1e-6
# the X arms are one face through the center: the pick point chooses the -X arm
through = face_of(R, V(5 - 15, 0, R))
info = T.cylinder_info(j, through, V(-15 + 5, 0, R))
assert abs(info["length"] - (22 - R)) < 1e-6 and abs(info["ends"][0].x - (5 - 22)) < 1e-6, info

body, base = T.body_feature(j, create=True)
assert base is not None and body.BaseFeature == j and body.Placement == j.Placement
bb = body.Shape.BoundBox
assert (body.Shape.CenterOfMass - j.Shape.CenterOfMass).Length < 1e-6  # exactly on the junction
assert (T.base_point(j, base, V(5, 15, R)) - V(0, 15, R)).Length < 1e-6
before = body.Shape
s = spec(size="M14", diameter=2 * R, pitch=2.0)
sketch, helix = T.build_thread(base, arm, s)
doc.recompute()
assert helix.isValid() and helix.Shape.isValid(), helix.getStatusString()
assert body.Shape.BoundBox.isInside(bb.XMin + 1e-3, bb.YMin + 1e-3, bb.ZMin + 1e-3)
assert abs(body.Shape.BoundBox.XMax - bb.XMax) < 1e-3  # still where the junction is
r = R - T.depth("iso60", 2.0) / 2
local = helix.Shape  # body coordinates = junction coordinates without its placement
assert all(any(not local.isInside(V(r * math.cos(math.radians(a)), y, r * math.sin(math.radians(a))),
                                   1e-7, True) for y in (20.5, 21.0, 21.5, 21.9)) for a in range(0, 360, 20)), \
    "tip not threaded all around"
for q in (V(R - 0.3, R - 0.5, 0), V(-(R - 0.3), R - 0.5, 0)):  # hub next to the arm is untouched
    assert local.isInside(q, 1e-7, True)

sketch2, helix2 = T.build_thread(base, through, s, near=j.Placement.inverse().multVec(V(-10, 0, R)))
doc.recompute()
assert helix2.isValid() and helix2.Shape.isValid(), helix2.getStatusString()
parts = T.find_thread(helix2)
assert (parts["near"] - V(-15, 0, R)).Length < 1e-6
assert abs(T.cylinder_info(parts["feature"], parts["face"], parts["near"])["ends"][0].x + 22) < 1e-6
assert body.Tip.Shape.isInside(V(0, 0, R - 0.3), 1e-7, True)  # hub between the arms is untouched

# internal thread in the +X socket: open at the tip, stops at the socket floor
socket = face_of(rod["size"] / 2, V(5 + 18, 0, rod["size"] / 2))
info = T.cylinder_info(base, socket)
assert info["internal"] and info["open"] == [True, False], info
d = rod["size"] + 2 * T.depth("iso60", 1.25)
sketch3, helix3 = T.build_thread(base, socket, spec(diameter=d, pitch=1.25))
doc.recompute()
assert helix3.isValid() and helix3.Shape.isValid(), helix3.getStatusString()

j.Placement.Base = V(0, 0, 7)  # the body follows the junction
doc.recompute()
assert body.Placement == j.Placement
assert (base.Shape.CenterOfMass - j.Placement.inverse().multVec(j.Shape.CenterOfMass)).Length < 1e-6
# a body made by hand: its base feature may have a placement (FreeCAD after 1.1), points still map
k = doc.addObject("Part::Cylinder", "Shaft")
k.Radius, k.Height, k.Placement = 5, 20, App.Placement(V(30, 0, 0), App.Rotation(V(1, 0, 0), 90))
doc.recompute()
by_hand = doc.addObject("PartDesign::Body", "ByHand")
by_hand.BaseFeature = k
doc.recompute()
found, base = T.body_feature(k)
p = T.base_point(k, base, k.Placement.multVec(V(5, 0, 10)))
assert found == by_hand and base.Shape.distToShape(Part.Vertex(p))[0] < 1e-6
App.closeDocument(doc.Name)

print("thread tests passed")
