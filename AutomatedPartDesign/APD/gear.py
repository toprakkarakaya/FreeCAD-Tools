"""Gears: involute spur, helical and double helical gears, worms and worm wheels stacked
in layers on one shaft, racks, and how they mesh (no GUI).

A gear (Part::FeaturePython, "Gear") is a stack of layers along +Z, each one a gear of
its own kind, with a shared hub, bore, set screws and nut traps. Layers are stored as
JSON in APD_Layers; the hub and bore are ordinary properties.

Conventions (layer local frame, layer bottom at z = 0):
    - tooth 0 is centered on the angle `rotation` (deg) of the layer;
    - helix hand "Right" twists the teeth counterclockwise going up (+Z);
    - module: normal module for spur/helical gears, axial module for worms and worm wheels
      (a worm wheel's transverse module);
    - a worm is a thread around +Z; at z = 0 a thread is centered on angle `rotation`.

A gear that meshes with another (MateOf) gets its placement from it through an expression
on its Placement (or on the Placement of its Body): Mate.Placement * offset. The offset is
worked out by update_network() whenever gears are created or edited through the panels.
"""

import json
import math

import FreeCAD as App
import Part

from .geometry import set_base_feature

V = App.Vector

KINDS = ("Spur", "Helical", "Double helical", "Worm", "Worm wheel")
HANDS = ("Right", "Left")
RACK_KINDS = ("Spur", "Helical", "Double helical")
SIDES = ("None", "Bottom", "Top", "Both")
BORES = ("None", "Round", "D-Flat", "Double-D", "Hexagon", "Square", "Keyway", "Key")


class GearError(Exception):
    pass


def default_layer(kind="Spur"):
    return {"kind": kind, "teeth": 2 if kind == "Worm" else 20, "module": 1.0,
            "pressure_angle": 20.0, "helix_angle": 15.0 if "elical" in kind else 0.0,
            "hand": "Right", "width": 20.0 if kind == "Worm" else 6.0, "gap": 0.0,
            "clearance": 0.25, "backlash": 0.1, "rotation": 0.0, "worm_diameter": 10.0}


def clean_layer(layer):
    out = default_layer(layer.get("kind", "Spur"))
    out.update(layer)
    out["teeth"] = int(out["teeth"])
    for k in ("module", "pressure_angle", "helix_angle", "width", "gap", "clearance",
              "backlash", "rotation", "worm_diameter"):
        out[k] = float(out[k])
    return out


def hand_sign(hand):
    return 1 if hand == "Right" else -1


# --------------------------------------------------------------------------
# Gear math
# --------------------------------------------------------------------------

def lead_angle(layer):
    """Worm lead angle (deg)."""
    return math.degrees(math.atan(layer["teeth"] * layer["module"] / layer["worm_diameter"]))


def helix(layer):
    """Helix angle (deg) a gear layer is cut with (0 for spur)."""
    if layer["kind"] == "Spur":
        return 0.0
    if layer["kind"] == "Worm":
        return lead_angle(layer)
    return layer["helix_angle"]


def dims(layer):
    """Derived sizes of a layer: dict with r (pitch radius), ra, rf, rb, mt (transverse
    module), alpha_t (rad), beta (rad), pitch (transverse circular pitch), lead (worm)."""
    m, z = layer["module"], layer["teeth"]
    alpha = math.radians(layer["pressure_angle"])
    ha, hf = m, (1 + layer["clearance"]) * m
    if layer["kind"] == "Worm":
        r = layer["worm_diameter"] / 2
        return {"r": r, "ra": r + ha, "rf": r - hf, "rb": 0.0, "mt": m, "alpha_t": alpha,
                "beta": math.radians(lead_angle(layer)), "pitch": math.pi * m,
                "lead": z * math.pi * m}
    beta = math.radians(helix(layer))
    if layer["kind"] == "Worm wheel":
        mt = m  # module is the worm's axial module
    else:
        mt = m / math.cos(beta)
    alpha_t = math.atan(math.tan(alpha) / math.cos(beta))
    r = z * mt / 2
    return {"r": r, "ra": r + ha, "rf": r - hf, "rb": r * math.cos(alpha_t), "mt": mt,
            "alpha_t": alpha_t, "beta": beta, "pitch": math.pi * mt, "lead": 0.0}


def twist(layer, h):
    """Rotation (deg) of the teeth at height h above the layer bottom."""
    d = dims(layer)
    if layer["kind"] == "Worm":
        return hand_sign(layer["hand"]) * 360.0 * h / d["lead"]
    if layer["kind"] == "Spur":
        return 0.0
    if layer["kind"] == "Double helical" and h > layer["width"] / 2:
        h = layer["width"] - h
    return hand_sign(layer["hand"]) * math.degrees(h * math.tan(d["beta"]) / d["r"])


def min_teeth(layer):
    """Fewest teeth without undercut (profile not shifted)."""
    a = dims(layer)["alpha_t"]
    return math.ceil(2 / math.sin(a) ** 2 * math.cos(dims(layer)["beta"]) ** 3)


def check_layer(layer):
    if layer["kind"] not in KINDS:
        raise GearError("Unknown gear kind %s" % layer["kind"])
    if layer["module"] <= 0 or layer["width"] <= 0:
        raise GearError("Module and width must be greater than 0")
    if layer["gap"] < 0:
        raise GearError("Gap must not be negative")
    if layer["kind"] == "Worm":
        if layer["teeth"] < 1:
            raise GearError("A worm needs at least 1 start")
        if dims(layer)["rf"] <= 0:
            raise GearError("Worm diameter too small for this module")
        return
    if layer["teeth"] < 4:
        raise GearError("At least 4 teeth")
    if not 0 <= abs(helix(layer)) < 60:
        raise GearError("Helix angle must be below 60°")
    if dims(layer)["rf"] <= 0:
        raise GearError("Too few teeth for this module")


# --------------------------------------------------------------------------
# 2D profiles
# --------------------------------------------------------------------------

def _inv(a):
    return math.tan(a) - a


def _pt(r, a):
    return V(r * math.cos(a), r * math.sin(a), 0)


def _arc(r, a0, a1):
    return Part.ArcOfCircle(Part.Circle(V(), V(0, 0, 1), r), a0, a1).toShape()


def _spline(points):
    c = Part.BSplineCurve()
    c.interpolate(points)
    return c.toShape()


def gear_face(layer):
    """Transverse section of an involute gear layer (tooth 0 on angle `rotation`).

    Flanks are involutes from the base (or root) circle to the tip; below the base circle
    the flank runs radially to the root circle.
    """
    # ponytail: no undercut/root fillet; teeth below min_teeth() can touch the mate's tips
    d = dims(layer)
    z = layer["teeth"]
    r, ra, rf, rb, at = d["r"], d["ra"], d["rf"], d["rb"], d["alpha_t"]
    s = d["pitch"] / 2 - layer["backlash"] / 2  # transverse tooth thickness on the pitch circle
    if s <= 0:
        raise GearError("Backlash too large")
    psi_p = s / (2 * r) + _inv(at)

    def psi(rho):  # half tooth angle at radius rho >= rb
        return psi_p - _inv(math.acos(min(1.0, rb / rho)))

    if psi(ra) <= 0:  # pointed teeth: lower the tip to where the flanks meet
        lo, hi = max(rb, rf), ra
        for _ in range(60):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if psi(mid) > 0 else (lo, mid)
        ra = lo
    r0 = max(rb, rf)
    tau = 2 * math.pi / z
    rot = math.radians(layer["rotation"])
    radii = [r0 + (ra - r0) * (k / 12) ** 1.5 for k in range(13)]
    edges = []
    for k in range(z):
        c = rot + k * tau
        right = [_pt(rho, c - psi(rho)) for rho in radii]
        left = [_pt(rho, c + psi(rho)) for rho in reversed(radii)]
        a_low = psi(r0)
        if rf < r0 - 1e-9:
            edges.append(Part.LineSegment(_pt(rf, c - a_low), _pt(r0, c - a_low)).toShape())
        edges.append(_spline(right))
        edges.append(_arc(ra, c - psi(ra), c + psi(ra)))
        edges.append(_spline(left))
        if rf < r0 - 1e-9:
            edges.append(Part.LineSegment(_pt(r0, c + a_low), _pt(rf, c + a_low)).toShape())
        if tau - 2 * a_low <= 1e-9:
            raise GearError("Too few teeth: the teeth overlap at the root")
        edges.append(_arc(rf, c + a_low, c + tau - a_low))
    return Part.Face(Part.Wire(Part.__sortEdges__(edges)))


def worm_face(layer):
    """Transverse section (z = 0) of a worm: the axial thread profile (trapezoid with
    flanks at the pressure angle) seen on a plane square to the axis."""
    d = dims(layer)
    n = layer["teeth"]
    r, ra, rf, px, lead = d["r"], d["ra"], d["rf"], d["pitch"], d["lead"]
    t = math.tan(math.radians(layer["pressure_angle"]))
    half = (px / 2 - layer["backlash"] / 2) / 2  # half thread width on the pitch line
    u_tip = half - (ra - r) * t                  # |axial offset| up to which the tip is reached
    u_root = half + (r - rf) * t                 # ... from which the root is reached
    if u_tip <= 0:
        raise GearError("Worm threads are pointed: lower the pressure angle or the module")
    if u_root >= px / 2:
        raise GearError("Worm threads leave no room at the root: raise the clearance")
    sign = hand_sign(layer["hand"])
    rot = math.radians(layer["rotation"])

    def ang(u):  # angle at which the thread center is the axial distance u away
        return rot + sign * 2 * math.pi * u / lead

    def radius(u):
        return r + (half - abs(u)) / t

    edges = []
    for j in range(n):
        u0 = j * px  # thread j is centered here (axially) at angle 0
        a = [ang(u0 + u) for u in (-px / 2, -u_root, -u_tip, u_tip, u_root, px / 2)]
        if sign < 0:
            a = a[::-1]
        a_root0, a_flank0, a_tip0, a_tip1, a_flank1, a_root1 = a
        edges.append(_arc(rf, a_root0, a_flank0))
        us = [-u_root + (u_root - u_tip) * k / 8 for k in range(9)]
        f0 = [_pt(radius(u), ang(u0 + u)) for u in us]
        f1 = [_pt(radius(u), ang(u0 - u)) for u in reversed(us)]
        if sign < 0:
            f0, f1 = f1[::-1], f0[::-1]
        edges.append(_spline(f0))
        edges.append(_arc(ra, a_tip0, a_tip1))
        edges.append(_spline(f1))
        edges.append(_arc(rf, a_flank1, a_root1))
    return Part.Face(Part.Wire(Part.__sortEdges__(edges)))


def twist_extrude(face, height, angle):
    """Extrude face by height along +Z while turning it by angle (deg) about Z."""
    if abs(angle) < 1e-9:
        return face.extrude(V(0, 0, height))
    spine = Part.Wire(Part.LineSegment(V(), V(0, 0, height)).toShape())
    aux = Part.Wire(Part.makeHelix(360.0 * height / abs(angle), height, 10.0, 0, angle < 0))
    faces = []
    for wire in face.Wires:
        pipe = Part.BRepOffsetAPI.MakePipeShell(spine)
        pipe.setAuxiliarySpine(aux, True, 0)
        pipe.add(wire, False, False)
        pipe.build()
        faces += pipe.shape().Faces
    top = face.copy()
    top.rotate(V(), V(0, 0, 1), angle)
    top.translate(V(0, 0, height))
    solid = Part.Solid(Part.Shell(faces + [face.copy(), top]))
    if solid.Volume < 0:
        solid.reverse()
    return solid


def layer_solid(layer):
    """Solid of one layer, from z = 0 to its width."""
    w = layer["width"]
    face = worm_face(layer) if layer["kind"] == "Worm" else gear_face(layer)
    if layer["kind"] == "Double helical":
        half = twist_extrude(face, w / 2, twist(layer, w / 2))
        upper = half.mirror(V(0, 0, w / 2), V(0, 0, 1))
        return half.fuse(upper).removeSplitter()
    return twist_extrude(face, w, twist(layer, w))


def stack(layers):
    """[(layer, z bottom)] of a list of layers stacked along +Z."""
    out, z = [], 0.0
    for layer in layers:
        z += layer["gap"]
        out.append((layer, z))
        z += layer["width"]
    return out


# --------------------------------------------------------------------------
# Hub, bore, set screws
# --------------------------------------------------------------------------

def _box(x0, x1, y0, y1):
    return Part.Face(Part.makePolygon([V(x0, y0, 0), V(x1, y0, 0), V(x1, y1, 0),
                                       V(x0, y1, 0), V(x0, y0, 0)]))


def bore_face(shape, diameter, flat=0.0, key_width=0.0, key_depth=0.0):
    """Bore cross-section at z = 0. diameter: round diameter, or across flats for
    Hexagon/Square; flat: axis to flat (D-Flat, Double-D)."""
    r = diameter / 2
    circle = Part.Face(Part.Wire(Part.makeCircle(r)))
    if shape == "Round":
        return circle
    if shape in ("D-Flat", "Double-D"):
        if not 0 < flat < r:
            raise GearError("Flat distance must be between 0 and the bore radius")
        face = circle.cut(_box(flat, r + 1, -r - 1, r + 1))
        if shape == "Double-D":
            face = face.cut(_box(-r - 1, -flat, -r - 1, r + 1))
        return face.Faces[0]  # booleans return a compound
    if shape in ("Hexagon", "Square"):
        n = 6 if shape == "Hexagon" else 4
        rc = r / math.cos(math.pi / n)
        a0 = 0.0 if n == 6 else math.pi / 4
        pts = [_pt(rc, a0 + 2 * math.pi * i / n) for i in range(n)]
        return Part.Face(Part.makePolygon(pts + [pts[0]]))
    if shape == "Keyway":
        if key_width <= 0 or key_depth <= 0:
            raise GearError("Key width and depth must be greater than 0")
        return circle.fuse(_box(0, r + key_depth, -key_width / 2, key_width / 2)).removeSplitter().Faces[0]
    if shape == "Key":
        if key_width <= 0 or not 0 < key_depth < r:
            raise GearError("Key width must be > 0 and the key height below the bore radius")
        return circle.cut(_box(r - key_depth, r + 1, -key_width / 2, key_width / 2)).Faces[0]
    raise GearError("Unknown bore shape %s" % shape)


def revolved(radius, z0, z1, c0=0.0, c1=0.0):
    """Cylinder from z0 to z1 with chamfered outer edges."""
    pts = [V(0, 0, z0), V(radius - c0, 0, z0), V(radius, 0, z0 + c0), V(radius, 0, z1 - c1),
           V(radius - c1, 0, z1), V(0, 0, z1)]
    vs = []
    for p in pts:
        if not vs or (p - vs[-1]).Length > 1e-9:
            vs.append(p)
    return Part.Face(Part.makePolygon(vs + [vs[0]])).revolve(V(), V(0, 0, 1), 360)


def extent(face, angle):
    """How far a face at z = 0 (star-shaped around the axis) reaches from the axis in the
    direction angle (deg)."""
    far = 2 * face.BoundBox.DiagonalLength + 1
    ray = Part.LineSegment(V(), _pt(far, math.radians(angle))).toShape()
    return max((v.Point.Length for e in face.common(ray).Edges for v in e.Vertexes), default=0.0)


def bore_sections(hub, z_min, z_max):
    """[(face or None, z0, z1)] of the through-hole from z_min to z_max: one section, or,
    with SplitBore, the second section (Bore2...) Bore2Length long from the Bore2From end
    and the first section in the rest. Faces are bore_face()s with clearance, flats toward
    +X (where the first set screw goes); None leaves that section closed."""
    gap = hub["BoreClearance"]

    def face(prefix):
        shape, d = hub[prefix + "Shape"], hub[prefix + "Diameter"]
        if shape == "None":
            return None
        if d + gap <= 0:
            raise GearError("Bore diameter must be greater than 0")
        p = "Bore2" if prefix == "Bore2" else ""
        return bore_face(shape, d + gap, hub[p + "FlatDistance"] + gap / 2,
                         hub[p + "KeyWidth"] + gap, hub[p + "KeyDepth"])

    first = face("Bore")
    length = min(hub["Bore2Length"], z_max - z_min) if hub["SplitBore"] else 0.0
    if length <= 1e-9:
        return [(first, z_min, z_max)]
    second = face("Bore2")
    if hub["Bore2From"] == "Bottom":
        return [(second, z_min, z_min + length), (first, z_min + length, z_max)]
    return [(first, z_min, z_max - length), (second, z_max - length, z_max)]


def value(q):
    return float(getattr(q, "Value", q))


def build(layers, hub):
    """Solid of a gear: stacked layers, hubs, bore, set screws and nut traps.
    hub: dict of the hub/bore properties (see PROPERTIES)."""
    if not layers:
        raise GearError("Add at least one layer")
    for layer in layers:
        check_layer(layer)
    placed = stack(layers)
    solids = []
    for layer, z in placed:
        s = layer_solid(layer)
        s.translate(V(0, 0, z))
        solids.append(s)
    z_bottom, z_top = 0.0, placed[-1][1] + placed[-1][0]["width"]
    r_core = min(dims(layer)["rf"] for layer in layers)

    side = hub["Hub"]
    l_hub, r_hub = hub["HubLength"], hub["HubDiameter"] / 2
    z_gear = z_top
    hubs = []  # (z0, z1, z of the free end)
    if side != "None":
        if r_hub <= 0 or l_hub <= 0:
            raise GearError("Hub diameter and length must be greater than 0")
        c = min(hub["EdgeChamfer"], l_hub / 2.5, r_hub / 4)
        if side in ("Bottom", "Both"):
            solids.append(revolved(r_hub, z_bottom - l_hub, z_bottom + 0.01, c, 0))
            hubs.append((z_bottom - l_hub, z_bottom, z_bottom - l_hub))
        if side in ("Top", "Both"):
            solids.append(revolved(r_hub, z_top - 0.01, z_top + l_hub, 0, c))
            hubs.append((z_top, z_top + l_hub, z_top + l_hub))
    body = solids[0].fuse(solids[1:]).removeSplitter() if len(solids) > 1 else solids[0]

    # the hole runs through everything, in one or two sections (each may have its own shape)
    walls = [(0.0, z_gear, r_core, "the tooth roots (root \u00d8%.2f)" % (2 * r_core))] + [
        (z0, z1, r_hub, "the hub surface (hub \u00d8%.2f)" % (2 * r_hub)) for z0, z1, _ in hubs]
    z_min, z_max = min(w[0] for w in walls), max(w[1] for w in walls)
    sections = bore_sections(hub, z_min, z_max)
    wall = 0.3  # each section as it is (flats, corners, key) must leave a wall everywhere
    cutters = []
    for n, (face, z0, z1) in enumerate(sections):
        if face is None:
            continue
        for w0, w1, r, what in walls:
            if min(z1, w1) - max(z0, w0) > 1e-6 and face.cut(
                    Part.Face(Part.Wire(Part.makeCircle(r - wall)))).Area > 1e-6:
                raise GearError("%s too large: it comes within %g mm of %s" % (
                    ("Bore section %d" % (n + 1)) if len(sections) > 1 else "Bore", wall, what))
        lo = z0 - (1 if z0 == z_min else 0)
        hi = z1 + (1 if z1 == z_max else 0)
        f = face.copy()
        f.translate(V(0, 0, lo))
        cutters.append(f.extrude(V(0, 0, hi - lo)))
        bc = hub["BoreChamfer"]
        r = math.sqrt(face.Area / math.pi)  # ponytail: chamfer cone from the bore's equivalent radius
        if bc > 0 and z0 == z_min:
            cutters.append(Part.makeCone(r + bc + 1, r, bc + 1, V(0, 0, z0 - 1)))
        if bc > 0 and z1 == z_max:
            cutters.append(Part.makeCone(r, r + bc + 1, bc + 1, V(0, 0, z1 - bc)))
    if cutters:
        body = body.cut(cutters)

    screws = hub["SetScrews"] if hubs else 0
    if screws:
        z0, z1, z_end = hubs[0]
        zc = (z0 + z1) / 2
        ds = hub["SetScrewDiameter"]
        cutters = []
        for i in range(screws):
            # nut centered in the wall between the bore section at the screw (its flat or
            # corner where there is one along this screw) and the hub surface
            bore = next((f for f, b0, b1 in sections if b0 - 1e-9 <= zc <= b1 + 1e-9), None)
            r_in = extent(bore, 90 * i) if bore is not None else 0.0
            group = [Part.makeCylinder(ds / 2, r_hub + 1, V(0, 0, zc), V(1, 0, 0))]
            if hub["NutTrap"]:
                w, t = hub["NutWidth"], hub["NutThickness"]
                r_mid = (r_in + r_hub) / 2
                if t / 2 + 0.8 > (r_hub - r_in) / 2:
                    raise GearError("Hub wall too thin for the nut trap (%.2f mm between the "
                                    "bore and the hub surface, the nut needs %.2f)"
                                    % (r_hub - r_in, t + 1.6))
                below = w / 2 / math.cos(math.pi / 6)  # nut corner below the screw axis
                lo, hi = (zc - below, z_end + 1) if z_end > zc else (z_end - 1, zc + below)
                group.append(Part.makeBox(t, w, hi - lo, V(r_mid - t / 2, -w / 2, lo)))
            for g in group:
                g.rotate(V(), V(0, 0, 1), 90 * i)
                cutters.append(g)
        body = body.cut(cutters)
    body = body.removeSplitter()
    if len(body.Solids) == 1:
        body = body.Solids[0]
    return body


def rack_solid(spec):
    """Rack along +X, pitch line at y = 0, teeth toward +Y, width along +Z.
    spec: kind, teeth, module, pressure_angle, helix_angle, hand, width, height (body
    below the roots), clearance, backlash."""
    m, z = spec["module"], spec["teeth"]
    beta = math.radians(spec["helix_angle"]) if spec["kind"] != "Spur" else 0.0
    mt = m / math.cos(beta)
    p = math.pi * mt
    at = math.atan(math.tan(math.radians(spec["pressure_angle"])) / math.cos(beta))
    ha, hf = m, (1 + spec["clearance"]) * m
    s = p / 2 - spec["backlash"] / 2
    if s <= 0 or z < 1 or spec["width"] <= 0 or spec["height"] <= 0:
        raise GearError("Rack needs teeth, a width, a height and less backlash")
    t = math.tan(at)
    if s / 2 - ha * t <= 0:
        raise GearError("Rack teeth are pointed")
    y_root = -hf
    x_start = -z * p / 2
    pts = [V(x_start, y_root - spec["height"], 0), V(x_start, y_root, 0)]
    for k in range(z):
        c = x_start + (k + 0.5) * p
        for x, y in ((-s / 2 - hf * t, y_root), (-s / 2 + ha * t, ha), (s / 2 - ha * t, ha),
                     (s / 2 + hf * t, y_root)):
            pts.append(V(c + x, y, 0))
    pts += [V(-x_start, y_root, 0), V(-x_start, y_root - spec["height"], 0)]
    face = Part.Face(Part.makePolygon(pts + [pts[0]]))
    w = spec["width"]
    slant = hand_sign(spec["hand"]) * math.tan(beta)
    if spec["kind"] == "Double helical":
        lower = face.extrude(V(slant * w / 2, 0, w / 2))
        upper = lower.mirror(V(0, 0, w / 2), V(0, 0, 1))
        return lower.fuse(upper).removeSplitter()
    return face.extrude(V(slant * w, 0, w))


# --------------------------------------------------------------------------
# Meshing
# --------------------------------------------------------------------------

def mate_kind(kind):
    """Layer kind that meshes with a layer of this kind."""
    return {"Worm": "Worm wheel", "Worm wheel": "Worm"}.get(kind, kind)


def sync(src, dst):
    """Copy the meshing parameters of layer src into layer dst (in place)."""
    dst["module"] = src["module"]
    dst["pressure_angle"] = src["pressure_angle"]
    if src["kind"] in ("Worm", "Worm wheel"):
        dst["kind"] = mate_kind(src["kind"])
        dst["hand"] = src["hand"]
        if dst["kind"] == "Worm wheel":
            dst["helix_angle"] = lead_angle(src)
    else:
        dst["kind"] = src["kind"]
        dst["helix_angle"] = src["helix_angle"]
        dst["hand"] = HANDS[1 - HANDS.index(src["hand"])]


def sync_rack(src, rack):
    rack["module"] = src["module"]
    rack["pressure_angle"] = src["pressure_angle"]
    rack["helix_angle"] = src["helix_angle"] if src["kind"] != "Spur" else 0.0
    rack["kind"] = src["kind"] if src["kind"] in RACK_KINDS else "Spur"
    rack["hand"] = src["hand"]


def center_distance(a, b):
    """Distance between the axes of two meshing layers."""
    return dims(a)["r"] + dims(b)["r"]


def _ref(layer):
    """Height (above the layer bottom) where meshing layers are lined up."""
    return layer["width"] / 2 if layer["kind"] in ("Double helical", "Worm", "Worm wheel") else 0.0


def _tooth_angle(layer, h):
    """Angle (deg) of tooth 0 at height h above the layer bottom."""
    return layer["rotation"] + twist(layer, h)


def _wrap(x, period):
    return (x + period / 2) % period - period / 2


def _frame(ex, ey, ez, origin):
    m = App.Matrix(ex.x, ey.x, ez.x, origin.x, ex.y, ey.y, ez.y, origin.y,
                   ex.z, ey.z, ez.z, origin.z)
    return App.Placement(m)


def mesh_placement(src, src_z, dst, dst_z, angle):
    """Placement of the gear holding layer dst (bottom at dst_z in that gear) in the frame
    of the gear holding layer src (bottom at src_z), so the two mesh. angle (deg): where
    around src the mate sits."""
    phi = math.radians(angle)
    ur = V(math.cos(phi), math.sin(phi), 0)
    t = V(-math.sin(phi), math.cos(phi), 0)
    z_ref = src_z + _ref(src)
    a = center_distance(src, dst)
    d1, d2 = dims(src), dims(dst)
    if src["kind"] == "Worm" or dst["kind"] == "Worm":
        if src["kind"] == "Worm":  # wheel axis along t, its mid-plane through the worm axis
            worm, wheel = src, dst
            lead, px, sign = d1["lead"], d1["pitch"], hand_sign(src["hand"])
            h_c = sign * lead * math.radians(angle - _tooth_angle(worm, 0)) / (2 * math.pi)
            gap = _wrap(h_c + px / 2 - _ref(worm), px)  # thread gap offset along +Z
            rot = math.degrees(gap / d2["r"]) - _tooth_angle(wheel, _ref(wheel))
            origin = ur * a + V(0, 0, z_ref) - t * (dst_z + _ref(dst))
            return _frame(-ur, V(0, 0, 1), t, origin).multiply(
                App.Placement(V(), App.Rotation(V(0, 0, 1), rot)))
        # worm around a wheel: worm axis along t, mid-plane on the wheel's
        lead, px, sign = d2["lead"], d2["pitch"], hand_sign(dst["hand"])
        tooth = _tooth_angle(src, _ref(src))
        delta = d1["r"] * math.radians(_wrap(tooth - angle, 360.0 / src["teeth"]))
        # gap center on the worm (at its contact angle 0 - psi) at height ref + delta
        h = _ref(dst) + delta - px / 2
        psi = -_tooth_angle(dst, 0) - math.degrees(sign * 2 * math.pi * h / lead)
        origin = ur * a + V(0, 0, z_ref) - t * (dst_z + _ref(dst))
        return _frame(-ur, V(0, 0, 1), t, origin).multiply(
            App.Placement(V(), App.Rotation(V(0, 0, 1), psi)))
    # parallel gears: the contact point lies on the line of centers at angle phi
    th1 = _tooth_angle(src, _ref(src))
    th2 = _tooth_angle(dst, _ref(dst))
    rot = angle + 180 - (d1["r"] / d2["r"]) * (th1 - angle) + 180.0 / dst["teeth"] - th2
    return App.Placement(ur * a + V(0, 0, z_ref - dst_z - _ref(dst)), App.Rotation(V(0, 0, 1), rot))


def rack_placement(src, src_z, rack, angle, offset=0.0):
    """Placement of a rack (see rack_solid) meshing with layer src, touching it at
    `angle` (deg). offset: move along the rack (snapped to whole pitches)."""
    phi = math.radians(angle)
    d = dims(src)
    p = d["pitch"]
    ur = V(math.cos(phi), math.sin(phi), 0)
    t = V(-math.sin(phi), math.cos(phi), 0)
    z_ref = src_z + _ref(src)
    delta = d["r"] * math.radians(_wrap(_tooth_angle(src, _ref(src)) - angle, 360.0 / src["teeth"]))
    # rack teeth sit at x = (k + 0.5 - n/2) p; a rack gap must face the gear tooth
    x0 = (0.5 - rack["teeth"] / 2) * p
    e = _wrap(delta + p / 2 - x0, p) + round(offset / p) * p
    rack_ref = rack["width"] / 2 if rack["kind"] == "Double helical" else 0.0
    if rack["kind"] != "Spur":  # teeth slant along x going up
        e -= hand_sign(rack["hand"]) * math.tan(math.radians(rack["helix_angle"])) * rack_ref
    origin = ur * d["r"] + t * e + V(0, 0, z_ref - rack_ref)
    return App.Placement(origin, App.Rotation(V(0, 0, 1), angle + 90))


# --------------------------------------------------------------------------
# Document objects
# --------------------------------------------------------------------------

PROPERTIES = [
    # (type, name, group, tooltip, default)
    ("App::PropertyEnumeration", "Hub", "Hub", "Side(s) with a hub (boss for set screws)", SIDES),
    ("App::PropertyLength", "HubDiameter", "Hub", "Hub diameter", 12.0),
    ("App::PropertyLength", "HubLength", "Hub", "Hub length (per hub)", 6.0),
    ("App::PropertyLength", "EdgeChamfer", "Hub", "Chamfer on the hub's outer edge", 0.4),
    ("App::PropertyEnumeration", "BoreShape", "Bore",
     "Hole through the gear and hubs (its first section when split): Round, D-Flat (one flat), Double-D, Hexagon, Square (across "
     "flats), Keyway (slot for a key) or Key (key built into the bore, for a slotted shaft)", BORES),
    ("App::PropertyLength", "BoreDiameter", "Bore",
     "Shaft diameter (across flats for Hexagon and Square)", 5.0),
    ("App::PropertyLength", "BoreClearance", "Bore", "Added to the bore diameter and flats", 0.15),
    ("App::PropertyLength", "FlatDistance", "Bore", "D-Flat/Double-D: axis to flat", 2.0),
    ("App::PropertyLength", "KeyWidth", "Bore", "Key width (Keyway, Key)", 2.0),
    ("App::PropertyLength", "KeyDepth", "Bore",
     "Keyway: slot depth beyond the bore. Key: how far the key stands into the bore", 1.0),
    ("App::PropertyLength", "BoreChamfer", "Bore", "Chamfer at the bore ends", 0.4),
    ("App::PropertyBool", "SplitBore", "Bore section 2",
     "Split the hole (gear and hubs) into two sections with their own shapes, e.g. round for a "
     "bearing and D-Flat for the shaft", False),
    ("App::PropertyEnumeration", "Bore2From", "Bore section 2", "End the second section starts at",
     ("Bottom", "Top")),
    ("App::PropertyLength", "Bore2Length", "Bore section 2", "Length of the second section", 6.0),
    ("App::PropertyEnumeration", "Bore2Shape", "Bore section 2",
     "Shape of the second section (None leaves it closed)", BORES),
    ("App::PropertyLength", "Bore2Diameter", "Bore section 2",
     "Diameter (across flats for Hexagon and Square)", 5.0),
    ("App::PropertyLength", "Bore2FlatDistance", "Bore section 2", "D-Flat/Double-D: axis to flat", 2.0),
    ("App::PropertyLength", "Bore2KeyWidth", "Bore section 2", "Key width (Keyway, Key)", 2.0),
    ("App::PropertyLength", "Bore2KeyDepth", "Bore section 2",
     "Keyway: slot depth beyond the bore. Key: how far the key stands into the bore", 1.0),
    ("App::PropertyIntegerConstraint", "SetScrews", "Set screw",
     "Radial set screw holes through the first hub (second one at 90°)", (0, 0, 2, 1)),
    ("App::PropertyLength", "SetScrewDiameter", "Set screw",
     "Hole diameter (2.5 to tap M3, 3.2 for an M3 screw with a nut)", 3.0),
    ("App::PropertyBool", "NutTrap", "Set screw", "Slot for a captive nut in the hub", False),
    ("App::PropertyLength", "NutWidth", "Set screw", "Nut size across flats, with clearance", 5.7),
    ("App::PropertyLength", "NutThickness", "Set screw", "Nut thickness, with clearance", 2.6),
]
HUB_KEYS = [p[1] for p in PROPERTIES]
_RAW = ("App::PropertyEnumeration", "App::PropertyBool", "App::PropertyIntegerConstraint")


def hub_values(obj):
    """The hub/bore properties of a gear as plain values (for build())."""
    return {name: getattr(obj, name) if kind in _RAW else value(getattr(obj, name))
            for kind, name, *_ in PROPERTIES}

MATE_PROPERTIES = [
    ("App::PropertyLink", "MateOf", "Mesh", "Gear (or rack) this one meshes with; it follows it"),
    ("App::PropertyInteger", "MateLayer", "Mesh", "Layer of MateOf it meshes with (0 = bottom)"),
    ("App::PropertyInteger", "OwnLayer", "Mesh", "Own layer that meshes (0 = bottom)"),
    ("App::PropertyAngle", "MateAngle", "Mesh", "Where around MateOf this gear sits"),
]


def _add_props(obj, props):
    for kind, name, group, tip, *default in props:
        if name not in obj.PropertiesList:
            obj.addProperty(kind, name, group, tip)
            if default:
                setattr(obj, name, default[0])


class Gear:
    """Part::FeaturePython proxy of a gear stack."""

    def __init__(self, obj):
        obj.Proxy = self
        self.setup(obj)

    def setup(self, obj):
        for old in ("HubShape", "HubFlatDistance", "HubBoreShape", "HubBoreDiameter",
                    "HubBoreFlatDistance", "HubKeyWidth", "HubKeyDepth"):  # replaced by SplitBore
            if old in obj.PropertiesList:
                obj.removeProperty(old)
        new_split = "Bore2Shape" not in obj.PropertiesList
        _add_props(obj, PROPERTIES)
        _add_props(obj, MATE_PROPERTIES)
        if new_split:
            obj.Bore2Shape = "Round"
        if "APD_Layers" not in obj.PropertiesList:
            obj.addProperty("App::PropertyString", "APD_Layers", "Gear",
                            "Layers as JSON, bottom first; edit with the panel")
            obj.setEditorMode("APD_Layers", 1)
            obj.APD_Layers = json.dumps([default_layer()])
        obj.setEditorMode("MateOf", 1)  # set by the Mesh gears tool

    def onDocumentRestored(self, obj):
        self.setup(obj)

    def onChanged(self, obj, prop):
        _replace_on_change(obj, prop, ("MateLayer", "OwnLayer", "MateAngle"))

    def execute(self, obj):
        obj.Shape = build(layers(obj), hub_values(obj))

    def dumps(self):
        return None

    def loads(self, state):
        return None


RACK_PROPERTIES = [
    ("App::PropertyEnumeration", "Kind", "Rack", "Straight, helical or double helical teeth",
     list(RACK_KINDS)),
    ("App::PropertyIntegerConstraint", "Teeth", "Rack", "Number of teeth", (20, 1, 10000, 1)),
    ("App::PropertyLength", "Module", "Rack", "Normal module", 1.0),
    ("App::PropertyAngle", "PressureAngle", "Rack", "Normal pressure angle", 20.0),
    ("App::PropertyAngle", "HelixAngle", "Rack", "Helix angle (helical kinds)", 0.0),
    ("App::PropertyEnumeration", "Hand", "Rack", "Helix hand (same as the pinion's)", list(HANDS)),
    ("App::PropertyLength", "Width", "Rack", "Face width", 6.0),
    ("App::PropertyLength", "Height", "Rack", "Body thickness below the tooth roots", 4.0),
    ("App::PropertyFloat", "Clearance", "Rack", "Bottom clearance factor (x module)", 0.25),
    ("App::PropertyLength", "Backlash", "Rack", "Tooth thinning on the pitch line", 0.1),
    ("App::PropertyDistance", "Offset", "Mesh", "Shift along the rack (whole pitches)", 0.0),
]


def rack_spec(obj):
    return {"kind": obj.Kind, "teeth": obj.Teeth, "module": value(obj.Module),
            "pressure_angle": value(obj.PressureAngle), "helix_angle": value(obj.HelixAngle),
            "hand": obj.Hand, "width": value(obj.Width), "height": value(obj.Height),
            "clearance": obj.Clearance, "backlash": value(obj.Backlash)}


def write_rack(obj, spec):
    for key, prop in (("kind", "Kind"), ("teeth", "Teeth"), ("module", "Module"),
                      ("pressure_angle", "PressureAngle"), ("helix_angle", "HelixAngle"),
                      ("hand", "Hand"), ("width", "Width"), ("height", "Height"),
                      ("clearance", "Clearance"), ("backlash", "Backlash")):
        if key in spec:
            setattr(obj, prop, spec[key])


class Rack:
    def __init__(self, obj):
        obj.Proxy = self
        self.setup(obj)

    def setup(self, obj):
        _add_props(obj, RACK_PROPERTIES)
        _add_props(obj, [p for p in MATE_PROPERTIES if p[1] != "OwnLayer"])
        obj.setEditorMode("MateOf", 1)

    def onDocumentRestored(self, obj):
        self.setup(obj)

    def onChanged(self, obj, prop):
        _replace_on_change(obj, prop, ("MateLayer", "MateAngle", "Offset", "Teeth", "Kind",
                                       "HelixAngle", "Hand", "Width", "Module"))

    def execute(self, obj):
        obj.Shape = rack_solid(rack_spec(obj))

    def dumps(self):
        return None

    def loads(self, state):
        return None


def _replace_on_change(obj, prop, props):
    """Re-place a meshing gear/rack when a property its placement depends on changes."""
    if prop not in props or getattr(obj, "MateOf", None) is None or obj.Document.Restoring:
        return
    try:
        place(obj)
    except Exception as e:  # e.g. a layer index out of range while typing
        App.Console.PrintWarning("%s: %s\n" % (obj.Label, e))


def is_gear(obj):
    return isinstance(getattr(obj, "Proxy", None), Gear)


def is_rack(obj):
    return isinstance(getattr(obj, "Proxy", None), Rack)


def layers(obj):
    return [clean_layer(layer) for layer in json.loads(obj.APD_Layers)]


def set_layers(obj, layer_list):
    obj.APD_Layers = json.dumps([clean_layer(layer) for layer in layer_list])


def gear_of(obj):
    """The gear or rack obj is, or is the Body of, or None."""
    if obj is None:
        return None
    if is_gear(obj) or is_rack(obj):
        return obj
    if obj.isDerivedFrom("PartDesign::Body") and obj.BaseFeature is not None:
        return gear_of(obj.BaseFeature)
    return None


def body_of(obj):
    return next((o for o in obj.InList if o.isDerivedFrom("PartDesign::Body")
                 and o.BaseFeature == obj), None)


def owner(obj):
    """Object whose Placement places the gear: its Body if it is one's base feature."""
    return body_of(obj) or obj


def make_gear(doc, layer_list=None, name="Gear", **props):
    obj = doc.addObject("Part::FeaturePython", name)
    Gear(obj)
    obj.Hub, obj.BoreShape = "None", "Round"
    for k, v in props.items():
        setattr(obj, k, v)
    if layer_list:
        set_layers(obj, layer_list)
    _view(obj, "APD_Gear.svg")
    return obj


def make_rack(doc, spec, name="Rack"):
    obj = doc.addObject("Part::FeaturePython", name)
    Rack(obj)
    write_rack(obj, spec)
    _view(obj, "APD_Gear.svg")
    return obj


class ViewProviderGear:
    """Gear/rack icon; double-clicking a gear opens its panel."""

    def __init__(self, vobj):
        vobj.Proxy = self

    def attach(self, vobj):
        self.Object = vobj.Object

    def getIcon(self):
        from . import icon

        return icon("APD_Gear.svg")

    def doubleClicked(self, vobj):
        import FreeCADGui as Gui

        if not is_gear(vobj.Object) or Gui.Control.activeDialog():
            return False
        from .gear_gui import GearTaskPanel

        Gui.Control.showDialog(GearTaskPanel(vobj.Object))
        return True

    def dumps(self):
        return None

    def loads(self, state):
        return None


def _view(obj, icon_name=None):
    if App.GuiUp:
        ViewProviderGear(obj.ViewObject)
        obj.ViewObject.ShapeColor = (0.80, 0.82, 0.85)


def make_body(obj):
    """Make the gear the base feature of a new PartDesign Body, which takes over its
    placement (and the placement expression of a meshing gear)."""
    doc = obj.Document
    body = doc.addObject("PartDesign::Body", obj.Name + "Body")
    body.Label = obj.Label + " body"
    body.Placement = obj.Placement
    for path, expr in obj.ExpressionEngine:
        if path.lstrip(".").startswith("Placement"):
            body.setExpression(path, expr)
            obj.setExpression(path, None)
    obj.Placement = App.Placement()
    obj.setEditorMode("Placement", 1)  # move the body instead
    set_base_feature(body, obj)
    if App.GuiUp:
        obj.ViewObject.Visibility = False
    for o in obj.InList:  # gears placed from this one now follow the body
        if (is_gear(o) or is_rack(o)) and o.MateOf == obj:
            place(o)
    return body


def mates(obj):
    """Gears and racks meshing with obj (whose MateOf is obj)."""
    return [o for o in obj.InList if (is_gear(o) or is_rack(o)) and o.MateOf == obj]


def mate_offset(obj):
    """Placement of obj relative to its MateOf."""
    src = obj.MateOf
    src_stack = stack(layers(src))
    if not 0 <= obj.MateLayer < len(src_stack):
        raise GearError("%s has no layer %d" % (src.Label, obj.MateLayer + 1))
    src_layer, src_z = src_stack[obj.MateLayer]
    if is_rack(obj):
        return rack_placement(src_layer, src_z, rack_spec(obj), value(obj.MateAngle),
                              value(obj.Offset))
    own = stack(layers(obj))
    if not 0 <= obj.OwnLayer < len(own):
        raise GearError("%s has no layer %d" % (obj.Label, obj.OwnLayer + 1))
    dst_layer, dst_z = own[obj.OwnLayer]
    return mesh_placement(src_layer, src_z, dst_layer, dst_z, value(obj.MateAngle))


def _num(x):
    return "%.12g" % x


def place(obj):
    """Set the placement expression of obj's owner from its MateOf."""
    pl = mate_offset(obj)
    axis, angle = pl.Rotation.Axis, math.degrees(pl.Rotation.Angle)
    b = pl.Base
    expr = "%s.Placement * placement(vector(%s; %s; %s); rotation(vector(%s; %s; %s); %s))" % (
        owner(obj.MateOf).Name, _num(b.x), _num(b.y), _num(b.z),
        _num(axis.x), _num(axis.y), _num(axis.z), _num(angle))
    target = owner(obj)
    target.setExpression("Placement", expr)
    target.Placement = owner(obj.MateOf).Placement.multiply(pl)


def update_network(start):
    """After start (a gear or rack) changed: copy its meshing parameters to the gears and
    racks it meshes with, outward through the whole gear train, and re-place them."""
    seen, todo = {start.Name}, [start]
    while todo:
        g = todo.pop(0)
        links = [(g, m) for m in mates(g)]                       # g is the source
        if (is_gear(g) or is_rack(g)) and g.MateOf is not None:  # g follows its source
            links.append((g.MateOf, g))
        for src, dst in links:
            other = dst if src == g else src
            if other.Name in seen:
                if dst == g:
                    place(g)  # its source was handled already
                continue
            seen.add(other.Name)
            src_layers = layers(src)
            if not 0 <= dst.MateLayer < len(src_layers):
                continue
            a = src_layers[dst.MateLayer]
            if is_rack(dst):
                spec = rack_spec(dst)
                if other == dst:
                    sync_rack(a, spec)
                    write_rack(dst, spec)
                else:  # the gear follows the edited rack
                    a.update({k: spec[k] for k in ("module", "pressure_angle", "helix_angle", "hand")})
                    set_layers(src, src_layers)
            else:
                dst_layers = layers(dst)
                if not 0 <= dst.OwnLayer < len(dst_layers):
                    continue
                b = dst_layers[dst.OwnLayer]
                if other == dst:
                    sync(a, b)
                else:  # the source follows the edited gear
                    sync(b, a)
                    if b["kind"] == "Worm wheel":  # the worm sets the wheel's helix
                        b["helix_angle"] = lead_angle(a)
                set_layers(src, src_layers)
                set_layers(dst, dst_layers)
            place(dst)
            todo.append(other)


def make_mate(src, layer_index, kind, angle, teeth, **extra):
    """New gear (kind "Gear") or rack (kind "Rack") meshing with layer layer_index of src.
    teeth: of the new gear's layer (worm: starts; rack: teeth). extra: hub properties of
    the gear, or rack width/height/offset; "make_body": also make a Body."""
    doc = src.Document
    src_layer = layers(src)[layer_index]
    make_body_ = extra.pop("make_body", False)
    if kind == "Rack":
        spec = {"teeth": teeth, "width": src_layer["width"], "height": 4.0,
                "clearance": src_layer["clearance"], "backlash": src_layer["backlash"]}
        sync_rack(src_layer, spec)
        offset = extra.pop("offset", 0.0)
        spec.update(extra)
        obj = make_rack(doc, spec)
        obj.Offset = offset
    else:
        layer = default_layer(mate_kind(src_layer["kind"]))
        for k in ("width", "clearance", "backlash"):
            layer[k] = src_layer[k]
        if layer["kind"] == "Worm":
            layer["width"] = max(layer["width"], 6 * src_layer["module"] * math.pi / 2)
        sync(src_layer, layer)
        layer["teeth"] = teeth
        if layer["kind"] == "Worm wheel":
            layer["helix_angle"] = lead_angle(src_layer)
        obj = make_gear(doc, [layer], **extra)
    obj.MateOf = src
    obj.MateLayer = layer_index
    obj.MateAngle = angle
    if make_body_:
        make_body(obj)
    place(obj)
    return obj
