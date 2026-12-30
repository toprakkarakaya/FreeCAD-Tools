"""Junction tool: pipe/rod junction geometry, profile library and the document object (no GUI).

A junction has up to six arms along +X, -X, +Y, -Y, +Z, -Z. Each arm uses a profile:
    category - group shown in the first combo box (e.g. "Round tube")
    name    - size label (e.g. "Ø16")
    shape   - socket shape, one of SHAPES (the pipe/rod that goes in)
    size    - circle: diameter, square: side, rectangle: width (mm)
    height  - rectangle only: second side (mm)
    outer   - outer wall shape, one of SHAPES (independent of the socket shape)
    wall    - wall thickness around the socket (mm)
    stop    - socket depth: how far the pipe/rod goes in (mm)
    length  - distance from the junction center to the arm tip (mm)
    lip     - hollow mode only: shoulder the pipe stops against; the passage to the
              center is the socket shrunk by this on every side; 0 = no stop lip, the
              passage is as wide as the socket and the pipe can slide past the stop (mm)

The outer body is not built around a cube. Each arm is a prism from the center to its
tip; the center is filled with the intersection of the arms' prisms extended through
the center (per axis the arms on it are fused first). Its surface consists of the arms'
own side surfaces, so the arms meet like mitered pipes and nothing sticks out past
them (round arms give a Steinmetz-solid corner, square arms a flush cube).

Hollow: socket, then a passage (socket shrunk by lip) to the center, all connected.
Solid:  only the sockets; inserted rods stop at the socket floor.

Center zone off (spec["center"] = False): no hub, every arm is only its extension, a
sleeve starting at the edge of the center zone (half the largest outside size off the
center). Ribs (spec["ribs"], spec["rib_thickness"]) are triangular webs between every
two perpendicular arms, in the plane of their axes, filling the corner between the arms'
facing walls out to spec["rib_end"] before both tips;
they hold sleeves without a center zone together, and then stay out of that zone.

Offsets (spec["clearance"] for the socket size, spec["offsets"] for the rest) are added to
every arm's profile when the junction is built. The lip offset only changes arms whose
profile has a stop lip; spec["stop_lip"] = False drops the stop lips of all arms. check() rejects totals that go negative
(or otherwise make no junction) before any geometry is made.
"""

import json
import math
import os

import FreeCAD as App
import Part

from .geometry import set_base_feature
from .profiles import save_profiles

V = App.Vector

SHAPES = ("circle", "square", "rectangle")
SHAPE_LABELS = {"circle": "Circle", "square": "Square", "rectangle": "Rectangle"}
MODES = ("Hollow", "Solid")

# (label, axis, u, v): u is the rectangle width direction, v its height direction.
ARMS = (
    ("+X", V(1, 0, 0), V(0, 1, 0), V(0, 0, 1)),
    ("-X", V(-1, 0, 0), V(0, 1, 0), V(0, 0, 1)),
    ("+Y", V(0, 1, 0), V(1, 0, 0), V(0, 0, 1)),
    ("-Y", V(0, -1, 0), V(1, 0, 0), V(0, 0, 1)),
    ("+Z", V(0, 0, 1), V(1, 0, 0), V(0, 1, 0)),
    ("-Z", V(0, 0, -1), V(1, 0, 0), V(0, 1, 0)),
)

PRESETS = (
    ("End cap", "+X"),
    ("Straight coupling", "+X -X"),
    ("L corner (elbow)", "+X +Y"),
    ("T junction", "+X -X +Y"),
    ("3-way corner", "+X +Y +Z"),
    ("Cross", "+X -X +Y -Y"),
    ("4-way side outlet T", "+X -X +Y +Z"),
    ("4-way corner", "+X +Y -Y +Z"),
    ("5-way", "+X -X +Y -Y +Z"),
    ("6-way", "+X -X +Y -Y +Z -Z"),
)


# Profile values that take an offset, with their labels.
OFFSETS = (("wall", "Wall thickness"), ("stop", "Stop distance"), ("length", "Length"),
           ("lip", "Stop lip"))


class JunctionError(Exception):
    pass


# ------------------------------------------------------------------ profiles

def _p(category, name, shape, size, height, outer, wall, stop, length, lip):
    return {"category": category, "name": name, "shape": shape, "size": size, "height": height, "outer": outer,
            "wall": wall, "stop": stop, "length": length, "lip": lip}


DEFAULT_PROFILES = (
    _p("Round tube", "Ø16", "circle", 16.0, 0.0, "circle", 2.5, 15.0, 30.0, 1.5),
    _p("Round tube", "Ø20", "circle", 20.0, 0.0, "circle", 2.5, 18.0, 35.0, 1.5),
    _p("Round tube", "Ø25", "circle", 25.0, 0.0, "circle", 3.0, 22.0, 42.0, 2.0),
    _p("Round rod", "Ø8", "circle", 8.0, 0.0, "circle", 3.0, 12.0, 22.0, 0.0),
    _p("Round rod", "Ø8, square outside", "circle", 8.0, 0.0, "square", 3.0, 12.0, 22.0, 0.0),
    _p("Square tube", "20×20", "square", 20.0, 0.0, "square", 2.5, 18.0, 35.0, 1.5),
    _p("Square tube", "25×25", "square", 25.0, 0.0, "square", 3.0, 22.0, 42.0, 2.0),
    _p("Rectangular tube", "40×20", "rectangle", 40.0, 20.0, "rectangle", 3.0, 20.0, 45.0, 1.5),
)


def default_profiles():
    return [dict(p) for p in DEFAULT_PROFILES]


def profiles_path():
    return os.path.join(App.getUserAppDataDir(), "AutomatedPartDesign", "junction_profiles.json")


def validate_profile(p):
    """Return an error string, or None if the profile is usable."""
    if not str(p.get("category", "")).strip():
        return "Category is empty"
    if not str(p.get("name", "")).strip():
        return "Name is empty"
    for key in ("shape", "outer"):
        if p.get(key) not in SHAPES:
            return "Unknown shape '%s'" % p.get(key)
    try:
        if float(p["size"]) <= 0:
            return "Size must be greater than 0"
        if p["shape"] == "rectangle" and float(p.get("height", 0.0)) <= 0:
            return "Rectangle height must be greater than 0"
        if float(p["wall"]) <= 0:
            return "Wall thickness must be greater than 0"
        if float(p["stop"]) <= 0:
            return "Stop distance must be greater than 0"
        if float(p["stop"]) >= float(p["length"]):
            return "Stop distance must be shorter than the length"
        if float(p.get("lip", 0.0)) < 0:
            return "Stop lip must not be negative"
    except (KeyError, TypeError, ValueError):
        return "Sizes must be numbers"
    return None


def _clean(p):
    q = dict(p)
    for key in ("size", "height", "wall", "stop", "length", "lip"):
        q[key] = float(q.get(key, 0.0))
    return q


def load_profiles():
    path = profiles_path()
    if not os.path.isfile(path):
        return default_profiles()
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        profiles = [dict({"category": "Custom"}, **p) for p in data.get("profiles", [])]
        return [_clean(p) for p in profiles if validate_profile(p) is None]
    except (OSError, ValueError, AttributeError) as e:
        App.Console.PrintWarning(
            "Automated Part Design: could not read %s (%s), using defaults\n" % (path, e))
        return default_profiles()


def store_profiles(profiles):
    save_profiles(profiles, profiles_path())


def categories(profiles):
    return list(dict.fromkeys(p["category"] for p in profiles))


def describe(p):
    if p["shape"] == "circle":
        socket = "Ø%g" % p["size"]
    elif p["shape"] == "square":
        socket = "%g×%g" % (p["size"], p["size"])
    else:
        socket = "%g×%g" % (p["size"], p["height"])
    lip = "stop lip %g" % p["lip"] if p.get("lip", 0.0) > 0 else "no stop lip"
    return "%s %s socket, %s outside, wall %g, stop %g, length %g, %s" % (
        SHAPE_LABELS[p["shape"]], socket, SHAPE_LABELS[p["outer"]].lower(), p["wall"],
        p["stop"], p["length"], lip)


# ------------------------------------------------------------------ geometry

def effective(p, spec):
    """The arm profile with the spec's offsets added."""
    offsets = spec.get("offsets") or {}
    q = dict(p)
    for key, _ in OFFSETS:
        q[key] = float(p.get(key, 0.0)) + float(offsets.get(key, 0.0))
    if not has_lip(p, spec):
        q["lip"] = 0.0
    return q


def has_lip(p, spec):
    """Whether the arm gets a stop lip: the profile has one and stop lips are on."""
    return spec.get("stop_lip", True) and float(p.get("lip", 0.0)) > 0


def _total(label, base, offset):
    return "%s %g %s %g = %g mm" % (label, base, "−" if offset < 0 else "+", abs(offset), base + offset)


def _center_zone(arms, clearance):
    """Half size of the center zone: half the largest outside size of the arms."""
    return max(max(_outer(e, *_socket_dims(e, clearance))[1:]) for _, e in arms) / 2


def _hollow(spec, arms):
    # a lone arm has nothing to connect to: its passage would only open the back face
    return spec.get("mode", "Hollow") == "Hollow" and len(arms) > 1


def check(spec):
    """Every reason the junction cannot be built (profile + offsets), without building it."""
    arms = [(ARMS[i], a) for i, a in enumerate(spec["arms"]) if a]
    if not arms:
        return ["Enable at least one arm"]
    clearance = float(spec.get("clearance", 0.0))
    offsets = spec.get("offsets") or {}
    hollow = _hollow(spec, arms)
    errors = []
    for arm, p in arms:
        error = validate_profile(p)
        if error:
            errors.append("%s arm (%s %s): %s" % (arm[0], p.get("category"), p.get("name"), error))
            continue
        e, problems = effective(p, spec), []
        sizes = [("Socket size", p["size"])]
        if p["shape"] == "rectangle":
            sizes.append(("Socket height", p["height"]))
        for label, base in sizes:
            if base + clearance <= 0:
                problems.append(_total(label, base, clearance) + ", must be greater than 0")
        for key, label in OFFSETS:
            off = float(offsets.get(key, 0.0))
            if key == "lip":
                # solid junctions have no passage; 0 = no lip, only an offset can go below
                if hollow and has_lip(p, spec) and e[key] < 0:
                    problems.append(_total(label, p[key], off) + ", must not be negative "
                                    "(0 = no stop lip)")
            elif e[key] <= 0:
                problems.append(_total(label, p[key], off) + ", must be greater than 0")
        if not problems and e["stop"] >= e["length"]:
            problems.append("stop distance %g mm must be shorter than the length %g mm"
                            % (e["stop"], e["length"]))
        if not problems and hollow:
            w, h = _socket_dims(e, clearance)
            if min(w, h) - 2 * e["lip"] <= 0:
                problems.append("stop lip %g mm closes the %g mm wide passage"
                                % (e["lip"], min(w, h)))
        errors += ["%s arm: %s" % (arm[0], text) for text in problems]
    if spec.get("ribs") and float(spec.get("rib_thickness", 0.0)) <= 0:
        errors.append("Rib thickness %g mm must be greater than 0" % float(spec.get("rib_thickness", 0.0)))
    if errors:
        return errors
    eff = [(arm, effective(p, spec)) for arm, p in arms]
    c = _center_zone(eff, clearance)
    if spec.get("ribs"):
        d = float(spec.get("rib_end", 0.0))
        if d < 0:
            errors.append("Rib end distance %g mm must not be negative" % d)
        for arm, e in eff if d >= 0 else ():
            ribbed = any(abs(arm[1].dot(o[1])) < 1e-9 for o, _ in eff)
            # the rib runs along the other arms' walls: it must get past them (the center zone)
            if ribbed and e["length"] - d <= c:
                errors.append("%s arm: ribs ending %g mm before the %g mm long arm's tip do not "
                              "reach past the center zone (%g mm from the center)"
                              % (arm[0], d, e["length"], c))
    if errors or spec.get("center", True):
        return errors
    for arm, e in eff:
        if e["length"] <= c:
            errors.append("%s arm: length %g mm ends inside the center zone (%g mm), so "
                          "nothing of it is left without the center zone" % (arm[0], e["length"], c))
        elif e["length"] - e["stop"] <= c and (not hollow or has_lip(e, spec)):
            errors.append("%s arm: the socket floor (%g mm from the center) lies in the removed "
                          "center zone (%g mm), so nothing stops the %s; shorten the stop "
                          "distance or lengthen the arm" % (arm[0], e["length"] - e["stop"], c,
                                                            "pipe" if hollow else "rod"))
    return errors


def _socket_dims(p, clearance):
    w = p["size"] + clearance
    h = w if p["shape"] != "rectangle" else p["height"] + clearance
    return w, h


def _outer(p, w, h):
    """Outer (shape, width, height) around a socket of w × h."""
    t = 2 * p["wall"]
    if p["outer"] == "circle":
        d = (w if p["shape"] == "circle" else math.hypot(w, h)) + t
        return "circle", d, d
    if p["outer"] == "square":
        s = max(w, h) + t
        return "square", s, s
    return "rectangle", w + t, h + t


def _prism(shape, w, h, a, b, arm, rotate):
    """Prism of the profile along the arm axis, from distance a to b off the center."""
    _, axis, u, v = arm
    if rotate:
        u, v = v, u
    base = axis * a
    if shape == "circle":
        wire = Part.Wire(Part.makeCircle(w / 2, base, axis))
    else:
        pts = [base + u * (su * w / 2) + v * (sv * h / 2)
               for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1), (-1, -1))]
        wire = Part.makePolygon(pts)
    return Part.Face(wire).extrude(axis * (b - a))


def _half_extent(section, toward):
    """Half the outside size of an arm section (shape, w, h, length, arm, rotate) toward a
    direction perpendicular to the arm."""
    _, w, h, _, arm, rotate = section
    u = arm[3] if rotate else arm[2]  # width direction, as in _prism()
    return w / 2 if abs(u.dot(toward)) > 0.5 else h / 2


def _fuse(shapes):
    return shapes[0] if len(shapes) == 1 else shapes[0].multiFuse(shapes[1:])


def _body(sections, reach):
    """Arms (shape, w, h, length, arm, rotate) from the center plus the seamless hub."""
    parts = [_prism(s, w, h, 0, l, arm, rot) for s, w, h, l, arm, rot in sections]
    per_axis = {}
    for s, w, h, l, arm, rot in sections:
        key = tuple(abs(c) for c in arm[1])
        per_axis.setdefault(key, []).append(_prism(s, w, h, -reach, reach, arm, rot))
    if len(per_axis) >= 2:  # arms on one axis only meet flat at the center
        hub = None
        for prisms in per_axis.values():
            fused = _fuse(prisms)
            hub = fused if hub is None else hub.common(fused)
        parts.append(hub)
    return _fuse(parts)


def build(spec):
    """spec: {"mode", "clearance", "offsets": {key: mm}, "stop_lip": bool, "center": bool,
    "ribs": bool, "rib_thickness": mm, "rib_end": mm, "arms": 6 × (profile + "rotate") or None}.
    Returns (solid, warnings). Raises JunctionError for unusable input."""
    errors = check(spec)
    if errors:
        raise JunctionError("\n".join(errors))
    arms = [(ARMS[i], effective(a, spec)) for i, a in enumerate(spec["arms"]) if a]
    clearance = float(spec.get("clearance", 0.0))
    hollow = _hollow(spec, arms)
    outer, sockets, passages = [], [], []
    for arm, p in arms:
        rot = bool(p.get("rotate"))
        w, h = _socket_dims(p, clearance)
        os_, ow, oh = _outer(p, w, h)
        outer.append((os_, ow, oh, p["length"], arm, rot))
        # the socket runs 1 mm past the tip so the cut opens the end face cleanly
        sockets.append((arm[0], _prism(p["shape"], w, h, p["length"] - p["stop"],
                                       p["length"] + 1, arm, rot)))
        if hollow:
            lip = p.get("lip", 0.0)
            pw, ph = w - 2 * lip, h - 2 * lip
            # passage reaches halfway into the socket so the two fuse into one cavity
            passages.append((p["shape"], pw, ph, p["length"] - p["stop"] / 2, arm, rot))

    reach = max(max(o[1], o[2]) for o in outer)
    cavities = [s for _, s in sockets]
    if spec.get("center", True):
        body = _body(outer, reach)
        if passages:
            cavities.append(_body(passages, reach))
    else:
        c = reach / 2  # = _center_zone()
        body = _fuse([_prism(s, w, h, c, l, arm, rot) for s, w, h, l, arm, rot in outer])
        # passages open the inner end of each sleeve (1 mm before it, for a clean cut)
        cavities += [_prism(s, w, h, min(c, l) - 1, l, arm, rot) for s, w, h, l, arm, rot in passages]

    warnings = []
    if spec.get("ribs"):
        t = float(spec["rib_thickness"])
        ribs = []
        d = float(spec.get("rib_end", 0.0))
        for i, (oa, pa) in enumerate(zip(outer, (p for _, p in arms))):
            for ob, pb in zip(outer[i + 1:], (p for _, p in arms[i + 1:])):
                a, b = oa[4][1], ob[4][1]
                if abs(a.dot(b)) > 1e-9:
                    continue  # same axis: no corner between them
                n = a.cross(b)
                la, lb = pa["length"] - d, pb["length"] - d
                # the rib's tips sit on the arms' inside walls (the walls facing each other),
                # d before the tips; inside the arms it runs back to their axes so it fuses in
                ea, eb = _half_extent(oa, b), _half_extent(ob, a)
                pts = [V(0, 0, 0), a * la, a * la + b * ea, b * lb + a * eb, b * lb]
                rib = Part.Face(Part.makePolygon(pts + [pts[0]]))
                ribs.append(rib.extrude(n * t).translated(n * (-t / 2)))
        if ribs and not spec.get("center", True):
            # the removed center zone stays empty: cut the ribs where the hub and the arms'
            # inner ends would be (all of the full body inside the zone's cube)
            c = reach / 2
            zone = _body(outer, reach).common(Part.makeBox(2 * c, 2 * c, 2 * c, V(-c, -c, -c)))
            ribs = [r.cut(zone) for r in ribs]
        if ribs:
            body = body.multiFuse(ribs)
        else:
            warnings.append("No ribs: ribs go between perpendicular arms, this junction has none")

    solid = body.cut(_fuse(cavities)).removeSplitter()
    if not solid.isValid():
        # ponytail: OCC booleans now and then leave tolerance faults (e.g. square sleeves
        # touching edge to edge plus ribs); a shape fix repairs those, anything else is refused
        solid.fix(1e-7, 1e-7, 1e-7)
        if not solid.isValid():
            raise JunctionError("The geometry kernel could not build a valid solid for these "
                                "settings; try a slightly different rib thickness or length")
    if len(solid.Solids) == 1:
        solid = solid.Solids[0]
    else:
        warnings.append("The junction is %d separate pieces: turn on the center zone or ribs "
                        "between perpendicular arms to hold them together" % len(solid.Solids))

    for i in range(len(sockets)):
        for j in range(i + 1, len(sockets)):
            if sockets[i][1].common(sockets[j][1]).Volume > 1e-6:
                warnings.append("Sockets %s and %s overlap: inserted pipes/rods would hit each "
                                "other. Lengthen the arms or reduce the stop distance."
                                % (sockets[i][0], sockets[j][0]))
    return solid, warnings


# ------------------------------------------------------------------ document object

class Junction:
    """Part::FeaturePython proxy. APD_Arms holds the arm profiles as JSON."""

    def __init__(self, obj):
        obj.Proxy = self
        self.setup(obj)

    def setup(self, obj):
        if not hasattr(obj, "APD_Mode"):
            obj.addProperty("App::PropertyEnumeration", "APD_Mode", "Junction",
                            "Hollow: connected passages; Solid: rods stop at the socket floor")
            obj.APD_Mode = list(MODES)
        if getattr(obj, "APD_Clearance", None) is not None and \
                obj.getTypeIdOfProperty("APD_Clearance") != "App::PropertyDistance":
            value = float(obj.APD_Clearance)  # was a Length, which cannot be negative
            obj.removeProperty("APD_Clearance")
            obj.addProperty("App::PropertyDistance", "APD_Clearance", "Junction")
            obj.APD_Clearance = value
        if not hasattr(obj, "APD_Clearance"):
            obj.addProperty("App::PropertyDistance", "APD_Clearance", "Junction",
                            "Added to the socket width/diameter (fit for printing)")
        if not hasattr(obj, "APD_StopLip"):
            obj.addProperty("App::PropertyBool", "APD_StopLip", "Junction",
                            "Hollow: pipes stop against a lip at the stop distance; off = "
                            "passages as wide as the sockets")
            obj.APD_StopLip = True
        if not hasattr(obj, "APD_CenterZone"):
            obj.addProperty("App::PropertyBool", "APD_CenterZone", "Junction",
                            "Fill the center where the arms meet; off = only the arm sleeves")
            obj.APD_CenterZone = True
        if not hasattr(obj, "APD_Ribs"):
            obj.addProperty("App::PropertyBool", "APD_Ribs", "Junction",
                            "Triangular ribs between every two perpendicular arms")
        if not hasattr(obj, "APD_RibThickness"):
            obj.addProperty("App::PropertyLength", "APD_RibThickness", "Junction",
                            "Thickness of the ribs")
            obj.APD_RibThickness = 2.0
        if not hasattr(obj, "APD_RibEndDistance"):
            obj.addProperty("App::PropertyLength", "APD_RibEndDistance", "Junction",
                            "How far before the arm tips the ribs end")
        for key, label in OFFSETS:
            name = "APD_%sOffset" % key.capitalize()
            if not hasattr(obj, name):
                obj.addProperty("App::PropertyDistance", name, "Junction",
                                "Added to every arm's %s (negative to reduce)" % label.lower())
        if not hasattr(obj, "APD_Arms"):
            obj.addProperty("App::PropertyString", "APD_Arms", "Junction",
                            "Arm profiles (+X, -X, +Y, -Y, +Z, -Z) as JSON; edit with the panel")
            obj.setEditorMode("APD_Arms", 1)
            obj.APD_Arms = json.dumps([None] * 6)

    def onDocumentRestored(self, obj):
        self.setup(obj)

    def execute(self, obj):
        shape, warnings = build(read_spec(obj))
        for w in warnings:
            App.Console.PrintWarning("%s: %s\n" % (obj.Label, w))
        obj.Shape = shape

    def dumps(self):
        return None

    def loads(self, state):
        return None


def read_spec(obj):
    arms = [dict({"category": "Custom"}, **a) if a else None for a in json.loads(obj.APD_Arms)]
    offsets = {key: float(getattr(obj, "APD_%sOffset" % key.capitalize(), 0.0)) for key, _ in OFFSETS}
    return {"mode": obj.APD_Mode, "clearance": float(obj.APD_Clearance), "offsets": offsets,
            "stop_lip": bool(obj.APD_StopLip), "center": bool(obj.APD_CenterZone),
            "ribs": bool(obj.APD_Ribs), "rib_thickness": float(obj.APD_RibThickness),
            "rib_end": float(obj.APD_RibEndDistance), "arms": arms}


def write_spec(obj, spec):
    obj.APD_Mode = spec["mode"]
    obj.APD_Clearance = spec["clearance"]
    obj.APD_StopLip = bool(spec.get("stop_lip", True))
    obj.APD_CenterZone = bool(spec.get("center", True))
    obj.APD_Ribs = bool(spec.get("ribs", False))
    obj.APD_RibThickness = float(spec.get("rib_thickness", 2.0))
    obj.APD_RibEndDistance = float(spec.get("rib_end", 0.0))
    for key, _ in OFFSETS:
        setattr(obj, "APD_%sOffset" % key.capitalize(), (spec.get("offsets") or {}).get(key, 0.0))
    obj.APD_Arms = json.dumps(spec["arms"])


def is_junction(obj):
    return isinstance(getattr(obj, "Proxy", None), Junction)


def find_junction(obj):
    """The junction behind obj: itself, a body built on it or that body's BaseFeature."""
    if obj is not None and (obj.isDerivedFrom("PartDesign::Body") or
                            obj.isDerivedFrom("PartDesign::FeatureBase")):
        obj = obj.BaseFeature
    return obj if is_junction(obj) else None


def body_of(obj):
    """The PartDesign Body that uses this junction as its base feature, or None."""
    return next((o for o in obj.InList
                 if o.isDerivedFrom("PartDesign::Body") and o.BaseFeature == obj), None)


def make_body(obj):
    """Make the junction the base feature of a new PartDesign Body, so sketches, pockets,
    fillets, flush pockets... can build on it and follow when it changes. The body takes
    over the placement (a body ignores its base feature's placement)."""
    body = obj.Document.addObject("PartDesign::Body", "JunctionBody")
    body.Label = obj.Label + " body"
    body.Placement = obj.Placement
    obj.Placement = App.Placement()
    obj.setEditorMode("Placement", 1)  # move the body instead
    set_base_feature(body, obj)
    return body


def make_junction(doc, spec):
    obj = doc.addObject("Part::FeaturePython", "Junction")
    Junction(obj)
    write_spec(obj, spec)
    return obj
