# SPDX-License-Identifier: LGPL-2.1-or-later
"""Document objects of Simple Assembly.

A Simple Assembly is an App::Part (so it has its own Origin) holding
components (App::Link, App::Part, PartDesign::Body, Part features, ...)
and a "Joints" group.

A joint relates the *origins* of two components:

    P2.Placement = P1.Placement * Offset1 * Offset * Motion * Flip * Offset2^-1

Offset1 / Offset2 are the joint frames expressed in each component's own
origin coordinate system.  They are computed from the picked faces / edges
/ vertices (References) but are stored as plain placements, so editing the
features of a part never breaks the joint: at worst the offsets are stale
until they are updated (manually, or automatically when AutoUpdate is on
and the references can still be matched safely).
"""

import math

import FreeCAD as App

from . import geometry

SA_TYPE = "SAType"
ASSEMBLY = "SimpleAssembly"
JOINTS_GROUP = "SimpleAssemblyJoints"

# Constraints work on faces (their normal) and edges / axes (their direction).
CONSTRAINT_TYPES = ["Distance", "Parallel", "Perpendicular", "Angle"]
JOINT_TYPES = ["Fixed", "Revolute", "Cylindrical", "Slider", "Ball", "Planar"] + CONSTRAINT_TYPES

# Which motion parameters each joint type uses.
JOINT_PARAMS = {
    "Fixed": [],
    "Revolute": ["Angle"],
    "Cylindrical": ["Angle", "Distance"],
    "Slider": ["Distance"],
    "Ball": ["Angle", "Angle2", "Angle3"],
    "Planar": ["Angle", "Distance", "Distance2"],
}
ALL_PARAMS = ["Angle", "Angle2", "Angle3", "Distance", "Distance2", "Distance3"]

# property status bits
PROP_READONLY = 1
PROP_HIDDEN = 4
PROP_OUTPUT = 8

Vector = App.Vector


# --------------------------------------------------------------------------
# Lookup helpers
# --------------------------------------------------------------------------


def is_assembly(obj):
    return obj is not None and getattr(obj, SA_TYPE, None) == ASSEMBLY


def is_joints_group(obj):
    return obj is not None and getattr(obj, SA_TYPE, None) == JOINTS_GROUP


def is_joint(obj):
    return obj is not None and isinstance(getattr(obj, "Proxy", None), Joint)


def is_ground(obj):
    return obj is not None and isinstance(getattr(obj, "Proxy", None), Ground)


def is_couple(obj):
    return obj is not None and isinstance(getattr(obj, "Proxy", None), GearCouple)


def assemblies(doc):
    return [o for o in doc.Objects if is_assembly(o)] if doc else []


def assembly_of(obj):
    """The Simple Assembly that owns `obj` (joint, ground, group or component)."""
    seen = set()
    todo = [obj]
    while todo:
        o = todo.pop()
        if o is None or o.Name in seen:
            continue
        seen.add(o.Name)
        if is_assembly(o):
            return o
        todo.extend(o.InList)
    return None


def joints_group(assembly, create=True):
    for o in assembly.Group:
        if is_joints_group(o):
            return o
    if not create:
        return None
    grp = assembly.Document.addObject("App::DocumentObjectGroup", "Joints")
    grp.addProperty("App::PropertyString", SA_TYPE, "Base", "", PROP_HIDDEN)
    setattr(grp, SA_TYPE, JOINTS_GROUP)
    assembly.addObject(grp)
    return grp


def joints(assembly):
    grp = joints_group(assembly, create=False)
    return [o for o in grp.Group if is_joint(o)] if grp else []


def grounds(assembly):
    grp = joints_group(assembly, create=False)
    return [o for o in grp.Group if is_ground(o)] if grp else []


def components(assembly):
    """Movable children of the assembly."""
    out = []
    for o in assembly.Group:
        if is_joints_group(o) or o.TypeId == "App::Origin" or o.isDerivedFrom("App::OriginFeature"):
            continue
        if hasattr(o, "Placement") and not is_joint(o) and not is_ground(o):
            out.append(o)
    return out


def couples(assembly):
    grp = joints_group(assembly, create=False)
    return [o for o in grp.Group if is_couple(o)] if grp else []


def grounded_components(assembly):
    return [g.Component for g in grounds(assembly) if g.Component is not None]


def global_placement(obj):
    try:
        return obj.getGlobalPlacement()
    except Exception:
        return obj.Placement


def resolve_selection(root, sub, assembly=None):
    """Locate the component of a selection path.

    root/sub as given by the selection (root object + full sub-name path).
    Returns (assembly, component, rest, comp_path) or None, where `rest` is the
    sub-name relative to the component and `comp_path` the sub-name (from
    root) of the component itself.
    """
    if root is None:
        return None
    segs = sub.split(".") if sub else []
    cur = root
    for k, seg in enumerate(segs[:-1]):
        if is_assembly(cur) and (assembly is None or cur == assembly):
            comp = cur.Document.getObject(seg)
            if comp is None or comp not in components(cur):
                return None
            return cur, comp, ".".join(segs[k + 1:]), ".".join(segs[: k + 1]) + "."
        nxt = cur.Document.getObject(seg) if cur.Document else None
        if nxt is None:
            try:
                nxt = cur.getSubObject(seg + ".", retType=1)
            except Exception:
                nxt = None
        if nxt is None:
            return None
        cur = nxt
    return None


# --------------------------------------------------------------------------
# Assembly container
# --------------------------------------------------------------------------


def make_assembly(doc, name="SimpleAssembly"):
    asm = doc.addObject("App::Part", name)
    asm.addProperty("App::PropertyString", SA_TYPE, "Base", "", PROP_HIDDEN)
    setattr(asm, SA_TYPE, ASSEMBLY)
    asm.addProperty(
        "App::PropertyBool",
        "AutoSolve",
        "Simple Assembly",
        "Re-solve the assembly automatically after every recompute",
    )
    asm.AutoSolve = True
    joints_group(asm)
    return asm


def add_component(assembly, obj):
    """Insert `obj` into the assembly as an App::Link."""
    doc = assembly.Document
    lnk = doc.addObject("App::Link", obj.Name + "_Link" if obj.Document == doc else "Link")
    lnk.setLink(obj)
    lnk.Label = obj.Label
    assembly.addObject(lnk)
    return lnk


# --------------------------------------------------------------------------
# Joint
# --------------------------------------------------------------------------


def _ypr_rotation(yaw, pitch, roll):
    return App.Rotation(yaw, pitch, roll)


Z_AXIS = Vector(0, 0, 1)
X_AXIS = Vector(1, 0, 0)


def wrap(deg):
    return (deg + 180.0) % 360.0 - 180.0


def angle_z(rot):
    """Rotation angle about Z of `rot` (from where it sends the X axis)."""
    x = rot.multVec(X_AXIS)
    return math.degrees(math.atan2(x.y, x.x))


def dir_kinds(obj):
    """Per side: "plane" if the joint Z is a plane normal, "line" if it is a line direction."""
    return tuple((geometry.sig_loads(getattr(obj, "Signature{}".format(i))) or {}).get("dir", "plane")
                 for i in (1, 2))


def is_constraint(obj):
    return obj.JointType in CONSTRAINT_TYPES


def _tilt(obj):
    """Angle between the two joint Z axes that a constraint requires."""
    k1, k2 = dir_kinds(obj)
    if obj.JointType == "Distance":
        return 0.0 if k1 == k2 else 90.0
    target = {"Parallel": 0.0, "Perpendicular": 90.0}.get(obj.JointType)
    if target is None:
        target = obj.ConstraintAngle.Value
    return target if k1 == k2 else 90.0 - target  # a plane's normal is perpendicular to it


def _parallel_lines(obj):
    return obj.JointType == "Distance" and dir_kinds(obj) == ("line", "line")


def joint_params(obj):
    """Motion values a joint uses. For constraints these are its free values."""
    if not is_constraint(obj):
        return JOINT_PARAMS.get(obj.JointType, [])
    if _parallel_lines(obj):
        return ["Angle", "Angle2", "Distance3"]
    params = ["Angle"]
    if abs(math.sin(math.radians(_tilt(obj)))) > 1e-9:
        params.append("Angle2")  # otherwise the two Z rotations are the same rotation
    params += ["Distance", "Distance2"]
    return params if obj.JointType == "Distance" else params + ["Distance3"]


def _tilted(x, y, z, a, tilt, a2):
    rot = App.Rotation(Z_AXIS, a).multiply(App.Rotation(X_AXIS, tilt)).multiply(App.Rotation(Z_AXIS, a2))
    return App.Placement(Vector(x, y, z), rot)


def _values(obj, values):
    """Motion values of a joint; `values` overrides the stored ones. Unused values are 0."""
    used = joint_params(obj)
    values = values or {}
    return {p: (values.get(p, getattr(obj, p).Value) if p in used else 0.0) for p in ALL_PARAMS}


def _constraint_motion(obj, v, rev=None):
    """Motion of a constraint: the constrained value is fixed, the free values move.

    Angle constraints: translation (Distance, Distance2, Distance3), rotation
    Angle about Z1, tilt by the constrained angle, spin Angle2 about Z2.
    Distance: planes are parallel at the distance (normal of component 1);
    lines are parallel at the distance; a line is parallel to a plane at the
    distance (measured along the plane normal).
    """
    if obj.JointType != "Distance":
        return _tilted(v["Distance"], v["Distance2"], v["Distance3"], v["Angle"], _tilt(obj), v["Angle2"])
    d = obj.ConstraintDistance.Value
    if _parallel_lines(obj):
        base = App.Rotation(Z_AXIS, v["Angle"]).multVec(Vector(d, 0, 0)) + Vector(0, 0, v["Distance3"])
        return App.Placement(base, App.Rotation(Z_AXIS, v["Angle2"]))
    m = _tilted(v["Distance"], v["Distance2"], d, v["Angle"], _tilt(obj), v["Angle2"])
    if dir_kinds(obj)[0] == "line":  # the plane is on component 2: measure along its normal
        return m.inverse().multiply(joint_flip(obj, rev).inverse())
    return m


def _fit_constraint(obj, m, used, rev=None):
    vals = {}
    if _parallel_lines(obj):
        b = m.Base
        s = 1.0 if obj.ConstraintDistance.Value >= 0 else -1.0
        if math.hypot(b.x, b.y) > 1e-9:
            vals["Angle"] = math.degrees(math.atan2(s * b.y, s * b.x))
        vals["Distance3"] = b.z
        vals["Angle2"] = angle_z(m.Rotation)
        return vals
    if obj.JointType == "Distance" and dir_kinds(obj)[0] == "line":
        m = m.multiply(joint_flip(obj, rev)).inverse()  # undo the inversion of _constraint_motion
    tilt = _tilt(obj)
    rot = m.Rotation
    vals.update(Distance=m.Base.x, Distance2=m.Base.y, Distance3=m.Base.z)
    if "Angle2" in used:
        # Angle turns the tilt so that Z2 points (nearly) where it is now
        z2 = rot.multVec(Z_AXIS)
        s = 1.0 if math.sin(math.radians(tilt)) > 0 else -1.0
        a = obj.Angle.Value
        if math.hypot(z2.x, z2.y) > 1e-9:
            a = math.degrees(math.atan2(s * z2.x, -s * z2.y))
        vals["Angle"] = a
        vals["Angle2"] = angle_z(
            App.Rotation(Z_AXIS, a).multiply(App.Rotation(X_AXIS, tilt)).inverted().multiply(rot))
    else:
        vals["Angle"] = angle_z(rot.multiply(App.Rotation(X_AXIS, -tilt)))
    return vals


def fit_values(obj, m, rev=None):
    """Free values whose motion comes as close as possible to the motion `m`.

    Angles are kept continuous with the stored values. Nothing is written.
    rev: Reversed to assume instead of the stored one.
    """
    used = joint_params(obj)
    jtype = obj.JointType
    if jtype in CONSTRAINT_TYPES:
        vals = _fit_constraint(obj, m, used, rev)
    elif jtype == "Ball":
        vals = dict(zip(("Angle", "Angle2", "Angle3"), m.Rotation.toEuler()))
    else:
        vals = {"Angle": angle_z(m.Rotation)}
        if jtype == "Planar":
            vals.update(Distance=m.Base.x, Distance2=m.Base.y)
        else:
            vals["Distance"] = m.Base.z
    out = {}
    for p, val in vals.items():
        if p not in used:
            continue
        if p.startswith("Angle"):
            cur = getattr(obj, p).Value
            val = cur + wrap(val - cur)
        out[p] = val
    return out


def set_values(obj, vals):
    """Store motion values; returns True if any changed."""
    changed = False
    for p, val in vals.items():
        if abs(getattr(obj, p).Value - val) > 1e-9:
            setattr(obj, p, val)
            changed = True
    return changed


def joint_motion(obj, values=None, rev=None):
    """Placement produced by the joint's motion parameters (in the joint frame).

    values: optional {param: value} used instead of the stored values.
    rev: Reversed to assume instead of the stored one.
    """
    jtype = obj.JointType
    v = _values(obj, values)
    if jtype in CONSTRAINT_TYPES:
        return _constraint_motion(obj, v, rev)
    angle, dist = v["Angle"], v["Distance"]
    if jtype in ("Revolute", "Cylindrical"):
        return App.Placement(Vector(0, 0, dist), App.Rotation(Vector(0, 0, 1), angle))
    if jtype == "Slider":
        return App.Placement(Vector(0, 0, dist), App.Rotation())
    if jtype == "Ball":
        return App.Placement(Vector(), _ypr_rotation(angle, v["Angle2"], v["Angle3"]))
    if jtype == "Planar":
        return App.Placement(Vector(dist, v["Distance2"], 0), App.Rotation(Vector(0, 0, 1), angle))
    return App.Placement()


def _side_angles(comp, subs, frame):
    """Directions (degrees, mod 180) of the straight edges of `subs` in the XY plane of `frame`."""
    inv = frame.Rotation.inverted()
    out = []
    for sub in subs:
        elem = geometry.element_shape(comp, sub)
        for e in (elem.Edges if elem is not None else []):
            if geometry.geom_type(e) != "Part::GeomLine" or len(e.Vertexes) < 2:
                continue
            d = inv.multVec(e.Vertexes[-1].Point - e.Vertexes[0].Point)
            if math.hypot(d.x, d.y) > 0.5 * d.Length:  # roughly across the axis
                out.append(math.degrees(math.atan2(d.y, d.x)))
    return out


def define_rotation(obj):
    """Fix the rotation about the joint axis once, at definition (Slider).

    Keeps the current angle between the components, turned by the least
    amount that lines up a straight side of component 2's picks with one of
    component 1's (square and rectangular faces / edge loops). Stored in the
    yaw of the additional Offset.
    """
    c1, c2 = ref_component(obj.Reference1), ref_component(obj.Reference2)
    if c1 is None or c2 is None:
        return
    f1 = c1.Placement.multiply(obj.Offset1)
    f2 = c2.Placement.multiply(obj.Offset2)
    t = f1.inverse().multiply(f2).multiply(joint_flip(obj).inverse())
    yaw = angle_z(t.Rotation)
    s = 1.0 if obj.Reversed else -1.0  # the flip mirrors angles in the XY plane
    best = None
    for a in _side_angles(c1, ref_subs(obj.Reference1), obj.Offset1):
        for b in _side_angles(c2, ref_subs(obj.Reference2), obj.Offset2):
            d = (a - s * b - yaw + 90.0) % 180.0 - 90.0  # sides are lines: 180 degrees symmetric
            if best is None or abs(d) < abs(best):
                best = d
    if best is not None and abs(best) < 45.0 + 1e-9:
        yaw += best
    obj.Offset = App.Placement(obj.Offset.Base, App.Rotation(Z_AXIS, yaw))


def joint_flip(obj, rev=None):
    """By default the frames are mated (Z axes opposed, e.g. face against face)."""
    if obj.Reversed if rev is None else rev:
        return App.Placement()
    return App.Placement(Vector(), App.Rotation(Vector(1, 0, 0), 180))


def joint_transform(obj, values=None):
    """Transform from the frame on component 1 to the frame on component 2."""
    return obj.Offset.multiply(joint_motion(obj, values)).multiply(joint_flip(obj))


def ref_component(ref):
    if not ref:
        return None
    return ref[0]


def ref_subs(ref):
    if not ref or len(ref) < 2:
        return []
    subs = ref[1]
    if isinstance(subs, str):
        return [subs]
    return list(subs)


def make_joint(assembly, jtype="Fixed"):
    grp = joints_group(assembly)
    obj = assembly.Document.addObject("App::FeaturePython", jtype + "Joint")
    Joint(obj)
    obj.JointType = jtype
    grp.addObject(obj)
    if App.GuiUp:
        from . import gui_viewproviders

        gui_viewproviders.ViewProviderJoint(obj.ViewObject)
    return obj


class Joint:
    def __init__(self, obj):
        obj.Proxy = self
        self.setup(obj)

    def setup(self, obj):
        def add(ptype, name, group, doc, status=0):
            if not hasattr(obj, name):
                obj.addProperty(ptype, name, group, doc, status)

        add("App::PropertyEnumeration", "JointType", "Joint", "Kind of joint")
        if obj.getEnumerationsOfProperty("JointType") != JOINT_TYPES:
            cur = obj.JointType if obj.getEnumerationsOfProperty("JointType") else None
            obj.JointType = JOINT_TYPES  # documents of older versions lack the constraints
            if cur in JOINT_TYPES:
                obj.JointType = cur
        add(
            "App::PropertyXLinkSub",
            "Reference1",
            "Joint",
            "First component and the face/edge/vertex used to compute Offset1",
        )
        add(
            "App::PropertyXLinkSub",
            "Reference2",
            "Joint",
            "Second component and the face/edge/vertex used to compute Offset2",
        )
        add("App::PropertyBool", "Reversed", "Joint", "Align the joint frames instead of mating them")
        add("App::PropertyBool", "Suppressed", "Joint", "Ignore this joint while solving")
        add("App::PropertyAngle", "Angle", "Motion", "Rotation about the joint Z axis (yaw for Ball)")
        add("App::PropertyAngle", "Angle2", "Motion", "Pitch (Ball joint)")
        add("App::PropertyAngle", "Angle3", "Motion", "Roll (Ball joint)")
        add("App::PropertyDistance", "Distance", "Motion",
            "Translation along joint Z (X for Planar and constraints)")
        add("App::PropertyDistance", "Distance2", "Motion", "Translation along joint Y (Planar, constraints)")
        add("App::PropertyDistance", "Distance3", "Motion", "Translation along joint Z (constraints)")
        add("App::PropertyDistance", "ConstraintDistance", "Constraint",
            "Distance between the planes / lines (Distance constraint)")
        add("App::PropertyAngle", "ConstraintAngle", "Constraint",
            "Angle between the planes / lines (Angle constraint)")
        add(
            "App::PropertyPlacement",
            "Offset",
            "Motion",
            "Additional user offset, applied in the joint frame of component 1",
        )
        add(
            "App::PropertyPlacement",
            "Offset1",
            "Offsets",
            "Joint frame relative to the origin of component 1",
        )
        add(
            "App::PropertyPlacement",
            "Offset2",
            "Offsets",
            "Joint frame relative to the origin of component 2",
        )
        add(
            "App::PropertyBool",
            "AutoUpdate",
            "Offsets",
            "Recompute Offset1/Offset2 from the references on every recompute. "
            "When off, offsets only change with 'Update offsets'.",
        )
        add("App::PropertyString", "Signature1", "Offsets", "", PROP_HIDDEN | PROP_OUTPUT)
        add("App::PropertyString", "Signature2", "Offsets", "", PROP_HIDDEN | PROP_OUTPUT)
        add("App::PropertyString", "Status", "Status", "Result of the last update / solve",
            PROP_READONLY | PROP_OUTPUT)
        self.update_visibility(obj)

    def onDocumentRestored(self, obj):
        self.setup(obj)

    def onChanged(self, obj, prop):
        if prop in ("JointType", "ConstraintAngle", "Signature1", "Signature2"):
            self.update_visibility(obj)

    def update_visibility(self, obj):
        needed = ("JointType", "ConstraintAngle", "Signature1", "Signature2")
        if not all(hasattr(obj, p) for p in needed + tuple(ALL_PARAMS)):
            return
        used = joint_params(obj)
        for p in ALL_PARAMS:
            obj.setEditorMode(p, 0 if p in used else 2)
        obj.setEditorMode("ConstraintDistance", 0 if obj.JointType == "Distance" else 2)
        obj.setEditorMode("ConstraintAngle", 0 if obj.JointType == "Angle" else 2)

    def execute(self, obj):
        if obj.AutoUpdate:
            self.update_offsets(obj)

    # -- offsets ---------------------------------------------------------

    def update_offsets(self, obj, force=False):
        """Recompute Offset1/Offset2 from the references.

        Returns True if both frames could be computed. Frames that cannot be
        resolved safely keep their previous value.
        """
        messages = []
        ok = True
        for i in (1, 2):
            ref = getattr(obj, "Reference{}".format(i))
            comp = ref_component(ref)
            subs = ref_subs(ref)
            old_sig = geometry.sig_loads(getattr(obj, "Signature{}".format(i)))
            res = geometry.frame_from_reference(comp, subs, old_sig, force)
            label = comp.Label if comp else "component {}".format(i)
            if res.state == "lost":
                ok = False
                messages.append("{}: {} - previous offset kept".format(label, res.message))
                continue
            if res.message:
                messages.append("{}: {}".format(label, res.message))
            if res.subs != subs:
                setattr(obj, "Reference{}".format(i), (comp, res.subs))
            cur = getattr(obj, "Offset{}".format(i))
            if not _same_placement(cur, res.placement):
                setattr(obj, "Offset{}".format(i), res.placement)
            sig = geometry.sig_dumps(res.signature)
            if getattr(obj, "Signature{}".format(i)) != sig:
                setattr(obj, "Signature{}".format(i), sig)
        set_status(obj, "; ".join(messages) if messages else "OK")
        for m in messages:
            App.Console.PrintWarning("Simple Assembly: {}: {}\n".format(obj.Label, m))
        return ok

    def dumps(self):
        return None

    def loads(self, state):
        return None

    __getstate__ = dumps
    __setstate__ = loads


def set_status(obj, text):
    if hasattr(obj, "Status") and obj.Status != text:
        obj.Status = text


def _same_placement(a, b, tol=1e-9):
    try:
        return a.isSame(b, tol)
    except Exception:
        return (a.Base - b.Base).Length < tol and a.Rotation.isSame(b.Rotation, tol)


# --------------------------------------------------------------------------
# Ground
# --------------------------------------------------------------------------


def make_ground(assembly, comp):
    grp = joints_group(assembly)
    obj = assembly.Document.addObject("App::FeaturePython", "Grounded")
    Ground(obj)
    obj.Component = comp
    obj.Label = "Grounded: " + comp.Label
    grp.addObject(obj)
    if App.GuiUp:
        from . import gui_viewproviders

        gui_viewproviders.ViewProviderGround(obj.ViewObject)
    return obj


class Ground:
    """Keeps a component where it is; the solver never moves it."""

    def __init__(self, obj):
        obj.Proxy = self
        obj.addProperty("App::PropertyLink", "Component", "Ground", "Component that stays fixed")

    def execute(self, obj):
        pass

    def dumps(self):
        return None

    def loads(self, state):
        return None

    __getstate__ = dumps
    __setstate__ = loads


# --------------------------------------------------------------------------
# Gear couples
# --------------------------------------------------------------------------

# type: (sign of the driven motion, short description)
COUPLE_TYPES = {
    "Spur": (-1, "External spur / helical gears: opposite rotation"),
    "Internal": (1, "Pinion inside a ring gear: same rotation direction"),
    "Bevel": (-1, "Bevel gears on intersecting axes"),
    "Worm": (-1, "Worm (driver) and worm wheel: Size1 = starts, Size2 = wheel teeth"),
    "RackPinion": (1, "Pinion rotation <-> rack translation: size of the pinion = pitch radius (mm)"),
    "Belt": (1, "Belt / chain / pulleys: same rotation direction"),
}

ROTARY_JOINTS = ("Revolute", "Cylindrical")
LINEAR_JOINTS = ("Slider",)


def joint_kind(joint):
    """'rotary' / 'linear' / None: which motion value a couple can drive."""
    if joint is None:
        return None
    if joint.JointType in ROTARY_JOINTS:
        return "rotary"
    if joint.JointType in LINEAR_JOINTS:
        return "linear"
    return None


def joint_value(joint):
    return joint.Angle.Value if joint_kind(joint) == "rotary" else joint.Distance.Value


def set_joint_value(joint, value):
    prop = "Angle" if joint_kind(joint) == "rotary" else "Distance"
    if abs(getattr(joint, prop).Value - value) > 1e-9:
        setattr(joint, prop, value)
        return True
    return False


def couple_factor(couple):
    """k in: driven = Phase + k * driver."""
    import math

    sign = COUPLE_TYPES.get(couple.CoupleType, (1, ""))[0]
    if couple.Reversed:
        sign = -sign
    k1, k2 = joint_kind(couple.Driver), joint_kind(couple.Driven)
    s1, s2 = couple.Size1, couple.Size2
    if k1 == "rotary" and k2 == "linear":  # pinion drives rack: mm per degree
        return sign * s1 * math.pi / 180.0
    if k1 == "linear" and k2 == "rotary":  # rack drives pinion: degrees per mm
        return sign * 180.0 / (math.pi * s2) if s2 else 0.0
    return sign * s1 / s2 if s2 else 0.0


def make_couple(assembly, ctype="Spur"):
    grp = joints_group(assembly)
    obj = assembly.Document.addObject("App::FeaturePython", ctype + "Gears")
    GearCouple(obj)
    obj.CoupleType = ctype
    grp.addObject(obj)
    if App.GuiUp:
        from . import gui_viewproviders

        gui_viewproviders.ViewProviderCouple(obj.ViewObject)
    return obj


class GearCouple:
    """Couples the motion values of two joints: Driven = Phase + k * Driver."""

    def __init__(self, obj):
        obj.Proxy = self
        obj.addProperty("App::PropertyEnumeration", "CoupleType", "Couple", "Kind of gear couple")
        obj.CoupleType = list(COUPLE_TYPES)
        obj.addProperty("App::PropertyLink", "Driver", "Couple",
                        "Joint (revolute / cylindrical / slider) of the driving gear")
        obj.addProperty("App::PropertyLink", "Driven", "Couple", "Joint of the driven gear")
        obj.addProperty("App::PropertyFloat", "Size1", "Couple",
                        "Driver size: tooth count or pitch radius (worm: number of starts)")
        obj.addProperty("App::PropertyFloat", "Size2", "Couple",
                        "Driven size: tooth count or pitch radius (same unit as Size1)")
        obj.addProperty("App::PropertyBool", "Reversed", "Couple", "Invert the direction of the driven motion")
        obj.addProperty("App::PropertyFloat", "Phase", "Couple",
                        "Driven value when the driver is at 0 (degrees, or mm for a rack)")
        obj.addProperty("App::PropertyBool", "Suppressed", "Couple", "Ignore this couple")
        obj.addProperty("App::PropertyString", "Status", "Status", "", PROP_READONLY | PROP_OUTPUT)
        obj.Size1 = 1.0
        obj.Size2 = 1.0

    def execute(self, obj):
        pass

    def dumps(self):
        return None

    def loads(self, state):
        return None

    __getstate__ = dumps
    __setstate__ = loads
