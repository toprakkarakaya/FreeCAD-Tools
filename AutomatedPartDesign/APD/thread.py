"""Thread tool: standard thread table and document-side logic (no GUI).

Result in the body:
    ThreadProfile   sketch attached (SectionOfRevolution) to the circular edge at
                    the start end of the picked cylindrical face. Its Y axis runs
                    along the cylinder axis toward the other end, X is radial. It
                    holds the groove profile (basic profile of the standard).
    Thread          PartDesign SubtractiveHelix of ThreadProfile around its V axis.

External threads assume the face is the major diameter (bolt), internal threads
the minor diameter (tapped hole). The groove is cut a little past the face, so a
face slightly off the nominal size still gets a complete thread.

The settings are stored as APD_ properties of Thread. find_thread() collects a
thread from either object, read_spec() reads it back and build_thread() with
those parts updates it in place.
"""

import math

import FreeCAD as App
import Part
import Sketcher

from . import geometry as G

V = App.Vector
INCH = 25.4


class ThreadError(Exception):
    pass


def _metric(rows):
    return [(name, d, p) for name, d, p in rows]


def _unified(rows):
    return [(name, d * INCH, INCH / tpi) for name, d, tpi in rows]


def _inch(rows):
    return [(name, d, INCH / tpi) for name, d, tpi in rows]


# standard name -> (form, [(size name, nominal diameter mm, pitch mm)])
STANDARDS = {
    "ISO metric coarse (ISO 261 / DIN 13-1)": ("iso60", _metric([
        ("M1", 1.0, 0.25), ("M1.2", 1.2, 0.25), ("M1.4", 1.4, 0.3), ("M1.6", 1.6, 0.35),
        ("M2", 2.0, 0.4), ("M2.5", 2.5, 0.45), ("M3", 3.0, 0.5), ("M3.5", 3.5, 0.6),
        ("M4", 4.0, 0.7), ("M5", 5.0, 0.8), ("M6", 6.0, 1.0), ("M8", 8.0, 1.25),
        ("M10", 10.0, 1.5), ("M12", 12.0, 1.75), ("M14", 14.0, 2.0), ("M16", 16.0, 2.0),
        ("M18", 18.0, 2.5), ("M20", 20.0, 2.5), ("M22", 22.0, 2.5), ("M24", 24.0, 3.0),
        ("M27", 27.0, 3.0), ("M30", 30.0, 3.5), ("M33", 33.0, 3.5), ("M36", 36.0, 4.0),
        ("M42", 42.0, 4.5), ("M48", 48.0, 5.0), ("M56", 56.0, 5.5), ("M64", 64.0, 6.0),
    ])),
    "ISO metric fine (ISO 261 / DIN 13-2..11)": ("iso60", _metric([
        ("M3x0.35", 3.0, 0.35), ("M4x0.5", 4.0, 0.5), ("M5x0.5", 5.0, 0.5),
        ("M6x0.75", 6.0, 0.75), ("M8x0.75", 8.0, 0.75), ("M8x1", 8.0, 1.0),
        ("M10x0.75", 10.0, 0.75), ("M10x1", 10.0, 1.0), ("M10x1.25", 10.0, 1.25),
        ("M12x1", 12.0, 1.0), ("M12x1.25", 12.0, 1.25), ("M12x1.5", 12.0, 1.5),
        ("M14x1.5", 14.0, 1.5), ("M16x1.5", 16.0, 1.5), ("M18x1.5", 18.0, 1.5),
        ("M20x1.5", 20.0, 1.5), ("M22x1.5", 22.0, 1.5), ("M24x2", 24.0, 2.0),
        ("M27x2", 27.0, 2.0), ("M30x2", 30.0, 2.0), ("M36x3", 36.0, 3.0),
    ])),
    "Unified coarse (UNC)": ("iso60", _unified([
        ("#1-64", 0.073, 64), ("#2-56", 0.086, 56), ("#3-48", 0.099, 48), ("#4-40", 0.112, 40),
        ("#5-40", 0.125, 40), ("#6-32", 0.138, 32), ("#8-32", 0.164, 32), ("#10-24", 0.190, 24),
        ("#12-24", 0.216, 24), ("1/4-20", 0.25, 20), ("5/16-18", 0.3125, 18),
        ("3/8-16", 0.375, 16), ("7/16-14", 0.4375, 14), ("1/2-13", 0.5, 13),
        ("9/16-12", 0.5625, 12), ("5/8-11", 0.625, 11), ("3/4-10", 0.75, 10),
        ("7/8-9", 0.875, 9), ("1-8", 1.0, 8),
    ])),
    "Unified fine (UNF)": ("iso60", _unified([
        ("#0-80", 0.060, 80), ("#1-72", 0.073, 72), ("#2-64", 0.086, 64), ("#3-56", 0.099, 56),
        ("#4-48", 0.112, 48), ("#5-44", 0.125, 44), ("#6-40", 0.138, 40), ("#8-36", 0.164, 36),
        ("#10-32", 0.190, 32), ("#12-28", 0.216, 28), ("1/4-28", 0.25, 28),
        ("5/16-24", 0.3125, 24), ("3/8-24", 0.375, 24), ("7/16-20", 0.4375, 20),
        ("1/2-20", 0.5, 20), ("9/16-18", 0.5625, 18), ("5/8-18", 0.625, 18),
        ("3/4-16", 0.75, 16), ("7/8-14", 0.875, 14), ("1-12", 1.0, 12),
    ])),
    "Metric trapezoidal (ISO 2904 / DIN 103)": ("trapezoidal", _metric([
        ("Tr8x1.5", 8.0, 1.5), ("Tr10x2", 10.0, 2.0), ("Tr12x3", 12.0, 3.0),
        ("Tr14x3", 14.0, 3.0), ("Tr16x4", 16.0, 4.0), ("Tr18x4", 18.0, 4.0),
        ("Tr20x4", 20.0, 4.0), ("Tr22x5", 22.0, 5.0), ("Tr24x5", 24.0, 5.0),
        ("Tr26x5", 26.0, 5.0), ("Tr28x5", 28.0, 5.0), ("Tr30x6", 30.0, 6.0),
        ("Tr32x6", 32.0, 6.0), ("Tr36x6", 36.0, 6.0), ("Tr40x7", 40.0, 7.0),
    ])),
    "Round thread Rd (DIN 405)": ("round", _inch(
        [("Rd%d x 1/10\"" % d, d, 10) for d in (8, 9, 10, 11, 12)]
        + [("Rd%d x 1/8\"" % d, d, 8) for d in (14, 16, 18, 20, 22, 24, 26, 28, 30, 32, 36, 38)]
        + [("Rd%d x 1/6\"" % d, d, 6) for d in (40, 42, 44, 46, 48, 50, 52, 55, 60, 65, 70, 75,
                                                80, 85, 90, 95, 100)])),
    "Pipe thread G (ISO 228-1 / DIN EN ISO 228)": ("whitworth", _inch([
        ("G1/16", 7.723, 28), ("G1/8", 9.728, 28), ("G1/4", 13.157, 19), ("G3/8", 16.662, 19),
        ("G1/2", 20.955, 14), ("G5/8", 22.911, 14), ("G3/4", 26.441, 14), ("G7/8", 30.201, 14),
        ("G1", 33.249, 11), ("G1 1/8", 37.897, 11), ("G1 1/4", 41.910, 11),
        ("G1 1/2", 47.803, 11), ("G1 3/4", 53.746, 11), ("G2", 59.614, 11),
        ("G2 1/4", 65.710, 11), ("G2 1/2", 75.184, 11), ("G3", 87.884, 11),
        ("G4", 113.030, 11),
    ])),
}

FORMS = {"iso60": "60° V (ISO 68-1 / UN)", "trapezoidal": "30° trapezoidal",
         "round": "30° round (DIN 405)", "whitworth": "55° Whitworth"}

# symmetric forms with equally rounded crests and roots: (half flank angle, depth / pitch)
ROUNDED = {"round": (15.0, 0.5), "whitworth": (27.5, 0.640327)}


def depth(form, pitch):
    """Basic thread depth: the face of an internal thread is this much (on the
    radius) inside the nominal diameter."""
    if form == "iso60":
        return 5 * math.sqrt(3) / 16 * pitch  # 5/8 of the fundamental triangle height
    if form == "trapezoidal":
        return pitch / 2
    return ROUNDED[form][1] * pitch


def _arc_mid(c, r, p, q):
    """Point halfway along the (short) arc of circle (c, r) from p to q."""
    m = (p[0] + q[0] - 2 * c[0], p[1] + q[1] - 2 * c[1])
    n = math.hypot(*m)
    return (c[0] + r * m[0] / n, c[1] + r * m[1] / n)


def groove(form, internal, pitch):
    """Groove cut into the face by the basic profile.

    Returns (width at the face, path): the path runs from about (-width/2, 0)
    to (width/2, 0) in (axial, depth) coordinates, depth into the material from
    the face, as [("line", p, q) or ("arc", p, mid, q)]. The face is the major
    diameter of external threads and the minor diameter of internal threads.
    Roots are rounded tangent to the flanks: ISO 68-1 R = H/6 for external
    threads (gives d3 = d - 1.22687 P), H/12 for internal ones.
    """
    p = pitch
    if form in ("iso60", "trapezoidal"):
        if form == "iso60":
            H = math.sqrt(3) / 2 * p
            w, b, bulge = (3 * p / 4, p / 8, H / 24) if internal else (7 * p / 8, p / 4, H / 12)
        else:
            t = p / 2 * math.tan(math.radians(15))
            w, b, bulge = p / 2 + t, p / 2 - t, 0.0
        h = depth(form, p)
        left, right = (-b / 2, h), (b / 2, h)
        bottom = ("arc", left, (0.0, h + bulge), right) if bulge else ("line", left, right)
        return w, [("line", (-w / 2, 0.0), left), bottom, ("line", right, (w / 2, 0.0))]

    half, h = ROUNDED[form]
    h *= p
    a = math.radians(half)
    r = (p / 4 * math.cos(a) - h / 2 * math.sin(a)) / (1 - math.sin(a))

    def foot(c):  # point of the left flank nearest to c (tangent point)
        qa, qd = -p / 4, h / 2
        t = (c[0] - qa) * math.sin(a) + (c[1] - qd) * math.cos(a)
        return (qa + t * math.sin(a), qd + t * math.cos(a))

    crest, root = (-p / 2, r), (0.0, h - r)
    # Start a hair past the crest top: adjacent turns must not touch.
    e = 0.01 * p
    s = (-p / 2 + e, r - math.sqrt(r * r - e * e))
    t1, t2 = foot(crest), foot(root)
    half_path = [("arc", s, _arc_mid(crest, r, s, t1), t1), ("line", t1, t2),
                 ("arc", t2, _arc_mid(root, r, t2, (0.0, h)), (0.0, h))]
    mirror = [(kind,) + tuple((-x, y) for x, y in reversed(pts))
              for kind, *pts in reversed(half_path)]
    return p - 2 * e, half_path + mirror


def face_diameter(form, internal, diameter, pitch):
    """Diameter the cylindrical face should have for this thread."""
    return diameter - 2 * depth(form, pitch) if internal else diameter


def thread_radius(spec):
    """Radius the face must have for this thread: the minor radius of internal
    threads, the major radius of external ones. Clearance widens the gap between
    bolt and nut (on the diameter)."""
    if spec["internal"]:
        return (spec["diameter"] + spec["clearance"]) / 2 - depth(spec["form"], spec["pitch"])
    return (spec["diameter"] - spec["clearance"]) / 2


def profile_geometry(spec, y0):
    """Closed groove profile as sketch geometry (x radial, y axial), centered on
    y0, cut into a face at thread_radius()."""
    form, internal, pitch = spec["form"], spec["internal"], spec["pitch"]
    r = thread_radius(spec)
    k = 1 if internal else -1  # groove goes outward / inward
    # Reach past the face so the cut is clean.
    reach = pitch / 2
    if internal:
        reach = min(reach, 0.9 * r)
    _, path = groove(form, internal, pitch)
    first, last = path[0][1], path[-1][-1]
    path = [("line", (first[0], -reach), first)] + path + [
        ("line", last, (last[0], -reach)), ("line", (last[0], -reach), (first[0], -reach))]

    def pt(q):
        return V(r + k * q[1], y0 + q[0], 0)

    geo = []
    for kind, *pts in path:
        if kind == "line":
            geo.append(Part.LineSegment(pt(pts[0]), pt(pts[1])))
        else:
            arc = Part.ArcOfCircle(*map(pt, pts))
            if arc.Axis.z < 0:  # sketch arcs must run counterclockwise around +Z
                arc = Part.ArcOfCircle(*map(pt, reversed(pts)))
            geo.append(arc)
    return geo


# --------------------------------------------------------------------------
# Cylindrical face
# --------------------------------------------------------------------------

def _subtract(intervals, a, b):
    out = []
    for x, y in intervals:
        if b <= x or a >= y:
            out.append((x, y))
            continue
        if a > x:
            out.append((x, a))
        if b < y:
            out.append((b, y))
    return out


def _open_end(shape, center, axis, radius, t, outward, internal):
    """True if nothing is just past this end of the face on the open side of the
    surface (outside a shaft, inside a hole): a free rod tip or through hole, but not
    a shoulder, a hole bottom or the hub of a junction. Threads may run out there."""
    x = axis.cross(V(0, 0, 1) if abs(axis.z) < 0.9 else V(1, 0, 0)).normalize()
    y = axis.cross(x)
    d = 0.02 * radius
    r = radius - d if internal else radius + d
    base = center + axis * (t + outward * d)
    return not any(shape.isInside(base + (x * math.cos(a) + y * math.sin(a)) * r, 1e-7, True)
                   for a in (2 * math.pi * k / 16 for k in range(16)))


def cylinder_info(feature, face_name, near=None):
    """Axis, ends and kind of the threadable part of a cylindrical face, in
    feature (body) coordinates.

    The threadable part is a stretch the face covers all the way around: a junction
    arm stops where it merges into the hub, and a face running straight through a
    junction splits into its arms. With several, the one nearest to `near` (a
    point in feature coordinates) is taken, else the longest.

    Returns dict: radius, axis, ends [Vector, Vector], edges [name or None] (a
    circular edge at each end), open [bool, bool] (see _open_end), length,
    internal. An open end comes first when only one end is open.
    """
    shape = feature.Shape
    try:
        face = shape.getElement(face_name)
    except Exception:
        raise ThreadError("%s.%s no longer exists" % (feature.Label, face_name))
    if not isinstance(face.Surface, Part.Cylinder):
        raise ThreadError("%s.%s is not cylindrical" % (feature.Label, face_name))
    cyl = face.Surface
    radius = cyl.Radius
    axis = V(cyl.Axis).normalize()
    center = V(cyl.Center)
    u0, u1, v0, v1 = face.ParameterRange

    u, v = (u0 + u1) / 2, (v0 + v1) / 2
    p = face.valueAt(u, v)
    radial = p - (center + axis * (p - center).dot(axis))
    internal = face.normalAt(u, v).dot(radial) < 0

    def ring(e):  # circle/arc around the axis at the face radius
        c = e.Curve
        return G._is_circular(e) and abs(c.Radius - radius) < 1e-6 \
            and abs(abs(V(c.Axis).dot(axis)) - 1) < 1e-9 \
            and (V(c.Center) - center).cross(axis).Length < 1e-6

    # Boundary edges other than end rings and lines along the axis (seams) are
    # where the face stops going all around.
    def radial(q):
        return (q - center - axis * (q - center).dot(axis)).normalize()

    spans = [(min(v0, v1), max(v0, v1))]
    for e in face.Edges:
        if ring(e):
            continue
        pts = e.discretize(Deflection=1e-3 * radius)
        first = radial(pts[0])
        if all((radial(q) - first).Length < 1e-6 for q in pts):
            continue  # seam or split line along the axis (may be a B-spline)
        ts = [(q - center).dot(axis) for q in pts]
        spans = _subtract(spans, min(ts), max(ts))
    spans = [sp for sp in spans if sp[1] - sp[0] > 1e-6]
    if not spans:
        raise ThreadError("No part of %s.%s goes all the way around" % (feature.Label, face_name))
    if near is not None:
        t = (near - center).dot(axis)
        a, b = min(spans, key=lambda sp: max(sp[0] - t, t - sp[1], 0))
    else:
        a, b = max(spans, key=lambda sp: sp[1] - sp[0])

    ends = [center + axis * a, center + axis * b]
    edges = []
    for end in ends:
        e = next((e for e in face.Edges if ring(e) and (V(e.Curve.Center) - end).Length < 1e-6), None)
        i = G._index(shape.Edges, e) if e is not None else None
        edges.append("Edge%d" % (i + 1) if i is not None else None)
    open_ = [_open_end(shape, center, axis, radius, a, -1, internal),
             _open_end(shape, center, axis, radius, b, 1, internal)]
    if open_ == [False, True]:
        ends, edges, open_ = ends[::-1], edges[::-1], open_[::-1]
    return {"radius": radius, "axis": axis, "ends": ends, "edges": edges, "open": open_,
            "length": b - a, "internal": internal}


def helix_range(spec, info):
    """(start, end) of the helix sweep along the axis, measured from the start end.
    With run out, a thread reaching an open end (see _open_end) overshoots it by one
    pitch, so the groove cuts through the end face all around instead of stopping
    somewhere in the last turn. At a shoulder or the hub of a junction it stops."""
    pitch, length, s = spec["pitch"], info["length"], spec["start_end"]
    start = spec["offset"]
    end = length if spec["full_length"] else start + spec["length"]
    if spec["run_out"] and start < 1e-9 and info["open"][s]:
        start -= pitch
    if spec["run_out"] and end > length - 1e-9 and info["open"][1 - s]:
        end += pitch
    return start, end


def body_feature(obj, create=False):
    """(body, feature in it) to thread faces of obj on, or (None, None).

    A Part object outside any body (e.g. a junction) is used as the base feature of
    a body: the one it already is the base of, or with create a new one. The base
    feature of a new body drops obj's Placement and the body follows it instead; points
    in obj's shape map to the base feature with base_point().
    """
    body = G.find_body(obj)
    if body is not None:
        return body, obj
    if not obj.isDerivedFrom("Part::Feature"):
        return None, None
    body = next((o for o in obj.InList if o.isDerivedFrom("PartDesign::Body")
                 and o.BaseFeature == obj), None)
    if body is None:
        if not create:
            return None, None
        body = obj.Document.addObject("PartDesign::Body", "Body")
        body.Label = obj.Label + " body"
        G.set_base_feature(body, obj)
        body.setExpression("Placement", "%s.Placement" % obj.Name)
        obj.Document.recompute()
    base = next((o for o in body.Group if o.isDerivedFrom("PartDesign::FeatureBase")), None)
    return (body, base) if base is not None else (None, None)


def base_point(obj, base, point):
    """point on obj's shape in the coordinates of base, the base feature made from obj.
    (A body made by hand in FreeCAD after 1.1 has a base feature with a Placement.)"""
    return base.Placement.multVec(obj.Placement.inverse().multVec(point))


def validate_spec(spec, info=None):
    if spec["form"] not in FORMS:
        raise ThreadError("Unknown thread form %s" % spec["form"])
    if spec["pitch"] <= 0:
        raise ThreadError("Pitch must be greater than 0")
    c = spec["clearance"] if spec["internal"] else -spec["clearance"]
    # deepest point of the profile (1.15: ISO root rounding of external threads)
    if (spec["diameter"] + c) / 2 - depth(spec["form"], spec["pitch"]) * (
            1 if spec["internal"] else 1.15) <= 0:
        raise ThreadError("Diameter is too small for this pitch")
    if spec["offset"] < 0:
        raise ThreadError("Offset must not be negative")
    if info is not None:
        start, end = helix_range(spec, info)
        if end - start <= spec["pitch"]:
            raise ThreadError("The thread must be longer than one pitch (%.3f mm)" % spec["pitch"])


# --------------------------------------------------------------------------
# Building
# --------------------------------------------------------------------------

# spec key -> (property type, documentation); stored on the helix
FIELDS = (
    ("standard", "App::PropertyString", "Thread standard"),
    ("size", "App::PropertyString", "Thread size"),
    ("form", "App::PropertyString", "Thread form (iso60, trapezoidal)"),
    ("internal", "App::PropertyBool", "Internal thread (tapped hole)"),
    ("diameter", "App::PropertyLength", "Nominal (major) diameter"),
    ("pitch", "App::PropertyLength", "Pitch"),
    ("clearance", "App::PropertyDistance", "Added to the gap between bolt and nut (on the diameter)"),
    ("start_end", "App::PropertyInteger", "End of the face the thread starts at (0 or 1)"),
    ("offset", "App::PropertyLength", "Distance of the thread from the start end"),
    ("length", "App::PropertyLength", "Thread length (when not full length)"),
    ("full_length", "App::PropertyBool", "Thread runs to the other end of the face"),
    ("run_out", "App::PropertyBool", "Groove runs out through open ends (not at shoulders)"),
    ("left_handed", "App::PropertyBool", "Left-hand thread"),
)


def _set_prop(obj, ptype, name, value, doc):
    G._set_prop(obj, ptype, name, value, doc, True, group="Thread")


def _attach(sketch, feature, info, start_end):
    """Attach the sketch at the start end: Y along the axis into the face."""
    start, other = info["ends"][start_end], info["ends"][1 - start_end]
    inward = (other - start).normalize() if (other - start).Length > 1e-9 else info["axis"]
    edge = info["edges"][start_end]
    if edge is None:
        # ponytail: fixed placement when the end is not a full circle (slanted/cut face);
        # it does not follow the face, editing the thread updates it.
        sketch.AttachmentSupport = []
        sketch.MapMode = "Deactivated"
        sketch.Placement = App.Placement(start, App.Rotation(V(0, 1, 0), inward))
        return
    sketch.AttachmentSupport = [(feature, edge)]
    sketch.MapMode = "SectionOfRevolution"
    engine = Part.AttachEngine("Attacher::AttachEngine3D")
    engine.References = [(feature, edge)]
    engine.Mode = "SectionOfRevolution"
    pl = engine.calculateAttachedPlacement(App.Placement())
    flip = pl.Rotation.multVec(V(0, 1, 0)).dot(inward) < 0
    sketch.AttachmentOffset = App.Placement(V(), App.Rotation(V(1, 0, 0), 180 if flip else 0))


def _sizing(body, feature, info, spec, parts):
    """Bring the face to thread_radius() over the threaded length, so the thread is
    complete whatever the face diameter: an additive revolution where the face is too
    far from the material (oversize hole, thin shaft), a groove where it is too close.
    Updates or replaces parts["sizing"]; returns the feature, or None if the face fits."""
    radius, length = thread_radius(spec), info["length"]
    a = max(spec["offset"], 0.0)
    b = min(length if spec["full_length"] else spec["offset"] + spec["length"], length)
    grow = (info["radius"] > radius) == info["internal"]
    wanted = None if abs(radius - info["radius"]) < 1e-4 or b - a < 1e-6 else (
        "PartDesign::Revolution" if grow else "PartDesign::Groove")
    sketch, sizing = parts.get("sizing_sketch"), parts.get("sizing")
    if sizing is not None and sizing.TypeId != wanted:
        G._remove_feature(body, sizing)
        G._remove_feature(body, sketch)
        sketch = sizing = None
    if wanted is None:
        return None

    after = parts["helix"].BaseFeature if parts.get("helix") else None
    if sketch is None:
        sketch = G._new_object(body, "Sketcher::SketchObject", "ThreadSizing", after)
    else:
        G.clear_sketch(sketch)
    _set_prop(sketch, "App::PropertyString", "APD_Role", "thread_sizing_profile", "Part of a thread")
    _attach(sketch, feature, info, spec["start_end"])
    r0, r1 = sorted((radius, info["radius"]))
    pts = [V(r0, a, 0), V(r1, a, 0), V(r1, b, 0), V(r0, b, 0)]
    lines = [sketch.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]), False) for i in range(4)]
    sketch.addConstraint([Sketcher.Constraint("Block", i) for i in lines])
    if sizing is None:
        sizing = G._new_object(body, wanted, "ThreadSizing", after)
    sizing.Profile = sketch
    sizing.ReferenceAxis = (sketch, ["V_Axis"])
    sizing.Angle = 360
    _set_prop(sizing, "App::PropertyString", "APD_Role", "thread_sizing", "Part of a thread")
    sizing.Label = sketch.Label = "ThreadSizing %s \u00d8%.3f" % (
        "fill" if grow else "cut", 2 * radius)
    return sizing


def build_thread(feature, face_name, spec, parts=None, near=None):
    """Create the thread on feature.face_name, or update `parts` (from
    find_thread()) in place. near: point on the face (feature coordinates)
    choosing the part of the face, see cylinder_info(). Returns [sketch, helix]."""
    body = G.find_body(feature)
    if body is None:
        raise ThreadError("'%s' is not inside a PartDesign Body" % feature.Label)
    info = cylinder_info(feature, face_name, near)
    spec = dict(spec, internal=info["internal"])
    validate_spec(spec, info)
    parts = parts or {}
    pitch = spec["pitch"]
    start, end = helix_range(spec, info)

    sizing = _sizing(body, feature, info, spec, parts)
    if sizing is not None and not parts:
        body.Tip = sizing  # the thread goes after it

    sketch = parts.get("sketch")
    if sketch is None:
        sketch = body.newObject("Sketcher::SketchObject", "ThreadProfile")
    else:
        G.clear_sketch(sketch)
    _set_prop(sketch, "App::PropertyString", "APD_Role", "thread_profile", "Part of a thread")
    _attach(sketch, feature, info, spec["start_end"])
    geo = profile_geometry(spec, start + pitch / 2)
    lines = [sketch.addGeometry(g, False) for g in geo]
    sketch.addConstraint([Sketcher.Constraint("Block", i) for i in lines])

    helix = parts.get("helix")
    if helix is None:
        helix = body.newObject("PartDesign::SubtractiveHelix", "Thread")
    label = "%s %s" % (spec["size"] or "Thread", "internal" if spec["internal"] else "external")
    sketch.Label = "ThreadProfile " + label
    helix.Label = "Thread " + label
    helix.Profile = sketch
    helix.ReferenceAxis = (sketch, ["V_Axis"])
    helix.Mode = "pitch-height-angle"
    helix.Pitch = pitch
    # The groove spans [start, start + pitch] at the first turn, so the helix
    # rises by the remaining length.
    helix.Height = end - start - pitch
    helix.Angle = 0
    helix.Reversed = False
    helix.LeftHanded = spec["left_handed"]
    _set_prop(helix, "App::PropertyString", "APD_Role", "thread", "Part of a thread")
    for key, ptype, doc in FIELDS:
        _set_prop(helix, ptype, _prop_name(key), spec[key], doc)
    _set_prop(helix, "App::PropertyLinkSub", "APD_Face", (feature, [face_name]),
              "Cylindrical face the thread is on")
    _set_prop(helix, "App::PropertyLink", "APD_Sizing", sizing,
              "Feature bringing the face to the thread diameter (None if it already fits)")
    if near is not None:
        _set_prop(helix, "App::PropertyVector", "APD_Near", near,
                  "Point on the face choosing the threaded part of it (e.g. one junction arm)")
    if not parts:
        body.Tip = helix
    return [sketch, helix]


# --------------------------------------------------------------------------
# Reading back
# --------------------------------------------------------------------------

def _prop_name(key):
    return "APD_" + "".join(w.capitalize() for w in key.split("_"))


def find_thread(obj):
    """{body, sketch, helix, feature, face, near, sizing, sizing_sketch} of the thread `obj` belongs to, or None."""
    r = getattr(obj, "APD_Role", "")
    helix = None
    if r == "thread":
        helix = obj
    elif r in ("thread_profile", "thread_sizing"):
        helix = next((o for o in obj.InList if getattr(o, "APD_Role", "") == "thread"), None)
    if helix is None or not helix.Profile or not helix.APD_Face:
        return None
    feature, subs = helix.APD_Face
    sizing = getattr(helix, "APD_Sizing", None)
    return {"body": G.find_body(helix), "sketch": helix.Profile[0], "helix": helix,
            "feature": feature, "face": subs[0] if subs else None,
            "near": getattr(helix, "APD_Near", None), "sizing": sizing,
            "sizing_sketch": sizing.Profile[0] if sizing is not None and sizing.Profile else None}


def read_spec(parts):
    helix = parts["helix"]
    spec = {}
    for key, ptype, _ in FIELDS:
        v = getattr(helix, _prop_name(key))
        spec[key] = float(getattr(v, "Value", v)) if ptype in (
            "App::PropertyLength", "App::PropertyDistance") else v
    return spec
