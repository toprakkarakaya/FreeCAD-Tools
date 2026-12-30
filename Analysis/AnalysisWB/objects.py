"""Material data stored on document objects.

An object with a material gets:
    AnalysisMaterial      - enumeration of the library materials; picking another one
                            in the property editor applies it, picking BROWSE opens
                            the material library
    AnalysisMaterialData  - hidden JSON copy of the applied material, so documents
                            keep their material data without the library
    one property per material value (Density, YoungsModulus, ...), read-only,
    grouped by PROPERTIES group ("Analysis Mechanical", "Analysis Thermal", ...);
    values the material does not define are 0 and hidden
"""

import json

import FreeCAD as App

from . import materials as M

MATERIAL_PROP = "AnalysisMaterial"
DATA_PROP = "AnalysisMaterialData"
MATERIAL_GROUP = "Analysis Material"
BROWSE = "Browse library…"

# Objects whose AnalysisMaterial we are changing ourselves; the observer ignores them.
busy = set()


def group_name(prop):
    return "Analysis " + prop.group


def can_have_material(obj):
    """Solids (bodies, Part features, links to them) and containers (parts, assemblies)."""
    resolved = obj.getLinkedObject(True)
    if resolved.isDerivedFrom("Part::Feature"):
        return True
    return bool(obj.getSubObjects())


def material_name(obj):
    if obj is None or MATERIAL_PROP not in obj.PropertiesList:
        return None
    data = material_data(obj)
    return data["name"] if data else None


def material_data(obj):
    """The material applied to `obj` (dict), or None."""
    if obj is None or DATA_PROP not in obj.PropertiesList:
        return None
    try:
        data = json.loads(obj.getPropertyByName(DATA_PROP))
    except ValueError:
        return None
    return data if isinstance(data, dict) and data.get("name") else None


def _key(obj):
    return (obj.Document.Name, obj.Name)


def set_enum(obj, current, lib=None):
    """Fill the AnalysisMaterial list and select `current`."""
    items = M.names(lib)
    if current and current not in items:
        items.append(current)
    items.append(BROWSE)
    key = _key(obj)
    busy.add(key)
    try:
        if list(obj.getEnumerationsOfProperty(MATERIAL_PROP) or []) != items:
            setattr(obj, MATERIAL_PROP, items)
        if current and obj.getPropertyByName(MATERIAL_PROP) != current:
            setattr(obj, MATERIAL_PROP, current)
    finally:
        busy.discard(key)


def _add(obj, type_, name, group, tooltip):
    if name not in obj.PropertiesList:
        obj.addProperty(type_, name, group, tooltip)
    # "Output": changing the value does not touch the object, so no recompute is needed
    obj.setPropertyStatus(name, "Output")


def apply_material(obj, material, lib=None):
    """Store `material` on `obj`. Returns True if anything changed."""
    old = material_data(obj)
    _add(obj, "App::PropertyEnumeration", MATERIAL_PROP, MATERIAL_GROUP,
         "Material used by the Analysis workbench. Pick another material to change it, "
         "or '%s' to open the material library." % BROWSE)
    _add(obj, "App::PropertyString", DATA_PROP, MATERIAL_GROUP,
         "Copy of the applied material (JSON)")
    obj.setEditorMode(DATA_PROP, 2)
    set_enum(obj, material["name"], lib)
    data = json.dumps(material, sort_keys=True, ensure_ascii=False)
    if obj.getPropertyByName(DATA_PROP) != data:
        setattr(obj, DATA_PROP, data)

    # All properties always exist, unknown values are hidden: switching materials only
    # changes values, which is safe while the property editor is still editing.
    values = material.get("properties", {})
    for p in M.PROPERTIES:
        _add(obj, p.fc_type, p.key, group_name(p),
             "%s (%s)" % (p.tooltip, p.unit) if p.unit else p.tooltip)
        if p.key in values:
            setattr(obj, p.key, M.quantity(p.key, values[p.key]))
            obj.setEditorMode(p.key, 1)
        else:
            setattr(obj, p.key, M.quantity(p.key, 0.0))
            obj.setEditorMode(p.key, 2)
    return old != json.loads(data)


def remove_material(obj):
    for name in (MATERIAL_PROP, DATA_PROP):
        if name in obj.PropertiesList:
            obj.removeProperty(name)
    for p in M.PROPERTIES:
        if p.key in obj.PropertiesList and obj.getGroupOfProperty(p.key) == group_name(p):
            obj.removeProperty(p.key)


def objects_with_material(docs=None):
    for doc in docs or App.listDocuments().values():
        for obj in doc.Objects:
            if DATA_PROP in obj.PropertiesList:
                yield obj


def refresh_from_library(lib=None):
    """After the library was edited: update material lists and values on open documents.

    Returns the objects whose material values changed."""
    lib = lib or M.load_library()
    changed = []
    for obj in objects_with_material():
        name = material_name(obj)
        mat = M.find(name, lib) if name else None
        if mat is None:
            set_enum(obj, name, lib)  # renamed or removed: keep the stored copy
        elif apply_material(obj, mat, lib):
            changed.append(obj)
    return changed
