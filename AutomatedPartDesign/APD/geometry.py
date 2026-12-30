"""Document-side logic of the Flush Pocket tool (no GUI dependencies).

Result in the body:
    [FlushPoints]   only when points were picked on the body: a sketch on the
                    face holding one sketch point per pick. Points picked on
                    vertices or circular edges are linked to them.
    FlushProfile    sketch attached to the point sketch (ObjectXY). Each profile
                    is fully constrained and its center is coincident with an
                    external reference to a point of the point sketch, so moving
                    points in the point sketch moves the pockets.
    FlushPocket     PartDesign Pocket of FlushProfile.
    [FlushHoleProfile, FlushHole]
                    optional: circles at the same points, pocketed to the
                    pocket depth plus the hole depth, or through all.
    [FlushChamferProfile, FlushChamfer]
                    optional: profiles widened by 2 x chamfer, pocketed
                    chamfer-deep with a -45 deg taper (lead-in chamfer).

Size/rotation are custom properties of FlushProfile, the depth is a custom
property of FlushPocket, hole diameter/depth and chamfer size are custom
properties of the hole/chamfer objects. The constraints and the pocket lengths
are driven by expressions, so editing those properties later updates the model.

Every object stores its APD_Role. find_parts() collects a flush pocket from any
of its objects, read_spec() reads its settings back, and build_flush_pocket()
with those parts updates it in place (object names stay the same).
"""

import math
import re

import FreeCAD as App
import Part
import Sketcher

V = App.Vector

SIDES = {"square": 4, "hexagon": 6}
SHAPES = ("circle", "square", "hexagon", "rectangle")
_ELEMENT_RE = re.compile(r"(Vertex|Edge|Face)\d+$")


class FlushPocketError(Exception):
    pass


def element_name(sub):
    """'Pad.;g3;SKT.Face6' or 'Face6' -> 'Face6' (None if no element)."""
    m = _ELEMENT_RE.search(sub or "")
    return m.group(0) if m else None


def find_body(obj):
    parent = obj.getParentGeoFeatureGroup() if obj else None
    if parent is not None and parent.isDerivedFrom("PartDesign::Body"):
        return parent
    return None


def set_base_feature(body, obj):
    """Make obj the base feature of body, with obj's shape at the body's origin whatever
    obj's Placement is. FreeCAD up to 1.1 always does that; later versions give the base
    feature a Placement that keeps the shape where obj is, which shifts it once the body
    takes over or follows obj's Placement."""
    body.BaseFeature = obj
    for o in body.Group:
        if o.isDerivedFrom("PartDesign::FeatureBase"):
            o.Placement = App.Placement()


def circumradius(shape, size):
    """Size is the diameter (circle) or across-flats (polygons)."""
    if shape == "circle":
        return size / 2.0
    return size / 2.0 / math.cos(math.pi / SIDES[shape])


def polygon_corners(shape, center, size, rotation_deg):
    """Corners in sketch coordinates; edge 0 points along rotation_deg."""
    n = SIDES[shape]
    r = circumradius(shape, size)
    phi = math.radians(rotation_deg) - math.pi / 2 - math.pi / n
    return [
        V(center.x + r * math.cos(phi + 2 * math.pi * k / n),
          center.y + r * math.sin(phi + 2 * math.pi * k / n), 0)
        for k in range(n)
    ]


def rectangle_corners(center, width, length, rotation_deg):
    """Corners in sketch coordinates; edge 0 (width) points along rotation_deg."""
    a = math.radians(rotation_deg)
    u = V(math.cos(a), math.sin(a), 0)
    v = V(-math.sin(a), math.cos(a), 0)
    c0 = V(center.x, center.y, 0) - u * (width / 2.0) - v * (length / 2.0)
    return [c0, c0 + u * width, c0 + u * width + v * length, c0 + v * length]


def outline(shape, center, size, rotation_deg, length=0.0, segments=48):
    """Closed polyline of a profile in sketch coordinates (for previews)."""
    if size <= 0 or (shape == "rectangle" and length <= 0):
        return []
    if shape == "rectangle":
        pts = rectangle_corners(center, size, length, rotation_deg)
    elif shape == "circle":
        r = size / 2.0
        pts = [V(center.x + r * math.cos(2 * math.pi * k / segments),
                 center.y + r * math.sin(2 * math.pi * k / segments), 0)
               for k in range(segments)]
    else:
        pts = polygon_corners(shape, center, size, rotation_deg)
    return pts + [pts[0]]


# --------------------------------------------------------------------------
# Point sources
#
# A position is referenced by a shape element name: "VertexN" (the vertex) or
# "EdgeN" of a circle/ellipse or an arc of one (its center). ext_pos() gives the sketcher point
# position to constrain to for such an external reference.
# --------------------------------------------------------------------------

def ext_pos(element):
    return 3 if element.startswith("Edge") else 1


def _index(items, item):
    for i, it in enumerate(items):
        if it.isSame(item):
            return i
    return None


def _is_circular(edge):
    return isinstance(edge.Curve, (Part.Circle, Part.ArcOfCircle))


def _has_center(edge):
    """Circular, or elliptical: the rim of a hole through an inclined face. The center
    of either is where the hole axis meets the face."""
    return _is_circular(edge) or isinstance(edge.Curve, (Part.Ellipse, Part.ArcOfEllipse))


def hole_wall(shape, element):
    """Cylindrical face (hole wall, shaft) an edge belongs to, or None."""
    if not element.startswith("Edge"):
        return None
    return next((f for f in shape.ancestorsOfType(shape.getElement(element), Part.Face)
                 if isinstance(f.Surface, Part.Cylinder)), None)


def rim_in_plane(shape, element, point, normal):
    """Rim in the plane (point, normal) of the hole that edge `element` belongs to;
    `element` itself if there is none."""
    wall = hole_wall(shape, element)
    for e in (wall.Edges if wall is not None else []):
        if _has_center(e) and abs((e.Curve.Center - point).dot(normal)) < 1e-6 \
                and abs(abs(e.Curve.Axis.dot(normal)) - 1) < 1e-6:
            i = _index(shape.Edges, e)
            return "Edge%d" % (i + 1) if i is not None else element
    return element


def axis_angles(axis):
    """(angle_x, angle_y) in deg tilting the pocket axis (Z) onto a direction with
    positive Z, see pocket_frame()."""
    a = V(axis).normalize()
    return (math.degrees(math.asin(max(-1.0, min(1.0, -a.y)))), math.degrees(math.atan2(a.x, a.z)))


def uphill_depth(spec):
    """Depth on the other side a tilted pocket needs to clear the inclined face it
    starts on: the face rises above the pocket plane on the uphill side."""
    cos = math.cos(math.radians(spec["angle_x"])) * math.cos(math.radians(spec["angle_y"]))
    if cos > 1 - 1e-12:
        return 0.0
    grow = spec["size_offset"] + 2 * spec["chamfer"]
    if spec["shape"] == "rectangle":
        r = math.hypot(spec["size"] + grow, spec["length"] + grow) / 2
    else:
        r = circumradius(spec["shape"], spec["size"] + grow)
    r += math.hypot(spec["offset_x"], spec["offset_y"])
    # a little more, so the cut does not end tangent to the face
    return max(0.0, r * math.sqrt(1 - cos * cos) / cos - spec["offset_z"] + 0.1)


def snap_element(shape, element, near=None):
    """Element a pick on `element` stands for, or None if it has no position.

    Vertex -> itself (the rim if it is the seam point of one); circle/ellipse edge or arc -> itself (center); straight edge ->
    the endpoint nearest to `near`; cylindrical face -> its rim nearest to `near`.
    `near` is in the coordinates of `shape`.
    """
    try:
        sub = shape.getElement(element)
    except Exception:
        return None
    if element.startswith("Vertex"):
        # where a full rim starts and ends there is no corner: the rim was meant
        rim = next((e for e in shape.ancestorsOfType(sub, Part.Edge)
                    if _has_center(e) and e.isClosed()), None)
        i = _index(shape.Edges, rim) if rim is not None else None
        return "Edge%d" % (i + 1) if i is not None else element
    if element.startswith("Edge"):
        if _has_center(sub):
            return element
        if isinstance(sub.Curve, Part.Line) and len(sub.Vertexes) == 2:
            v = sub.Vertexes[0]
            if near is not None and (sub.Vertexes[1].Point - near).Length < (v.Point - near).Length:
                v = sub.Vertexes[1]
            i = _index(shape.Vertexes, v)
            return "Vertex%d" % (i + 1) if i is not None else None
        return None
    if element.startswith("Face") and isinstance(sub.Surface, Part.Cylinder):
        circles = [e for e in sub.Edges if _has_center(e)]
        if not circles:
            return None
        if near is not None:
            circles.sort(key=lambda e: (e.Curve.Center - near).Length)
        i = _index(shape.Edges, circles[0])
        return "Edge%d" % (i + 1) if i is not None else None
    return None


def same_element(base, shape, element, near=None):
    """Element of an earlier state `base` of a body that is `element` (snapped, or a planar
    face containing `near`) of `shape`, or None if it is not there yet."""
    sub = shape.getElement(element)
    if element.startswith("Face"):
        point = Part.Vertex(near if near is not None else sub.CenterOfMass)
        normal = sub.normalAt(0, 0)
        return next(("Face%d" % (i + 1) for i, f in enumerate(base.Faces)
                     if isinstance(f.Surface, Part.Plane) and f.normalAt(0, 0).dot(normal) > 1 - 1e-6
                     and f.distToShape(point)[0] < 1e-4), None)
    if element.startswith("Vertex"):
        return next(("Vertex%d" % (i + 1) for i, v in enumerate(base.Vertexes)
                     if (v.Point - sub.Point).Length < 1e-6), None)
    return next(("Edge%d" % (i + 1) for i, e in enumerate(base.Edges)
                 if _has_center(e) and (e.Curve.Center - sub.Curve.Center).Length < 1e-6
                 and abs(e.Length - sub.Length) < 1e-6), None)


def element_position(shape, element):
    """Position (in shape coordinates) of a snapped element."""
    sub = shape.getElement(element)
    if element.startswith("Edge"):
        return V(sub.Curve.Center)
    return V(sub.Point)


def sketch_points(sketch, elements=None):
    """Positions of a sketch as [(element or None, local Vector)].

    elements=None takes every sketch point and every full circle. Construction
    geometry is not part of the sketch shape, so it cannot be referenced and
    gets element None (the pocket is then placed at a fixed position).
    """
    inv = sketch.Placement.inverse()
    shape = sketch.Shape
    if elements:
        result = []
        for name in elements:
            try:
                pos = inv.multVec(element_position(shape, name))
            except Exception:
                continue
            result.append((name, V(pos.x, pos.y, 0)))
        return result

    vertices = [("Vertex%d" % (i + 1), inv.multVec(v.Point)) for i, v in enumerate(shape.Vertexes)]
    circles = [("Edge%d" % (i + 1), inv.multVec(e.Curve.Center), e.Curve.Radius)
               for i, e in enumerate(shape.Edges) if _is_circular(e) and e.isClosed()]
    result = []
    for i, geo in enumerate(sketch.Geometry):
        construction = sketch.getConstruction(i)
        name = None
        if isinstance(geo, Part.Point):
            pos = V(geo.X, geo.Y, 0)
            if not construction:
                name = next((n for n, p in vertices if (p - pos).Length < 1e-6), None)
        elif isinstance(geo, Part.Circle):
            pos = V(geo.Center.x, geo.Center.y, 0)
            if not construction:
                name = next((n for n, c, r in circles
                             if (c - pos).Length < 1e-6 and abs(r - geo.Radius) < 1e-6), None)
        else:
            continue
        result.append((name, pos))
    return result


def face_placement(feature, face_name):
    """Body-local placement a FlatFace-attached sketch on this face would get."""
    engine = Part.AttachEngine("Attacher::AttachEngine3D")
    engine.References = [(feature, face_name)]
    engine.Mode = "FlatFace"
    return engine.calculateAttachedPlacement(App.Placement())


def check_planar_face(feature, face_name):
    try:
        face = feature.getSubObject(face_name)
    except Exception:
        face = None
    if face is None or face.ShapeType != "Face":
        raise FlushPocketError("%s is not a face" % face_name)
    if not isinstance(face.Surface, Part.Plane):
        raise FlushPocketError("%s.%s is not planar" % (feature.Label, face_name))
    return face


def fill_points_sketch(sketch, feature, face_name, picks):
    """(Re)build a points sketch on a face with one sketch point per pick.

    picks - [(global Vector, ref)] where ref is (object, element) or None.
    Points with a ref are constrained to an external reference of that
    vertex / circle center, so they follow it when the model changes.
    """
    clear_sketch(sketch)
    sketch.AttachmentSupport = [(feature, face_name)]
    sketch.MapMode = "FlatFace"
    _set_prop(sketch, "App::PropertyString", "APD_Role", "points", "Part of a flush pocket", True)
    sketch.recompute()
    inv = sketch.getGlobalPlacement().inverse()
    ext_count = 0
    for gp, ref in picks:
        local = inv.multVec(gp)
        point = sketch.addGeometry(Part.Point(V(local.x, local.y, 0)), False)
        if ref is None:
            continue
        obj, element = ref
        try:
            sketch.addExternal(obj.Name, element)
        except Exception as e:
            App.Console.PrintWarning("Flush Pocket: cannot link to %s.%s (%s), using a fixed point\n"
                                     % (obj.Label, element, e))
            continue
        sketch.addConstraint(Sketcher.Constraint("Coincident", point, 1, -3 - ext_count, ext_pos(element)))
        ext_count += 1
    sketch.recompute()
    return sketch


def create_points_sketch(body, feature, face_name, picks, after=None):
    sketch = _new_object(body, "Sketcher::SketchObject", "FlushPoints", after)
    return fill_points_sketch(sketch, feature, face_name, picks)


def _external_refs(sketch):
    """[(object, element)] of the external geometry of a sketch."""
    refs = []
    for obj, subs in sketch.ExternalGeometry:
        for sub in (subs if isinstance(subs, (list, tuple)) else [subs]):
            name = element_name(sub)
            if name:
                refs.append((obj, name))
    return refs


def read_points_picks(sketch):
    """Points of a points sketch as picks [(global Vector, ref or None)]."""
    pl = sketch.getGlobalPlacement()
    linked = []
    for obj, element in _external_refs(sketch):
        try:
            body_pl = find_body(obj).getGlobalPlacement() if find_body(obj) else App.Placement()
            linked.append((body_pl.multVec(element_position(obj.Shape, element)), (obj, element)))
        except Exception:
            pass
    inv = pl.inverse()
    picks = []
    for i, geo in enumerate(sketch.Geometry):
        if not isinstance(geo, Part.Point):
            continue
        gp = pl.multVec(V(geo.X, geo.Y, 0))
        ref = None
        for pos, r in linked:
            local = inv.multVec(pos)
            if (V(local.x, local.y, 0) - V(geo.X, geo.Y, 0)).Length < 1e-6:
                ref = r
                break
        picks.append((gp, ref))
    return picks


def read_profile_points(profile, source):
    """Positions a profile sketch was built on, as sketch_points() returns them."""
    inv = source.Placement.inverse()
    points = []
    for obj, element in _external_refs(profile):
        if obj != source:
            continue
        try:
            pos = inv.multVec(element_position(source.Shape, element))
        except Exception:
            App.Console.PrintWarning("Flush Pocket: %s.%s no longer exists\n" % (source.Label, element))
            continue
        points.append((element, V(pos.x, pos.y, 0)))
    blocked = {c.First for c in profile.Constraints if c.Type == "Block"}
    inv_frame = profile.AttachmentOffset.inverse()
    for i, geo in enumerate(profile.Geometry):
        if isinstance(geo, Part.Point) and profile.getConstruction(i) and i in blocked:
            # anchor of an unlinked position, in the (possibly tilted) frame
            pos = profile.AttachmentOffset.multVec(V(geo.X, geo.Y, 0))
            points.append((None, V(pos.x, pos.y, 0)))
    return points


# --------------------------------------------------------------------------
# Profile sketches + pockets
# --------------------------------------------------------------------------

ROLES = ("points", "profile", "pocket", "hole_profile", "hole", "chamfer_profile", "chamfer")


def _set_prop(obj, ptype, name, value, doc, readonly=False, group="Flush Pocket"):
    if name not in obj.PropertiesList:
        obj.addProperty(ptype, name, group, doc)
        if readonly:
            obj.setEditorMode(name, 1)
    setattr(obj, name, value)


def clear_sketch(sketch):
    """Remove all geometry, constraints, constraint expressions and external geometry."""
    for path, _ in list(sketch.ExpressionEngine):
        if "Constraints" in path:
            sketch.setExpression(path, None)
    sketch.deleteAllGeometry()
    for _ in range(len(_external_refs(sketch))):
        sketch.delExternal(0)


def _add_rectangle(sketch, center, ext, width, length, rotation, width_expr, length_expr,
                   rotation_expr):
    """Fully constrained rectangle centered on ext (or a blocked anchor point)."""
    C = Sketcher.Constraint
    corners = rectangle_corners(center, width, length, rotation)
    lines = [sketch.addGeometry(Part.LineSegment(corners[k], corners[(k + 1) % 4]), False)
             for k in range(4)]
    if ext is None:
        anchor = sketch.addGeometry(Part.Point(center), True)
        sketch.addConstraint(C("Block", anchor))
        ext = (anchor, 1)
    cons = [C("Coincident", lines[k], 2, lines[(k + 1) % 4], 1) for k in range(4)]
    cons += [C("Perpendicular", lines[0], lines[1]),
             C("Parallel", lines[0], lines[2]),
             C("Parallel", lines[1], lines[3]),
             # opposite corners symmetric about the center point
             C("Symmetric", lines[0], 1, lines[2], 1, ext[0], ext[1])]
    sketch.addConstraint(cons)
    for constraint, expr in ((C("Angle", lines[0], math.radians(rotation)), rotation_expr),
                             (C("Distance", lines[0], width), width_expr),
                             (C("Distance", lines[1], length), length_expr)):
        i = sketch.addConstraint(constraint)
        sketch.setExpression("Constraints[%d]" % i, expr)


def _add_profile(sketch, shape, center, ext, size, rotation, size_expr, rotation_expr,
                 length=0.0, length_expr=None):
    """Add one fully constrained profile. ext: (external geo id, pos id) or None."""
    if shape == "rectangle":
        _add_rectangle(sketch, center, ext, size, length, rotation, size_expr, length_expr,
                       rotation_expr)
        return
    C = Sketcher.Constraint
    r = circumradius(shape, size)

    # Construction circle (or the real circle) defines center and size.
    circle = sketch.addGeometry(Part.Circle(center, V(0, 0, 1), r), shape != "circle")
    if ext is not None:
        sketch.addConstraint(C("Coincident", circle, 3, ext[0], ext[1]))
    else:
        anchor = sketch.addGeometry(Part.Point(center), True)
        sketch.addConstraint(C("Block", anchor))
        sketch.addConstraint(C("Coincident", circle, 3, anchor, 1))

    if shape == "circle":
        c = sketch.addConstraint(C("Diameter", circle, size))
        sketch.setExpression("Constraints[%d]" % c, size_expr)
        return

    corners = polygon_corners(shape, center, size, rotation)
    n = len(corners)
    lines = [sketch.addGeometry(Part.LineSegment(corners[k], corners[(k + 1) % n]), False)
             for k in range(n)]
    cons = []
    for k in range(n):
        cons.append(C("Coincident", lines[k], 2, lines[(k + 1) % n], 1))
        cons.append(C("PointOnObject", lines[k], 1, circle))
    for k in range(1, n):
        cons.append(C("Equal", lines[0], lines[k]))
    sketch.addConstraint(cons)

    a = sketch.addConstraint(C("Angle", lines[0], math.radians(rotation)))
    sketch.setExpression("Constraints[%d]" % a, rotation_expr)
    d = sketch.addConstraint(C("Diameter", circle, 2 * r))
    factor = 1.0 / math.cos(math.pi / n)
    sketch.setExpression("Constraints[%d]" % d, "(%s) * %.12f" % (size_expr, factor))


def _new_object(body, type_name, name, after):
    """New body object placed after the solid feature `after` (None: the tip).
    The body inserts new objects before the next solid feature after the tip,
    so the tip is moved temporarily."""
    tip = body.Tip
    if after is not None and after != tip:
        body.Tip = after
        obj = body.newObject(type_name, name)
        body.Tip = tip
        return obj
    return body.newObject(type_name, name)


def _remove_feature(body, obj):
    if obj is None:
        return
    doc = obj.Document
    if obj in body.Group:
        body.removeObject(obj)
    doc.removeObject(obj.Name)


def _label(name, label):
    return "%s %s" % (name, label) if label else name


def pocket_frame(spec, positions):
    """Placement of the profile sketches relative to the source sketch.

    The pocket axis is tilted by angle_x, then angle_y about the first position,
    and moved offset_z along it. Offsets X/Y are applied in the sketch (see
    _profile_sketch). positions: local Vectors (z = 0) in source coordinates.
    Raises FlushPocketError if tilted positions do not share one plane.
    """
    rot = App.Rotation(0, spec.get("angle_y", 0.0), spec.get("angle_x", 0.0))
    dz = rot.multVec(V(0, 0, spec.get("offset_z", 0.0)))
    if abs(spec.get("angle_x", 0.0)) < 1e-9 and abs(spec.get("angle_y", 0.0)) < 1e-9:
        return App.Placement(dz, rot)
    # ponytail: on a user's own sketch the tilt pivot is fixed when built (_link_pivot() only
    # adds to our points sketches); points moving later need an edit (OK rebuilds the frame).
    pivot = positions[0] if positions else V()
    n = rot.multVec(V(0, 0, 1))
    if any(abs(n.dot(p - pivot)) > 1e-3 for p in positions):  # angles are rounded in the panel
        raise FlushPocketError("Tilted pockets at several positions must lie in one tilted plane "
                               "(a row along the tilt axis); make separate pockets otherwise")
    return App.Placement(pivot + dz, rot)


def _link_pivot(source, pivot):
    """Expressions (x, y) of the point at pivot in our points sketch, through reference
    dimensions, so the frame of tilted pockets follows it; None for a user's sketch."""
    if role(source) != "points":
        return None
    index = next((i for i, g in enumerate(source.Geometry) if isinstance(g, Part.Point)
                  and math.hypot(g.X - pivot.x, g.Y - pivot.y) < 1e-6), None)
    if index is None:
        return None
    for name in ("PivotX", "PivotY"):
        for i in reversed([i for i, c in enumerate(source.Constraints) if c.Name == name]):
            source.delConstraint(i)
    for name, kind, val in (("PivotX", "DistanceX", pivot.x), ("PivotY", "DistanceY", pivot.y)):
        i = source.addConstraint(Sketcher.Constraint(kind, -1, 1, index, 1, val))
        source.setDriving(i, False)
        source.renameConstraint(i, name)
    return tuple("%s.Constraints.%s" % (source.Name, n) for n in ("PivotX", "PivotY"))


def _profile_sketch(sketch, body, after, source, points, name, label, role, props, shape, size,
                    rotation, size_expr, rotation_expr="0 deg", length=0.0, length_expr=None,
                    frame=None, offset=(0.0, 0.0), offset_expr=(None, None), pivot=None):
    """Create (sketch None) or rebuild a sketch attached to the source sketch
    with one profile per point.

    props: [(type, name, value, doc[, readonly])] custom properties set before
    the constraints, so expressions can refer to them.
    frame: AttachmentOffset (see pocket_frame()); offset: (x, y) of each profile from
    its point, in the frame, driven by offset_expr (expressions) if given.
    pivot: ((x, y), (x expression, y expression)) the frame moves with, or None.
    """
    if sketch is None:
        sketch = _new_object(body, "Sketcher::SketchObject", name, after)
    else:
        clear_sketch(sketch)
    sketch.Label = _label(name, label)
    sketch.AttachmentSupport = [(source, "")]
    sketch.MapMode = "ObjectXY"
    for path, _ in list(sketch.ExpressionEngine):
        if "AttachmentOffset" in path:
            sketch.setExpression(path, None)
    sketch.AttachmentOffset = frame or App.Placement()
    if pivot is not None:
        base = sketch.AttachmentOffset.Base
        for axis, at, expr in zip("xy", pivot[0], pivot[1]):
            # expressions have no "+ -"
            sketch.setExpression("AttachmentOffset.Base." + axis,
                                 "%s + (%.12f mm)" % (expr, getattr(base, axis) - at))
    _set_prop(sketch, "App::PropertyString", "APD_Role", role, "Part of a flush pocket", True)
    for prop in props:
        _set_prop(sketch, *prop)

    C = Sketcher.Constraint
    inv = sketch.AttachmentOffset.inverse()
    ext_count = 0
    for element, pos in points:
        local = inv.multVec(V(pos.x, pos.y, 0))  # the point projected into the frame
        local = V(local.x, local.y, 0)
        if element:
            sketch.addExternal(source.Name, element)
            base = (-3 - ext_count, ext_pos(element))
            ext_count += 1
        else:
            anchor = sketch.addGeometry(Part.Point(local), True)
            sketch.addConstraint(C("Block", anchor))
            base = (anchor, 1)
        # the profile center sits at an offset from the point (0 by default)
        dx, dy = offset
        center = sketch.addGeometry(Part.Point(local + V(dx, dy, 0)), True)
        for kind, value, expr in (("DistanceX", dx, offset_expr[0]),
                                  ("DistanceY", dy, offset_expr[1])):
            i = sketch.addConstraint(C(kind, base[0], base[1], center, 1, value))
            if expr:
                sketch.setExpression("Constraints[%d]" % i, expr)
        _add_profile(sketch, shape, local + V(dx, dy, 0), (center, 1), size, rotation, size_expr,
                     rotation_expr, length, length_expr)
    return sketch


def _pocket(pocket, body, after, name, label, role, sketch, reversed_):
    if pocket is None:
        pocket = _new_object(body, "PartDesign::Pocket", name, after)
    pocket.Label = _label(name, label)
    pocket.Profile = sketch
    pocket.Reversed = reversed_
    _set_prop(pocket, "App::PropertyString", "APD_Role", role, "Part of a flush pocket", True)
    return pocket


def _second_side(pocket, spec, expr):
    """Length type, extended out of the surface by the back depth (expr) if there is one."""
    back = spec.get("back_depth", 0.0)
    pocket.Type = "Length"
    if "SideType" in pocket.PropertiesList:  # FreeCAD 1.1; older: Type TwoLengths
        pocket.SideType = "Two sides" if back > 0 else "One side"
        if back > 0:
            pocket.Type2 = "Length"
    elif back > 0:
        pocket.Type = "TwoLengths"
    pocket.Length2 = back
    pocket.setExpression("Length2", expr)


def validate_spec(spec):
    """Raise FlushPocketError if the spec cannot give a valid result."""
    if spec["shape"] not in SHAPES:
        raise FlushPocketError("Unknown shape %s" % spec["shape"])
    size = spec["size"] + spec["size_offset"]
    if size <= 0:
        raise FlushPocketError("Size plus offset must be greater than 0")
    if spec["shape"] == "rectangle" and spec.get("length", 0.0) + spec["size_offset"] <= 0:
        raise FlushPocketError("Length plus offset must be greater than 0")
    depth = spec["depth"] + spec["depth_offset"]
    if depth <= 0:
        raise FlushPocketError("Depth plus offset must be greater than 0")
    if spec.get("back_depth", 0.0) < 0:
        raise FlushPocketError("Depth on the other side must not be negative")
    chamfer = spec.get("chamfer", 0.0)
    if chamfer < 0:
        raise FlushPocketError("Chamfer must not be negative")
    if chamfer >= depth:
        raise FlushPocketError("Chamfer must be smaller than the pocket depth")
    if spec.get("hole"):
        if spec["hole_diameter"] <= 0:
            raise FlushPocketError("Hole diameter must be greater than 0")
        if not spec.get("hole_through_all") and spec["hole_depth"] <= 0:
            raise FlushPocketError("Hole depth must be greater than 0 (or use Through all)")


def build_flush_pocket(body, source, points, spec, parts=None):
    """Create the profile sketch + pocket, and optionally hole and chamfer, or
    update an existing flush pocket (parts from find_parts()) in place.

    source  - sketch holding the points (profiles are attached to it)
    points  - [(element or None, local Vector)] in source sketch coords
    spec    - dict: label, category, profile_name, shape, size, length
              (rectangle), size_offset, rotation, depth, depth_offset, reversed,
              chamfer, hole, hole_diameter, hole_depth, hole_through_all,
              back_depth, offset_x, offset_y, offset_z, angle_x, angle_y

    Returns the features and sketches in body order (the last one is the last
    feature of the flush pocket).
    """
    if not points:
        raise FlushPocketError("No points selected")
    validate_spec(spec)
    parts = parts or {}
    shape = spec["shape"]
    size = spec["size"] + spec["size_offset"]
    rotation = spec.get("rotation", 0.0)
    reversed_ = bool(spec.get("reversed", False))
    label = spec.get("label", "")
    rectangle = shape == "rectangle"
    length = spec.get("length", 0.0) + spec["size_offset"] if rectangle else 0.0

    frame = pocket_frame(spec, [pos for _, pos in points])
    pivot = None
    if spec.get("angle_x", 0.0) or spec.get("angle_y", 0.0):
        at = points[0][1]
        linked = _link_pivot(source, at)
        pivot = ((at.x, at.y), linked) if linked else None
    tip = body.Tip
    existing = [parts.get(k) for k in ("pocket", "hole", "chamfer") if parts.get(k)]
    keep_at_tip = tip in existing

    props = [("App::PropertyString", "APD_Profile", label, "Profile used to create this pocket", True),
             ("App::PropertyString", "APD_Category", spec.get("category", ""), "Profile category", True),
             ("App::PropertyString", "APD_ProfileName", spec.get("profile_name", ""), "Profile name", True),
             ("App::PropertyString", "APD_Shape", shape, "Profile shape", True),
             ("App::PropertyLength", "APD_NominalSize", spec["size"],
              "Diameter (circle), across-flats size (square, hexagon) or width (rectangle)")]
    if rectangle:
        props.append(("App::PropertyLength", "APD_NominalLength", spec["length"],
                      "Length of the rectangle (perpendicular to the width)"))
    props += [("App::PropertyDistance", "APD_SizeOffset", spec["size_offset"],
               "Added to the nominal size (and length) (negative to shrink)"),
              ("App::PropertyAngle", "APD_Rotation", rotation,
               "Rotation of square/hexagon/rectangle profiles (angle Z)"),
              ("App::PropertyDistance", "APD_OffsetX", spec.get("offset_x", 0.0),
               "Offset of the pockets from their points along the sketch X axis"),
              ("App::PropertyDistance", "APD_OffsetY", spec.get("offset_y", 0.0),
               "Offset of the pockets from their points along the sketch Y axis"),
              ("App::PropertyDistance", "APD_OffsetZ", spec.get("offset_z", 0.0),
               "Offset along the pocket axis (positive = out of the surface); edit with the panel", True),
              ("App::PropertyAngle", "APD_AngleX", spec.get("angle_x", 0.0),
               "Tilt of the pocket axis about X (around the first point); edit with the panel", True),
              ("App::PropertyAngle", "APD_AngleY", spec.get("angle_y", 0.0),
               "Tilt of the pocket axis about Y, after X; edit with the panel", True)]
    offset = (spec.get("offset_x", 0.0), spec.get("offset_y", 0.0))
    offset_expr = (".APD_OffsetX", ".APD_OffsetY")
    sketch = _profile_sketch(
        parts.get("profile"), body, None, source, points, "FlushProfile", label, "profile", props,
        shape, size, rotation, ".APD_NominalSize + .APD_SizeOffset", ".APD_Rotation",
        length, ".APD_NominalLength + .APD_SizeOffset" if rectangle else None, frame, offset,
        offset_expr, pivot)
    main_offset = tuple("%s%s" % (sketch.Name, e) for e in offset_expr)
    if not rectangle and "APD_NominalLength" in sketch.PropertiesList:
        sketch.removeProperty("APD_NominalLength")

    pocket = _pocket(parts.get("pocket"), body, None, "FlushPocket", label, "pocket", sketch, reversed_)
    _set_prop(pocket, "App::PropertyLength", "APD_Depth", spec["depth"], "Nominal pocket depth")
    _set_prop(pocket, "App::PropertyDistance", "APD_DepthOffset", spec["depth_offset"],
              "Added to the depth (e.g. to sink heads slightly below the surface)")
    _set_prop(pocket, "App::PropertyLength", "APD_BackDepth", spec.get("back_depth", 0.0),
              "Pocket extension out of the surface, the other way (second side)")
    pocket.Length = spec["depth"] + spec["depth_offset"]
    pocket.setExpression("Length", ".APD_Depth + .APD_DepthOffset")
    _second_side(pocket, spec, ".APD_BackDepth")
    result = [sketch, pocket]
    last = pocket

    if spec.get("hole"):
        hole_sketch = _profile_sketch(
            parts.get("hole_profile"), body, last, source, points, "FlushHoleProfile", label,
            "hole_profile",
            [("App::PropertyLength", "APD_HoleDiameter", spec["hole_diameter"], "Hole diameter")],
            "circle", spec["hole_diameter"], 0.0, ".APD_HoleDiameter", frame=frame,
            offset=offset, offset_expr=main_offset, pivot=pivot)
        hole = _pocket(parts.get("hole"), body, last, "FlushHole", label, "hole",
                       hole_sketch, reversed_)
        _set_prop(hole, "App::PropertyLength", "APD_HoleDepth", spec["hole_depth"],
                  "Hole depth below the pocket bottom (used when Type is Length)")
        hole.Type = "ThroughAll" if spec.get("hole_through_all") else "Length"
        # The hole starts at the surface, so it is as long as the pocket plus the hole depth.
        hole.Length = pocket.Length.Value + spec["hole_depth"]
        hole.setExpression("Length", "%s.Length + .APD_HoleDepth" % pocket.Name)
        result += [hole_sketch, hole]
        last = hole
    else:
        _remove_feature(body, parts.get("hole"))
        _remove_feature(body, parts.get("hole_profile"))

    if spec.get("chamfer", 0.0) > 0:
        # A pocket starting chamfer-wider than the profile with a -45 deg taper
        # cuts a chamfer x 45 deg lead-in around the pocket rim.
        main = sketch.Name
        chamfer_sketch = _profile_sketch(
            parts.get("chamfer_profile"), body, last, source, points, "FlushChamferProfile", label,
            "chamfer_profile",
            [("App::PropertyLength", "APD_Chamfer", spec["chamfer"],
              "Chamfer size (45 deg) around the pocket rim")],
            shape, size + 2 * spec["chamfer"], rotation,
            "%s.APD_NominalSize + %s.APD_SizeOffset + 2 * .APD_Chamfer" % (main, main),
            "%s.APD_Rotation" % main,
            length + 2 * spec["chamfer"],
            "%s.APD_NominalLength + %s.APD_SizeOffset + 2 * .APD_Chamfer" % (main, main)
            if rectangle else None, frame, offset, main_offset, pivot)
        chamfer = _pocket(parts.get("chamfer"), body, last, "FlushChamfer", label,
                          "chamfer", chamfer_sketch, reversed_)
        # above the surface the lead-in goes straight up, else it would be an undercut there
        _second_side(chamfer, spec, "%s.APD_BackDepth" % pocket.Name)
        chamfer.TaperAngle = -45
        chamfer.Length = spec["chamfer"]
        chamfer.setExpression("Length", "%s.APD_Chamfer" % chamfer_sketch.Name)
        result += [chamfer_sketch, chamfer]
        last = chamfer
    else:
        _remove_feature(body, parts.get("chamfer"))
        _remove_feature(body, parts.get("chamfer_profile"))

    if keep_at_tip or not parts:
        body.Tip = last
    return result


def create_flush_pocket(body, source, points, spec):
    return build_flush_pocket(body, source, points, spec)


# --------------------------------------------------------------------------
# Reading an existing flush pocket back
# --------------------------------------------------------------------------

def role(obj):
    """Role of an object in a flush pocket ("" if none). Also recognizes
    objects created before roles were stored."""
    r = getattr(obj, "APD_Role", "")
    if r:
        return r
    props = obj.PropertiesList
    if obj.isDerivedFrom("Sketcher::SketchObject"):
        for prop, r in (("APD_Shape", "profile"), ("APD_HoleDiameter", "hole_profile"),
                        ("APD_Chamfer", "chamfer_profile")):
            if prop in props:
                return r
        if obj.Name.startswith("FlushPoints"):
            return "points"
        return ""
    if obj.isDerivedFrom("PartDesign::Pocket"):
        if "APD_Depth" in props:
            return "pocket"
        if "APD_HoleDepth" in props:
            return "hole"
        if obj.Profile and role(obj.Profile[0]) == "chamfer_profile":
            return "chamfer"
    return ""


def _expressions(obj):
    return " ".join(e for _, e in obj.ExpressionEngine)


def _references(obj, name, prop):
    return re.search(r"(?<![\w.])%s\.%s\b" % (re.escape(name), prop), _expressions(obj)) is not None


def _pocket_of(sketch, wanted):
    for o in sketch.InList:
        if o.isDerivedFrom("PartDesign::Pocket") and o.Profile and o.Profile[0] == sketch \
                and role(o) == wanted:
            return o
    return None


def find_parts(obj):
    """All objects of the flush pocket `obj` belongs to, or None.

    Returns dict: body, source, points_owned, profile, pocket, hole_profile,
    hole, chamfer_profile, chamfer (missing optional parts are None).
    """
    r = role(obj)
    body = find_body(obj)
    if body is None or r in ("", "points"):
        return None
    doc = obj.Document
    main = None
    if r == "pocket":
        main = obj
    elif r == "profile":
        main = _pocket_of(obj, "pocket")
    elif r in ("hole", "hole_profile"):
        hole = obj if r == "hole" else _pocket_of(obj, "hole")
        if hole is not None:
            main = next((o for o in body.Group if role(o) == "pocket"
                         and _references(hole, o.Name, "Length")), None)
    elif r in ("chamfer", "chamfer_profile"):
        sk = obj.Profile[0] if r == "chamfer" else obj
        prof = next((o for o in body.Group if role(o) == "profile"
                     and _references(sk, o.Name, "APD_NominalSize")), None)
        main = _pocket_of(prof, "pocket") if prof is not None else None
    if main is None or not main.Profile:
        return None

    profile = main.Profile[0]
    hole = next((o for o in body.Group if role(o) == "hole" and _references(o, main.Name, "Length")), None)
    chamfer_profile = next((o for o in body.Group if role(o) == "chamfer_profile"
                            and _references(o, profile.Name, "APD_NominalSize")), None)
    parts = {
        "body": body,
        "source": profile.AttachmentSupport[0][0] if profile.AttachmentSupport else None,
        "profile": profile,
        "pocket": main,
        "hole": hole,
        "hole_profile": hole.Profile[0] if hole is not None and hole.Profile else None,
        "chamfer_profile": chamfer_profile,
        "chamfer": _pocket_of(chamfer_profile, "chamfer") if chamfer_profile is not None else None,
    }
    if parts["source"] is None:
        return None
    ours = {o for o in parts.values() if o is not None and not isinstance(o, bool)}
    source = parts["source"]
    users = [o for o in source.InList if o not in ours]
    parts["points_owned"] = role(source) == "points" and not users
    return parts


def _value(obj, prop, default=0.0):
    v = getattr(obj, prop, default) if obj is not None else default
    return float(getattr(v, "Value", v))


def read_spec(parts):
    """Settings of an existing flush pocket, as a spec for build_flush_pocket()."""
    profile, pocket, hole = parts["profile"], parts["pocket"], parts["hole"]
    return {
        "label": getattr(profile, "APD_Profile", ""),
        "category": getattr(profile, "APD_Category", ""),
        "profile_name": getattr(profile, "APD_ProfileName", ""),
        "shape": getattr(profile, "APD_Shape", "circle"),
        "size": _value(profile, "APD_NominalSize"),
        "length": _value(profile, "APD_NominalLength"),
        "size_offset": _value(profile, "APD_SizeOffset"),
        "rotation": _value(profile, "APD_Rotation"),
        "depth": _value(pocket, "APD_Depth"),
        "depth_offset": _value(pocket, "APD_DepthOffset"),
        "reversed": bool(pocket.Reversed),
        "chamfer": _value(parts["chamfer_profile"], "APD_Chamfer"),
        "hole": hole is not None,
        "hole_diameter": _value(parts["hole_profile"], "APD_HoleDiameter"),
        "hole_depth": _value(hole, "APD_HoleDepth"),
        "hole_through_all": hole is not None and hole.Type == "ThroughAll",
        "back_depth": _value(pocket, "APD_BackDepth"),
        "offset_x": _value(profile, "APD_OffsetX"),
        "offset_y": _value(profile, "APD_OffsetY"),
        "offset_z": _value(profile, "APD_OffsetZ"),
        "angle_x": _value(profile, "APD_AngleX"),
        "angle_y": _value(profile, "APD_AngleY"),
    }
