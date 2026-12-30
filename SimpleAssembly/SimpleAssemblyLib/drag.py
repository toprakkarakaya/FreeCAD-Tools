# SPDX-License-Identifier: LGPL-2.1-or-later
"""Drag math: turn a desired component placement into joint values.

Two modes:

* obey  - the joint keeps its rules; only its motion values change
          (Angle / Distance / ...). Fixed joints cannot be dragged.
* free  - the joint's additional Offset absorbs the move, so the component
          lands exactly where it was dragged (the joint values change).

All placements here are in assembly coordinates unless noted otherwise.
"""

import math

import FreeCAD as App

from . import model

Vector = App.Vector

OBEY = "obey"
FREE = "free"

# What a drag does in obey mode, per joint type: (plain drag, shift drag)
OBEY_GESTURES = {
    "Fixed": (None, None),
    "Revolute": ("rotate", "rotate"),
    "Cylindrical": ("rotate", "slide"),
    "Slider": ("slide", "slide"),
    "Ball": ("trackball", "trackball"),
    "Planar": ("plane", "spin"),
    **{t: ("screen", "spin") for t in model.CONSTRAINT_TYPES},
}


def components_of(joint):
    return model.ref_component(joint.Reference1), model.ref_component(joint.Reference2)


def joint_frame(joint):
    """Frame (assembly coords) in which the joint motion acts, seen from component 1."""
    c1, _ = components_of(joint)
    return c1.Placement.multiply(joint.Offset1).multiply(joint.Offset)


def dragged_frame(joint, dragged_is_2):
    """Joint frame attached to the dragged component (e.g. its face center)."""
    c1, c2 = components_of(joint)
    if dragged_is_2:
        return c2.Placement.multiply(joint.Offset2)
    return c1.Placement.multiply(joint.Offset1)


def required_transform(joint, dragged_is_2, p_des):
    """Offset * Motion * Flip needed for the dragged component to sit at p_des."""
    c1, c2 = components_of(joint)
    p1 = c1.Placement if dragged_is_2 else p_des
    p2 = p_des if dragged_is_2 else c2.Placement
    return p1.multiply(joint.Offset1).inverse().multiply(p2).multiply(joint.Offset2)


def apply_free(joint, dragged_is_2, p_des):
    """Change the joint's additional Offset so the component lands at p_des."""
    t = required_transform(joint, dragged_is_2, p_des)
    flip = model.joint_flip(joint)
    motion = model.joint_motion(joint)
    joint.Offset = t.multiply(flip.inverse()).multiply(motion.inverse())


def apply_obey(joint, dragged_is_2, p_des):
    """Project p_des onto the joint's free motion and store the values."""
    t = required_transform(joint, dragged_is_2, p_des)
    m = joint.Offset.inverse().multiply(t).multiply(model.joint_flip(joint).inverse())
    model.set_values(joint, model.fit_values(joint, m))


def joint_values_text(joint):
    used = model.joint_params(joint)
    vals = []
    for p in used:
        q = getattr(joint, p)
        vals.append("{} {:.3f}{}".format(p, q.Value, "°" if p.startswith("Angle") else " mm"))
    off = joint.Offset
    if not off.isIdentity():
        ypr = off.Rotation.toEuler()
        vals.append("Offset ({:.3f}, {:.3f}, {:.3f}) mm, yaw {:.2f}°".format(
            off.Base.x, off.Base.y, off.Base.z, ypr[0]))
    return ", ".join(vals) if vals else "no values"


# --------------------------------------------------------------------------
# Ray geometry (world coordinates)
# --------------------------------------------------------------------------


def ray_plane(origin, direction, point, normal):
    """Intersection of a ray with a plane, or None when (nearly) parallel."""
    den = direction.dot(normal)
    if abs(den) < 1e-3 * direction.Length * normal.Length:
        return None
    t = (point - origin).dot(normal) / den
    return origin + direction * t


def ray_line_param(origin, direction, point, axis):
    """Parameter along the line (point, axis) of the point closest to the ray."""
    a = Vector(axis)
    a.normalize()
    d = Vector(direction)
    d.normalize()
    w = point - origin
    b = a.dot(d)
    den = 1.0 - b * b
    if den < 1e-6:
        return None
    return (b * w.dot(d) - w.dot(a)) / den


def signed_angle(v0, v1, axis):
    a = Vector(axis)
    a.normalize()
    p0 = v0 - a * v0.dot(a)
    p1 = v1 - a * v1.dot(a)
    if p0.Length < 1e-9 or p1.Length < 1e-9:
        return 0.0
    return math.degrees(math.atan2(a.dot(p0.cross(p1)), p0.dot(p1)))


def rotation_about(center, axis, angle):
    return App.Placement(Vector(), App.Rotation(axis, angle), center)
