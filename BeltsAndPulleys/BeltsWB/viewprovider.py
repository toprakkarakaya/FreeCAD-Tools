"""View provider for belts and pulleys: icon, and double-click opens the edit panel."""

from . import icon


class ViewProvider:
    def __init__(self, vobj, icon_name):
        self.icon_name = icon_name
        vobj.Proxy = self

    def attach(self, vobj):
        self.Object = vobj.Object

    def getIcon(self):
        return icon(self.icon_name)

    def setEdit(self, vobj, mode=0):
        if mode != 0:
            return None
        import FreeCADGui as Gui

        from .panels import PropertyPanel

        Gui.Control.showDialog(PropertyPanel(vobj.Object))
        return True

    def unsetEdit(self, vobj, mode=0):
        if mode != 0:
            return None
        import FreeCADGui as Gui

        Gui.Control.closeDialog()
        return True

    def doubleClicked(self, vobj):
        import FreeCADGui as Gui

        Gui.ActiveDocument.setEdit(vobj.Object, 0)
        return True

    def setupContextMenu(self, vobj, menu):
        from PySide import QtGui

        action = QtGui.QAction("Edit %s" % vobj.Object.Label, menu)
        action.triggered.connect(lambda: self.doubleClicked(vobj))
        menu.addAction(action)

    def dumps(self):
        return {"icon": self.icon_name}

    def loads(self, state):
        self.icon_name = (state or {}).get("icon", "Belts_Belt.svg")

    __getstate__ = dumps
    __setstate__ = loads
