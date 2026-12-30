"""Parametric timing pulley (Part::FeaturePython).

The toothed section runs from z = 0 to z = Width. Flanges and hubs are stacked
below (Bottom) and above (Top) it; the bore goes through everything.
"""

import math

import FreeCAD as App
import Part

from . import geometry as G, profiles as P
from .feature import ProfileFeature, value

SIDES = ["None", "Bottom", "Top", "Both"]
BORES = ["None", "Round", "D-Flat", "Double-D", "Hexagon", "Square", "Keyway", "Key"]

PROPERTIES = [
    # (type, name, group, tooltip, default)
    ("App::PropertyIntegerConstraint", "Teeth", "Pulley", "Number of teeth", (20, 4, 1000, 1)),
    ("App::PropertyEnumeration", "Type", "Pulley",
     "Toothed pulley, or a smooth idler (diameter = toothed pulley outer diameter)",
     ["Toothed", "Smooth"]),
    ("App::PropertyLength", "Width", "Pulley", "Length of the toothed section (belt width + play)", 7.0),
    ("App::PropertyLength", "Clearance", "Pulley",
     "Extra room in the grooves on flanks and bottom, for printing tolerance", 0.1),
    ("App::PropertyLength", "PitchDiameter", "Pulley", "Pitch diameter (output)", 0.0),
    ("App::PropertyLength", "OuterDiameter", "Pulley", "Outer diameter of the teeth (output)", 0.0),

    ("App::PropertyEnumeration", "Flanges", "Flanges", "Retainer walls keeping the belt on", SIDES),
    ("App::PropertyLength", "FlangeThickness", "Flanges", "Thickness of a flange", 1.0),
    ("App::PropertyLength", "FlangeHeight", "Flanges", "How far the flange stands above the teeth", 1.5),

    ("App::PropertyEnumeration", "Hub", "Hub", "Side(s) with a hub (boss for the set screw)", SIDES),
    ("App::PropertyLength", "HubDiameter", "Hub", "Hub diameter", 16.0),
    ("App::PropertyLength", "HubLength", "Hub", "Hub length (per hub)", 7.0),

    ("App::PropertyEnumeration", "BoreShape", "Bore",
     "Center hole: Round, D-Flat (one flat), Double-D, Hexagon, Square (across flats), "
     "Keyway (slot for a key) or Key (key built into the bore, for a slotted shaft)", BORES),
    ("App::PropertyLength", "BoreDiameter", "Bore",
     "Shaft diameter (across flats for Hexagon and Square)", 5.0),
    ("App::PropertyLength", "BoreClearance", "Bore", "Added to the bore diameter and flats", 0.15),
    ("App::PropertyLength", "FlatDistance", "Bore",
     "D-Flat/Double-D: distance from the axis to the flat (5 mm shaft with 0.5 mm flat: 2.0)",
     2.0),
    ("App::PropertyLength", "KeyWidth", "Bore", "Key width (Keyway, Key)", 2.0),
    ("App::PropertyLength", "KeyDepth", "Bore",
     "Keyway: depth of the slot beyond the bore. Key: how far the key stands into the bore", 1.0),

    ("App::PropertyIntegerConstraint", "SetScrews", "Set screw",
     "Radial set screw holes through the hub (second one at 90°)", (1, 0, 2, 1)),
    ("App::PropertyLength", "SetScrewDiameter", "Set screw",
     "Hole diameter (2.5 to tap M3, 3.2 for an M3 screw with a nut)", 3.0),
    ("App::PropertyBool", "NutTrap", "Set screw", "Slot for a captive nut in the hub", False),
    ("App::PropertyLength", "NutWidth", "Set screw", "Nut size across flats, with clearance", 5.7),
    ("App::PropertyLength", "NutThickness", "Set screw", "Nut thickness, with clearance", 2.6),

    ("App::PropertyLength", "EdgeChamfer", "Chamfers",
     "Chamfer on the outer edges of flanges, hubs and flangeless tooth ends", 0.4),
    ("App::PropertyLength", "BoreChamfer", "Chamfers", "Chamfer at the bore ends", 0.4),
]

OUTPUTS = ["PitchDiameter", "OuterDiameter"]

PANEL = [
    ("Pulley", ["Profile", "Teeth", "Type", "Width", "Clearance", "PitchDiameter", "OuterDiameter"]),
    ("Flanges", ["Flanges", "FlangeThickness", "FlangeHeight"]),
    ("Hub", ["Hub", "HubDiameter", "HubLength"]),
    ("Bore", ["BoreShape", "BoreDiameter", "BoreClearance", "FlatDistance", "KeyWidth", "KeyDepth"]),
    ("Set screw", ["SetScrews", "SetScrewDiameter", "NutTrap", "NutWidth", "NutThickness"]),
    ("Chamfers", ["EdgeChamfer", "BoreChamfer"]),
    ("Tooth profile", ["Pitch", "PitchLineOffset", "ToothHeight", "BeltThickness", "ToothWidth",
                       "FlankAngle", "TipRadius", "RootRadius"]),
]


class Pulley(ProfileFeature):
    TYPE = "BeltsPulley"

    def __init__(self, obj):
        super().__init__(obj, PROPERTIES, OUTPUTS)
        obj.Flanges = "Both"
        obj.Hub = "Bottom"
        obj.BoreShape = "Round"
        self.update_visibility(obj)

    def update_visibility(self, obj):
        bore = obj.BoreShape
        hub = obj.Hub != "None"
        self.show(obj, {
            "FlangeThickness": obj.Flanges != "None",
            "FlangeHeight": obj.Flanges != "None",
            "HubDiameter": hub, "HubLength": hub,
            "BoreDiameter": bore != "None", "BoreClearance": bore != "None",
            "BoreChamfer": bore != "None",
            "FlatDistance": bore in ("D-Flat", "Double-D"),
            "KeyWidth": bore in ("Keyway", "Key"), "KeyDepth": bore in ("Keyway", "Key"),
            "SetScrews": hub, "SetScrewDiameter": hub and obj.SetScrews > 0,
            "NutTrap": hub and obj.SetScrews > 0,
            "NutWidth": hub and obj.SetScrews > 0 and obj.NutTrap,
            "NutThickness": hub and obj.SetScrews > 0 and obj.NutTrap,
            "Clearance": obj.Type == "Toothed",
        })

    def onChanged(self, obj, prop):
        super().onChanged(obj, prop)
        if prop in ("BoreShape", "Hub", "Flanges", "SetScrews", "NutTrap", "Type"):
            self.update_visibility(obj)

    def build(self, obj):
        prof = self.profile(obj)
        teeth = obj.Teeth
        r_pitch = G.pitch_radius(teeth, prof.pitch)
        r_out = r_pitch - prof.pld
        width = value(obj.Width)
        if width <= 0:
            raise ValueError("width must be positive")
        self.set_output(obj, "PitchDiameter", 2 * r_pitch)
        self.set_output(obj, "OuterDiameter", 2 * r_out)

        chamfer = value(obj.EdgeChamfer)
        bottom_flange = obj.Flanges in ("Bottom", "Both")
        top_flange = obj.Flanges in ("Top", "Both")
        bottom_hub = obj.Hub in ("Bottom", "Both")
        top_hub = obj.Hub in ("Top", "Both")

        # toothed section
        if obj.Type == "Toothed":
            groove = prof.groove(value(obj.Clearance))
            for x, y in groove.outline():
                if y > prof.pld + 1e-9 and 2 * abs(x - prof.pitch / 2) >= prof.pitch * (1 - y / r_pitch) * 0.98:
                    raise ValueError("too few teeth for this profile: the grooves overlap")
            body = G.pulley_face(prof, teeth, value(obj.Clearance)).extrude(App.Vector(0, 0, width))
        else:
            body = G.revolved(r_out, 0, width)
        c0 = 0.0 if bottom_flange else chamfer
        c1 = 0.0 if top_flange else chamfer
        if c0 or c1:
            c = min(chamfer, width / 2.5, prof.height)
            body = body.common(G.chamfer_tool(r_out, 0, width, c if c0 else 0, c if c1 else 0))

        # flanges and hubs, stacked outward from the toothed section
        parts = []
        z_bottom, z_top = 0.0, width
        r_flange = r_out + value(obj.FlangeHeight)
        t_flange = value(obj.FlangeThickness)
        if bottom_flange or top_flange:
            if t_flange <= 0:
                raise ValueError("flange thickness must be positive")
            c = min(chamfer, t_flange / 2.5, value(obj.FlangeHeight))
        if bottom_flange:
            parts.append(G.revolved(r_flange, z_bottom - t_flange, z_bottom, c, c))
            z_bottom -= t_flange
        if top_flange:
            parts.append(G.revolved(r_flange, z_top, z_top + t_flange, c, c))
            z_top += t_flange

        r_hub, l_hub = value(obj.HubDiameter) / 2, value(obj.HubLength)
        hubs = []  # (z0, z1, z of the free end)
        if bottom_hub or top_hub:
            if r_hub <= 0 or l_hub <= 0:
                raise ValueError("hub diameter and length must be positive")
            c = min(chamfer, l_hub / 2.5, r_hub / 4)
        if bottom_hub:
            parts.append(G.revolved(r_hub, z_bottom - l_hub, z_bottom, c, 0))
            hubs.append((z_bottom - l_hub, z_bottom, z_bottom - l_hub))
            z_bottom -= l_hub
        if top_hub:
            parts.append(G.revolved(r_hub, z_top, z_top + l_hub, 0, c))
            hubs.append((z_top, z_top + l_hub, z_top + l_hub))
            z_top += l_hub
        if parts:
            body = body.fuse(parts).removeSplitter()

        # bore
        shape = obj.BoreShape
        if shape != "None":
            gap = value(obj.BoreClearance)
            d = value(obj.BoreDiameter) + gap
            if d <= 0:
                raise ValueError("bore diameter must be positive")
            r_core = min(r_out - prof.height - value(obj.Clearance), r_hub if hubs else math.inf)
            if d / 2 >= r_core - 0.3:
                raise ValueError("bore too large for this pulley")
            face = G.bore_face(shape, d, value(obj.FlatDistance) + gap / 2,
                               value(obj.KeyWidth) + gap, value(obj.KeyDepth))
            face.translate(App.Vector(0, 0, z_bottom - 1))
            cutters = [face.extrude(App.Vector(0, 0, z_top - z_bottom + 2))]
            bc = value(obj.BoreChamfer)
            if bc > 0:
                e = 1.0
                cutters.append(Part.makeCone(d / 2 + bc + e, d / 2, bc + e,
                                               App.Vector(0, 0, z_bottom - e)))
                cutters.append(Part.makeCone(d / 2, d / 2 + bc + e, bc + e,
                                               App.Vector(0, 0, z_top - bc)))
            body = body.cut(cutters)

        # set screws and nut traps
        screws = obj.SetScrews if hubs else 0
        if screws:
            z0, z1, z_end = hubs[0]
            zc = (z0 + z1) / 2
            ds = value(obj.SetScrewDiameter)
            cutters = []
            bore_d = d if shape != "None" else 0.0
            for i in range(screws):
                group = [Part.makeCylinder(ds / 2, r_hub + 1, App.Vector(0, 0, zc),
                                           App.Vector(1, 0, 0))]
                if obj.NutTrap:
                    group.append(self._nut_trap(obj, bore_d, r_hub, zc, z_end))
                for c in group:
                    if c is not None:
                        c.rotate(App.Vector(0, 0, 0), App.Vector(0, 0, 1), 90 * i)
                        cutters.append(c)
            body = body.cut(cutters)

        return body.removeSplitter() if screws or shape != "None" else body

    def _nut_trap(self, obj, bore_d, r_hub, zc, z_end):
        """Slot from the hub end down past the screw axis, at +X."""
        w, t = value(obj.NutWidth), value(obj.NutThickness)
        r_in = bore_d / 2 + 0.8
        r_mid = (r_in + r_hub - 0.8) / 2
        if r_mid - t / 2 < r_in or r_mid + t / 2 > r_hub - 0.8:
            App.Console.PrintWarning("Pulley: hub too small for the nut trap, skipped\n")
            return None
        half = w / 2 / math.cos(math.pi / 6)  # nut corner below the screw axis
        zmin, zmax = (zc - half, z_end + 1) if z_end > zc else (z_end - 1, zc + half)
        return Part.makeBox(t, w, zmax - zmin, App.Vector(r_mid - t / 2, -w / 2, zmin))


def is_pulley(obj):
    return isinstance(getattr(obj, "Proxy", None), Pulley)


def make_body_default():
    return App.ParamGet("User parameter:BaseApp/Preferences/Mod/BeltsAndPulleys").GetBool(
        "PulleyMakeBody", True)


def set_make_body_default(on):
    App.ParamGet("User parameter:BaseApp/Preferences/Mod/BeltsAndPulleys").SetBool(
        "PulleyMakeBody", on)


def body_of(obj):
    """The PartDesign Body that uses this pulley as its base feature, or None."""
    return next((o for o in obj.InList
                 if o.isDerivedFrom("PartDesign::Body") and o.BaseFeature == obj), None)


def make_body(obj):
    """Make the pulley the base feature of a new PartDesign Body, so sketches, pockets,
    fillets... can build on it and follow when it changes. The body takes over the
    placement and its expressions (a body ignores its base feature's placement), and the
    pulley's place in groups."""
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
    for grp in obj.InList:
        if grp.isDerivedFrom("App::DocumentObjectGroup"):
            grp.removeObject(obj)
            grp.addObject(body)
    body.BaseFeature = obj
    if App.GuiUp:
        obj.ViewObject.Visibility = False
    return body


def make(doc, name="Pulley", **props):
    obj = doc.addObject("Part::FeaturePython", name)
    Pulley(obj)
    for k, v in props.items():
        setattr(obj, k, v)
    if App.GuiUp:
        from .viewprovider import ViewProvider

        ViewProvider(obj.ViewObject, "Belts_Pulley.svg")
        obj.ViewObject.ShapeColor = (0.80, 0.82, 0.85)
    return obj
