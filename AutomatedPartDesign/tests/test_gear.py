"""Headless check of the gear tools: FreeCADCmd tests/test_gear.py"""

import math
import os
import sys

import FreeCAD as App

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from APD import gear as G  # noqa: E402

V = App.Vector


def shape(g):
    return G.owner(g).Shape


def overlap(a, b):
    return shape(a).common(shape(b)).Volume


def clash_if_turned(mate, by):
    """Overlap after turning the mate by `by` deg about its own axis (in place)."""
    s = shape(mate).copy()
    pl = G.owner(mate).Placement
    axis = pl.Rotation.multVec(V(0, 0, 1))
    s.rotate(pl.Base, axis, by)
    return s


def check_mesh(src, mate, label, tol=0.5):
    ov = overlap(src, mate)
    assert ov < tol, "%s: meshing gears overlap by %.3f mm3" % (label, ov)
    layer = G.layers(mate)[mate.OwnLayer] if G.is_gear(mate) else None
    if layer is not None and layer["kind"] != "Worm":
        bad = shape(src).common(clash_if_turned(mate, 180.0 / layer["teeth"])).Volume
        assert bad > 20 * max(ov, 0.05), "%s: half a tooth off should clash (%.3f)" % (label, bad)
    print("%s: overlap %.4f mm3" % (label, ov))


doc = App.newDocument("GearTest")

# 1. spur pair at an odd angle, source turned and moved
g1 = G.make_gear(doc, [dict(G.default_layer("Spur"), teeth=20, module=1.5, rotation=7)])
g1.Placement = App.Placement(V(10, -5, 3), App.Rotation(V(0, 0, 1), 23))
doc.recompute()
g2 = G.make_mate(g1, 0, "Gear", 37.0, 31)
doc.recompute()
d = (G.owner(g2).Placement.Base - g1.Placement.Base).Length
assert abs(d - 1.5 * (20 + 31) / 2) < 1e-6, d
check_mesh(g1, g2, "spur")

# 2. helical and double helical pairs (mate gets the opposite hand)
for kind in ("Helical", "Double helical"):
    a = G.make_gear(doc, [dict(G.default_layer(kind), teeth=18, helix_angle=20, width=8)])
    a.Placement.Base = V(0, 200 if kind == "Helical" else 300, 0)
    doc.recompute()
    b = G.make_mate(a, 0, "Gear", 110.0, 27)
    doc.recompute()
    assert G.layers(b)[0]["hand"] == "Left"
    check_mesh(a, b, kind.lower())

# 3. layered gear: big spur below, small helical on top; a mate on the top layer
stackg = G.make_gear(doc, [dict(G.default_layer("Spur"), teeth=40),
                           dict(G.default_layer("Helical"), teeth=18, width=5, gap=1, helix_angle=12)])
stackg.Placement.Base = V(200, 0, 0)
doc.recompute()
top = G.make_mate(stackg, 1, "Gear", -60.0, 24)
doc.recompute()
z_top = G.stack(G.layers(stackg))[1][1]
assert abs(G.owner(top).Placement.Base.z - z_top) < 1e-6
assert top.Shape.common(G.owner(stackg).Shape).Volume < 0.5
check_mesh(stackg, top, "layered")
# ... and a gear on the mate's own new top layer: a gear train
ls = G.layers(top) + [dict(G.default_layer("Spur"), teeth=17, width=4)]
G.set_layers(top, ls)
third = G.make_mate(top, 1, "Gear", 10.0, 30)
doc.recompute()
check_mesh(top, third, "train")

# 4. rack and pinion (helical)
pin = G.make_gear(doc, [dict(G.default_layer("Helical"), teeth=20, helix_angle=15, rotation=3)])
pin.Placement.Base = V(-200, 0, 0)
doc.recompute()
rack = G.make_mate(pin, 0, "Rack", 250.0, 15, offset=0.0)
doc.recompute()
ov = overlap(pin, rack)
assert ov < 0.5, ov
s = shape(rack).copy()
s.translate(G.owner(rack).Placement.Rotation.multVec(V(G.dims(G.layers(pin)[0])["pitch"] / 2, 0, 0)))
assert shape(pin).common(s).Volume > 1, "rack half a pitch off should clash"
print("rack: overlap %.4f mm3" % ov)

# 5. worm and wheel, both ways round
worm = G.make_gear(doc, [dict(G.default_layer("Worm"), teeth=1, worm_diameter=12, width=24)])
worm.Placement.Base = V(0, -200, 0)
doc.recompute()
wheel = G.make_mate(worm, 0, "Gear", 30.0, 30)
doc.recompute()
wl = G.layers(wheel)[0]
assert wl["kind"] == "Worm wheel" and abs(wl["helix_angle"] - G.lead_angle(G.layers(worm)[0])) < 1e-9
ov_worm = overlap(worm, wheel)
s = clash_if_turned(wheel, 180.0 / wl["teeth"])
bad = shape(worm).common(s).Volume
assert bad > 5 * max(ov_worm, 0.1), (ov_worm, bad)
print("worm -> wheel: overlap %.4f mm3 (half a tooth off: %.2f)" % (ov_worm, bad))

wheel2 = G.make_gear(doc, [dict(G.default_layer("Worm wheel"), teeth=25, helix_angle=0)])
wheel2.Placement.Base = V(-200, -200, 0)
doc.recompute()
worm2 = G.make_mate(wheel2, 0, "Gear", 75.0, 2)
G.update_network(worm2)  # the worm sets the wheel's helix angle
doc.recompute()
assert abs(G.layers(wheel2)[0]["helix_angle"] - G.lead_angle(G.layers(worm2)[0])) < 1e-9
ov = overlap(wheel2, worm2)
print("wheel -> worm: overlap %.4f mm3" % ov)
assert ov < max(1.0, 3 * ov_worm), ov

# 6. editing the source updates the train: module change and a moved source
l1 = G.layers(g1)
l1[0]["module"] = 2.0
G.set_layers(g1, l1)
G.update_network(g1)
doc.recompute()
assert G.layers(g2)[0]["module"] == 2.0
d = (G.owner(g2).Placement.Base - g1.Placement.Base).Length
assert abs(d - 2.0 * (20 + 31) / 2) < 1e-6, d
check_mesh(g1, g2, "spur after module change")
g1.Placement = App.Placement(V(-30, 40, 5), App.Rotation(V(1, 0, 0), 90))
doc.recompute()
check_mesh(g1, g2, "spur after moving the source")

# 7. bodies: source and mate as PartDesign bodies, the mate still follows
body1 = G.make_body(g1)
body2 = G.make_body(g2)
doc.recompute()
assert G.owner(g1) == body1 and G.owner(g2) == body2
for b, g in ((body1, g1), (body2, g2)):  # the body's shape is where its placement puts the gear
    assert (b.Shape.CenterOfMass - b.Placement.multVec(g.Shape.CenterOfMass)).Length < 1e-6, b.Name
body1.Placement = App.Placement(V(5, 5, 5), App.Rotation(V(0, 1, 0), 30))
doc.recompute()
check_mesh(g1, g2, "bodies")

# 8. hub, bore shapes, set screw and nut trap
for bore in G.BORES[1:]:
    h = G.make_gear(doc, [dict(G.default_layer("Spur"), teeth=30)], Hub="Both", HubDiameter=16,
                    BoreShape=bore, SetScrews=2, NutTrap=True)
    doc.recompute()
    assert h.isValid() and h.Shape.isValid(), (bore, h.getStatusString())
    plain = G.build([dict(G.default_layer("Spur"), teeth=30)],
                    dict(G.hub_values(h), BoreShape="None", SetScrews=0))
    assert h.Shape.Volume < plain.Volume - 1, bore

# 9. split bore: the hole (gear and hubs as one) in two sections, the second measured from
# either end, e.g. round for a bearing and D-Flat for the shaft
def solid_at(g, x, y, z):
    return g.Shape.isInside(V(x, y, z), 1e-7, True)


spur30 = [dict(G.default_layer("Spur"), teeth=30)]  # gear from z = 0 to 6, hubs 8 long
for start, second in (("Bottom", "D-Flat"), ("Top", "D-Flat"), ("Bottom", "None")):
    h = G.make_gear(doc, spur30, Hub="Both", HubDiameter=16, HubLength=8, BoreShape="Round",
                    BoreDiameter=8, SplitBore=True, Bore2From=start, Bore2Length=10,
                    Bore2Shape=second, Bore2Diameter=5, Bore2FlatDistance=2)
    doc.recompute()
    assert h.isValid() and h.Shape.isValid() and len(h.Shape.Solids) == 1, (start, h.getStatusString())
    # hole runs from z = -8 to 14; the second section covers 10 mm from the chosen end
    z2, z1 = (-5.0, 7.0) if start == "Bottom" else (11.0, -1.0)  # in section 2 / section 1
    near_split = -8 + 10 + 0.5 if start == "Bottom" else 14 - 10 - 0.5  # section 1 just past it
    for z in (z1, near_split):
        assert not solid_at(h, 3.5, 0.5, z), (start, z)  # round Ø8
    if second == "D-Flat":
        assert solid_at(h, 3.0, 0, z2) and solid_at(h, 3.5, 0.5, z2)  # past the flat
        assert not solid_at(h, -2.3, 0, z2) and not solid_at(h, 2.0, 0, z2)
    else:
        assert solid_at(h, 0.5, 0.5, z2)  # closed
h = G.make_gear(doc, spur30, Hub="Bottom", HubDiameter=16, BoreShape="Hexagon", BoreDiameter=6)
doc.recompute()
assert not solid_at(h, 2.9, 0, -3) and not solid_at(h, 2.9, 0, 3), "unsplit bore runs through"

# 10. nut traps centered in the hub wall between the bore section at the screw (its flat
# along the first screw, its round side along the second) and the hub surface
h = G.make_gear(doc, spur30, Hub="Bottom", HubDiameter=16, HubLength=8, BoreShape="Round",
                BoreDiameter=8, SplitBore=True, Bore2From="Bottom", Bore2Length=8,
                Bore2Shape="D-Flat", Bore2Diameter=5, Bore2FlatDistance=2, SetScrews=2, NutTrap=True)
doc.recompute()
assert h.isValid() and h.Shape.isValid(), h.getStatusString()
hv = G.hub_values(h)
t, gap = hv["NutThickness"], hv["BoreClearance"]
d_face = G.bore_sections(hv, -8, 6)[0][0]
for i, r_in in ((0, 2 + gap / 2), (1, (5 + gap) / 2)):
    assert abs(G.extent(d_face, 90 * i) - r_in) < 1e-6
    mid = (r_in + 8) / 2
    rot = App.Rotation(V(0, 0, 1), 90 * i)
    for x, inside in ((mid, False), (mid - t / 2 - 0.15, True), (mid + t / 2 + 0.15, True)):
        assert h.Shape.isInside(rot.multVec(V(x, 2.5, -6.5)), 1e-7, True) == inside, (i, x, inside)

# 11. each section is checked against the walls it passes: the tooth roots in the gear, the
# hub surface in a hub; a section only in the gear may be wider than the hub
base = dict(hv, SetScrews=0, Bore2Length=6, Bore2From="Top", Bore2Shape="Round", BoreDiameter=4,
            BoreShape="D-Flat", FlatDistance=1.5, HubDiameter=8)
G.build(spur30, dict(base, Bore2Diameter=10))  # Ø10 only through the gear, hub is Ø8
for bad, word in (({"Bore2Diameter": 27}, "section 2"), ({"Bore2Length": 7, "Bore2Diameter": 10}, "hub"),
                  ({"SplitBore": False, "BoreShape": "Round", "BoreDiameter": 7.6}, "hub")):
    try:
        G.build(spur30, dict(base, **bad))
        raise AssertionError("no error for %s" % bad)
    except G.GearError as e:
        assert word in str(e), (bad, e)

print("gear tests passed")
