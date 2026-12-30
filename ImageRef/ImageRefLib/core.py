# SPDX-License-Identifier: LGPL-2.1-or-later
"""Pure placement/size math for image planes (no GUI, testable in freecadcmd).

Image::ImagePlane is centred on its Placement, spanning XSize x YSize in the local XY plane.
"""
import math

import FreeCAD as App

V = App.Vector
EPS = 1e-9


def set_global_placement(obj, gpl):
    """Give obj the global placement gpl, whatever container it sits in."""
    parent = obj.getGlobalPlacement() * obj.Placement.inverse()
    obj.Placement = parent.inverse() * gpl


def face_frame(face):
    """(global placement on the face, width, height) of a face's extent in that frame."""
    u0, u1, v0, v1 = face.ParameterRange
    um, vm = (u0 + u1) / 2, (v0 + v1) / 2
    surf = face.Surface
    if surf.TypeId == "Part::GeomPlane":
        rot = surf.Rotation
        if face.Orientation == "Reversed":
            rot = rot.multiply(App.Rotation(V(1, 0, 0), 180))
    else:
        rot = App.Rotation(V(0, 0, 1), face.normalAt(um, vm))
    pl = App.Placement(face.valueAt(um, vm), rot)
    local = face.copy()
    local.transformShape(pl.inverse().toMatrix())
    bb = local.BoundBox
    # sit on top of the face: z = ZMax (0 for planar faces, tangent top for curved ones)
    centre = pl.multVec(V(bb.Center.x, bb.Center.y, bb.ZMax))
    return App.Placement(centre, rot), bb.XLength, bb.YLength


def fit(ratio, w, h):
    """Largest (x, y) with y/x == ratio that fits in w x h."""
    x = min(w, h / ratio)
    return x, x * ratio


def lift(gpl, dz):
    """Move a placement dz along its own normal (local Z)."""
    return App.Placement(gpl.Base + gpl.Rotation.multVec(V(0, 0, dz)), gpl.Rotation)


def scale_about(gpl, xs, ys, anchor, factor):
    """Scale the image by factor keeping the global point anchor fixed."""
    base = anchor + (gpl.Base - anchor) * factor
    return App.Placement(base, gpl.Rotation), xs * factor, ys * factor


def ray_plane(origin, direction, gpl):
    """Intersection of a ray with the plane of placement gpl, or None if parallel."""
    n = gpl.Rotation.multVec(V(0, 0, 1))
    d = direction.dot(n)
    if abs(d) < EPS:
        return None
    return origin + direction * ((gpl.Base - origin).dot(n) / d)


def keep_aspect(t0, s0, t, s, ratio):
    """Force a 2D tab-dragger result (translation t, half-size s) to ratio = sy/sx.

    t0/s0 are the values at drag start. The axis that changed most drives the size;
    the other axis keeps the edge that stayed put (corner drag) or its centre (edge drag).
    """
    fx, fy = s[0] / s0[0], s[1] / s0[1]
    ns = [s[0], s[0] * ratio] if abs(fx - 1) >= abs(fy - 1) else [s[1] / ratio, s[1]]
    nt = list(t[:2])
    for i in (0, 1):
        if abs(ns[i] - s[i]) < EPS or abs(s[i] - s0[i]) < EPS:
            continue  # driving axis, or untouched axis (stays centred)
        lo_moved = abs((t[i] - s[i]) - (t0[i] - s0[i]))
        hi_moved = abs((t[i] + s[i]) - (t0[i] + s0[i]))
        nt[i] = t0[i] - s0[i] + ns[i] if lo_moved < hi_moved else t0[i] + s0[i] - ns[i]
    return nt, ns


def plane_axes(normal):
    """(horizontal, vertical) reference axes for a plane: vertical is global Z projected onto
    the plane; for a level plane, horizontal is global X projected and vertical follows."""
    n = App.Vector(normal).normalize()
    up = V(0, 0, 1) - n * n.z
    if up.Length > 1e-6:
        v = up.normalize()
        return v.cross(n), v
    h = (V(1, 0, 0) - n * n.x).normalize()
    return h, n.cross(h)


def line_angle(gpl, p1, p2, axis):
    """Signed angle (degrees, within +-90) about the image normal that turns line p1-p2
    parallel to axis, both projected onto the image plane. None if either is degenerate."""
    n = gpl.Rotation.multVec(V(0, 0, 1))
    d, a = p2 - p1, App.Vector(axis)
    d, a = d - n * d.dot(n), a - n * a.dot(n)
    if d.Length < EPS or a.Length < EPS:
        return None
    angle = math.degrees(math.atan2(n.dot(d.cross(a)), d.dot(a)))
    # a line has no direction: never turn it more than 90 degrees
    return angle - 180 if angle > 90 else angle + 180 if angle < -90 else angle


def rotate_about(gpl, point, angle):
    """Rotate placement gpl by angle (degrees) about its own normal through point."""
    r = App.Rotation(gpl.Rotation.multVec(V(0, 0, 1)), angle)
    return App.Placement(point + r.multVec(gpl.Base - point), r.multiply(gpl.Rotation))
