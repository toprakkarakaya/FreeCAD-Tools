"""Parametric timing belt (Part::FeaturePython).

Layouts:
    Pulleys   closed belt wrapped around two pulleys, pulley 1 at the origin and
              pulley 2 on +X at the center distance that fits the belt
    Straight  open belt: a straight strip; closed belt: the loop pressed flat
    Compact   folded in S meanders to fit a print bed
    Circle    closed belt: a ring; open belt: a spiral coil
In Straight, Compact and Circle the belt lies flat on the bed (its width along Z),
ready to print in TPU.
"""

import math

import FreeCAD as App

from . import geometry as G, profiles as P
from .feature import ProfileFeature, value

LAYOUTS = ["Pulleys", "Straight", "Compact", "Circle"]

PROPERTIES = [
    ("App::PropertyIntegerConstraint", "Teeth", "Belt", "Number of teeth", (100, 2, 100000, 1)),
    ("App::PropertyLength", "Width", "Belt", "Belt width", 6.0),
    ("App::PropertyEnumeration", "Type", "Belt", "Closed loop or open ended belt", ["Closed", "Open"]),
    ("App::PropertyEnumeration", "Layout", "Belt",
     "Pulleys: wrapped around two pulleys. Straight: open strip, or closed loop pressed flat. "
     "Compact: folded in S shapes to fit a print bed. Circle: closed belt as a ring, open belt "
     "as a spiral coil", LAYOUTS),
    ("App::PropertyLength", "Length", "Belt", "Pitch length of the belt (output)", 0.0),

    ("App::PropertyIntegerConstraint", "Pulley1Teeth", "Drive", "Teeth of pulley 1 (at the origin)",
     (20, 4, 1000, 1)),
    ("App::PropertyIntegerConstraint", "Pulley2Teeth", "Drive", "Teeth of pulley 2 (on +X)",
     (20, 4, 1000, 1)),
    ("App::PropertyLength", "CenterDistance", "Drive", "Pulley center distance (output)", 0.0),
    ("App::PropertyAngle", "Pulley1Angle", "Drive",
     "Rotation that meshes pulley 1 with the belt teeth (output)", 0.0),
    ("App::PropertyAngle", "Pulley2Angle", "Drive",
     "Rotation that meshes pulley 2 with the belt teeth (output)", 0.0),
    ("App::PropertyFloat", "TeethInMesh", "Drive", "Teeth engaged on the smaller pulley (output)", 0.0),

    ("App::PropertyLength", "MaxRowLength", "Compact",
     "Longest straight row; about the print bed size minus a margin", 200.0),
    ("App::PropertyIntegerConstraint", "Rows", "Compact", "Number of rows, 0 = as few as fit",
     (0, 0, 1000, 1)),
    ("App::PropertyLength", "Gap", "Compact", "Space between neighbouring parts of the belt", 0.8),
    ("App::PropertyLength", "MinBendRadius", "Compact",
     "Smallest pitch radius of bends with the teeth inside, 0 = automatic from the tooth profile",
     0.0),
    ("App::PropertyFloat", "Prestretch", "Compact",
     "Print the belt this many percent shorter so it is tensioned when stretched onto the "
     "pulleys (Straight and Compact layouts)", 0.0),
    ("App::PropertyIntegerConstraint", "RowsUsed", "Compact",
     "Rows of the Compact layout, turns of the open Circle layout (output)",
     (0, 0, 100000, 1)),
    ("App::PropertyString", "Footprint", "Compact", "Size on the print bed (output)", ""),
]

OUTPUTS = ["Length", "CenterDistance", "Pulley1Angle", "Pulley2Angle", "TeethInMesh",
           "RowsUsed", "Footprint"]

PANEL = [
    ("Belt", ["Profile", "Teeth", "Width", "Type", "Layout", "Length"]),
    ("Drive", ["Pulley1Teeth", "Pulley2Teeth", "CenterDistance", "TeethInMesh"]),
    ("Compact / print layout", ["MaxRowLength", "Rows", "Gap", "MinBendRadius", "Prestretch",
                                "RowsUsed", "Footprint"]),
    ("Tooth profile", ["Pitch", "PitchLineOffset", "ToothHeight", "BeltThickness", "ToothWidth",
                       "FlankAngle", "TipRadius", "RootRadius"]),
]


def bend_radii(prof, gap, min_bend):
    """(teeth inside, back inside) minimum pitch radii of bends in compact layouts.

    With the back inside, the teeth stand rigidly on the outside of the bend; the
    land radius is kept at least one tooth width so the land does not fall away
    from under the tooth."""
    r_teeth = max(min_bend or P.min_bend_radius(prof), prof.pld + prof.height + gap / 2)
    return r_teeth, max(prof.back + gap / 2, prof.base_width - prof.pld)


def layout_path(prof, teeth, closed, layout, max_row, rows, gap, min_bend, scale=1.0):
    """Path for the Straight, Compact and Circle layouts: (path, rows or turns, size)."""
    length = teeth * prof.pitch * scale
    if layout == "Straight":
        max_row, rows = math.inf, 1
    r_teeth, r_back = bend_radii(prof, gap, min_bend)
    if layout == "Circle":
        if not closed:
            return G.spiral(length, r_teeth, prof.thickness + gap)
        path, turns, r = G.ring(length)
        if r < r_teeth:
            raise ValueError("belt too short for a ring: radius %.2f mm, needs %.2f mm"
                             % (r, r_teeth))
        return path, turns, r
    if closed:
        return G.closed_meander(length, max_row, rows, r_teeth, r_teeth + r_back)
    return G.open_meander(length, max_row, rows, r_teeth, r_back)


class Belt(ProfileFeature):
    TYPE = "BeltsBelt"

    def __init__(self, obj):
        super().__init__(obj, PROPERTIES, OUTPUTS)
        obj.Layout = "Compact"
        self.update_visibility(obj)

    def update_visibility(self, obj):
        drive = obj.Layout == "Pulleys"
        compact = obj.Layout == "Compact"
        self.show(obj, {
            "Pulley1Teeth": drive, "Pulley2Teeth": drive, "CenterDistance": drive,
            "Pulley1Angle": drive, "Pulley2Angle": drive, "TeethInMesh": drive,
            "MaxRowLength": compact, "Rows": compact,
            "Gap": not drive, "MinBendRadius": not drive, "Prestretch": not drive,
            "RowsUsed": compact or (obj.Layout == "Circle" and obj.Type == "Open"),
            "Footprint": not drive,
        })

    def onDocumentRestored(self, obj):
        if list(obj.getEnumerationsOfProperty("Layout")) != LAYOUTS:  # older files
            layout = obj.Layout
            obj.Layout = LAYOUTS
            obj.Layout = layout
        super().onDocumentRestored(obj)

    def onChanged(self, obj, prop):
        super().onChanged(obj, prop)
        if getattr(self, "_filling", True) or "Restore" in obj.State:
            return
        if prop == "Type" and obj.Type == "Open" and obj.Layout == "Pulleys":
            obj.Layout = "Straight"
        elif prop == "Layout" and obj.Layout == "Pulleys" and obj.Type == "Open":
            obj.Type = "Closed"
        if prop in ("Layout", "Type"):
            self.update_visibility(obj)

    def build(self, obj):
        prof = self.profile(obj)
        teeth = obj.Teeth
        width = value(obj.Width)
        if width <= 0:
            raise ValueError("width must be positive")
        closed = obj.Type == "Closed"
        scale = 1.0
        if obj.Layout == "Pulleys":
            drive = G.Drive.from_belt(prof.pitch, obj.Pulley1Teeth, obj.Pulley2Teeth, teeth)
            path = drive.path()
            a1, a2 = drive.pulley_angles()
            self.set_output(obj, "CenterDistance", drive.center)
            self.set_output(obj, "Pulley1Angle", math.degrees(a1))
            self.set_output(obj, "Pulley2Angle", math.degrees(a2))
            self.set_output(obj, "TeethInMesh", round(drive.teeth_in_mesh(), 2))
        else:
            scale = 1 / (1 + obj.Prestretch / 100)
            path, rows, _ = layout_path(prof, teeth, closed, obj.Layout, value(obj.MaxRowLength),
                                        obj.Rows, value(obj.Gap), value(obj.MinBendRadius), scale)
            if obj.RowsUsed != rows:
                obj.RowsUsed = rows
        self.set_output(obj, "Length", teeth * prof.pitch)
        shape = G.belt_shape(path, prof, teeth, width, scale)
        if obj.Layout != "Pulleys":
            bb = shape.BoundBox
            footprint = "%.1f x %.1f mm" % (bb.XLength, bb.YLength)
            if obj.Footprint != footprint:
                obj.Footprint = footprint
        return shape


def make(doc, name="Belt", **props):
    obj = doc.addObject("Part::FeaturePython", name)
    Belt(obj)
    for k, v in props.items():
        setattr(obj, k, v)
    if App.GuiUp:
        from .viewprovider import ViewProvider

        ViewProvider(obj.ViewObject, "Belts_Belt.svg")
        obj.ViewObject.ShapeColor = (0.18, 0.18, 0.20)
    return obj


def is_belt(obj):
    return getattr(getattr(obj, "Proxy", None), "Type", "") == Belt.TYPE
