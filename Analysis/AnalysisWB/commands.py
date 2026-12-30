"""Workbench commands."""

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui

from . import icon, massprops as MP, objects as O, params


def selected_objects():
    """Selected objects, with PartDesign features and sketches mapped to their body."""
    result = []
    for obj in Gui.Selection.getSelection():
        grp = obj.getParentGeoFeatureGroup() if hasattr(obj, "getParentGeoFeatureGroup") else None
        if grp is not None and grp.isDerivedFrom("PartDesign::Body"):
            obj = grp
        if obj not in result:
            result.append(obj)
    return result


def _warn(title, text):
    QtGui.QMessageBox.information(Gui.getMainWindow(), title, text)


def _recompute_if_needed(objs):
    for doc in {o.Document for o in objs}:
        if any("Touched" in o.State or "Invalid" in o.State for o in doc.Objects):
            doc.recompute()


def _compute(objs, title):
    _recompute_if_needed(objs)
    results = []
    for doc in {o.Document for o in objs}:
        doc.openTransaction(title)
    try:
        for obj in objs:
            try:
                r = MP.compute(obj)
            except Exception as e:
                App.Console.PrintError("Analysis: %s: %s\n" % (obj.Label, e))
                continue
            if r is None:
                App.Console.PrintWarning("Analysis: %s has no solids\n" % obj.Label)
                continue
            if r.source == MP.DEFAULT_SOURCE:
                App.Console.PrintMessage("Analysis: %s had no material, assigned %s\n"
                                         % (obj.Label, r.material))
            for c in r.components:
                if c.source == MP.DEFAULT_SOURCE:
                    App.Console.PrintMessage("Analysis: %s had no material, assigned %s\n"
                                             % (c.resolved.Label, c.material))
            results.append(r)
    finally:
        for doc in {o.Document for o in objs}:
            doc.commitTransaction()
    return results


class AssignMaterial:
    def GetResources(self):
        return {
            "Pixmap": icon("Analysis_AssignMaterial.svg"),
            "MenuText": "Assign material",
            "ToolTip": "Choose a library material for the selected bodies, parts or "
                       "assemblies. Components of an assembly without their own material "
                       "use the assembly's material.",
        }

    def IsActive(self):
        return bool(Gui.Selection.getSelection())

    def Activated(self):
        objs = [o for o in selected_objects() if O.can_have_material(o)]
        if not objs:
            _warn("Assign material", "Select bodies, Part objects, parts or assemblies.")
            return
        from .library_dialog import pick_material

        mat = pick_material(select=O.material_name(objs[0]))
        if mat is None:
            return
        for doc in {o.Document for o in objs}:
            doc.openTransaction("Assign material")
        for obj in objs:
            O.apply_material(obj, mat)
            if MP.has_results(obj):
                MP.compute(obj)
            App.Console.PrintMessage("Analysis: %s ← %s\n" % (obj.Label, mat["name"]))
        for doc in {o.Document for o in objs}:
            doc.commitTransaction()


class MassOverride:
    def GetResources(self):
        return {
            "Pixmap": icon("Analysis_MassOverride.svg"),
            "MenuText": "Mass override",
            "ToolTip": "Set the real mass of the selected parts (weighed, or from the slicer "
                       "for 3D prints). It replaces density \u00d7 volume; the CoG and inertia "
                       "distribution still come from the geometry.",
        }

    def IsActive(self):
        return bool(Gui.Selection.getSelection())

    def Activated(self):
        objs = [o for o in selected_objects() if MP.is_component(o)]
        if not objs:
            _warn("Mass override", "Select bodies or Part objects (not assemblies).")
            return
        from .override_dialog import edit_override

        edit_override(objs)


class MaterialLibrary:
    def GetResources(self):
        return {
            "Pixmap": icon("Analysis_MaterialLibrary.svg"),
            "MenuText": "Material library",
            "ToolTip": "Create, edit and remove materials and choose the default material",
        }

    def IsActive(self):
        return True

    def Activated(self):
        from .library_dialog import MaterialLibraryDialog

        MaterialLibraryDialog().exec_()


class MassProperties:
    def GetResources(self):
        return {
            "Pixmap": icon("Analysis_MassProperties.svg"),
            "MenuText": "Mass properties",
            "ToolTip": "Calculate mass, volume, center of gravity and moments of inertia of "
                       "the selected bodies, parts or assemblies and store them as "
                       "properties. Components without a material get the default material.",
        }

    def IsActive(self):
        return bool(Gui.Selection.getSelection())

    def Activated(self):
        objs = [o for o in selected_objects() if MP.is_component(o) or MP.is_assembly(o)]
        if not objs:
            _warn("Mass properties", "Select bodies, Part objects, parts or assemblies.")
            return
        results = _compute(objs, "Mass properties")
        if results and params().GetBool("ShowReport", True):
            from . import report

            report.show(results)


class ToggleCoG:
    def GetResources(self):
        return {
            "Pixmap": icon("Analysis_ToggleCoG.svg"),
            "MenuText": "Toggle CoG marker",
            "ToolTip": "Show or hide the center of gravity of the selected objects in the "
                       "3D view (all analysed objects if nothing is selected)",
        }

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        from . import cog_marker

        objs = selected_objects() or [o for o in App.ActiveDocument.Objects
                                      if MP.has_results(o)]
        objs = [o for o in objs if MP.is_component(o) or MP.is_assembly(o)]
        if not objs:
            _warn("CoG marker", "Select bodies, parts or assemblies.")
            return
        if any(cog_marker.is_shown(o) for o in objs):
            for o in objs:
                cog_marker.hide(o)
            return
        missing = [o for o in objs if not MP.has_results(o)]
        if missing:
            _compute(missing, "Mass properties")
        for o in objs:
            if MP.has_results(o):
                cog_marker.show(o)


class UpdateAll:
    def GetResources(self):
        return {
            "Pixmap": icon("Analysis_UpdateAll.svg"),
            "MenuText": "Update all",
            "ToolTip": "Recalculate the mass properties of every analysed object in the "
                       "active document",
        }

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        doc = App.ActiveDocument
        objs = [o for o in doc.Objects if MP.has_results(o)]
        if not objs:
            _warn("Update all", "No object in this document has mass properties yet.")
            return
        # Components first, so the assemblies see their final materials.
        objs.sort(key=lambda o: MP.is_assembly(o))
        results = _compute(objs, "Update mass properties")
        App.Console.PrintMessage("Analysis: updated %d objects\n" % len(results))


class RemoveData:
    def GetResources(self):
        return {
            "Pixmap": icon("Analysis_RemoveData.svg"),
            "MenuText": "Remove analysis data",
            "ToolTip": "Remove the material, mass override and mass property properties "
                       "from the selected objects",
        }

    def IsActive(self):
        return bool(Gui.Selection.getSelection())

    def Activated(self):
        from . import cog_marker

        objs = selected_objects()
        if QtGui.QMessageBox.question(
            Gui.getMainWindow(), "Remove analysis data",
            "Remove the material, mass override and mass properties from %d object(s)?" % len(objs),
        ) != QtGui.QMessageBox.Yes:
            return
        for doc in {o.Document for o in objs}:
            doc.openTransaction("Remove analysis data")
        for obj in objs:
            cog_marker.hide(obj)
            O.remove_material(obj)
            MP.remove_results(obj)
            MP.remove_mass_override(obj)
        for doc in {o.Document for o in objs}:
            doc.commitTransaction()


COMMANDS = {
    "Analysis_AssignMaterial": AssignMaterial(),
    "Analysis_MaterialLibrary": MaterialLibrary(),
    "Analysis_MassOverride": MassOverride(),
    "Analysis_MassProperties": MassProperties(),
    "Analysis_ToggleCoG": ToggleCoG(),
    "Analysis_UpdateAll": UpdateAll(),
    "Analysis_RemoveData": RemoveData(),
}
for _name, _cmd in COMMANDS.items():
    Gui.addCommand(_name, _cmd)
