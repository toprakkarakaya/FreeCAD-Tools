"""Dialog to set the real (weighed or sliced) mass of components."""

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui

from . import icon, massprops as MP


def parse_mass(text):
    """Mass in kg from text like '125 g', '0.2 kg' or '125' (grams). Raises ValueError."""
    text = text.strip().replace(",", ".")
    if not text:
        raise ValueError("Enter a mass")
    try:
        grams = float(text)
    except ValueError:
        q = App.Units.Quantity(text)
        if q.Unit != App.Units.Unit("kg"):
            raise ValueError("'%s' is not a mass" % text)
        mass = float(q)
    else:
        mass = grams / 1000.0
    if mass <= 0:
        raise ValueError("The mass must be greater than 0")
    return mass


def _g(kg):
    return "%g g" % round(kg * 1000.0, 3)


class MassOverrideDialog(QtGui.QDialog):
    def __init__(self, objs, parent=None):
        super().__init__(parent or Gui.getMainWindow())
        self.objs = objs
        self.setWindowTitle("Mass Override")
        self.setWindowIcon(QtGui.QIcon(icon("Analysis_MassOverride.svg")))
        layout = QtGui.QVBoxLayout(self)

        names = ", ".join(o.Label for o in objs[:5]) + (" …" if len(objs) > 5 else "")
        intro = QtGui.QLabel(
            "Real mass of <b>%s</b>, e.g. weighed after printing or from the slicer. "
            "It replaces density × volume in the mass properties and in assemblies; "
            "the center of gravity and the inertia distribution still come from the "
            "geometry." % names)
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QtGui.QFormLayout()
        self.use = QtGui.QCheckBox("Use this mass")
        form.addRow(self.use)
        self.mass = QtGui.QLineEdit()
        self.mass.setPlaceholderText("e.g. 125 g, 0.4 kg (a plain number is grams)")
        form.addRow("Mass:", self.mass)
        self.material_mass = QtGui.QLabel()
        form.addRow("Material mass:", self.material_mass)
        layout.addLayout(form)

        box = QtGui.QDialogButtonBox(QtGui.QDialogButtonBox.Ok | QtGui.QDialogButtonBox.Cancel)
        self.remove = box.addButton("Remove override", QtGui.QDialogButtonBox.DestructiveRole)
        self.remove.clicked.connect(self._remove)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout.addWidget(box)

        first = objs[0]
        self.use.setChecked(True)
        if MP.has_mass_override(first):
            self.mass.setText(_g(float(getattr(first, MP.OVERRIDE))))
            self.use.setChecked(bool(getattr(first, MP.USE_OVERRIDE)))
        else:
            self.remove.setEnabled(False)
        self.material_mass.setText(self._material_mass_text(first))
        self.removed = False

    def _material_mass_text(self, obj):
        try:
            shape = MP.global_shape(obj)
            r = MP.solid_props(shape, (obj,), obj.getLinkedObject(True), assign_default=False)
        except Exception:
            r = None
        if r is None or r[3] is None:
            return "— (no material)"
        return "%s with %s (density × volume)" % (_g(r[3]), r[1])

    def _remove(self):
        self.removed = True
        super().accept()

    def accept(self):
        try:
            self.value = parse_mass(self.mass.text())
        except ValueError as e:
            if self.use.isChecked() or self.mass.text().strip():
                QtGui.QMessageBox.warning(self, "Mass override", str(e))
                return
            self.value = None
        super().accept()


def edit_override(objs):
    """Show the dialog and apply the result in one undo step. Returns True if applied."""
    dlg = MassOverrideDialog(objs)
    if dlg.exec_() != QtGui.QDialog.Accepted:
        return False
    for doc in {o.Document for o in objs}:
        doc.openTransaction("Mass override")
    for obj in objs:
        if dlg.removed:
            MP.remove_mass_override(obj)
        else:
            MP.set_mass_override(obj, dlg.value, dlg.use.isChecked())
        if MP.has_results(obj):
            MP.compute(obj)
    for doc in {o.Document for o in objs}:
        doc.commitTransaction()
    return True
