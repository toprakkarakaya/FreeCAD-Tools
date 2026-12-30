# SPDX-License-Identifier: LGPL-2.1-or-later
"""GUI commands of the Simple Assembly workbench."""

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui

from . import gui_viewproviders, model, solver
from .gui_viewproviders import icon


def _msg(text):
    QtGui.QMessageBox.information(Gui.getMainWindow(), "Simple Assembly", text)


def active_assembly(doc=None):
    """Assembly to work on: active part, selected one, or the only one."""
    doc = doc or App.ActiveDocument
    if doc is None:
        return None
    try:
        act = Gui.ActiveDocument.ActiveView.getActiveObject("part")
        if model.is_assembly(act):
            return act
    except Exception:
        pass
    for sel in Gui.Selection.getSelection():
        asm = model.assembly_of(sel)
        if asm is not None:
            return asm
    for sel in Gui.Selection.getSelectionEx("", 0):
        if model.is_assembly(sel.Object):
            return sel.Object
        for sub in sel.SubElementNames:
            r = model.resolve_selection(sel.Object, sub)
            if r:
                return r[0]
    asms = model.assemblies(doc)
    return asms[0] if len(asms) == 1 else None


def _need_assembly():
    asm = active_assembly()
    if asm is None:
        _msg("No Simple Assembly found. Create one first, or activate / select the one to use.")
    return asm


class CreateAssembly:
    def GetResources(self):
        return {
            "Pixmap": icon("Assembly"),
            "MenuText": "Create Simple Assembly",
            "ToolTip": "Create a new Simple Assembly container (an App::Part with its own origin)",
        }

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        doc = App.ActiveDocument
        doc.openTransaction("Create Simple Assembly")
        asm = model.make_assembly(doc)
        doc.commitTransaction()
        doc.recompute()
        try:
            Gui.ActiveDocument.ActiveView.setActiveObject("part", asm)
        except Exception:
            pass


class InsertComponent:
    def GetResources(self):
        return {
            "Pixmap": icon("Component"),
            "MenuText": "Insert component",
            "ToolTip": "Insert the selected objects (bodies, parts, ... possibly from other open "
            "documents) into the active Simple Assembly as links",
        }

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        asm = _need_assembly()
        if asm is None:
            return
        sel = [o for o in Gui.Selection.getSelection("*") if not model.is_assembly(o)]
        if not sel:
            _msg("Select the bodies / parts to insert (they may be in another open document).")
            return
        doc = asm.Document
        doc.openTransaction("Insert component")
        for i, obj in enumerate(sel):
            if obj in asm.Group:
                continue
            lnk = model.add_component(asm, obj)
            lnk.Placement.Base = App.Vector(10 * i, 10 * i, 0)
        doc.commitTransaction()
        doc.recompute()


class Ground:
    def GetResources(self):
        return {
            "Pixmap": icon("Ground"),
            "MenuText": "Toggle grounded",
            "ToolTip": "Ground the selected component(s) (the solver will never move them), "
            "or remove an existing ground",
        }

    def IsActive(self):
        return App.ActiveDocument is not None and bool(Gui.Selection.getSelection())

    def Activated(self):
        doc = App.ActiveDocument
        doc.openTransaction("Toggle grounded")
        targets = []
        for sel in Gui.Selection.getSelectionEx("", 0):
            if not sel.SubElementNames:
                targets.append((model.assembly_of(sel.Object), sel.Object))
            for sub in sel.SubElementNames:
                r = model.resolve_selection(sel.Object, sub)
                if r:
                    targets.append((r[0], r[1]))
        for obj in Gui.Selection.getSelection():
            if model.is_ground(obj):
                doc.removeObject(obj.Name)
        for asm, comp in targets:
            if asm is None or comp not in model.components(asm):
                continue
            existing = [g for g in model.grounds(asm) if g.Component == comp]
            if existing:
                for g in existing:
                    doc.removeObject(g.Name)
            else:
                model.make_ground(asm, comp)
        doc.commitTransaction()
        doc.recompute()


class CreateJoint:
    def __init__(self, jtype, tip):
        self.jtype = jtype
        self.tip = tip

    def GetResources(self):
        return {
            "Pixmap": icon("Joint" + self.jtype),
            "MenuText": "{} joint".format(self.jtype),
            "ToolTip": self.tip,
        }

    def IsActive(self):
        return App.ActiveDocument is not None and not Gui.Control.activeDialog()

    def Activated(self):
        asm = _need_assembly()
        if asm is None:
            return
        presel = []
        for sel in Gui.Selection.getSelectionEx("", 0):
            points = list(sel.PickedPoints)
            for i, sub in enumerate(sel.SubElementNames):
                pnt = points[i] if i < len(points) else None
                presel.append((sel.Object, sub, tuple(pnt) if pnt is not None else None))
        doc = asm.Document
        doc.openTransaction("Create {} joint".format(self.jtype))
        joint = model.make_joint(asm, self.jtype)
        from . import gui_taskpanel

        Gui.Control.showDialog(gui_taskpanel.JointTaskPanel(joint, True, presel[:2]))


class UpdateOffsets:
    def GetResources(self):
        return {
            "Pixmap": icon("UpdateOffsets"),
            "MenuText": "Update offsets",
            "ToolTip": "Recompute the origin offsets of the selected joints (or all joints of the "
            "active assembly) from their picked geometry, then solve. References that "
            "cannot be matched safely keep their previous offsets.",
        }

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        selected = [o for o in Gui.Selection.getSelection() if model.is_joint(o)]
        if not selected:
            asm = _need_assembly()
            if asm is None:
                return
            selected = model.joints(asm)
        doc = App.ActiveDocument
        doc.openTransaction("Update offsets")
        doc.recompute()  # make sure the parts are up to date
        failed = [j.Label for j in selected if not j.Proxy.update_offsets(j)]
        for asm in {model.assembly_of(j).Name: model.assembly_of(j) for j in selected}.values():
            solver.solve(asm)
        doc.commitTransaction()
        doc.recompute()
        if failed:
            _msg("These joints could not be updated safely and kept their previous offsets:\n  "
                 + "\n  ".join(failed)
                 + "\n\nSee their Status property. Edit the joint to pick new geometry.")


class Solve:
    def GetResources(self):
        return {
            "Pixmap": icon("Solve"),
            "MenuText": "Solve assembly",
            "ToolTip": "Place all components from the joints (uses only origins and stored offsets)",
        }

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        asms = [active_assembly()] if active_assembly() else model.assemblies(App.ActiveDocument)
        doc = App.ActiveDocument
        doc.openTransaction("Solve Simple Assembly")
        for asm in asms:
            res = solver.solve(asm)
            App.Console.PrintMessage("Simple Assembly {}: {}\n".format(asm.Label, res.summary()))
            for j in res.conflicts:
                App.Console.PrintWarning("  conflicting joint: {}\n".format(j.Label))
            for j, why in res.skipped:
                App.Console.PrintWarning("  skipped joint {}: {}\n".format(j.Label, why))
        doc.commitTransaction()
        doc.recompute()


class Drag:
    def GetResources(self):
        return {
            "Pixmap": icon("Drag"),
            "MenuText": "Drag components",
            "ToolTip": "Move components with the mouse, either obeying the joints (changes "
            "Angle / Distance) or freely (changes the joint offsets)",
        }

    def IsActive(self):
        return App.ActiveDocument is not None and not Gui.Control.activeDialog()

    def Activated(self):
        asm = _need_assembly()
        if asm is None:
            return
        from . import gui_drag

        Gui.Selection.clearSelection()
        Gui.Control.showDialog(gui_drag.DragTaskPanel(asm))


class CreateCouple:
    def __init__(self, ctype, text):
        self.ctype = ctype
        self.text = text

    def GetResources(self):
        return {
            "Pixmap": icon("Gear" + self.ctype),
            "MenuText": self.text,
            "ToolTip": model.COUPLE_TYPES[self.ctype][1],
        }

    def IsActive(self):
        return App.ActiveDocument is not None and not Gui.Control.activeDialog()

    def Activated(self):
        asm = _need_assembly()
        if asm is None:
            return
        doc = asm.Document
        doc.openTransaction("Create gear couple")
        couple = model.make_couple(asm, self.ctype)
        from . import gui_gears

        Gui.Control.showDialog(gui_gears.CoupleTaskPanel(couple, True))


COUPLES = [
    ("Spur", "Spur gears"),
    ("Internal", "Internal gears"),
    ("Bevel", "Bevel gears"),
    ("Worm", "Worm gear"),
    ("RackPinion", "Rack and pinion"),
    ("Belt", "Belt / chain"),
]
COUPLE_COMMANDS = ["SA_Gear" + t for t, _ in COUPLES]


JOINTS = [
    ("Fixed", "Lock two components together (0 DOF)"),
    ("Revolute", "Rotation about the joint Z axis (driven by Angle)"),
    ("Cylindrical", "Rotation about and translation along the joint Z axis (Angle, Distance)"),
    ("Slider", "Translation along the axis through the center of the picks (a face, or edges such as "
               "the 4 sides of a square), along their normal. No rotation: it is fixed when the joint "
               "is defined, keeping the current angle with the straight sides lined up (Distance)"),
    ("Ball", "Spherical joint (yaw, pitch, roll)"),
    ("Planar", "Translation in the joint XY plane and rotation about Z"),
    ("Distance", "Planes / lines parallel at a distance, or a line parallel to a plane at a distance"),
    ("Parallel", "Make planes / lines parallel (a line and a plane: the line lies parallel to the plane)"),
    ("Perpendicular", "Make planes / lines perpendicular (a line and a plane: the line is normal to it)"),
    ("Angle", "Set the angle between planes / lines"),
]

JOINT_COMMANDS = ["SA_Joint" + t for t, _ in JOINTS]
COMMANDS = ["SA_CreateAssembly", "SA_InsertComponent", "SA_Ground"]
TOOLS = ["SA_Drag", "SA_UpdateOffsets", "SA_Solve"]


def register():
    Gui.addCommand("SA_CreateAssembly", CreateAssembly())
    Gui.addCommand("SA_InsertComponent", InsertComponent())
    Gui.addCommand("SA_Ground", Ground())
    for jtype, tip in JOINTS:
        Gui.addCommand("SA_Joint" + jtype, CreateJoint(jtype, tip))
    Gui.addCommand("SA_UpdateOffsets", UpdateOffsets())
    Gui.addCommand("SA_Solve", Solve())
    Gui.addCommand("SA_Drag", Drag())
    for ctype, text in COUPLES:
        Gui.addCommand("SA_Gear" + ctype, CreateCouple(ctype, text))
