# SPDX-License-Identifier: LGPL-2.1-or-later
"""Geometry helpers for Simple Assembly.

Everything in this module works in *component-local* coordinates, i.e. the
coordinate system of a component's own origin (before its Placement is
applied).  Faces, edges and vertices are only used to *derive* joint frames
(offsets from the component origin); they are never used by the solver.
"""

import json
import math

import FreeCAD as App
import Part

Vector = App.Vector

# Surface / curve types whose direction is an axis (sign is arbitrary).
AXIS_TYPES = {
    "Part::GeomCylinder",
    "Part::GeomCone",
    "Part::GeomTorus",
    "Part::GeomSphere",
    "Part::GeomCircle",
    "Part::GeomEllipse",
    "Part::GeomLine",
}

DIRECTION_TOL_DEG = 1.0


# --------------------------------------------------------------------------
# Sub-name handling
# --------------------------------------------------------------------------


def split_sub(sub):
    """Split a sub-name relative to a component.

    'Pad.Face3'            -> ('Pad.', 'Face3', False)
    'Pad.;mapped;:H1.Face3' -> ('Pad.', 'Face3', False)
    'Pad.?Face3'           -> ('Pad.', 'Face3', True)   (reference lost)
    'Body.DatumLine.'      -> ('Body.DatumLine.', '', False) (whole object)
    """
    if not sub:
        return "", "", False
    if "." in sub:
        prefix, elem = sub.rsplit(".", 1)
        segs = prefix.split(".")
    else:
        segs, elem = [], sub
    segs = [s for s in segs if s and not s.startswith(";")]
    prefix = "".join(s + "." for s in segs)
    missing = elem.startswith("?")
    elem = elem.lstrip("?")
    if elem and not element_kind(elem) and not missing:
        prefix, elem = prefix + elem + ".", ""
    return prefix, elem, missing


def element_kind(name):
    for kind in ("Face", "Edge", "Vertex"):
        if name.startswith(kind):
            return kind
    return ""


def parent_shape(comp, prefix):
    """Shape of `comp`/`prefix` in component-local coordinates (or None)."""
    try:
        shape = Part.getShape(comp, prefix, transform=False)
    except Exception:
        return None
    if shape is None or shape.isNull():
        return None
    return shape


def get_element(shape, name):
    if not element_kind(name):
        return None
    try:
        elem = shape.getElement(name)
    except Exception:
        return None
    if elem is None or elem.isNull():
        return None
    return elem


def whole_object_element(comp, prefix):
    """Element standing for a whole picked object (datum, origin axis, sketch line...).

    Returns a Face / Edge / Vertex in component-local coordinates, or None.
    """
    shape = parent_shape(comp, prefix)
    if shape is not None:
        if len(shape.Faces) == 1:
            return shape.Faces[0]
        if not shape.Faces and len(shape.Edges) == 1:
            return shape.Edges[0]
        if not shape.Edges and len(shape.Vertexes) == 1:
            return shape.Vertexes[0]
        return None

    # Origin features (App::Line / App::Plane / App::Point) have no shape:
    # build one from their placement, composed along the path.
    segs = [s for s in prefix.split(".") if s]
    if not segs:
        return None
    base = comp.getLinkedObject(True) if hasattr(comp, "getLinkedObject") else comp
    plc = App.Placement()
    obj = None
    for seg in segs:
        obj = base.Document.getObject(seg) or comp.Document.getObject(seg)
        if obj is None:
            return None
        if hasattr(obj, "Placement"):
            plc = plc.multiply(obj.Placement)
    origin = plc.Base
    if obj.isDerivedFrom("App::Line"):
        d = plc.Rotation.multVec(Vector(1, 0, 0))
        return Part.LineSegment(origin - d * 10, origin + d * 10).toShape()
    if obj.isDerivedFrom("App::Plane"):
        face = Part.makePlane(20, 20, Vector(-10, -10, 0))
        face.transformShape(plc.toMatrix())
        return face
    if obj.isDerivedFrom("App::Point"):
        return Part.Vertex(origin)
    return None


def element_index_name(shape, elem):
    """Name ('Face7', 'Vertex2', ...) of `elem` inside `shape`."""
    kind = elem.ShapeType
    items = {"Face": shape.Faces, "Edge": shape.Edges, "Vertex": shape.Vertexes}.get(kind, [])
    for i, item in enumerate(items, 1):
        if item.isSame(elem):
            return "{}{}".format(kind, i)
    return ""


# --------------------------------------------------------------------------
# Frames
# --------------------------------------------------------------------------


def make_frame(origin, zdir, xhint=None):
    """Placement with Base=origin, Z=zdir and a deterministic X axis."""
    z = Vector(zdir)
    if z.Length < 1e-12:
        z = Vector(0, 0, 1)
    z.normalize()
    hints = ([Vector(xhint)] if xhint is not None else []) + [Vector(1, 0, 0), Vector(0, 1, 0)]
    x = None
    for h in hints:
        cand = h - z * h.dot(z)
        if cand.Length > 1e-6:
            x = cand
            break
    x.normalize()
    y = z.cross(x)
    m = App.Matrix(
        x.x, y.x, z.x, origin.x,
        x.y, y.y, z.y, origin.y,
        x.z, y.z, z.z, origin.z,
        0, 0, 0, 1,
    )
    return App.Placement(m)


def flip_frame(plc):
    """Rotate a frame 180 deg about its own X axis (reverses Z)."""
    return plc.multiply(App.Placement(Vector(), App.Rotation(Vector(1, 0, 0), 180)))


def frame_z(plc):
    return plc.Rotation.multVec(Vector(0, 0, 1))


def geom_type(elem):
    kind = elem.ShapeType
    try:
        if kind == "Face":
            return elem.Surface.TypeId
        if kind == "Edge":
            return elem.Curve.TypeId
    except Exception:
        return "Unknown"
    return "Vertex"


def _axis_point(center, axis, point):
    axis = Vector(axis)
    axis.normalize()
    return center + axis * (point - center).dot(axis)


def element_frame(elem):
    """Default joint frame of an element: (origin, z direction)."""
    kind = elem.ShapeType
    if kind == "Vertex":
        return elem.Point, Vector(0, 0, 1)

    if kind == "Edge":
        curve = elem.Curve
        t = curve.TypeId
        if t == "Part::GeomCircle":
            return curve.Location, curve.Axis
        if t == "Part::GeomEllipse":
            return curve.Center, curve.Axis
        if t == "Part::GeomLine":
            if len(elem.Vertexes) >= 2:
                p0, p1 = elem.Vertexes[0].Point, elem.Vertexes[-1].Point
                return (p0 + p1) * 0.5, p1 - p0
            return curve.Location, curve.Direction  # infinite (datum) line
        u0, u1 = elem.ParameterRange
        um = 0.5 * (u0 + u1)
        return elem.valueAt(um), elem.tangentAt(um)

    # Face
    surf = elem.Surface
    t = surf.TypeId
    cog = elem.CenterOfGravity if hasattr(elem, "CenterOfGravity") else elem.CenterOfMass
    if t == "Part::GeomPlane":
        u0, u1, v0, v1 = elem.ParameterRange
        # normalAt respects the face orientation -> outward normal on solids
        return cog, elem.normalAt(0.5 * (u0 + u1), 0.5 * (v0 + v1))
    if t == "Part::GeomCylinder":
        return _axis_point(surf.Center, surf.Axis, cog), surf.Axis
    if t == "Part::GeomCone":
        return surf.Apex, surf.Axis
    if t in ("Part::GeomSphere", "Part::GeomTorus"):
        return surf.Center, surf.Axis
    u0, u1, v0, v1 = elem.ParameterRange
    return cog, elem.normalAt(0.5 * (u0 + u1), 0.5 * (v0 + v1))


def _sample_points(elem):
    """Points describing an element, used to fit a plane through several picks."""
    if elem.ShapeType == "Vertex":
        return [elem.Point]
    if elem.ShapeType == "Edge":
        if not elem.Vertexes:  # infinite (datum) line
            c = elem.Curve
            return [c.Location, c.Location + c.Direction]
        try:
            return elem.discretize(Number=8)
        except Exception:
            return [v.Point for v in elem.Vertexes]
    return [element_frame(elem)[0]]


def _fit_direction(points):
    """('plane', normal) / ('line', direction) / ('point', None) through points.

    Plain geometry instead of numpy: picks are exact (planar / collinear) point
    sets, and numpy's threaded BLAS can deadlock inside FreeCAD.
    """
    center = Vector()
    for p in points:
        center += p
    center = center * (1.0 / len(points))
    far = max(points, key=lambda p: (p - center).Length)
    u = far - center
    size = u.Length
    if size < 1e-9:
        return "point", None
    best = max((u.cross(p - center) for p in points), key=lambda v: v.Length)
    if best.Length < 1e-9 * size * size:
        u.normalize()
        return "line", u
    best.normalize()
    return "plane", best


def _contains(face, elem):
    items = face.Edges if elem.ShapeType == "Edge" else face.Vertexes
    return any(item.isSame(elem) for item in items)


def _common_face_normal(shape, elems):
    """Outward normal of a planar face of `shape` that contains all `elems`."""
    if shape is None:
        return None
    for face in shape.Faces:
        if face.Surface.TypeId == "Part::GeomPlane" and all(_contains(face, e) for e in elems):
            return element_frame(face)[1]
    return None


def multi_element_frame(elems, shape=None):
    """Joint frame from one or several elements: (origin, z, z_sign_is_arbitrary, kind).

    kind is "plane" when z is the normal of a plane (planar face, plane through
    the picks) and "line" when it is the direction of a line or an axis.

    Position: mean of the vertices if any were picked, else of the edges
    (midpoints / circle centers), else of the faces.
    Direction: first face normal if a face was picked, else the plane (or line)
    through the picked edges / vertices, else +Z.
    """
    verts = [e for e in elems if e.ShapeType == "Vertex"]
    edges = [e for e in elems if e.ShapeType == "Edge"]
    faces = [e for e in elems if e.ShapeType == "Face"]

    pos_set = verts or edges or faces
    origin = Vector()
    for e in pos_set:
        origin += element_frame(e)[0]
    origin = origin * (1.0 / len(pos_set))

    if faces:
        kind = "plane" if geom_type(faces[0]) == "Part::GeomPlane" else "line"
        return origin, element_frame(faces[0])[1], geom_type(faces[0]) in AXIS_TYPES, kind
    dir_set = edges or verts
    if len(dir_set) == 1:
        e = dir_set[0]
        if e.ShapeType == "Vertex":
            return origin, Vector(0, 0, 1), False, "plane"
        return origin, element_frame(e)[1], geom_type(e) in AXIS_TYPES, "line"

    circles = [e for e in edges if geom_type(e) == "Part::GeomCircle"]
    if edges and len(circles) == len(edges):
        axis = circles[0].Curve.Axis
        if all(abs(abs(c.Curve.Axis.dot(axis)) - 1.0) < 1e-6 for c in circles):
            return origin, axis, True, "line"  # coaxial / parallel circles: use their axis

    pts = []
    for e in dir_set:
        pts.extend(_sample_points(e))
    kind, d = _fit_direction(pts)
    if kind == "point":
        return origin, Vector(0, 0, 1), False, "plane"
    if kind == "line":
        return origin, d, True, "line"
    normal = _common_face_normal(shape, dir_set)
    if normal is not None:
        return origin, normal, False, "plane"  # outward normal of the face they bound
    # no face contains them: point away from the part's center
    if shape is not None and (origin - shape.BoundBox.Center).dot(d) < 0:
        d = -d
    return origin, d, True, "plane"


# --------------------------------------------------------------------------
# Signatures (used to verify / re-find references after model changes)
# --------------------------------------------------------------------------


def signature(elem, z=None):
    origin, zdir = element_frame(elem)
    if z is not None:
        zdir = z
    zdir = Vector(zdir)
    if zdir.Length > 1e-12:
        zdir.normalize()
    sig = {
        "kind": elem.ShapeType,
        "type": geom_type(elem),
        "origin": [origin.x, origin.y, origin.z],
        "z": [zdir.x, zdir.y, zdir.z],
        "size": 0.0,
        "radius": 0.0,
    }
    try:
        if elem.ShapeType == "Face":
            sig["size"] = elem.Area
            if hasattr(elem.Surface, "Radius"):
                sig["radius"] = elem.Surface.Radius
        elif elem.ShapeType == "Edge":
            sig["size"] = elem.Length
            if hasattr(elem.Curve, "Radius"):
                sig["radius"] = elem.Curve.Radius
    except Exception:
        pass
    return sig


def sig_dumps(sig):
    return json.dumps(sig) if sig else ""


def sig_loads(text):
    try:
        return json.loads(text) if text else None
    except ValueError:
        return None


def _angle_deg(a, b, axis_like):
    a, b = Vector(*a), Vector(*b)
    if a.Length < 1e-12 or b.Length < 1e-12:
        return 0.0
    c = a.dot(b) / (a.Length * b.Length)
    if axis_like:
        c = abs(c)
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def compatible(old, new):
    """True when `new` plausibly is the same element as `old` after an edit.

    Size and position may change freely (that is what feature edits do),
    but the geometric type and the direction in the component frame must
    stay the same.
    """
    if old is None:
        return True
    if old["kind"] != new["kind"]:
        return False
    if old["kind"] == "Vertex":
        return True
    if old["type"] != new["type"]:
        return False
    return _angle_deg(old["z"], new["z"], old["type"] in AXIS_TYPES) <= DIRECTION_TOL_DEG


def rematch(shape, old):
    """Find the element of `shape` that best matches signature `old`.

    Returns (name, element, ambiguous) or (None, None, False).
    """
    if old is None:
        return None, None, False
    items = {"Face": shape.Faces, "Edge": shape.Edges, "Vertex": shape.Vertexes}.get(old["kind"], [])
    o_origin = Vector(*old["origin"])
    scored = []
    for i, item in enumerate(items, 1):
        new = signature(item)
        if not compatible(old, new):
            continue
        dist = (Vector(*new["origin"]) - o_origin).Length
        dr = abs(new["radius"] - old["radius"])
        ds = abs(new["size"] - old["size"]) / max(old["size"], 1e-9) if old["size"] else 0.0
        scored.append((dist + 2.0 * dr + 10.0 * ds, i, item))
    if not scored:
        return None, None, False
    scored.sort(key=lambda s: s[0])
    best = scored[0]
    ambiguous = len(scored) > 1 and abs(scored[1][0] - best[0]) < 1e-6
    return "{}{}".format(old["kind"], best[1]), best[2], ambiguous


# --------------------------------------------------------------------------
# Reference -> frame
# --------------------------------------------------------------------------


class FrameResult:
    """Outcome of computing a joint frame from a stored reference."""

    def __init__(self):
        self.placement = None  # App.Placement in component-local coords
        self.signature = None
        self.state = "lost"  # ok | rematched | lost
        self.subs = None  # possibly corrected sub-names
        self.message = ""


def _old_signatures(old_sig, count):
    """Per-element signatures and previous frame Z from a stored signature."""
    if not old_sig:
        return [None] * count, None
    if "elements" in old_sig:
        sigs = list(old_sig["elements"]) + [None] * count
        return sigs[:count], old_sig.get("z")
    # single-element signature of older versions (the second sub was an anchor)
    return [old_sig] + [None] * (count - 1), old_sig.get("z")


def _resolve_one(comp, sub, old, force):
    """Resolve one element sub-name: (element, sub, state, message, shape, prefix)."""
    prefix, name, missing = split_sub(sub)
    if not name and not missing:
        elem = whole_object_element(comp, prefix)
        if elem is None:
            return None, sub, "lost", "cannot use {} as a reference".format(
                prefix.rstrip(".") or comp.Label), None, prefix
        return elem, prefix, "ok", "", None, prefix

    shape = parent_shape(comp, prefix)
    if shape is None:
        return None, sub, "lost", "cannot get shape of {}{}".format(
            comp.Label, "/" + prefix if prefix else ""), None, prefix
    elem = None if missing else get_element(shape, name)
    if elem is not None and not force and not compatible(old, signature(elem)):
        elem = None
    if elem is not None:
        return elem, prefix + name, "ok", "", shape, prefix
    new_name, elem, ambiguous = rematch(shape, old)
    if elem is None:
        return None, sub, "lost", "reference {} lost (no matching element found)".format(name), shape, prefix
    msg = "{} re-matched to {}{}".format(name, new_name, " (ambiguous, please verify)" if ambiguous else "")
    return elem, prefix + new_name, "rematched", msg, shape, prefix


def frame_from_reference(comp, subs, old_sig=None, force=False):
    """Compute the joint frame for a component reference.

    subs: element sub-names relative to `comp` (one or several faces, edges,
          vertices or whole datum objects).
    old_sig: signature saved when the frame was last computed.
    force: accept the current elements even if they fail the signature check.
    """
    res = FrameResult()
    if comp is None or not subs:
        res.message = "no reference"
        return res

    olds, old_z = _old_signatures(old_sig, len(subs))
    elems, new_subs, sigs, messages, shapes, prefixes = [], [], [], [], [], set()
    state = "ok"
    for sub, old in zip(subs, olds):
        elem, used, st, msg, shape, prefix = _resolve_one(comp, sub, old, force)
        if elem is None:
            res.message = msg
            return res
        if st == "rematched":
            state = "rematched"
        if msg:
            messages.append(msg)
        elems.append(elem)
        new_subs.append(used)
        sigs.append(signature(elem))
        shapes.append(shape)
        prefixes.add(prefix)

    common = shapes[0] if len(prefixes) == 1 else None
    origin, zdir, arbitrary_sign, dir_kind = multi_element_frame(elems, common)
    zdir = Vector(zdir)
    if old_z is not None and arbitrary_sign and zdir.dot(Vector(*old_z)) < 0:
        zdir = -zdir  # keep the direction continuous
    zdir.normalize()
    if dir_kind == "plane" and len(elems) > 1 and not any(e.ShapeType == "Face" for e in elems):
        # e.g. 4 edges of a chamfered square where one edge is on the far side of a chamfer
        off = max(abs((p - origin).dot(zdir)) for e in elems for p in _sample_points(e))
        if off > 1e-3:
            messages.append("picked edges / vertices are not in one plane (up to {:.3f} mm off), "
                            "so the frame is tilted: check the picks".format(off))

    res.placement = make_frame(origin, zdir)
    res.signature = {"elements": sigs, "z": [zdir.x, zdir.y, zdir.z], "dir": dir_kind}
    res.state = state
    res.subs = new_subs
    res.message = "; ".join(messages)
    return res


def element_shape(comp, sub):
    """Element of a stored sub-name in component-local coordinates (or None)."""
    prefix, name, missing = split_sub(sub)
    if missing:
        return None
    if not name:
        return whole_object_element(comp, prefix)
    shape = parent_shape(comp, prefix)
    return get_element(shape, name) if shape is not None else None


def element_label(sub):
    """Short display name of an element sub-name ('Face6', 'DatumLine', ...)."""
    prefix, name, missing = split_sub(sub)
    if not name:
        name = prefix.rstrip(".").split(".")[-1]
    return ("?" if missing else "") + name
