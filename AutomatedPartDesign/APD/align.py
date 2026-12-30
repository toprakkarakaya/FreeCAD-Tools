"""Align tool: move an object so one of its faces, edges or vertices lies on another (no GUI).

No joint or constraint is created: only the Placement of the moving object
changes (or its AttachmentOffset, when it is attached).

An element is referenced like a selection: (root object, subname), e.g.
(Part, "Body.Pad.Face3"), so faces inside containers, links and binders work.

SubShapeBinders (BindMode Synchronized or Frozen, Relative) keep their copied
geometry where the source is, in global coordinates. Moving a Body or Part that
contains such a binder would leave the binder (and every feature built on it)
behind, so their Placement is corrected to move along. Binders whose source is
inside the moved object already follow it and are left alone.
"""

import math

import FreeCAD as App
import Part

V = App.Vector


class AlignError(Exception):
    pass


def element_shape(root, sub):
    """Face, edge or vertex in global coordinates."""
    try:
        shape = Part.getShape(root, sub, needSubElement=True)
    except Exception:
        shape = None
    if shape is None or shape.isNull() or shape.ShapeType not in ("Face", "Edge", "Vertex"):
        raise AlignError("%s.%s is not a face, edge or vertex" % (root.Label, sub))
    return shape


def element(shape):
    """What a face/edge/vertex offers to align with:
    point  - reference point (vertex, circle center, face/edge center, point on the axis)
    line   - direction of a straight edge or of the axis of a circle/cylinder/cone
    plane  - normal of a planar face or circle
    is_point - the point is a real point (vertex, circle center), not just a center
    oriented - the direction has a meaning (face normal); else it may be flipped freely
    """
    e = {"line": None, "plane": None, "is_point": False, "oriented": False}
    if shape.ShapeType == "Vertex":
        return dict(e, point=V(shape.Point), is_point=True)
    if shape.ShapeType == "Edge":
        c = shape.Curve
        if isinstance(c, Part.Line):
            return dict(e, point=shape.CenterOfMass, line=V(c.Direction).normalize())
        if isinstance(c, (Part.Circle, Part.ArcOfCircle)):
            axis = V(c.Axis).normalize()
            return dict(e, point=V(c.Center), line=axis, plane=axis, is_point=True)
        raise AlignError("Only straight and circular edges can be aligned")
    s = shape.Surface
    center = shape.CenterOfMass
    if isinstance(s, Part.Plane):
        u0, u1, v0, v1 = shape.ParameterRange
        n = shape.normalAt((u0 + u1) / 2, (v0 + v1) / 2).normalize()
        return dict(e, point=center, plane=n, oriented=True)
    if isinstance(s, (Part.Cylinder, Part.Cone)):
        axis = V(s.Axis).normalize()
        base = V(s.Center) if isinstance(s, Part.Cylinder) else V(s.Apex)
        return dict(e, point=base + axis * (center - base).dot(axis), line=axis)
    raise AlignError("Only planar, cylindrical and conical faces can be aligned")


# (moving role, target role) in order of preference
PAIRS = (("line", "line"), ("plane", "plane"), ("line", "plane"), ("plane", "line"),
         ("point", "point"), ("point", "plane"), ("point", "line"), ("plane", "point"),
         ("line", "point"))


def _has(e, role):
    return e["is_point"] if role == "point" else e[role] is not None


def pairing(m, t):
    """(moving role, target role) used to align element m onto element t."""
    for pair in PAIRS:
        if _has(m, pair[0]) and _has(t, pair[1]):
            return pair
    raise AlignError("These two cannot be aligned")


def _perp(v, d):
    """Part of v perpendicular to unit direction d."""
    return v - d * v.dot(d)


def _turn(a, b):
    """Shortest rotation taking unit vector a onto unit vector b (App.Rotation(a, b)
    gives NaN for nearly equal vectors)."""
    axis = a.cross(b)
    if axis.Length < 1e-12:
        if a.dot(b) > 0:
            return App.Rotation()
        # ponytail: a half turn has no unique axis; any one perpendicular to a is taken
        axis = a.cross(V(1, 0, 0) if abs(a.x) < 0.9 else V(0, 1, 0))
        return App.Rotation(axis, 180)
    return App.Rotation(axis, math.degrees(math.atan2(axis.Length, a.dot(b))))


def transform(moving, target, facing="auto", gap=0.0, angle=0.0, centers=False):
    """Global Placement taking the moving element onto the target element, changing
    as little as possible: the shortest rotation that lines up the directions, and a
    translation only along the directions that are constrained (so earlier alignments
    in other directions are kept).

    facing: "auto" (faces end up opposed, edges/axes take the smaller turn),
    "opposite" or "same". gap: distance from the target along its normal / axis.
    angle: extra rotation (deg) about the target direction.
    centers: also slide the centers onto each other.
    """
    m, t = element(moving), element(target)
    mr, tr = pairing(m, t)
    rot, gap_dir, keep = App.Rotation(), None, None  # keep: translate only along / across it
    if mr == tr and mr != "point":
        d1, d2 = m[mr], t[tr]
        if facing == "auto":
            sign = -1 if m["oriented"] and t["oriented"] else (1 if d1.dot(d2) >= 0 else -1)
        else:
            sign = -1 if facing == "opposite" else 1
        rot = _turn(d1, d2 * sign)
        gap_dir, keep = d2, (mr, d2)
    elif (mr, tr) == ("line", "plane"):
        q = _perp(m["line"], t["plane"])
        if q.Length < 1e-9:
            raise AlignError("The line is perpendicular to the plane")
        rot = _turn(m["line"], q.normalize())
        gap_dir, keep = t["plane"], ("plane", t["plane"])
    elif (mr, tr) == ("plane", "line"):
        q = _perp(m["plane"], t["line"])
        if q.Length < 1e-9:
            raise AlignError("The plane is perpendicular to the line")
        rot = _turn(m["plane"], q.normalize())
        n = rot.multVec(m["plane"])
        gap_dir, keep = n, ("plane", n)
    elif tr in ("plane", "line"):  # point onto plane / line
        gap_dir, keep = (t["plane"], ("plane", t["plane"])) if tr == "plane" else \
            (None, ("line", t["line"]))
    elif mr in ("plane", "line"):  # plane / line through a point
        d = m[mr]
        gap_dir, keep = (d, (mr, d)) if mr == "plane" else (None, (mr, d))

    p1 = App.Placement(V(), rot).multVec(m["point"])
    g = gap_dir * gap if gap_dir is not None else V()
    d = t["point"] + g - p1
    if not centers and keep is not None:
        kind, n = keep
        # plane: only along its normal; line: only across it (plus the gap along it)
        d = n * (d - g).dot(n) + g if kind == "plane" else _perp(d - g, n) + g
    end = p1 + d
    axis = t["plane"] if tr == "plane" else t["line"] if tr == "line" else \
        rot.multVec(m[mr]) if mr in ("plane", "line") else None
    move = App.Placement(d, App.Rotation()).multiply(App.Placement(V(), rot))
    if axis is not None and angle:
        move = App.Placement(V(), App.Rotation(axis, angle), end).multiply(move)
    return move


# --------------------------------------------------------------------------
# Moving objects
# --------------------------------------------------------------------------

def _is_link(obj):
    return obj.isDerivedFrom("App::Link") or obj.hasExtension("App::LinkBaseExtension")


def _movable(obj):
    if "Placement" not in obj.PropertiesList or obj.isDerivedFrom("PartDesign::ShapeBinder"):
        return False
    if obj.isDerivedFrom("PartDesign::SubShapeBinder"):
        return True
    parent = obj.getParentGeoFeatureGroup()
    # Body features get their placement from the body
    return not (parent is not None and parent.isDerivedFrom("PartDesign::Body"))


def candidates(root, sub):
    """[(object, subname to it)] that can be moved to move the face, outermost
    first. Nothing past a link: moving the linked object moves every link of it."""
    out, path = [], ""
    names = sub.split(".")[:-1]
    for i, obj in enumerate(root.getSubObjectList(sub)):
        if i:
            path += names[i - 1] + "."
        if _movable(obj):
            out.append((obj, path))
        if _is_link(obj):
            break
    return out


def _global(root, obj, path):
    """Global placement of obj, reached from root by subname path."""
    return App.GeoFeature.getGlobalPlacementOf(obj, root, path) if path else root.Placement


def _ancestors(obj):
    p = obj.getParentGeoFeatureGroup()
    while p is not None:
        yield p
        p = p.getParentGeoFeatureGroup()


def _inside(obj, container):
    return obj == container or container in _ancestors(obj)


def _relative(obj, container):
    """Placement of obj's parent relative to container (obj inside container)."""
    chain = []
    p = obj.getParentGeoFeatureGroup()
    while p is not None and p != container:
        chain.append(p.Placement)
        p = p.getParentGeoFeatureGroup()
    pl = App.Placement()
    for c in reversed(chain):
        pl = pl.multiply(c)
    return pl


def synced_binders(obj):
    """SubShapeBinders inside obj that stay with their source outside obj."""
    found = []
    for o in obj.Document.Objects:
        if o == obj or not o.isDerivedFrom("PartDesign::SubShapeBinder") or not _inside(o, obj):
            continue
        if o.BindMode == "Detached" or not o.Relative:
            continue
        # ponytail: a binder of sources both inside and outside obj counts as outside
        sources = [s for s, _ in o.Support]
        if any(not _inside(s, obj) for s in sources):
            found.append(o)
    return found


def _set_placement(obj, new):
    """Give obj this Placement, through AttachmentOffset when it is attached."""
    if getattr(obj, "MapMode", "Deactivated") != "Deactivated":
        attached = obj.Placement.multiply(obj.AttachmentOffset.inverse())
        obj.AttachmentOffset = attached.inverse().multiply(new)
    else:
        obj.Placement = new


def apply(root, path, obj, move):
    """Move obj (reached from root by path) by the global Placement `move`.
    Returns the binders whose Placement was corrected."""
    g = _global(root, obj, path)
    parent = g.multiply(obj.Placement.inverse())
    binders = [(b, g.multiply(_relative(b, obj))) for b in synced_binders(obj)]
    _set_placement(obj, parent.inverse().multiply(move).multiply(parent).multiply(obj.Placement))
    # A binder shows its source at Q * P * Q^-1 * S (Q: its parent's global
    # placement). With Q' = M * Q it moves along when P' = P * Q^-1 * M * Q.
    for b, q in binders:
        b.Placement = b.Placement.multiply(q.inverse()).multiply(move).multiply(q)
    return [b for b, _ in binders]
