# SPDX-License-Identifier: LGPL-2.1-or-later
"""View providers for joints and grounds."""

import os

import FreeCADGui as Gui

from . import ICON_DIR


def icon(name):
    return os.path.join(ICON_DIR, name + ".svg")


class _BaseViewProvider:
    def __init__(self, vobj):
        vobj.Proxy = self

    def attach(self, vobj):
        from pivy import coin

        self.Object = vobj.Object
        vobj.addDisplayMode(coin.SoGroup(), "Default")

    def getDisplayModes(self, vobj):
        return ["Default"]

    def getDefaultDisplayMode(self):
        return "Default"

    def setDisplayMode(self, mode):
        return mode

    def onChanged(self, vobj, prop):
        pass

    def updateData(self, obj, prop):
        pass

    def dumps(self):
        return None

    def loads(self, state):
        return None

    __getstate__ = dumps
    __setstate__ = loads


class ViewProviderJoint(_BaseViewProvider):
    def updateData(self, obj, prop):
        if prop in ("JointType", "Status") and obj.ViewObject is not None:
            obj.ViewObject.signalChangeIcon()

    def getIcon(self):
        obj = getattr(self, "Object", None)
        jtype = obj.JointType if obj is not None and hasattr(obj, "JointType") else "Fixed"
        if obj is not None and getattr(obj, "Status", "OK") not in ("", "OK"):
            return icon("JointWarning")
        return icon("Joint" + jtype)

    def setEdit(self, vobj, mode=0):
        if mode != 0:
            return None
        from . import gui_taskpanel

        Gui.Control.showDialog(gui_taskpanel.JointTaskPanel(vobj.Object, is_new=False))
        return True

    def unsetEdit(self, vobj, mode=0):
        if mode != 0:
            return None
        Gui.Control.closeDialog()
        return True

    def doubleClicked(self, vobj):
        if Gui.Control.activeDialog():
            return False
        vobj.Document.setEdit(vobj.Object, 0)
        return True

    def setupContextMenu(self, vobj, menu):
        from PySide import QtGui

        action = QtGui.QAction("Edit joint", menu)
        action.triggered.connect(lambda: vobj.Document.setEdit(vobj.Object, 0))
        menu.addAction(action)
        action = QtGui.QAction("Update offsets from references", menu)
        action.triggered.connect(lambda: Gui.runCommand("SA_UpdateOffsets"))
        menu.addAction(action)


class ViewProviderGround(_BaseViewProvider):
    def getIcon(self):
        return icon("Ground")


class ViewProviderCouple(_BaseViewProvider):
    def getIcon(self):
        obj = getattr(self, "Object", None)
        if obj is not None and getattr(obj, "Status", "OK") not in ("", "OK"):
            return icon("JointWarning")
        return icon("Gear" + (obj.CoupleType if obj is not None else "Spur"))

    def updateData(self, obj, prop):
        if prop in ("CoupleType", "Status") and obj.ViewObject is not None:
            obj.ViewObject.signalChangeIcon()

    def setEdit(self, vobj, mode=0):
        if mode != 0:
            return None
        from . import gui_gears

        Gui.Control.showDialog(gui_gears.CoupleTaskPanel(vobj.Object, is_new=False))
        return True

    def unsetEdit(self, vobj, mode=0):
        if mode != 0:
            return None
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
        return True

    def doubleClicked(self, vobj):
        if Gui.Control.activeDialog():
            return False
        vobj.Document.setEdit(vobj.Object, 0)
        return True
