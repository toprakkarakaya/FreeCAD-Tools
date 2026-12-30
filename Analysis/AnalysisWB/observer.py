"""React to AnalysisMaterial being changed in the property editor (or by a script),
and update existing results when a mass override is changed.

Picking a material applies it from the library right away, inside the same undo
step. Picking BROWSE opens the material library to choose one.
"""

import FreeCAD as App

from . import materials as M, objects as O


def _recompute_results(obj):
    from . import massprops

    if massprops.has_results(obj):
        try:
            massprops.compute(obj)
        except Exception as e:
            App.Console.PrintWarning("Analysis: %s: %s\n" % (obj.Label, e))


def _browse(doc_name, obj_name):
    doc = App.listDocuments().get(doc_name)
    obj = doc.getObject(obj_name) if doc else None
    if obj is None or O.MATERIAL_PROP not in obj.PropertiesList:
        return
    current = O.material_name(obj)
    O.set_enum(obj, current)  # back to the applied material until one is chosen
    from .library_dialog import pick_material

    mat = pick_material(select=current)
    if mat is None:
        return
    doc.openTransaction("Assign material")
    O.apply_material(obj, mat)
    _recompute_results(obj)
    doc.commitTransaction()


def handle(obj):
    value = obj.getPropertyByName(O.MATERIAL_PROP)
    current = O.material_name(obj)
    if value == O.BROWSE:
        if App.GuiUp:
            # Deferred: the dialog must not open while the property editor is editing.
            from PySide import QtCore

            key = (obj.Document.Name, obj.Name)
            QtCore.QTimer.singleShot(0, lambda: _browse(*key))
        else:
            O.set_enum(obj, current)
        return
    if value == current:
        return
    mat = M.find(value)
    if mat is None:
        App.Console.PrintWarning("Analysis: material '%s' is not in the library\n" % value)
        return
    O.apply_material(obj, mat)
    _recompute_results(obj)


class MaterialObserver:
    def slotChangedObject(self, obj, prop):
        if prop not in (O.MATERIAL_PROP, "UseMassOverride", "MassOverride"):
            return
        try:
            doc = obj.Document
            # Undo/redo and file loading restore the material data themselves.
            if doc.Restoring or doc.Transacting or (doc.Name, obj.Name) in O.busy:
                return
        except Exception:
            return
        if prop != O.MATERIAL_PROP:
            _recompute_results(obj)
        elif O.DATA_PROP in obj.PropertiesList:
            handle(obj)


_observer = MaterialObserver()
App.addDocumentObserver(_observer)
