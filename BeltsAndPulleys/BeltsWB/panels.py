"""Task panel editing the properties of a belt or pulley, with live preview."""

import re

import FreeCADGui as Gui
from PySide import QtCore, QtGui

from . import belt, pulley
from .feature import value

# (document name, object name) of objects just created by a command: their panel
# commits or aborts the creation transaction instead of opening its own
NEW = set()

SUFFIX = {"App::PropertyLength": " mm", "App::PropertyAngle": " °"}
RANGES = {"Prestretch": (0.0, 50.0, " %"), "FlankAngle": (0.0, 45.0, " °")}


def edit_new(obj):
    NEW.add((obj.Document.Name, obj.Name))
    Gui.ActiveDocument.setEdit(obj, 0)


def label(name):
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name)


class PropertyPanel:
    def __init__(self, obj):
        self.obj = obj
        self.doc = obj.Document
        module = belt if belt.is_belt(obj) else pulley
        key = (self.doc.Name, obj.Name)
        self.new = key in NEW
        NEW.discard(key)
        if not self.new:
            self.doc.openTransaction("Edit %s" % obj.Label)
        limits = {p[1]: p[4] for p in module.PROPERTIES if isinstance(p[4], tuple)}

        self.form = QtGui.QWidget()
        self.form.setWindowTitle(obj.Label)
        self.form.setWindowIcon(QtGui.QIcon(obj.ViewObject.Proxy.getIcon()))
        layout = QtGui.QVBoxLayout(self.form)
        self.rows, self.groups = {}, []
        for title, names in module.PANEL:
            box = QtGui.QGroupBox(title)
            form = QtGui.QFormLayout(box)
            for name in names:
                widget = self._widget(name, limits.get(name))
                caption = QtGui.QLabel(label(name))
                tip = obj.getDocumentationOfProperty(name)
                caption.setToolTip(tip)
                widget.setToolTip(tip)
                form.addRow(caption, widget)
                self.rows[name] = (caption, widget)
            layout.addWidget(box)
            self.groups.append((box, names))
        self.as_body = None
        if module is pulley:
            self.as_body = QtGui.QCheckBox("Make it a PartDesign body")
            self.as_body.setToolTip("Put the pulley in a PartDesign Body as its base feature, so "
                                    "you can attach sketches to it and add pockets, fillets, "
                                    "chamfers...; they follow when the pulley is edited. Move "
                                    "the body to place it.")
            body = pulley.body_of(obj)
            if body:
                self.as_body.setChecked(True)
                self.as_body.setEnabled(False)
                self.as_body.setText("Base of PartDesign body '%s'" % body.Label)
            else:
                self.as_body.setChecked(self.new and pulley.make_body_default())
            layout.addWidget(self.as_body)
        self.status = QtGui.QLabel()
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color: #c0392b")
        layout.addWidget(self.status)
        layout.addStretch()

        self.updating = False
        self.timer = QtCore.QTimer()
        self.timer.setSingleShot(True)
        self.timer.setInterval(350)
        self.timer.timeout.connect(self.recompute)
        self.refresh()

    # ------------------------------------------------------------ widgets

    def _widget(self, name, limits):
        obj = self.obj
        kind = obj.getTypeIdOfProperty(name)
        if "ReadOnly" in obj.getEditorMode(name):
            return QtGui.QLabel()
        if kind == "App::PropertyEnumeration":
            w = QtGui.QComboBox()
            w.addItems(obj.getEnumerationsOfProperty(name))
            w.currentIndexChanged.connect(lambda i, n=name, w=w: self.set(n, w.itemText(i)))
        elif kind == "App::PropertyBool":
            w = QtGui.QCheckBox()
            w.toggled.connect(lambda v, n=name: self.set(n, v))
        elif kind.startswith("App::PropertyInteger"):
            w = QtGui.QSpinBox()
            lo, hi = limits[1:3] if limits else (0, 100000)
            w.setRange(lo, hi)
            w.valueChanged.connect(lambda v, n=name: self.set(n, v))
        else:
            w = QtGui.QDoubleSpinBox()
            lo, hi, suffix = RANGES.get(name, (0.0, 100000.0, SUFFIX.get(kind, "")))
            w.setRange(lo, hi)
            w.setDecimals(3)
            w.setSingleStep(0.1)
            w.setSuffix(suffix)
            w.valueChanged.connect(lambda v, n=name: self.set(n, v))
        return w

    def set(self, name, val):
        if self.updating:
            return
        setattr(self.obj, name, val)
        self.refresh()  # a new profile fills in dimensions, Layout changes visibility
        self.timer.start()

    def refresh(self):
        obj = self.obj
        self.updating = True
        try:
            for name, (caption, w) in self.rows.items():
                val = obj.getPropertyByName(name)
                if isinstance(w, QtGui.QLabel):
                    w.setText(getattr(val, "UserString", None) or
                              ("%g" % val if isinstance(val, float) else str(val)))
                elif isinstance(w, QtGui.QComboBox):
                    w.setCurrentIndex(max(w.findText(val), 0))
                elif isinstance(w, QtGui.QCheckBox):
                    w.setChecked(bool(val))
                elif isinstance(w, QtGui.QSpinBox):
                    w.setValue(int(val))
                else:
                    w.setValue(value(val))
                shown = "Hidden" not in obj.getEditorMode(name)
                caption.setVisible(shown)
                w.setVisible(shown)
            for box, names in self.groups:
                box.setVisible(any("Hidden" not in obj.getEditorMode(n) for n in names))
        finally:
            self.updating = False
        error = getattr(obj.Proxy, "last_error", "") if "Invalid" in obj.State else ""
        self.status.setText(error)
        self.status.setVisible(bool(error))

    # ------------------------------------------------------------ task dialog

    def recompute(self):
        self.doc.recompute()
        self.refresh()

    def getStandardButtons(self):
        return QtGui.QDialogButtonBox.Ok | QtGui.QDialogButtonBox.Cancel

    def accept(self):
        if self.timer.isActive():
            self.timer.stop()
            self.doc.recompute()
        if self.as_body is not None and self.as_body.isEnabled():
            if self.new:
                pulley.set_make_body_default(self.as_body.isChecked())
            if self.as_body.isChecked():
                body = pulley.make_body(self.obj)
                self.doc.recompute()
                try:
                    Gui.ActiveDocument.ActiveView.setActiveObject("pdbody", body)
                except Exception:
                    pass  # no 3D view: the body just is not active
        self.doc.commitTransaction()
        Gui.ActiveDocument.resetEdit()
        return True

    def reject(self):
        self.timer.stop()
        # abort before resetEdit: leaving edit mode commits the pending transaction
        self.doc.abortTransaction()
        Gui.ActiveDocument.resetEdit()
        self.doc.recompute()
        return True
