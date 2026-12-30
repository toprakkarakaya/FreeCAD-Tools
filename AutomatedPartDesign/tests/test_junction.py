"""Headless check of the junction geometry: FreeCADCmd tests/test_junction.py"""

import os
import sys

import FreeCAD as App

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from APD import junction as J  # noqa: E402

V = App.Vector
PROFILES = {p["category"] + " " + p["name"]: p for p in J.default_profiles()}


def spec(preset, profile="Round tube Ø16", mode="Hollow", clearance=0.0, **override):
    names = dict(J.PRESETS)[preset].split()
    p = dict(PROFILES[profile], **{"rotate": False, **override})
    return {"mode": mode, "clearance": clearance,
            "arms": [dict(p) if a[0] in names else None for a in J.ARMS]}


def check_all_presets():
    for preset, _ in J.PRESETS:
        for profile in PROFILES:
            for mode in J.MODES:
                s = spec(preset, profile, mode)
                solid, warnings = J.build(s)
                assert solid.isValid(), (preset, profile, mode)
                assert len(solid.Solids) == 1, (preset, profile, mode, len(solid.Solids))
                assert solid.Volume > 0
                assert not warnings, (preset, profile, mode, warnings)
    print("all presets × profiles × modes valid")


def check_seamless_corner():
    r = PROFILES["Round tube Ø16"]["size"] / 2 + 2.5
    solid, _ = J.build(spec("L corner (elbow)", mode="Solid"))
    # a cube hub would fill this corner; the mitered hub follows the cylinders
    assert not solid.isInside(V(-0.9 * r, 0, 0.9 * r), 1e-7, True)
    bb = solid.optimalBoundingBox()
    assert bb.XMin > -r - 1e-3 and bb.YMin > -r - 1e-3, (bb, r)
    # but the miter itself is filled
    assert solid.isInside(V(-0.5 * r, -0.5 * r, 0), 1e-7, True)
    print("round elbow corner is mitered, not a cube")


def cavity_count(s, solid):
    """Number of separate cavities inside the junction's outer body."""
    sections = [(*J._outer(a, *J._socket_dims(a, 0)), a["length"], J.ARMS[i], False)
                for i, a in enumerate(s["arms"]) if a]
    return len(J._body(sections, 100).cut(solid).Solids)


def check_connectivity():
    for preset in ("L corner (elbow)", "T junction", "3-way corner", "6-way"):
        n = len(dict(J.PRESETS)[preset].split())
        for mode, want in (("Hollow", 1), ("Solid", n)):
            s = spec(preset, mode=mode)
            solid, _ = J.build(s)
            got = cavity_count(s, solid)
            assert got == want, (preset, mode, got, want)
    print("hollow cavities connect, solid sockets stay separate")


def check_socket_depth():
    p = PROFILES["Round tube Ø16"]
    solid, _ = J.build(spec("End cap", mode="Solid"))
    floor = p["length"] - p["stop"]
    assert not solid.isInside(V(floor + 0.1, 0, 0), 1e-7, True)  # socket
    assert solid.isInside(V(floor - 0.1, 0, 0), 1e-7, True)  # solid behind the floor
    solid, _ = J.build(spec("Straight coupling", mode="Hollow"))
    r_lip = p["size"] / 2 - p["lip"]
    assert solid.isInside(V(floor - 1, r_lip + 0.2, 0), 1e-7, True)  # the lip
    assert not solid.isInside(V(floor - 1, r_lip - 0.2, 0), 1e-7, True)  # passage
    print("stop distance and lip are where they should be")


def check_rectangle_and_rotation():
    p = PROFILES["Rectangular tube 40×20"]
    solid, _ = J.build(spec("Straight coupling", "Rectangular tube 40×20"))
    bb = solid.BoundBox
    assert abs(bb.YLength - (p["size"] + 2 * p["wall"])) < 1e-6
    assert abs(bb.ZLength - (p["height"] + 2 * p["wall"])) < 1e-6
    solid, _ = J.build(spec("Straight coupling", "Rectangular tube 40×20", rotate=True))
    assert abs(solid.BoundBox.ZLength - (p["size"] + 2 * p["wall"])) < 1e-6
    print("rectangle width/height and 90° rotation ok")


def check_mixed_and_errors():
    s = spec("T junction")
    s["arms"][2] = dict(PROFILES["Round rod Ø8, square outside"], rotate=False)
    for mode in J.MODES:
        s["mode"] = mode
        solid, _ = J.build(s)
        assert solid.isValid() and len(solid.Solids) == 1
    _, warnings = J.build(spec("L corner (elbow)", mode="Solid", length=16.0, stop=12.0))
    assert warnings and "overlap" in warnings[0], warnings
    for bad in ({"stop": 40.0}, {"wall": 0.0}, {"lip": 9.0}):
        try:
            J.build(spec("L corner (elbow)", **bad))
        except J.JunctionError:
            continue
        raise AssertionError("no error for %s" % bad)
    print("mixed profiles, overlap warning and input errors ok")


def check_offsets():
    p = PROFILES["Square tube 20×20"]

    def with_offsets(mode="Hollow", clearance=0.0, **offsets):
        s = spec("Straight coupling", "Square tube 20×20", mode, clearance)
        s["offsets"] = offsets
        return s

    solid, _ = J.build(with_offsets(wall=1.5, length=-5.0))
    bb = solid.BoundBox
    assert abs(bb.YLength - (p["size"] + 2 * (p["wall"] + 1.5))) < 1e-6
    assert abs(bb.XLength - 2 * (p["length"] - 5.0)) < 1e-6
    solid, _ = J.build(with_offsets("Solid", stop=-5.0))
    floor = p["length"] - (p["stop"] - 5.0)
    assert not solid.isInside(V(floor + 0.1, 0, 0), 1e-7, True)
    assert solid.isInside(V(floor - 0.1, 0, 0), 1e-7, True)
    solid, _ = J.build(with_offsets(clearance=-0.5, lip=-1.0))  # lip 1.5 - 1 = 0.5
    half = (p["size"] - 0.5) / 2 - 0.5  # passage half width: socket 19.5, lip 0.5
    assert not solid.isInside(V(1, half - 0.25, 0), 1e-7, True)  # passage (closed by lip 1.5)
    assert solid.isInside(V(1, half + 0.25, 0), 1e-7, True)  # the lip

    bad = (
        (dict(wall=-2.5), "Wall thickness 2.5 − 2.5 = 0"),
        (dict(wall=-4.0), "Wall thickness"),
        (dict(stop=-20.0), "Stop distance"),
        (dict(length=-40.0), "Length"),
        (dict(length=-18.0), "shorter than the length"),
        (dict(lip=-2.0), "Stop lip"),
        (dict(lip=10.0), "closes"),
        (dict(clearance=-20.0), "Socket size"),
    )
    for kw, text in bad:
        s = with_offsets(**kw)
        errors = J.check(s)
        assert errors and text in errors[0], (kw, errors)
        assert len(errors) == 2  # both arms reported
        try:
            J.build(s)
        except J.JunctionError:
            continue
        raise AssertionError("built with %s" % kw)
    assert not J.check(with_offsets("Solid", lip=-2.0))  # solid junctions ignore the lip

    def lipped(solid, q, length_offset=0.0):
        """True if the pipe/rod end rests on something at the stop distance."""
        floor = q["length"] + length_offset - q["stop"]
        y = q["size"] / 2 - 0.2
        assert not solid.isInside(V(floor + 0.1, y, 0), 1e-7, True)  # socket
        return solid.isInside(V(floor - 0.1, y, 0), 1e-7, True)

    # stop lip 0 = no lip: a lip offset that brings it to 0 removes it, and is no error
    solid, _ = J.build(with_offsets(lip=-1.5))
    assert not lipped(solid, p)
    # profiles without a lip ignore the lip offset; the stop lip switch drops all lips
    rod = PROFILES["Round rod Ø8"]
    s = spec("L corner (elbow)", "Round rod Ø8")
    s["offsets"] = {"lip": 5.0}
    assert not J.check(s) and not lipped(J.build(s)[0], rod)
    s = with_offsets(lip=0.5)
    s["stop_lip"] = False
    assert not J.check(s) and not lipped(J.build(s)[0], p)
    s = with_offsets(lip=-3.0)
    s["stop_lip"] = False
    assert not J.check(s)  # the lip offset does not matter without lips

    # the stop depth stays put when the arms get longer or shorter
    for profile in ("Round tube Ø16", "Round rod Ø8", "Square tube 20×20"):
        q = PROFILES[profile]
        for mode in J.MODES:
            for off in (-5.0, 10.0):
                s = spec("L corner (elbow)", profile, mode)
                s["offsets"] = {"length": off}
                want = mode == "Solid" or q["lip"] > 0
                assert lipped(J.build(s)[0], q, off) == want, (profile, mode, off)
    print("offsets apply, stop lip on/off/0, stop depth holds, bad totals are refused")


def check_structure():
    def build(preset, profile="Round tube Ø16", mode="Hollow", **kw):
        s = spec(preset, profile, mode)
        s.update(kw)
        return J.build(s)

    r = PROFILES["Round tube Ø16"]["size"] / 2 + 2.5  # outside radius = center zone
    # ribs fill the inner corner of an elbow in the plane of the arms, and only there
    plain, _ = build("L corner (elbow)", mode="Solid")
    ribbed, _ = build("L corner (elbow)", mode="Solid", ribs=True, rib_thickness=2.0)
    corner = V(r + 3, r + 3, 0)
    assert not plain.isInside(corner, 1e-7, True) and ribbed.isInside(corner, 1e-7, True)
    assert not ribbed.isInside(V(r + 3, r + 3, 1.2), 1e-7, True)  # 2 mm thick
    assert ribbed.Volume > plain.Volume and len(ribbed.Solids) == 1

    # without the center zone only the sleeves are left: they start at the zone's edge
    loose, warnings = build("L corner (elbow)", mode="Solid", center=False)
    assert len(loose.Solids) == 2 and "separate pieces" in warnings[-1], warnings
    assert not loose.isInside(V(r - 0.5, 0, 0), 1e-7, True)
    assert loose.isInside(V(r + 0.5, 0, 0), 1e-7, True)
    # ribs hold them together
    for preset, names in J.PRESETS:
        for profile in ("Round tube Ø16", "Square tube 20×20", "Rectangular tube 40×20"):
            for mode in J.MODES:
                solid, warnings = build(preset, profile, mode, center=False, ribs=True,
                                        rib_thickness=2.0)
                assert solid.isValid(), (preset, profile, mode)
                if len({tuple(abs(c) for c in a[1]) for a in J.ARMS if a[0] in names.split()}) > 1:
                    assert len(solid.Solids) == 1 and not warnings, (preset, profile, mode, warnings)
    held, _ = build("3-way corner", mode="Hollow", center=False, ribs=True, rib_thickness=2.0)
    for pt in (V(0, 0, 0), V(3, 3, 0), V(r - 0.3, r - 0.3, 0), V(3, 3, 3), V(r - 0.3, 0, 0)):
        assert not held.isInside(pt, 1e-7, True), pt  # the center zone is empty, ribs too
    assert held.isInside(V(r + 3, r + 3, 0), 1e-7, True)  # the ribs start at its edge
    # short arms (45 mm, 46 mm wide outside): the rib bridges around the zone's corner
    q = PROFILES["Rectangular tube 40×20"]
    c = (q["size"] + 2 * q["wall"]) / 2
    held, warnings = build("L corner (elbow)", "Rectangular tube 40×20", center=False, ribs=True,
                           rib_thickness=2.0)
    assert len(held.Solids) == 1 and not warnings, warnings
    assert not held.isInside(V(c - 0.5, c - 0.5, 0), 1e-7, True)
    assert held.isInside(V(c + 1, c + 1, 0), 1e-7, True)

    # the rib's tips sit on the arms' facing walls, rib end distance before the tips (round
    # elbow, 30 mm arms, outside radius r): its long edge runs (30 - d, r) to (r, 30 - d)
    full, _ = build("L corner (elbow)", mode="Solid", ribs=True, rib_thickness=2.0)
    short, _ = build("L corner (elbow)", mode="Solid", ribs=True, rib_thickness=2.0, rib_end=5.0)
    assert full.isInside(V(28, r + 1, 0), 1e-7, True)  # right next to the wall, near the tip
    assert full.isInside(V(19.5, 19.5, 0), 1e-7, True) and not short.isInside(V(19.5, 19.5, 0), 1e-7, True)
    assert short.isInside(V(23, r + 1, 0), 1e-7, True) and not short.isInside(V(25.5, r + 0.5, 0), 1e-7, True)
    assert short.Volume < full.Volume
    # a rib thicker than the arm shows its tip: it ends d before the tip, at the facing wall
    thick, _ = build("L corner (elbow)", mode="Solid", ribs=True, rib_thickness=30.0, rib_end=5.0)
    assert thick.isInside(V(24.5, r - 0.5, 12), 1e-7, True)  # above the arm, inside its wall
    assert not thick.isInside(V(25.5, r - 0.5, 12), 1e-7, True)  # past the rib end
    assert not thick.isInside(V(24.5, -1, 12), 1e-7, True)  # nothing on the arm's far side
    for profile in ("Round tube Ø16", "Rectangular tube 40×20"):
        held, warnings = build("3-way corner", profile, center=False, ribs=True,
                               rib_thickness=2.0, rib_end=8.0)
        assert held.isValid() and len(held.Solids) == 1 and not warnings, (profile, warnings)

    # refused before building
    for kw, text in ((dict(ribs=True, rib_thickness=0.0), "Rib thickness"),
                     (dict(ribs=True, rib_thickness=2.0, rib_end=20.0), "past the center zone"),
                     (dict(ribs=True, rib_thickness=2.0, rib_end=20.0, center=False),
                      "past the center zone"),
                     (dict(ribs=True, rib_thickness=2.0, rib_end=-1.0), "must not be negative"),
                     (dict(center=False, offsets={"length": -20.0, "stop": -10.0}), "inside the center zone"),
                     (dict(center=False, offsets={"stop": 6.0}), "socket floor")):
        s = spec("L corner (elbow)")
        s.update(kw)
        errors = J.check(s)
        assert errors and text in errors[0], (kw, errors)
    s = spec("L corner (elbow)")
    s.update(center=False, offsets={"stop": 6.0}, stop_lip=False)  # no lip: pipes may go through
    assert not J.check(s)
    print("ribs, no center zone, and sleeves held by ribs ok")


def check_body():
    """A junction body takes sketches, pockets, chamfers and flush pockets, and they
    follow when the junction changes."""
    import Part
    from APD import geometry as G

    doc = App.newDocument("JunctionBodyTest")
    obj = J.make_junction(doc, spec("L corner (elbow)", "Square tube 20×20"))
    obj.Placement = App.Placement(V(100, 0, 0), App.Rotation())
    body = J.make_body(obj)
    doc.recompute()
    base = body.Group[0]
    assert base.isDerivedFrom("PartDesign::FeatureBase") and J.find_junction(base) == obj
    assert J.body_of(obj) == body and J.find_junction(body) == obj
    assert body.Placement.Base == V(100, 0, 0) and obj.Placement.Base == V(0, 0, 0)
    assert G.find_body(base) == body
    # the body sits where the junction was
    assert body.Shape.isInside(V(128, 11, 0), 1e-7, True) and base.Shape.isInside(V(28, 11, 0), 1e-7, True)

    # sketch on the top face of the +X arm, pocket through all, chamfer an edge
    top = next("Face%d" % (i + 1) for i, f in enumerate(base.Shape.Faces)
               if isinstance(f.Surface, Part.Plane) and f.normalAt(0, 0).z > 0.99
               and f.CenterOfMass.x > 20)
    sk = body.newObject("Sketcher::SketchObject", "Sketch")
    sk.AttachmentSupport = [(base, top)]
    sk.MapMode = "FlatFace"
    doc.recompute()
    c = sk.getGlobalPlacement().inverse().multVec(body.Placement.multVec(V(28, 0, 12.5)))
    sk.addGeometry(Part.Circle(V(c.x, c.y, 0), V(0, 0, 1), 2))
    pocket = body.newObject("PartDesign::Pocket", "Pocket")
    pocket.Profile, pocket.Type = sk, "ThroughAll"
    doc.recompute()
    assert pocket.isValid() and pocket.Shape.Volume < base.Shape.Volume - 1
    edge = next("Edge%d" % (i + 1) for i, e in enumerate(pocket.Shape.Edges)
                if isinstance(e.Curve, Part.Line) and abs(e.Vertexes[0].Point.x - 35) < 1e-6
                and abs(e.Vertexes[1].Point.x - 35) < 1e-6)
    chamfer = body.newObject("PartDesign::Chamfer", "Chamfer")
    chamfer.Base, chamfer.Size = (pocket, [edge]), 1.0
    doc.recompute()
    assert chamfer.isValid() and body.Tip == chamfer

    # flush pocket tool on a junction face
    picks = [(body.Placement.multVec(V(20, 0, 12.5)), None)]
    points = G.create_points_sketch(body, base, top, picks)
    flush = dict(label="", category="Hex nut (ISO 4032)", profile_name="M3", shape="hexagon",
                 size=5.5, length=0.0, size_offset=0.2, rotation=0.0, depth=2.4,
                 depth_offset=0.0, reversed=False, chamfer=0.0, hole=False, hole_diameter=3.4,
                 hole_depth=5.0, hole_through_all=True, back_depth=0.0, offset_x=0.0,
                 offset_y=0.0, offset_z=0.0, angle_x=0.0, angle_y=0.0)
    pt = points.Geometry[0]
    created = G.build_flush_pocket(body, points, [(None, V(pt.X, pt.Y, 0))], flush)
    doc.recompute()
    assert all(o.isValid() for o in created), [o.getStatusString() for o in created]
    assert body.Shape.isValid() and body.Shape.Volume < chamfer.Shape.Volume

    # editing the junction rebuilds everything on top of it
    before = body.Shape.Volume
    obj.APD_WallOffset = 1.0
    doc.recompute()
    assert all(o.isValid() for o in body.Group), [(o.Name, o.getStatusString()) for o in body.Group
                                                  if not o.isValid()]
    assert body.Shape.Volume > before
    App.closeDocument(doc.Name)
    print("junction body: sketch, pocket, chamfer, flush pocket, follows edits")


def check_document_object():
    doc = App.newDocument("JunctionTest")
    obj = J.make_junction(doc, spec("3-way corner", "Square tube 20×20", clearance=0.3))
    doc.recompute()
    assert obj.isValid() and obj.Shape.isValid() and obj.Shape.Volume > 0
    assert J.read_spec(obj)["arms"][4]["category"] == "Square tube"
    obj.APD_Clearance = -0.2  # negative clearance is allowed
    obj.APD_WallOffset = 0.5
    doc.recompute()
    assert obj.isValid() and J.read_spec(obj)["offsets"]["wall"] == 0.5
    obj.APD_WallOffset = -10.0  # refused: the old shape stays, the object is marked invalid
    doc.recompute()
    assert not obj.isValid()
    obj.APD_WallOffset = 0.5
    doc.recompute()
    assert obj.isValid()
    # documents from before the offsets had a Length clearance and no offset properties
    obj.removeProperty("APD_Clearance")
    obj.removeProperty("APD_WallOffset")
    obj.removeProperty("APD_StopLip")
    obj.addProperty("App::PropertyLength", "APD_Clearance", "Junction")
    obj.APD_Clearance = 0.3
    obj.Proxy.onDocumentRestored(obj)
    assert obj.getTypeIdOfProperty("APD_Clearance") == "App::PropertyDistance"
    assert abs(float(obj.APD_Clearance) - 0.3) < 1e-9 and float(obj.APD_WallOffset) == 0.0
    assert obj.APD_StopLip is True
    obj.APD_StopLip = False
    doc.recompute()
    assert obj.isValid() and J.read_spec(obj)["stop_lip"] is False
    obj.APD_CenterZone, obj.APD_Ribs, obj.APD_RibThickness = False, True, 3.0
    doc.recompute()
    assert obj.isValid() and len(obj.Shape.Solids) == 1
    assert J.read_spec(obj)["rib_thickness"] == 3.0
    obj.APD_RibEndDistance = 4.0
    doc.recompute()
    assert obj.isValid() and J.read_spec(obj)["rib_end"] == 4.0
    path = os.path.join(App.getUserAppDataDir(), "apd_junction_test.FCStd")
    doc.saveAs(path)
    App.closeDocument(doc.Name)
    doc = App.openDocument(path)
    obj = doc.getObject("Junction")
    obj.APD_Mode = "Solid"
    doc.recompute()
    assert J.is_junction(obj) and obj.isValid() and obj.Shape.Volume > 0
    App.closeDocument(doc.Name)
    os.remove(path)
    print("document object recomputes, saves and reloads")


check_all_presets()
check_seamless_corner()
check_connectivity()
check_socket_depth()
check_rectangle_and_rotation()
check_mixed_and_errors()
check_offsets()
check_structure()
check_body()
check_document_object()
print("ALL JUNCTION CHECKS PASSED")
