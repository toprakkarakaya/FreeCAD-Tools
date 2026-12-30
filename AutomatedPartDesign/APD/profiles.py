"""Pocket profile library.

A profile is a dict:
    category  - group shown in the first combo box (e.g. "Hex nut (ISO 4032)")
    name      - size label (e.g. "M3")
    shape     - one of SHAPES
    size      - circle: diameter, square/hexagon: across flats, rectangle: width (mm)
    length    - rectangle only: length, perpendicular to the width (mm)
    depth     - default pocket depth, usually the head/nut height (mm)
    hole      - default through-hole diameter, 0 = none (mm, optional)

User profiles are stored as JSON in the FreeCAD user data directory, so they
survive updates of the workbench itself.
"""

import json
import os

import FreeCAD

SHAPES = ("circle", "square", "hexagon", "rectangle")
SHAPE_LABELS = {"circle": "Circle", "square": "Square", "hexagon": "Hexagon", "rectangle": "Rectangle"}
SIZE_LABELS = {"circle": "Diameter", "square": "Across flats", "hexagon": "Across flats",
               "rectangle": "Width"}


# ISO 273 medium clearance holes.
CLEARANCE_HOLES = {
    "M2": 2.4, "M2.5": 2.9, "M3": 3.4, "M4": 4.5, "M5": 5.5, "M6": 6.6,
    "M8": 9.0, "M10": 11.0, "M12": 13.5,
}


def default_hole(name):
    return CLEARANCE_HOLES.get(str(name).strip().split()[0] if str(name).strip() else "", 0.0)


def _rows(category, shape, table):
    return [
        {"category": category, "name": name, "shape": shape, "size": size, "depth": depth,
         "hole": default_hole(name)}
        for name, size, depth in table
    ]


# Nominal dimensions from the standards. Add clearance with the size offset.
DEFAULT_PROFILES = (
    _rows("Socket head cap screw (ISO 4762)", "circle", [
        ("M2", 3.8, 2.0), ("M2.5", 4.5, 2.5), ("M3", 5.5, 3.0), ("M4", 7.0, 4.0),
        ("M5", 8.5, 5.0), ("M6", 10.0, 6.0), ("M8", 13.0, 8.0), ("M10", 16.0, 10.0),
        ("M12", 18.0, 12.0),
    ])
    + _rows("Button head screw (ISO 7380)", "circle", [
        ("M3", 5.7, 1.65), ("M4", 7.6, 2.2), ("M5", 9.5, 2.75), ("M6", 10.5, 3.3),
        ("M8", 14.0, 4.4), ("M10", 17.5, 5.5),
    ])
    + _rows("Hex head bolt (ISO 4017)", "hexagon", [
        ("M3", 5.5, 2.0), ("M4", 7.0, 2.8), ("M5", 8.0, 3.5), ("M6", 10.0, 4.0),
        ("M8", 13.0, 5.3), ("M10", 16.0, 6.4), ("M12", 18.0, 7.5),
    ])
    + _rows("Hex nut (ISO 4032)", "hexagon", [
        ("M2", 4.0, 1.6), ("M2.5", 5.0, 2.0), ("M3", 5.5, 2.4), ("M4", 7.0, 3.2),
        ("M5", 8.0, 4.7), ("M6", 10.0, 5.2), ("M8", 13.0, 6.8), ("M10", 16.0, 8.4),
        ("M12", 18.0, 10.8),
    ])
    + _rows("Thin hex nut (ISO 4035)", "hexagon", [
        ("M3", 5.5, 1.8), ("M4", 7.0, 2.2), ("M5", 8.0, 2.7), ("M6", 10.0, 3.2),
        ("M8", 13.0, 4.0), ("M10", 16.0, 5.0), ("M12", 18.0, 6.0),
    ])
    + _rows("Square nut (DIN 562)", "square", [
        ("M2", 4.0, 1.2), ("M2.5", 5.0, 1.6), ("M3", 5.5, 1.8), ("M4", 7.0, 2.2),
        ("M5", 8.0, 2.7), ("M6", 10.0, 3.2), ("M8", 13.0, 4.0),
    ])
    + _rows("Washer (ISO 7089)", "circle", [
        ("M2", 5.0, 0.3), ("M2.5", 6.0, 0.5), ("M3", 7.0, 0.5), ("M4", 9.0, 0.8),
        ("M5", 10.0, 1.0), ("M6", 12.0, 1.6), ("M8", 16.0, 1.6), ("M10", 20.0, 2.0),
        ("M12", 24.0, 2.5),
    ])
)


def profiles_path():
    return os.path.join(FreeCAD.getUserAppDataDir(), "AutomatedPartDesign", "profiles.json")


def default_profiles():
    return [dict(p) for p in DEFAULT_PROFILES]


def validate(profile):
    """Return an error string, or None if the profile is usable."""
    if not str(profile.get("category", "")).strip():
        return "Category is empty"
    if not str(profile.get("name", "")).strip():
        return "Name is empty"
    if profile.get("shape") not in SHAPES:
        return "Unknown shape '%s'" % profile.get("shape")
    try:
        if float(profile["size"]) <= 0:
            return "Size must be greater than 0"
        if float(profile["depth"]) < 0:
            return "Depth must not be negative"
        if profile["shape"] == "rectangle" and float(profile.get("length", 0.0)) <= 0:
            return "Rectangle length must be greater than 0"
        if float(profile.get("hole", 0.0)) < 0:
            return "Hole diameter must not be negative"
    except (KeyError, TypeError, ValueError):
        return "Size and depth must be numbers"
    return None


def load_profiles():
    path = profiles_path()
    if not os.path.isfile(path):
        return default_profiles()
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        profiles = [p for p in data.get("profiles", []) if validate(p) is None]
        for p in profiles:
            p["size"] = float(p["size"])
            p["depth"] = float(p["depth"])
            p["hole"] = float(p["hole"]) if "hole" in p else default_hole(p["name"])
            p["length"] = float(p.get("length", 0.0))
        return profiles
    except (OSError, ValueError, AttributeError) as e:
        FreeCAD.Console.PrintWarning(
            "Automated Part Design: could not read %s (%s), using defaults\n" % (path, e)
        )
        return default_profiles()


def save_profiles(profiles, path=None):
    path = path or profiles_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "profiles": profiles}, f, indent=2)
    os.replace(tmp, path)


def categories(profiles):
    seen = []
    for p in profiles:
        if p["category"] not in seen:
            seen.append(p["category"])
    return seen


def describe(profile, size_offset=0.0):
    size = profile["size"] + size_offset
    if profile["shape"] == "circle":
        return "Circle, Ø%.2f mm" % size
    if profile["shape"] == "rectangle":
        return "Rectangle, %.2f × %.2f mm" % (size, profile.get("length", 0.0) + size_offset)
    return "%s, %.2f mm across flats" % (SHAPE_LABELS[profile["shape"]], size)
