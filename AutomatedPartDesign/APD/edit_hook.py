"""Open the Flush Pocket / Thread panel when one of their features is edited
(double-click or Edit in the tree) instead of the standard PartDesign dialog, and the
Junction panel when the BaseFeature of a junction's body is edited."""

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore

_bypass = set()  # (document, object) names to open with the standard dialog once


def open_standard(doc, name):
    _bypass.add((doc.Name, name))
    Gui.getDocument(doc.Name).setEdit(name)


def selected_parts(find):
    """find(object) of the first object selected as a whole, or None. A face, edge or vertex
    clicked in the 3D view is a place for a new feature: it always belongs to the last feature
    of the body, whichever feature made it."""
    from . import geometry as G

    if any(G.element_name(n) for s in Gui.Selection.getSelectionEx("", 0) for n in s.SubElementNames):
        return None
    return next(filter(None, map(find, Gui.Selection.getSelection())), None)


def _open_panel(doc_name, name):
    from . import geometry as G
    from . import thread as T

    doc = App.getDocument(doc_name)
    obj = doc.getObject(name) if doc else None
    if obj is None:
        return
    if obj.isDerivedFrom("PartDesign::SubtractiveHelix"):
        from .thread_gui import ThreadTaskPanel as Panel

        parts = T.find_thread(obj)
    else:
        from .flush_pocket_gui import FlushPocketTaskPanel as Panel

        parts = G.find_parts(obj)
    if not parts:
        return
    gdoc = Gui.getDocument(doc_name)
    if gdoc.getInEdit() is not None:
        gdoc.resetEdit()
    if Gui.Control.activeDialog():
        Gui.Control.closeDialog()
    Gui.Control.showDialog(Panel(parts))


def _edit_junction(doc_name, name):
    doc = App.getDocument(doc_name)
    obj = doc.getObject(name) if doc else None
    if obj is None:
        return
    gdoc = Gui.getDocument(doc_name)
    if gdoc.getInEdit() is not None:
        gdoc.resetEdit()
    if Gui.Control.activeDialog():
        Gui.Control.closeDialog()
    gdoc.setEdit(obj, 0)


class EditObserver:
    def slotInEdit(self, vp):
        obj = getattr(vp, "Object", None)
        if obj is None:
            return
        if obj.isDerivedFrom("PartDesign::FeatureBase"):
            from . import junction as J

            junction = J.find_junction(obj)
            if junction:
                key = (obj.Document.Name, junction.Name)
                QtCore.QTimer.singleShot(0, lambda: _edit_junction(*key))
            return
        if obj.isDerivedFrom("PartDesign::Pocket"):
            from . import geometry as G

            ours = G.role(obj) in ("pocket", "hole", "chamfer")
        else:
            ours = obj.isDerivedFrom("PartDesign::SubtractiveHelix") and \
                getattr(obj, "APD_Role", "") == "thread"
        if not ours:
            return
        key = (obj.Document.Name, obj.Name)
        if key in _bypass:
            _bypass.discard(key)
            return
        QtCore.QTimer.singleShot(0, lambda: _open_panel(*key))


_observer = EditObserver()
Gui.addDocumentObserver(_observer)
