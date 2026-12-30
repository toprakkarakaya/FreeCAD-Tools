"""Mass properties of components (bodies, Part features) and assemblies.

All results are in global (document) coordinates:
    Mass, Volume, SurfaceArea, CenterOfGravity
    Ixx, Iyy, Izz            - moments of inertia about axes through the CoG,
                               parallel to the global X, Y, Z axes
    Ixy, Ixz, Iyz            - products of inertia, Ixy = integral of x*y dm
                               (the inertia tensor holds -Ixy off the diagonal)
    I1 <= I2 <= I3           - principal moments, about PrincipalAxis1..3

A component with a mass override (UseMassOverride + MassOverride, e.g. the
weighed or sliced mass of a 3D print) keeps its geometric CoG and the shape of
its inertia, scaled to that mass, as if the material were spread uniformly.

An assembly is any container (App::Part, Assembly, group, link to a part, link
array). Its components are found the same way the tree view shows them, links
followed and placed. A component's material comes from the component itself,
else from the nearest container above it that has one, else the default
material is assigned to it.
"""

import FreeCAD as App
import Part

from . import materials as M, objects as O, params

MASS_GROUP = "Analysis Mass Properties"
INERTIA_GROUP = "Analysis Inertia"
OVERRIDE_GROUP = "Analysis Mass Override"
USE_OVERRIDE = "UseMassOverride"
OVERRIDE = "MassOverride"

# Inertia display units: name -> factor from kg*mm^2
INERTIA_UNITS = {
    "kg·m²": 1e-6,
    "kg·mm²": 1.0,
    "g·mm²": 1e3,
    "g·cm²": 10.0,
    "lb·in²": 1.0 / (0.45359237 * 645.16),
}
DEFAULT_INERTIA_UNIT = "kg·m²"

RESULT_PROPS = (
    # name, type, group, tooltip
    ("Mass", "App::PropertyMass", MASS_GROUP, "Total mass"),
    ("Volume", "App::PropertyVolume", MASS_GROUP, "Total solid volume"),
    ("SurfaceArea", "App::PropertyArea", MASS_GROUP, "Total surface area of the solids"),
    ("CenterOfGravity", "App::PropertyPosition", MASS_GROUP,
     "Center of gravity in global coordinates"),
    ("ComponentCount", "App::PropertyInteger", MASS_GROUP,
     "Number of solid components included (assemblies)"),
    ("InertiaUnit", "App::PropertyString", INERTIA_GROUP, "Unit of the inertia values"),
    ("Ixx", "App::PropertyFloat", INERTIA_GROUP, "Moment of inertia about X through the CoG"),
    ("Iyy", "App::PropertyFloat", INERTIA_GROUP, "Moment of inertia about Y through the CoG"),
    ("Izz", "App::PropertyFloat", INERTIA_GROUP, "Moment of inertia about Z through the CoG"),
    ("Ixy", "App::PropertyFloat", INERTIA_GROUP, "Product of inertia ∫xy dm at the CoG"),
    ("Ixz", "App::PropertyFloat", INERTIA_GROUP, "Product of inertia ∫xz dm at the CoG"),
    ("Iyz", "App::PropertyFloat", INERTIA_GROUP, "Product of inertia ∫yz dm at the CoG"),
    ("I1", "App::PropertyFloat", INERTIA_GROUP, "Smallest principal moment of inertia"),
    ("I2", "App::PropertyFloat", INERTIA_GROUP, "Middle principal moment of inertia"),
    ("I3", "App::PropertyFloat", INERTIA_GROUP, "Largest principal moment of inertia"),
    ("PrincipalAxis1", "App::PropertyVector", INERTIA_GROUP, "Direction of I1"),
    ("PrincipalAxis2", "App::PropertyVector", INERTIA_GROUP, "Direction of I2"),
    ("PrincipalAxis3", "App::PropertyVector", INERTIA_GROUP, "Direction of I3"),
)

# Link properties through which a feature consumes its siblings (Cut.Base, Fusion.Shapes,
# Body.BaseFeature, group membership). Sub-element links (attachment, fasteners) and
# hidden links are only references, so they do not count.
CLAIM_TYPES = {
    "App::PropertyLink", "App::PropertyLinkChild", "App::PropertyLinkGlobal",
    "App::PropertyLinkList", "App::PropertyLinkListChild", "App::PropertyLinkListGlobal",
    "App::PropertyXLink", "App::PropertyXLinkList",
}


def inertia_unit():
    unit = params().GetString("InertiaUnit", DEFAULT_INERTIA_UNIT)
    return unit if unit in INERTIA_UNITS else DEFAULT_INERTIA_UNIT


# -- mass properties --------------------------------------------------------


def _zero():
    return [[0.0] * 3 for _ in range(3)]


class MassProps:
    """Mass (kg), volume (mm^3), area (mm^2), CoG (mm) and the inertia tensor
    about the CoG (kg*mm^2, global axes)."""

    def __init__(self, mass=0.0, volume=0.0, area=0.0, cog=None, tensor=None):
        self.mass = mass
        self.volume = volume
        self.area = area
        self.cog = cog if cog is not None else App.Vector()
        self.tensor = tensor if tensor is not None else _zero()

    @classmethod
    def from_shape(cls, shape, rho):
        """`rho` in kg/mm^3."""
        parts = []
        for solid in shape.Solids:
            vol = solid.Volume
            mat = solid.MatrixOfInertia  # unit density, about the solid's center of mass
            t = [[mat.A[4 * r + c] for c in range(3)] for r in range(3)]
            if vol < 0:  # reversed solid
                vol = -vol
                t = [[-x for x in row] for row in t]
            if vol <= 0:
                continue
            parts.append(cls(rho * vol, vol, solid.Area, solid.CenterOfMass,
                             [[rho * x for x in row] for row in t]))
        return combine(parts)

    def scaled_to(self, mass):
        """Same geometry, CoG and inertia distribution with a total mass of `mass`."""
        f = mass / self.mass if self.mass > 0 else 0.0
        return MassProps(mass, self.volume, self.area, App.Vector(self.cog),
                         [[x * f for x in row] for row in self.tensor])

    def products(self):
        t = self.tensor
        return -t[0][1], -t[0][2], -t[1][2]

    def principal(self):
        """((I1, I2, I3), (axis1, axis2, axis3)), ascending, right-handed."""
        import numpy

        values, vectors = numpy.linalg.eigh(numpy.array(self.tensor))
        axes = [App.Vector(*vectors[:, i]) for i in range(3)]
        for a in axes[:2]:
            # Make the largest component positive so the axes are stable between runs.
            if max((a.x, a.y, a.z), key=abs) < 0:
                a.multiply(-1)
        axes[2] = axes[0].cross(axes[1])
        return tuple(float(v) for v in values), tuple(axes)


def combine(parts):
    """Combine MassProps with the parallel axis theorem."""
    parts = [p for p in parts if p.mass > 0 or p.volume > 0]
    total = MassProps()
    total.mass = sum(p.mass for p in parts)
    total.volume = sum(p.volume for p in parts)
    total.area = sum(p.area for p in parts)
    if total.mass <= 0:
        return total
    cog = App.Vector()
    for p in parts:
        cog += p.cog * p.mass
    total.cog = cog * (1.0 / total.mass)
    t = _zero()
    for p in parts:
        d = p.cog - total.cog
        dv = (d.x, d.y, d.z)
        dd = d.Length ** 2
        for r in range(3):
            for c in range(3):
                t[r][c] += p.tensor[r][c] + p.mass * ((dd if r == c else 0.0) - dv[r] * dv[c])
    # Drop round-off noise (e.g. 1e-22 products of inertia of a symmetric part).
    eps = 1e-12 * max(abs(t[0][0]), abs(t[1][1]), abs(t[2][2]))
    total.tensor = [[x if abs(x) > eps else 0.0 for x in row] for row in t]
    return total


# -- geometry ---------------------------------------------------------------


def parent_matrix(obj):
    """Placement of the coordinate system `obj` lives in (its enclosing parts)."""
    grp = obj.getParentGeoFeatureGroup() if hasattr(obj, "getParentGeoFeatureGroup") else None
    return grp.getGlobalPlacement().toMatrix() if grp else App.Matrix()


def global_shape(root, sub=""):
    """Shape of `root` (or of `root`.`sub`) in global coordinates."""
    return Part.getShape(root, sub, mat=parent_matrix(root), needSubElement=False,
                         transform=True)


def is_component(obj):
    return obj.getLinkedObject(True).isDerivedFrom("Part::Feature")


def is_assembly(obj):
    return not is_component(obj) and bool(obj.getSubObjects())


def _claimed(siblings):
    claimed = set()
    for obj in siblings:
        if obj.isDerivedFrom("App::Link") or obj.isDerivedFrom("App::LinkElement"):
            continue
        for prop in obj.PropertiesList:
            try:
                if obj.getTypeIdOfProperty(prop) not in CLAIM_TYPES:
                    continue
                value = obj.getPropertyByName(prop)
            except Exception:
                continue
            for v in value if isinstance(value, (list, tuple)) else (value,):
                if isinstance(v, tuple):  # (obj, subnames)
                    v = v[0]
                if isinstance(v, App.DocumentObject) and v is not obj:
                    claimed.add(v)
    return claimed


DEFAULT_SOURCE = "default (assigned)"


def _home_chain(obj):
    """The containers `obj` lives in, innermost first."""
    out = []
    grp = obj.getParentGeoFeatureGroup() if hasattr(obj, "getParentGeoFeatureGroup") else None
    while grp is not None and grp not in out:
        out.append(grp)
        grp = grp.getParentGeoFeatureGroup()
    return out


def effective_material(resolved, instances=(), path=()):
    """(material, source) for a solid: its own material (or that of the links
    pointing to it), else that of its own containers, else that of the
    containers it was reached through (innermost first). (None, None) if none."""
    for obj in list(instances) + [resolved]:
        data = O.material_data(obj)
        if data:
            return data, "own"
    candidates = _home_chain(resolved)
    for obj in reversed(list(path)):
        candidates += [obj, obj.getLinkedObject(True)]
    for obj in candidates:
        data = O.material_data(obj)
        if data:
            return data, "inherited from %s" % obj.Label
    return None, None


# -- mass override ----------------------------------------------------------


def set_mass_override(obj, mass=None, use=True):
    """Give `obj` a mass override of `mass` kg (None keeps the stored value)."""
    for name, type_, tip in (
        (USE_OVERRIDE, "App::PropertyBool",
         "Use MassOverride instead of material density \u00d7 volume. The CoG and the "
         "inertia distribution still come from the geometry."),
        (OVERRIDE, "App::PropertyMass",
         "Real mass of this part, e.g. weighed or from the slicer for a 3D print"),
    ):
        if name not in obj.PropertiesList:
            obj.addProperty(type_, name, OVERRIDE_GROUP, tip)
        obj.setPropertyStatus(name, "Output")
    if mass is not None:
        setattr(obj, OVERRIDE, App.Units.Quantity(mass, App.Units.Unit("kg")))
    setattr(obj, USE_OVERRIDE, bool(use))


def remove_mass_override(obj):
    for name in (USE_OVERRIDE, OVERRIDE):
        if name in obj.PropertiesList and obj.getGroupOfProperty(name) == OVERRIDE_GROUP:
            obj.removeProperty(name)


def has_mass_override(obj):
    return OVERRIDE in obj.PropertiesList and obj.getGroupOfProperty(OVERRIDE) == OVERRIDE_GROUP


def mass_override(objs):
    """(mass in kg, object) of the first active override among `objs`, or (None, None)."""
    for obj in objs:
        if has_mass_override(obj) and getattr(obj, USE_OVERRIDE, False):
            mass = float(getattr(obj, OVERRIDE))
            if mass > 0:
                return mass, obj
    return None, None


def solid_props(shape, instances, resolved, path=(), assign_default=True):
    """(MassProps, material name, material source, material mass, override object)
    for one solid component, or None if it has neither a material nor an override.

    The material mass is density x volume (None without a material); with an
    override the returned MassProps carry the override mass instead."""
    candidates = list(instances) + ([resolved] if resolved not in instances else [])
    mass, override_obj = mass_override(candidates)
    data, source = effective_material(resolved, instances, path)
    if data is None and mass is None:
        if not assign_default:
            return None
        data, source = M.default_material(), DEFAULT_SOURCE
        O.apply_material(resolved, data)
    if data is not None:
        rho = float(M.quantity("Density", data["properties"]["Density"]))
        props = MassProps.from_shape(shape, rho)
        material_mass = props.mass
    else:
        props = MassProps.from_shape(shape, 1e-6)  # only the distribution is used
        material_mass = None
    if mass is not None:
        props = props.scaled_to(mass)
    return (props, data["name"] if data else None, source, material_mass, override_obj)


class Component:
    """One solid instance inside an assembly."""

    def __init__(self, path, obj, resolved, props, material, source, material_mass=None,
                 override=None):
        self.path = path  # labels from the assembly down
        self.obj = obj  # object in the assembly tree (may be a link)
        self.resolved = resolved  # the body / feature that has the shape
        self.props = props
        self.material = material  # None if only a mass override is given
        self.source = source  # "own", "inherited from <label>" or DEFAULT_SOURCE
        self.material_mass = material_mass  # density x volume, kg
        self.override = override  # object holding the active mass override, or None


def assembly_components(root, include_hidden=True, assign_default=True, notes=None):
    """List the Components of `root`, assigning the default material where needed."""
    notes = notes if notes is not None else []
    found = []

    def walk(node, sub, chain, labels, depth):
        if depth > 64:
            notes.append("Nesting too deep below %s, stopped" % " / ".join(labels))
            return
        entries = []
        for s in node.getSubObjects():
            try:
                child = root.getSubObject(sub + s, retType=1)
            except Exception:
                child = None
            if child is not None:
                entries.append((s, child))
        claimed = _claimed([c for _, c in entries])
        for s, child in entries:
            if child in claimed:
                continue
            if not include_hidden:
                vis = node.isElementVisible(s.rstrip("."))
                if vis == 0 or (vis < 0 and not child.Visibility):
                    continue
            resolved = child.getLinkedObject(True)
            label = child.Label
            if resolved.isDerivedFrom("Part::Feature"):
                try:
                    shape = global_shape(root, sub + s)
                except Exception as e:
                    notes.append("%s: no shape (%s)" % (label, e))
                    continue
                if not shape.Solids:
                    continue  # sketches, datums, surfaces
                r = solid_props(shape, (child,), resolved, chain, assign_default)
                if r is None:
                    notes.append("%s: no material, skipped" % label)
                    continue
                found.append(Component(labels + [label], child, resolved, *r))
            elif child.getSubObjects():
                walk(child, sub + s, chain + [child], labels + [label], depth + 1)

    walk(root, "", [root], [], 0)
    return found


# -- result properties ------------------------------------------------------


def write_results(obj, props, component_count=None):
    unit = inertia_unit()
    f = INERTIA_UNITS[unit]
    (i1, i2, i3), axes = props.principal() if props.mass > 0 else ((0.0,) * 3, (App.Vector(),) * 3)
    ixy, ixz, iyz = props.products()
    t = props.tensor
    values = {
        "Mass": App.Units.Quantity(props.mass, App.Units.Unit("kg")),
        "Volume": App.Units.Quantity(props.volume, App.Units.Unit("mm^3")),
        "SurfaceArea": App.Units.Quantity(props.area, App.Units.Unit("mm^2")),
        "CenterOfGravity": props.cog,
        "ComponentCount": component_count,
        "InertiaUnit": unit,
        "Ixx": t[0][0] * f, "Iyy": t[1][1] * f, "Izz": t[2][2] * f,
        "Ixy": ixy * f, "Ixz": ixz * f, "Iyz": iyz * f,
        "I1": i1 * f, "I2": i2 * f, "I3": i3 * f,
        "PrincipalAxis1": axes[0], "PrincipalAxis2": axes[1], "PrincipalAxis3": axes[2],
    }
    for name, type_, group, tooltip in RESULT_PROPS:
        value = values[name]
        if value is None:
            if name in obj.PropertiesList and obj.getGroupOfProperty(name) == group:
                obj.removeProperty(name)
            continue
        if name not in obj.PropertiesList:
            obj.addProperty(type_, name, group, tooltip)
        obj.setPropertyStatus(name, "Output")
        obj.setEditorMode(name, 1)
        setattr(obj, name, value)
    if App.GuiUp:
        from . import cog_marker

        cog_marker.update(obj)


def has_results(obj):
    return "Mass" in obj.PropertiesList and obj.getGroupOfProperty("Mass") == MASS_GROUP


def remove_results(obj):
    for name, _type, group, _tip in RESULT_PROPS:
        if name in obj.PropertiesList and obj.getGroupOfProperty(name) == group:
            obj.removeProperty(name)


# -- calculations -----------------------------------------------------------


class Result:
    def __init__(self, obj, props, kind, material=None, source=None, components=(), notes=(),
                 material_mass=None, override=None):
        self.obj = obj
        self.props = props
        self.kind = kind  # "component" or "assembly"
        self.material = material
        self.source = source
        self.components = list(components)
        self.notes = list(notes)
        self.material_mass = material_mass
        self.override = override


def compute_component(obj, assign_default=True, write=True):
    """Mass properties of a body / Part feature / link to one. None if it has no solids."""
    resolved = obj.getLinkedObject(True)
    shape = global_shape(obj)
    if not shape.Solids:
        return None
    r = solid_props(shape, (obj,), resolved, assign_default=assign_default)
    if r is None:
        return None
    props, material, source, material_mass, override = r
    if write:
        write_results(obj, props)
    return Result(obj, props, "component", material, source,
                  material_mass=material_mass, override=override)


def compute_assembly(root, write=True, update_components=None, include_hidden=None):
    p = params()
    if update_components is None:
        update_components = p.GetBool("UpdateComponents", True)
    if include_hidden is None:
        include_hidden = p.GetBool("IncludeHidden", True)
    notes = []
    comps = assembly_components(root, include_hidden=include_hidden, notes=notes)
    props = combine([c.props for c in comps])
    if write:
        write_results(root, props, len(comps))
    if update_components:
        done = set()
        for c in comps:
            if c.resolved not in done:
                done.add(c.resolved)
                try:
                    compute_component(c.resolved)
                except Exception as e:
                    notes.append("%s: %s" % (c.resolved.Label, e))
    return Result(root, props, "assembly", components=comps, notes=notes)


def compute(obj, **kw):
    if is_component(obj):
        return compute_component(obj)
    if is_assembly(obj):
        return compute_assembly(obj, **kw)
    return None

