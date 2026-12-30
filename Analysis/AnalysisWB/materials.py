"""Material library.

A material is a dict:
    name        - unique name (e.g. "Aluminium 6061-T6")
    category    - group shown in the library (e.g. "Aluminium")
    description - free text (source, condition, remarks)
    properties  - {key: value} for the keys in PROPERTIES, values in the library
                  units of each property; a missing key means "unknown"

To add a new material property (e.g. hardness, cost per kg), add a row to
PROPERTIES. The library dialog, the object properties and the JSON file pick
it up automatically.

User materials are stored as JSON in the FreeCAD user data directory, so they
survive updates of the workbench itself.
"""

import json
import os
from collections import namedtuple

import FreeCAD

Prop = namedtuple("Prop", "key label group unit fc_type fc_unit tooltip")

# key, label, group, library unit (shown to the user), FreeCAD property type,
# FreeCAD unit string (None = plain number), tooltip
PROPERTIES = (
    Prop("Density", "Density", "Mechanical", "kg/m³",
         "App::PropertyDensity", "kg/m^3", "Mass per unit volume"),
    Prop("YoungsModulus", "Young's modulus", "Mechanical", "GPa",
         "App::PropertyYoungsModulus", "GPa", "Elastic (tensile) modulus E"),
    Prop("ShearModulus", "Shear modulus", "Mechanical", "GPa",
         "App::PropertyShearModulus", "GPa", "Shear modulus G"),
    Prop("PoissonRatio", "Poisson's ratio", "Mechanical", "",
         "App::PropertyFloat", None, "Poisson's ratio ν"),
    Prop("YieldStrength", "Yield strength", "Mechanical", "MPa",
         "App::PropertyStress", "MPa", "Yield strength (Rp0.2)"),
    Prop("UltimateTensileStrength", "Tensile strength", "Mechanical", "MPa",
         "App::PropertyStress", "MPa", "Ultimate tensile strength (Rm)"),
    Prop("ElongationAtBreak", "Elongation", "Mechanical", "%",
         "App::PropertyFloat", None, "Elongation at break in %"),
    Prop("ThermalConductivity", "Thermal conductivity", "Thermal", "W/(m·K)",
         "App::PropertyThermalConductivity", "W/m/K", "Thermal conductivity"),
    Prop("ThermalExpansionCoefficient", "Thermal expansion", "Thermal", "µm/(m·K)",
         "App::PropertyThermalExpansionCoefficient", "um/m/K",
         "Linear thermal expansion coefficient"),
    Prop("SpecificHeat", "Specific heat", "Thermal", "J/(kg·K)",
         "App::PropertySpecificHeat", "J/kg/K", "Specific heat capacity"),
    Prop("ElectricalConductivity", "Electrical conductivity", "Electrical", "MS/m",
         "App::PropertyElectricalConductivity", "MS/m", "Electrical conductivity"),
)
PROPERTY_KEYS = tuple(p.key for p in PROPERTIES)
PROPERTY_BY_KEY = {p.key: p for p in PROPERTIES}


def _mat(category, name, description, values):
    props = {k: v for k, v in zip(PROPERTY_KEYS, values) if v is not None}
    return {"category": category, "name": name, "description": description, "properties": props}


# Typical room-temperature values from handbooks and datasheets. Real values depend on
# the supplier, heat treatment and (for printed parts) infill: check before relying on them.
# Columns: Density, E, G, nu, Yield, UTS, Elongation, k, alpha, cp, sigma
_ = None
DEFAULT_MATERIALS = (
    _mat("Steel", "Steel (generic)", "Generic carbon steel",
         (7850, 200, 79, 0.30, 250, 400, 20, 50, 12, 490, 6.0)),
    _mat("Steel", "Structural steel S235", "EN 10025-2",
         (7850, 210, 81, 0.30, 235, 360, 26, 50, 12, 460, 6.0)),
    _mat("Steel", "Structural steel S355", "EN 10025-2",
         (7850, 210, 81, 0.30, 355, 510, 22, 50, 12, 460, 6.0)),
    _mat("Steel", "Steel C45 (1045), normalized", "EN 10083-2",
         (7850, 205, 80, 0.29, 340, 620, 16, 49.8, 11.5, 486, 6.2)),
    _mat("Steel", "Steel 42CrMo4 (4140), Q+T", "EN 10083-3, quenched and tempered",
         (7850, 210, 80, 0.29, 655, 1020, 17, 42.6, 12.2, 473, 4.0)),
    _mat("Stainless steel", "Stainless steel 304 (1.4301)", "Austenitic, annealed",
         (8000, 193, 77, 0.29, 215, 505, 45, 16.2, 17.3, 500, 1.4)),
    _mat("Stainless steel", "Stainless steel 316 (1.4401)", "Austenitic, annealed",
         (8000, 193, 77, 0.30, 205, 515, 40, 16.3, 15.9, 500, 1.35)),
    _mat("Cast iron", "Grey cast iron EN-GJL-250", "No distinct yield point",
         (7200, 110, 44, 0.26, _, 250, 0.5, 48, 11, 460, 1.5)),
    _mat("Aluminium", "Aluminium 6061-T6", "",
         (2700, 68.9, 26, 0.33, 276, 310, 12, 167, 23.6, 896, 25)),
    _mat("Aluminium", "Aluminium 6082-T6", "",
         (2700, 70, 26, 0.33, 260, 310, 10, 180, 23.4, 894, 25)),
    _mat("Aluminium", "Aluminium 7075-T6", "",
         (2810, 71.7, 26.9, 0.33, 503, 572, 11, 130, 23.6, 960, 19)),
    _mat("Aluminium", "Aluminium 5083-H111", "",
         (2660, 70.3, 26.4, 0.33, 145, 290, 17, 117, 23.8, 900, 16)),
    _mat("Copper alloys", "Copper Cu-ETP (C11000)", "Annealed",
         (8940, 117, 44, 0.34, 70, 220, 45, 391, 17, 385, 58)),
    _mat("Copper alloys", "Brass CuZn39Pb3 (C38500)", "Free-cutting brass, half hard",
         (8470, 97, 37, 0.31, 250, 430, 20, 123, 20.9, 380, 15)),
    _mat("Titanium", "Titanium Ti-6Al-4V", "Grade 5, annealed",
         (4430, 113.8, 44, 0.34, 880, 950, 14, 6.7, 8.6, 526, 0.58)),
    _mat("Plastics", "PLA", "Solid material; printed parts weigh less depending on infill",
         (1240, 3.5, _, 0.36, _, 60, 6, 0.13, 68, 1800, _)),
    _mat("Plastics", "PETG", "Solid material; printed parts weigh less depending on infill",
         (1270, 2.1, _, 0.38, 50, 53, 23, 0.2, 60, 1200, _)),
    _mat("Plastics", "ABS", "",
         (1050, 2.3, _, 0.35, 43, 43, 25, 0.17, 90, 1400, _)),
    _mat("Plastics", "PA6 (Nylon 6), dry", "Properties drop when moisture conditioned",
         (1140, 2.8, _, 0.39, 80, 80, 30, 0.25, 80, 1700, _)),
    _mat("Plastics", "POM-H (Acetal)", "",
         (1420, 3.1, _, 0.35, 71, 71, 25, 0.31, 110, 1470, _)),
    _mat("Plastics", "Polycarbonate (PC)", "",
         (1200, 2.4, _, 0.37, 62, 65, 110, 0.2, 70, 1200, _)),
    _mat("Plastics", "HDPE", "",
         (950, 1.0, _, 0.42, 26, 30, 500, 0.48, 120, 1900, _)),
    _mat("Plastics", "PTFE", "",
         (2200, 0.5, _, 0.46, _, 25, 300, 0.25, 120, 1000, _)),
    _mat("Other", "Glass (soda-lime)", "Tensile strength is a design value",
         (2500, 70, 29, 0.22, _, 40, _, 1.0, 9, 840, _)),
    _mat("Other", "Concrete C30/37", "Tensile strength is fctm",
         (2400, 33, _, 0.2, _, 2.9, _, 1.7, 10, 880, _)),
    _mat("Other", "Pine wood (along grain)", "Strongly anisotropic and moisture dependent",
         (500, 10, _, _, _, 80, _, 0.12, 5, 1700, _)),
)
DEFAULT_MATERIAL_NAME = "Steel (generic)"


def library_path():
    return os.path.join(FreeCAD.getUserAppDataDir(), "Analysis", "materials.json")


def default_library():
    return {
        "default": DEFAULT_MATERIAL_NAME,
        "materials": [json.loads(json.dumps(m)) for m in DEFAULT_MATERIALS],
    }


def validate(material):
    """Return an error string, or None if the material is usable."""
    if not str(material.get("name", "")).strip():
        return "Name is empty"
    props = material.get("properties")
    if not isinstance(props, dict):
        return "No properties"
    for key, value in props.items():
        if key not in PROPERTY_BY_KEY:
            continue  # unknown keys are kept but ignored
        try:
            float(value)
        except (TypeError, ValueError):
            return "%s is not a number" % PROPERTY_BY_KEY[key].label
    try:
        if float(props.get("Density", 0)) <= 0:
            return "Density must be greater than 0"
    except (TypeError, ValueError):
        return "Density is not a number"
    return None


_cache = None  # (mtime, library)


def load_library():
    """Return {"default": name, "materials": [...]}, sorted by category and name."""
    global _cache
    path = library_path()
    if not os.path.isfile(path):
        lib = default_library()
    else:
        mtime = os.path.getmtime(path)
        if _cache and _cache[0] == mtime:
            return json.loads(json.dumps(_cache[1]))
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            mats = []
            for m in data.get("materials", []):
                if validate(m) is None:
                    m.setdefault("category", "")
                    m.setdefault("description", "")
                    m["properties"] = {k: float(v) for k, v in m["properties"].items()
                                       if k in PROPERTY_BY_KEY}
                    mats.append(m)
            lib = {"default": data.get("default", DEFAULT_MATERIAL_NAME), "materials": mats}
            _cache = (mtime, lib)
        except (OSError, ValueError, AttributeError, TypeError) as e:
            FreeCAD.Console.PrintWarning(
                "Analysis: could not read %s (%s), using built-in materials\n" % (path, e)
            )
            lib = default_library()
    lib = json.loads(json.dumps(lib))
    lib["materials"].sort(key=lambda m: (m.get("category", "").lower(), m["name"].lower()))
    return lib


def save_library(lib):
    global _cache
    path = library_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "default": lib.get("default", ""),
                   "materials": lib["materials"]}, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)
    _cache = None


def names(lib=None):
    lib = lib or load_library()
    return [m["name"] for m in lib["materials"]]


def find(name, lib=None):
    lib = lib or load_library()
    for m in lib["materials"]:
        if m["name"] == name:
            return m
    return None


def default_material(lib=None):
    """The material assigned automatically to components without one."""
    lib = lib or load_library()
    return find(lib.get("default", ""), lib) or find(DEFAULT_MATERIAL_NAME, lib) or (
        lib["materials"][0] if lib["materials"] else DEFAULT_MATERIALS[0])


def quantity(key, value):
    """FreeCAD value for property `key` from a library value."""
    p = PROPERTY_BY_KEY[key]
    if p.fc_unit is None:
        return float(value)
    return FreeCAD.Units.Quantity("%r %s" % (float(value), p.fc_unit))


def format_value(key, value):
    if value is None:
        return ""
    return ("%g %s" % (value, PROPERTY_BY_KEY[key].unit)).strip()
