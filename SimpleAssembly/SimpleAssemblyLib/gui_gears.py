# SPDX-License-Identifier: LGPL-2.1-or-later
"""Task panel for gear couples."""

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

from . import geometry, gui_observer, model, solver
from .gui_taskpanel import PickDeduper, help_label

HELP = (
    "Click a gear (any face or edge) or a joint in the tree: first the driver, then the "
    "driven one. Their revolute / cylindrical / slider joints are coupled. Clicking a "
    "circle or cylinder fills its radius as size; tooth counts work too."
)

SIZE_LABELS = {
    "Worm": ("Worm starts", "Wheel teeth"),
    "RackPinion": ("Pinion pitch radius (mm)", "Pinion pitch radius (mm)"),
}


class CoupleTaskPanel:
    def __init__(self, couple, is_new):
        self.couple = couple
        self.doc = couple.Document
        self.assembly = model.assembly_of(couple)
        self.is_new = is_new
        self._loading = False
        self._dedupe = PickDeduper()
        if not is_new:
            self.doc.openTransaction("Edit gear couple")
        gui_observer.suspend()
        self.form = self._build_form()
        self._load()
        Gui.Selection.clearSelection()
        Gui.Selection.addObserver(self, 0)
        self._refresh()

    # -- UI --------------------------------------------------------------

    def _build_form(self):
        w = QtGui.QWidget()
        w.setWindowTitle("Gear couple")
        lay = QtGui.QVBoxLayout(w)
        form = QtGui.QFormLayout()
        self.type_cb = QtGui.QComboBox()
        for t, (_, desc) in model.COUPLE_TYPES.items():
            self.type_cb.addItem(t)
            self.type_cb.setItemData(self.type_cb.count() - 1, desc, QtCore.Qt.ToolTipRole)
        form.addRow("Type", self.type_cb)
        self.type_desc = QtGui.QLabel()
        self.type_desc.setWordWrap(True)
        form.addRow(self.type_desc)
        self.joint_cb = [QtGui.QComboBox(), QtGui.QComboBox()]
        self.size_sb = [QtGui.QDoubleSpinBox(), QtGui.QDoubleSpinBox()]
        self.size_lbl = [QtGui.QLabel(), QtGui.QLabel()]
        for i, name in enumerate(("Driver joint", "Driven joint")):
            form.addRow(name, self.joint_cb[i])
            self.size_sb[i].setRange(0.0, 1e6)
            self.size_sb[i].setDecimals(4)
            self.size_sb[i].setKeyboardTracking(False)
            form.addRow(self.size_lbl[i], self.size_sb[i])
        self.reversed_cb = QtGui.QCheckBox("Reverse direction")
        form.addRow(self.reversed_cb)
        self.phase_sb = QtGui.QDoubleSpinBox()
        self.phase_sb.setRange(-1e6, 1e6)
        self.phase_sb.setDecimals(4)
        self.phase_sb.setKeyboardTracking(False)
        form.addRow("Phase", self.phase_sb)
        lay.addLayout(form)
        self.keep_btn = QtGui.QPushButton("Keep current positions (recompute phase)")
        lay.addWidget(self.keep_btn)
        self.ratio_lbl = QtGui.QLabel()
        self.status_lbl = QtGui.QLabel()
        self.status_lbl.setWordWrap(True)
        lay.addWidget(self.ratio_lbl)
        lay.addWidget(self.status_lbl)
        lay.addStretch(1)
        lay.addWidget(help_label(HELP))

        self.type_cb.currentIndexChanged.connect(self._on_changed)
        for cb in self.joint_cb:
            cb.currentIndexChanged.connect(self._on_joint_changed)
        for sb in self.size_sb:
            sb.valueChanged.connect(self._on_changed)
        self.reversed_cb.toggled.connect(self._on_changed)
        self.phase_sb.valueChanged.connect(self._on_changed)
        self.keep_btn.clicked.connect(self._keep_positions)
        return w

    def _candidate_joints(self):
        return [j for j in model.joints(self.assembly) if model.joint_kind(j) is not None]

    def _load(self):
        self._loading = True
        c = self.couple
        self.joints = self._candidate_joints()
        for i, cb in enumerate(self.joint_cb):
            cb.clear()
            cb.addItem("(pick a gear)")
            for j in self.joints:
                comps = [model.ref_component(j.Reference1), model.ref_component(j.Reference2)]
                cb.addItem("{} ({}: {})".format(
                    j.Label, j.JointType, " - ".join(x.Label for x in comps if x is not None)))
            current = c.Driver if i == 0 else c.Driven
            cb.setCurrentIndex(self.joints.index(current) + 1 if current in self.joints else 0)
        self.type_cb.setCurrentIndex(list(model.COUPLE_TYPES).index(c.CoupleType))
        self.size_sb[0].setValue(c.Size1)
        self.size_sb[1].setValue(c.Size2)
        self.reversed_cb.setChecked(c.Reversed)
        self.phase_sb.setValue(c.Phase)
        self._loading = False

    def _refresh(self):
        c = self.couple
        ctype = self.type_cb.currentText()
        self.type_desc.setText("<i>{}</i>".format(model.COUPLE_TYPES[ctype][1]))
        labels = SIZE_LABELS.get(ctype, ("Driver teeth / radius", "Driven teeth / radius"))
        for i in range(2):
            self.size_lbl[i].setText(labels[i])
        kinds = (model.joint_kind(c.Driver), model.joint_kind(c.Driven))
        if ctype == "RackPinion":
            # only the rotary side needs a size
            self.size_sb[0].setEnabled(kinds[0] != "linear")
            self.size_sb[1].setEnabled(kinds[1] != "linear")
        else:
            for sb in self.size_sb:
                sb.setEnabled(True)
        unit = {"rotary": "°", "linear": " mm"}
        self.phase_sb.setSuffix(unit.get(kinds[1], ""))
        if c.Driver is not None and c.Driven is not None and model.couple_factor(c):
            self.ratio_lbl.setText("{} = {:+.5g} × {} {}".format(
                c.Driven.Label, model.couple_factor(c), c.Driver.Label,
                "{:+.4g}".format(c.Phase) if c.Phase else ""))
        else:
            self.ratio_lbl.setText("")
        status = c.Status or ""
        color = "green" if status in ("", "OK") else "darkorange"
        self.status_lbl.setText("<span style='color:{}'>{}</span>".format(color, status))

    def _message(self, text):
        self.status_lbl.setText("<span style='color:darkorange'>{}</span>".format(text))

    # -- model updates ---------------------------------------------------

    def _write(self):
        c = self.couple
        c.CoupleType = self.type_cb.currentText()
        for i, prop in enumerate(("Driver", "Driven")):
            idx = self.joint_cb[i].currentIndex()
            joint = self.joints[idx - 1] if idx > 0 else None
            if getattr(c, prop) != joint:
                setattr(c, prop, joint)
        c.Size1 = self.size_sb[0].value()
        c.Size2 = self.size_sb[1].value()
        c.Reversed = self.reversed_cb.isChecked()
        c.Phase = self.phase_sb.value()

    def _ready(self):
        c = self.couple
        return c.Driver is not None and c.Driven is not None and model.couple_factor(c) != 0

    def _keep_positions(self):
        """Choose the phase so that the current joint values already satisfy the couple."""
        self._write()
        c = self.couple
        if not self._ready():
            return
        phase = model.joint_value(c.Driven) - model.couple_factor(c) * model.joint_value(c.Driver)
        self._loading = True
        self.phase_sb.setValue(phase)
        self._loading = False
        self._on_changed()

    def _on_joint_changed(self, *args):
        if self._loading:
            return
        if self.is_new:
            self._keep_positions()  # a new couple must not make the gears jump
        else:
            self._on_changed()

    def _on_changed(self, *args):
        if self._loading:
            return
        self._write()
        if self._ready():
            solver.solve(self.assembly)
            self.doc.recompute()
        self._refresh()

    # -- selection -------------------------------------------------------

    def addSelection(self, doc_name, obj_name, sub, pnt):
        if doc_name != self.doc.Name or self._dedupe.is_repeat(obj_name, sub):
            return
        QtCore.QTimer.singleShot(0, Gui.Selection.clearSelection)
        root = self.doc.getObject(obj_name)
        # a joint picked in the tree
        last = self.doc.getObject(sub.rstrip(".").split(".")[-1]) if sub else root
        if model.is_joint(last) or (not sub and model.is_joint(root)):
            self._assign(last if model.is_joint(last) else root, None)
            return
        r = model.resolve_selection(root, sub, self.assembly)
        if r is None:
            self._message("Pick a gear of {} or one of its joints".format(self.assembly.Label))
            return
        comp, rest = r[1], r[2]
        joint = self._joint_of(comp)
        if joint is None:
            self._message("{} has no revolute, cylindrical or slider joint".format(comp.Label))
            return
        radius = None
        elem = geometry.element_shape(comp, rest)
        if elem is not None:
            if elem.ShapeType == "Face" and hasattr(elem.Surface, "Radius"):
                radius = elem.Surface.Radius
            elif elem.ShapeType == "Edge" and hasattr(elem.Curve, "Radius"):
                radius = elem.Curve.Radius
        self._assign(joint, radius)

    def _joint_of(self, comp):
        """The movable joint holding `comp` (preferably the one that places it)."""
        cands = [j for j in self.joints
                 if comp in (model.ref_component(j.Reference1), model.ref_component(j.Reference2))]
        if not cands:
            return None
        parent = solver.solve(self.assembly, apply=False).parent.get(comp.Name)
        if parent is not None and parent[0] in cands:
            return parent[0]
        return cands[0]

    def _assign(self, joint, radius):
        if joint not in self.joints:
            self._message("{} is not a revolute, cylindrical or slider joint".format(joint.Label))
            return
        c = self.couple
        slot = 0 if c.Driver is None or c.Driver == joint else 1
        if slot == 1 and c.Driver == joint:
            return
        self._loading = True
        self.joint_cb[slot].setCurrentIndex(self.joints.index(joint) + 1)
        if radius:
            self.size_sb[slot].setValue(radius)
        self._loading = False
        self._write()
        self._on_joint_changed()

    # -- dialog ----------------------------------------------------------

    def getStandardButtons(self):
        return QtGui.QDialogButtonBox.Ok | QtGui.QDialogButtonBox.Cancel

    def _cleanup(self):
        try:
            Gui.Selection.removeObserver(self)
        except Exception:
            pass
        gui_observer.resume()

    def _close(self):
        Gui.Control.closeDialog()
        if Gui.ActiveDocument is not None and Gui.ActiveDocument.getInEdit() is not None:
            Gui.ActiveDocument.resetEdit()

    def accept(self):
        self._write()
        if not self._ready():
            QtGui.QMessageBox.warning(self.form, "Simple Assembly",
                                      "Choose a driver and a driven joint with non-zero sizes.")
            return False
        solver.solve(self.assembly)
        self.doc.recompute()
        self._cleanup()
        self.doc.commitTransaction()
        self._close()
        return True

    def reject(self):
        self._cleanup()
        self.doc.abortTransaction()
        self.doc.recompute()
        self._close()
        return True
