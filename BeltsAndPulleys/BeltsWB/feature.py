"""Base for belt and pulley features: tooth profile properties and helpers.

Picking a Profile copies its dimensions into the "Tooth profile" properties; editing
one of those switches Profile to Custom.
"""

import FreeCAD as App

from . import profiles as P

PROFILE_GROUP = "Tooth profile"

# property name -> (Profile field, tooltip)
PROFILE_PROPS = {
    "Pitch": ("pitch", "Tooth pitch"),
    "PitchLineOffset": ("pld", "Pitch line differential: pitch line to tooth land"),
    "ToothHeight": ("height", "Tooth height above the land"),
    "BeltThickness": ("thickness", "Total belt thickness, back to tooth tip"),
    "ToothWidth": ("base_width", "Tooth width at the land (flanks extended)"),
    "FlankAngle": ("flank_angle", "Flank angle from the belt normal (0 = parallel flanks)"),
    "TipRadius": ("tip_radius", "Tooth tip fillet radius (large = fully rounded tip)"),
    "RootRadius": ("root_radius", "Fillet between tooth flank and land"),
}


def value(q):
    """Float value of a Quantity or number."""
    return float(getattr(q, "Value", q))


class ProfileFeature:
    TYPE = ""

    def __init__(self, obj, properties, outputs):
        self.Type = self.TYPE
        self._filling = True
        obj.addProperty("App::PropertyEnumeration", "Profile", properties[0][2],
                        "Belt tooth profile. Custom keeps the values in Tooth profile")
        obj.Profile = P.NAMES
        for name, (field, tip) in PROFILE_PROPS.items():
            kind = "App::PropertyAngle" if field == "flank_angle" else "App::PropertyLength"
            obj.addProperty(kind, name, PROFILE_GROUP, tip)
        for kind, name, group, tip, default in properties:
            obj.addProperty(kind, name, group, tip)
            setattr(obj, name, default)
        for name in outputs:
            obj.setEditorMode(name, 1)
            obj.setPropertyStatus(name, "Output")
        obj.Proxy = self
        self._filling = False
        obj.Profile = P.DEFAULT
        self.fill_profile(obj)

    def dumps(self):
        return {"Type": self.Type}

    def loads(self, state):
        self.Type = (state or {}).get("Type", self.TYPE)

    __getstate__ = dumps
    __setstate__ = loads

    def onDocumentRestored(self, obj):
        self._filling = False
        self.update_visibility(obj)

    # ------------------------------------------------------------ profile

    def fill_profile(self, obj):
        prof = P.PROFILES.get(obj.Profile)
        if prof is None:
            return
        self._filling = True
        try:
            for name, (field, _) in PROFILE_PROPS.items():
                setattr(obj, name, getattr(prof, field))
        finally:
            self._filling = False

    def profile(self, obj):
        base = P.PROFILES.get(obj.Profile)
        prof = P.Profile(obj.Profile, min_teeth=base.min_teeth if base else 10,
                         **{f: value(getattr(obj, n)) for n, (f, _) in PROFILE_PROPS.items()})
        prof.check()
        return prof

    def onChanged(self, obj, prop):
        if getattr(self, "_filling", True) or "Restore" in obj.State:
            return
        if prop == "Profile":
            self.fill_profile(obj)
        elif prop in PROFILE_PROPS and obj.Profile != P.CUSTOM:
            prof = P.PROFILES[obj.Profile]
            field = PROFILE_PROPS[prop][0]
            if abs(value(getattr(obj, prop)) - getattr(prof, field)) > 1e-9:
                self._filling = True
                try:
                    obj.Profile = P.CUSTOM
                finally:
                    self._filling = False

    # ------------------------------------------------------------ helpers

    def update_visibility(self, obj):
        pass

    @staticmethod
    def show(obj, visible):
        for name, on in visible.items():
            mode = obj.getEditorMode(name)
            hidden = "Hidden" in mode
            if hidden == on:
                modes = [m for m in mode if m != "Hidden"] + ([] if on else ["Hidden"])
                obj.setEditorMode(name, modes)

    @staticmethod
    def set_output(obj, name, val):
        if abs(value(getattr(obj, name)) - val) > 1e-9:
            setattr(obj, name, val)

    def execute(self, obj):
        self.last_error = ""
        try:
            shape = self.build(obj)
        except ValueError as e:
            self.last_error = str(e)
            App.Console.PrintError("%s: %s\n" % (obj.Label, e))
            raise
        obj.Shape = shape

    def build(self, obj):
        raise NotImplementedError
