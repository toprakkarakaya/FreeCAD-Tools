"""Workbench commands."""

import FreeCAD as App
import FreeCADGui as Gui

from . import belt as B, icon, pulley as PU
from .feature import PROFILE_PROPS


def _document():
    return App.ActiveDocument or App.newDocument()


def _create(make, name, title):
    doc = _document()
    doc.openTransaction(title)
    obj = make(doc, name)
    doc.recompute()
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(obj)
    from .panels import edit_new

    edit_new(obj)


class Calculator:
    def GetResources(self):
        return {
            "Pixmap": icon("Belts_Calculator.svg"),
            "MenuText": "Belt drive calculator",
            "ToolTip": "Enter two pulleys and their center distance: get the belt that fits, "
                       "the pulleys and printable (compact) belts",
        }

    def IsActive(self):
        return not Gui.Control.activeDialog()

    def Activated(self):
        from .calculator import CalculatorPanel

        Gui.Control.showDialog(CalculatorPanel())


class NewBelt:
    def GetResources(self):
        return {
            "Pixmap": icon("Belts_Belt.svg"),
            "MenuText": "Timing belt",
            "ToolTip": "Create a parametric timing belt: closed or open, around two pulleys, "
                       "straight or compacted in S shapes to fit a print bed",
        }

    def IsActive(self):
        return not Gui.Control.activeDialog()

    def Activated(self):
        _create(B.make, "Belt", "Create belt")


class NewPulley:
    def GetResources(self):
        return {
            "Pixmap": icon("Belts_Pulley.svg"),
            "MenuText": "Timing pulley",
            "ToolTip": "Create a parametric timing pulley with flanges, hub, bore "
                       "(round, D, double-D, hex, square, keyway, key), set screws and chamfers",
        }

    def IsActive(self):
        return not Gui.Control.activeDialog()

    def Activated(self):
        _create(PU.make, "Pulley", "Create pulley")


class PrintableCopy:
    def GetResources(self):
        return {
            "Pixmap": icon("Belts_Compact.svg"),
            "MenuText": "Printable copy of belt",
            "ToolTip": "For each selected belt, add a compact copy folded to fit a print bed "
                       "(switch its Layout to Circle for a ring or spiral). The copy follows "
                       "the teeth count of the original",
        }

    def IsActive(self):
        return any(B.is_belt(o) for o in Gui.Selection.getSelection())

    def Activated(self):
        belts = [o for o in Gui.Selection.getSelection() if B.is_belt(o)]
        doc = belts[0].Document
        doc.openTransaction("Printable belt copy")
        copies = []
        for src in belts:
            props = {n: src.getPropertyByName(n) for n in
                     ("Profile", "Width", "Type", "MaxRowLength", "Rows", "Gap", "MinBendRadius",
                      "Prestretch")}
            copy = B.make(doc, src.Name + "_Print", **props)
            if src.Profile == "Custom":
                for name in PROFILE_PROPS:
                    setattr(copy, name, src.getPropertyByName(name))
            copy.Layout = "Compact"
            copy.Label = src.Label + " (print)"
            copy.setExpression("Teeth", "%s.Teeth" % src.Name)
            for grp in src.InList:
                if grp.isDerivedFrom("App::DocumentObjectGroup"):
                    grp.addObject(copy)
            copies.append((src, copy))
        doc.recompute()
        for src, copy in copies:
            bb, sb = copy.Shape.BoundBox, src.Shape.BoundBox
            copy.Placement = App.Placement(App.Vector(sb.XMin - bb.XMin, sb.YMin - 10 - bb.YMax, 0),
                                           App.Rotation())
        doc.recompute()
        doc.commitTransaction()


Gui.addCommand("Belts_Calculator", Calculator())
Gui.addCommand("Belts_Belt", NewBelt())
Gui.addCommand("Belts_Pulley", NewPulley())
Gui.addCommand("Belts_PrintableCopy", PrintableCopy())
