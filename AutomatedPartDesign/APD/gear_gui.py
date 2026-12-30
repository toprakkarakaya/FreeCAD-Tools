"""Gear tools: gear panel (layers, hub, bore) and mesh panel (generate the meshing gear)."""

import math

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

from . import gear as G
from . import icon, params
from .flush_pocket_gui import _spin

LAYER_FIELDS = [
    # key, label, widget args (min, max, step, decimals, suffix)
    ("module", "Module", (0.05, 100, 0.25, 3, " mm")),
    ("pressure_angle", "Pressure angle", (5, 45, 1, 2, " °")),
    ("helix_angle", "Helix angle", (0, 59, 1, 2, " °")),
    ("width", "Width", (0.1, 10000, 1, 3, " mm")),
    ("gap", "Gap below", (0, 10000, 0.5, 3, " mm")),
    ("clearance", "Root clearance", (0, 1, 0.05, 3, " × m")),
    ("backlash", "Backlash", (0, 5, 0.05, 3, " mm")),
    ("rotation", "Rotation", (-360, 360, 1, 2, " °")),
    ("worm_diameter", "Worm pitch Ø", (0.5, 10000, 1, 3, " mm")),
]


def _form_row(form, label, widget):
    lab = QtGui.QLabel(label)
    form.addRow(lab, widget)
    return lab


def _hub_widgets(form):
    """Widgets for G.PROPERTIES, keyed by property name."""
    widgets = {}
    for kind, name, group, tip, default in G.PROPERTIES:
        if kind == "App::PropertyEnumeration":
            w = QtGui.QComboBox()
            w.addItems(list(default))
        elif kind == "App::PropertyBool":
            w = QtGui.QCheckBox()
        elif kind == "App::PropertyIntegerConstraint":
            w = QtGui.QSpinBox()
            w.setRange(default[1], default[2])
        else:
            w = _spin(0, 1000, 0.1)
        w.setToolTip(tip)
        label = "".join(" " + c.lower() if c.isupper() and i else c for i, c in enumerate(name))
        widgets[name] = (w, _form_row(form, label.capitalize(), w))
    return widgets


def _get(w):
    if isinstance(w, QtGui.QComboBox):
        return w.currentText()
    if isinstance(w, QtGui.QCheckBox):
        return w.isChecked()
    return w.value()


def _set(w, v):
    w.blockSignals(True)
    if isinstance(w, QtGui.QComboBox):
        w.setCurrentIndex(max(0, w.findText(str(v))))
    elif isinstance(w, QtGui.QCheckBox):
        w.setChecked(bool(v))
    else:
        w.setValue(G.value(v))
    w.blockSignals(False)


def _connect(w, slot):
    if isinstance(w, QtGui.QComboBox):
        w.currentIndexChanged.connect(slot)
    elif isinstance(w, QtGui.QCheckBox):
        w.toggled.connect(slot)
    else:
        w.valueChanged.connect(slot)


class _LivePanel:
    """Changes are applied to the document right away (in one transaction) so the 3D view
    is the preview; Cancel undoes them."""

    def _start(self, doc, name):
        self.doc = doc
        self.doc.openTransaction(name)
        self.timer = QtCore.QTimer()
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._apply)

    def _changed(self, *_):
        self.timer.start(250)

    def _error(self, text):
        self.status.setText("<span style='color:#c0392b'>%s</span>" % text if text else "")

    def _finish(self, ok):
        self.timer.stop()
        if ok:
            self.doc.commitTransaction()
        else:
            self.doc.abortTransaction()
            self.doc.recompute()
        Gui.Control.closeDialog()
        return True


class GearTaskPanel(_LivePanel):
    """Creates a gear (gear=None) or edits one."""

    def __init__(self, gear=None):
        self._start(gear.Document if gear else App.ActiveDocument, "Edit gear" if gear else "Gear")
        self.new = gear is None
        if gear is None:
            p = params()
            layer = G.default_layer(p.GetString("GearKind", "Spur") or "Spur")
            layer["module"] = p.GetFloat("GearModule", 1.0)
            gear = G.make_gear(self.doc, [layer])
        self.gear = gear
        self.layers = G.layers(gear)
        self._build_ui()
        self._fill_list(0)
        for name, (w, _) in self.hub.items():
            _set(w, getattr(gear, name))
        self._show_hub()
        self._apply()

    # ------------------------------------------------------------- UI
    def _build_ui(self):
        form = QtGui.QWidget()
        form.setWindowTitle("Gear" if self.new else "Edit gear")
        form.setWindowIcon(QtGui.QIcon(icon("APD_Gear.svg")))
        lay = QtGui.QVBoxLayout(form)

        box = QtGui.QGroupBox("Layers (bottom first)")
        bl = QtGui.QVBoxLayout(box)
        self.list = QtGui.QListWidget()
        self.list.setMaximumHeight(110)
        self.list.currentRowChanged.connect(self._select)
        bl.addWidget(self.list)
        row = QtGui.QHBoxLayout()
        for text, slot, tip in (("Add", self._add, "Add a layer on top (copy of the selected one)"),
                                ("Remove", self._remove, "Remove the selected layer"),
                                ("Up", lambda: self._move(1), "Move the selected layer up"),
                                ("Down", lambda: self._move(-1), "Move the selected layer down")):
            b = QtGui.QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            row.addWidget(b)
        bl.addLayout(row)
        lay.addWidget(box)

        lbox = QtGui.QGroupBox("Selected layer")
        lf = QtGui.QFormLayout(lbox)
        self.kind = QtGui.QComboBox()
        self.kind.addItems(list(G.KINDS))
        _form_row(lf, "Kind", self.kind)
        self.teeth = QtGui.QSpinBox()
        self.teeth.setRange(1, 10000)
        self.teeth_label = _form_row(lf, "Teeth", self.teeth)
        self.fields, self.field_labels = {}, {}
        for key, label, args in LAYER_FIELDS:
            w = _spin(*args[:3], decimals=args[3], suffix=args[4])
            self.field_labels[key] = _form_row(lf, label, w)
            self.fields[key] = w
            if key == "module":  # circular pitch next to the module
                self.pitch = _spin(0.15, 400, 0.5, 3, " mm")
                self.pitch.setToolTip("Circular pitch = π × module")
                _form_row(lf, "Circular pitch", self.pitch)
        self.fields["clearance"].setToolTip("Root clearance factor: dedendum = (1 + this) × module")
        self.fields["backlash"].setToolTip("Tooth thinning on the pitch circle (each gear)")
        self.fields["rotation"].setToolTip("Turns the teeth of this layer about the axis")
        self.fields["gap"].setToolTip("Space below this layer (spacer between layers)")
        self.hand = QtGui.QComboBox()
        self.hand.addItems(list(G.HANDS))
        self.hand_label = _form_row(lf, "Hand", self.hand)
        self.layer_info = QtGui.QLabel()
        self.layer_info.setWordWrap(True)
        lf.addRow(self.layer_info)
        lay.addWidget(lbox)

        hbox = QtGui.QGroupBox("Hub, bore, set screws")
        hf = QtGui.QFormLayout(hbox)
        self.hub = _hub_widgets(hf)
        lay.addWidget(hbox)

        self.mesh_box = QtGui.QGroupBox("Meshes with")
        mf = QtGui.QFormLayout(self.mesh_box)
        self.mesh_label = QtGui.QLabel()
        self.mesh_label.setWordWrap(True)
        mf.addRow(self.mesh_label)
        self.own_layer = QtGui.QSpinBox()
        self.own_layer.setToolTip("Which of this gear's layers meshes (1 = bottom)")
        self.mate_angle = _spin(-360, 360, 5, 2, " °")
        self.mate_angle.setToolTip("Where around the other gear this one sits")
        _form_row(mf, "Own layer", self.own_layer)
        _form_row(mf, "Position angle", self.mate_angle)
        lay.addWidget(self.mesh_box)
        if self.gear.MateOf is not None:
            self.mesh_label.setText("<b>%s</b>, layer %d" % (self.gear.MateOf.Label, self.gear.MateLayer + 1))
            _set(self.own_layer, self.gear.OwnLayer + 1)
            _set(self.mate_angle, self.gear.MateAngle)
        else:
            self.mesh_box.hide()

        self.make_body = QtGui.QCheckBox("Make PartDesign Body")
        self.make_body.setToolTip("Use the gear as base feature of a Body for further PartDesign "
                                  "features (pockets, fillets...). Move the Body to place it")
        if G.body_of(self.gear) is not None:
            self.make_body.setChecked(True)
            self.make_body.setEnabled(False)
        else:
            self.make_body.setChecked(self.new and params().GetBool("GearMakeBody", False))
        lay.addWidget(self.make_body)
        self.status = QtGui.QLabel()
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        lay.addStretch()

        self.kind.currentIndexChanged.connect(self._kind_changed)
        self.teeth.valueChanged.connect(self._layer_edited)
        self.hand.currentIndexChanged.connect(self._layer_edited)
        for key, w in self.fields.items():
            w.valueChanged.connect(self._layer_edited)
        self.pitch.valueChanged.connect(self._pitch_edited)
        for name, (w, _) in self.hub.items():
            _connect(w, self._hub_edited)
        self.own_layer.valueChanged.connect(self._changed)
        self.mate_angle.valueChanged.connect(self._changed)
        self.form = form

    # ----------------------------------------------------- layer list
    def _fill_list(self, row):
        self.list.blockSignals(True)
        self.list.clear()
        for i, layer in enumerate(self.layers):
            d = G.dims(layer)
            what = "%d start%s" % (layer["teeth"], "s" * (layer["teeth"] > 1)) \
                if layer["kind"] == "Worm" else "%d teeth" % layer["teeth"]
            self.list.addItem("%d. %s, %s, m%g, Ø%.2f" % (
                i + 1, layer["kind"], what, layer["module"], 2 * d["r"]))
        self.list.blockSignals(False)
        self.list.setCurrentRow(min(row, len(self.layers) - 1))
        self._select(self.list.currentRow())
        self.own_layer.setRange(1, len(self.layers))

    def _row(self):
        return max(0, self.list.currentRow())

    def _select(self, row):
        if row < 0:
            return
        layer = self.layers[row]
        _set(self.kind, layer["kind"])
        _set(self.teeth, layer["teeth"])
        _set(self.hand, layer["hand"])
        for key, w in self.fields.items():
            _set(w, layer[key])
        _set(self.pitch, math.pi * layer["module"])
        self._show_layer()

    def _show_layer(self):
        layer = self.layers[self._row()]
        k = layer["kind"]
        worm = k == "Worm"
        self.teeth_label.setText("Starts" if worm else "Teeth")
        self.teeth.setMinimum(1 if worm else 4)
        self.field_labels["width"].setText("Length" if worm else "Width")
        self.field_labels["module"].setText("Module (axial)" if k in ("Worm", "Worm wheel") else "Module")
        for key, show in (("helix_angle", k in ("Helical", "Double helical", "Worm wheel")),
                          ("worm_diameter", worm)):
            self.fields[key].setVisible(show)
            self.field_labels[key].setVisible(show)
        self.hand.setVisible(k != "Spur")
        self.hand_label.setVisible(k != "Spur")
        d = G.dims(layer)
        text = "Pitch Ø%.3f, tip Ø%.3f, root Ø%.3f mm" % (2 * d["r"], 2 * d["ra"], 2 * d["rf"])
        if worm:
            text += "<br>Lead %.3f mm, lead angle %.2f°" % (d["lead"], G.lead_angle(layer))
        elif layer["teeth"] < G.min_teeth(layer):
            text += ("<br><span style='color:#d35400'>Below %d teeth the mating tips may touch "
                     "the roots (no undercut is cut)</span>" % G.min_teeth(layer))
        self.layer_info.setText(text)

    def _store(self):
        layer = self.layers[self._row()]
        layer["kind"] = self.kind.currentText()
        layer["teeth"] = self.teeth.value()
        layer["hand"] = self.hand.currentText()
        for key, w in self.fields.items():
            layer[key] = w.value()

    def _kind_changed(self, *_):
        row = self._row()
        new = G.default_layer(self.kind.currentText())
        old = self.layers[row]
        for k in ("module", "pressure_angle", "clearance", "backlash", "gap", "hand"):
            new[k] = old[k]
        if new["kind"] in ("Helical", "Double helical") and old["helix_angle"]:
            new["helix_angle"] = old["helix_angle"]
        if new["kind"] != "Worm" and old["kind"] != "Worm":
            new["teeth"], new["width"] = old["teeth"], old["width"]
        self.layers[row] = new
        self._fill_list(row)
        self._changed()

    def _layer_edited(self, *_):
        self._store()
        _set(self.pitch, math.pi * self.fields["module"].value())
        self._fill_list(self._row())
        self._changed()

    def _pitch_edited(self, value):
        _set(self.fields["module"], value / math.pi)
        self._layer_edited()

    def _add(self):
        row = self._row()
        layer = dict(self.layers[row])
        layer["gap"] = 0.0
        self.layers.insert(row + 1, layer)
        self._fill_list(row + 1)
        self._changed()

    def _remove(self):
        if len(self.layers) > 1:
            del self.layers[self._row()]
            self._fill_list(self._row())
            self._changed()

    def _move(self, step):
        row = self._row()
        new = row + step
        if 0 <= new < len(self.layers):
            self.layers[row], self.layers[new] = self.layers[new], self.layers[row]
            self._fill_list(new)
            self._changed()

    # ------------------------------------------------------- hub
    def _show_hub(self):
        h = {name: _get(w) for name, (w, _) in self.hub.items()}
        hub, bore = h["Hub"] != "None", h["BoreShape"]
        screws = hub and h["SetScrews"] > 0
        split = h["SplitBore"]
        b2 = h["Bore2Shape"]
        show = {"HubDiameter": hub, "HubLength": hub, "EdgeChamfer": hub,
                "Bore2From": split, "Bore2Length": split, "Bore2Shape": split,
                "Bore2Diameter": split and b2 != "None",
                "Bore2FlatDistance": split and b2 in ("D-Flat", "Double-D"),
                "Bore2KeyWidth": split and b2 in ("Keyway", "Key"),
                "Bore2KeyDepth": split and b2 in ("Keyway", "Key"),
                "BoreDiameter": bore != "None",
                "BoreClearance": bore != "None" or split and b2 != "None",
                "BoreChamfer": bore != "None" or split and b2 != "None", "FlatDistance": bore in ("D-Flat", "Double-D"),
                "KeyWidth": bore in ("Keyway", "Key"), "KeyDepth": bore in ("Keyway", "Key"),
                "SetScrews": hub, "SetScrewDiameter": screws, "NutTrap": screws,
                "NutWidth": screws and h["NutTrap"], "NutThickness": screws and h["NutTrap"]}
        for name, (w, label) in self.hub.items():
            w.setVisible(show.get(name, True))
            label.setVisible(show.get(name, True))

    def _hub_edited(self, *_):
        self._show_hub()
        self._changed()

    # ------------------------------------------------------- apply
    def _apply(self):
        g = self.gear
        try:
            for layer in self.layers:
                G.check_layer(layer)
            G.set_layers(g, self.layers)
            for name, (w, _) in self.hub.items():
                setattr(g, name, _get(w))
            if g.MateOf is not None:
                g.OwnLayer = self.own_layer.value() - 1
                g.MateAngle = self.mate_angle.value()
            G.update_network(g)
            self.doc.recompute()
            if not g.isValid():
                raise G.GearError(g.getStatusString())
            self._error("")
        except Exception as e:
            self._error(str(e))
            return False
        self.layers = G.layers(g)  # the mate may have set module/helix/hand
        self._fill_list(self._row())
        return True

    def accept(self):
        if not self._apply():
            return False
        if self.make_body.isChecked() and G.body_of(self.gear) is None:
            G.make_body(self.gear)
            self.doc.recompute()
        if self.new:
            p = params()
            p.SetString("GearKind", self.layers[0]["kind"])
            p.SetFloat("GearModule", self.layers[0]["module"])
            p.SetBool("GearMakeBody", self.make_body.isChecked())
        return self._finish(True)

    def reject(self):
        return self._finish(False)


class MeshTaskPanel(_LivePanel):
    """Generates the gear, rack, worm or worm wheel meshing with a layer of `source`."""

    def __init__(self, source):
        self._start(source.Document, "Mesh gear")
        self.source = source
        self.mate = None
        self.layers = G.layers(source)
        self._build_ui()
        self._source_layer_changed()

    def _build_ui(self):
        form = QtGui.QWidget()
        form.setWindowTitle("Mesh gear")
        form.setWindowIcon(QtGui.QIcon(icon("APD_GearMesh.svg")))
        lay = QtGui.QVBoxLayout(form)
        box = QtGui.QGroupBox("Mesh with")
        f = QtGui.QFormLayout(box)
        f.addRow(QtGui.QLabel("<b>%s</b>" % self.source.Label))
        self.src_layer = QtGui.QComboBox()
        for i, layer in enumerate(self.layers):
            self.src_layer.addItem("%d. %s, %d teeth, m%g" % (i + 1, layer["kind"], layer["teeth"], layer["module"]))
        self.src_layer.setCurrentIndex(len(self.layers) - 1)
        _form_row(f, "Layer", self.src_layer)
        self.what = QtGui.QComboBox()
        _form_row(f, "Generate", self.what)
        lay.addWidget(box)

        box = QtGui.QGroupBox("Size")
        f = QtGui.QFormLayout(box)
        self.mode = QtGui.QComboBox()
        self.mode.addItems(["Teeth", "Ratio", "Center distance"])
        self.mode.setToolTip("What you give; the other values are worked out")
        _form_row(f, "Size by", self.mode)
        self.teeth = QtGui.QSpinBox()
        self.teeth.setRange(1, 10000)
        self.teeth_label = _form_row(f, "Teeth", self.teeth)
        self.ratio = _spin(0.01, 1000, 0.1, 4, "")
        self.ratio.setToolTip("Teeth of the new gear / teeth of this layer (output speed down by this)")
        self.ratio_label = _form_row(f, "Ratio", self.ratio)
        self.distance = _spin(0.1, 100000, 1, 3, " mm")
        self.distance.setToolTip("Distance between the shafts")
        self.distance_label = _form_row(f, "Center distance", self.distance)
        self.fit = QtGui.QCheckBox("Fit exactly by changing the helix angle (both gears)")
        f.addRow(self.fit)
        lay.addWidget(box)

        box = QtGui.QGroupBox("Position")
        f = QtGui.QFormLayout(box)
        self.angle = _spin(-360, 360, 15, 2, " °")
        self.angle.setToolTip("Where around this gear the new one sits (0 = +X of the gear)")
        _form_row(f, "Angle", self.angle)
        self.offset = _spin(-10000, 10000, 5, 3, " mm")
        self.offset.setToolTip("Slide the rack along its length (whole pitches)")
        self.offset_label = _form_row(f, "Rack offset", self.offset)
        self.height = _spin(0.5, 1000, 1, 3, " mm")
        self.height.setValue(4.0)
        self.height.setToolTip("Rack body thickness below the tooth roots")
        self.height_label = _form_row(f, "Rack height", self.height)
        lay.addWidget(box)

        self.make_body = QtGui.QCheckBox("Make PartDesign Body")
        self.make_body.setChecked(params().GetBool("GearMakeBody", False))
        lay.addWidget(self.make_body)
        self.result = QtGui.QLabel()
        self.result.setWordWrap(True)
        lay.addWidget(self.result)
        self.status = self.result
        help_label = QtGui.QLabel(
            "The new gear gets this layer's module, pressure angle and helix angle (opposite "
            "hand), and follows this gear when it moves. Double-click it afterwards to add layers "
            "on it, then mesh further gears with those for a gear train.")
        help_label.setWordWrap(True)
        lay.addWidget(help_label)
        lay.addStretch()

        self.src_layer.currentIndexChanged.connect(self._source_layer_changed)
        self.what.currentIndexChanged.connect(self._mode_changed)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        for w in (self.teeth, self.ratio, self.distance, self.angle, self.offset, self.height):
            w.valueChanged.connect(self._changed)
        self.fit.toggled.connect(self._changed)
        self.form = form

    def _layer(self):
        return self.layers[self.src_layer.currentIndex()]

    def _source_layer_changed(self, *_):
        kind = self._layer()["kind"]
        self.what.blockSignals(True)
        self.what.clear()
        if kind in ("Worm", "Worm wheel"):
            self.what.addItem(G.mate_kind(kind))
        else:
            self.what.addItems(["Gear", "Rack"])
        self.what.blockSignals(False)
        z = self._layer()["teeth"]
        _set(self.teeth, 1 if kind == "Worm wheel" else 30 if kind == "Worm" else z)
        _set(self.ratio, 1.0)
        self._mode_changed()

    def _mode_changed(self, *_):
        rack = self.what.currentText() == "Rack"
        mode = self.mode.currentText()
        helical = self._layer()["kind"] in ("Helical", "Double helical")
        self.mode.setEnabled(not rack)
        for w, label, show in ((self.ratio, self.ratio_label, not rack),
                               (self.distance, self.distance_label, not rack),
                               (self.offset, self.offset_label, rack),
                               (self.height, self.height_label, rack)):
            w.setVisible(show)
            label.setVisible(show)
        self.teeth.setEnabled(rack or mode == "Teeth" or (
            mode == "Center distance" and self._layer()["kind"] == "Worm wheel"))
        self.ratio.setEnabled(mode == "Ratio")
        self.distance.setEnabled(mode == "Center distance")
        self.fit.setVisible(not rack and helical and mode == "Center distance")
        self.teeth_label.setText("Starts" if self.what.currentText() == "Worm" else "Teeth")
        self._changed()

    def _teeth(self):
        """Teeth of the new gear from the chosen size mode (and helix angle to fit, or None)."""
        src = self._layer()
        z1, mode = src["teeth"], self.mode.currentText()
        if self.what.currentText() == "Rack" or mode == "Teeth":
            return self.teeth.value(), None
        if mode == "Ratio":
            if src["kind"] == "Worm":  # wheel teeth = ratio x starts
                return max(4, round(self.ratio.value() * z1)), None
            if src["kind"] == "Worm wheel":
                return max(1, round(z1 / self.ratio.value())), None
            return max(4, round(self.ratio.value() * z1)), None
        a = self.distance.value()
        d = G.dims(src)
        if src["kind"] == "Worm":
            return max(4, round(2 * (a - d["r"]) / src["module"])), None
        if src["kind"] == "Worm wheel":
            return self.teeth.value(), None  # the worm diameter sets the distance
        z2 = max(4, round(2 * a / d["mt"] - z1))
        if not self.fit.isHidden() and self.fit.isChecked():
            c = src["module"] * (z1 + z2) / (2 * a)
            if not 0.5 < c <= 1:
                raise G.GearError("Cannot fit %.3f mm with a helix angle below 60°" % a)
            return z2, math.degrees(math.acos(c))
        return z2, None

    def _apply(self):
        doc = self.doc
        try:
            if self.mate is not None:
                body = G.body_of(self.mate)
                doc.removeObject(self.mate.Name)
                if body is not None:
                    doc.removeObject(body.Name)
                self.mate = None
            teeth, beta = self._teeth()
            index = self.src_layer.currentIndex()
            if beta is not None:
                self.layers[index]["helix_angle"] = beta
                G.set_layers(self.source, self.layers)
            what = self.what.currentText()
            extra = {}
            if what == "Rack":
                extra = {"offset": self.offset.value(), "height": self.height.value()}
            else:
                extra = {k: getattr(self.source, k) for k in G.HUB_KEYS}
            self.mate = G.make_mate(self.source, index, "Rack" if what == "Rack" else "Gear",
                                    self.angle.value(), teeth, **extra)
            G.update_network(self.source)
            doc.recompute()
            if not self.mate.isValid():
                raise G.GearError(self.mate.getStatusString())
        except Exception as e:
            self.result.setText("<span style='color:#c0392b'>%s</span>" % e)
            return False
        src = self.layers[index]
        if what == "Rack":
            text = "Rack: %d teeth, %.2f mm long" % (teeth, teeth * G.dims(src)["pitch"])
        else:
            dst = G.layers(self.mate)[0]
            ratio = dst["teeth"] / src["teeth"]
            text = "<b>%d %s</b>, ratio 1 : %.4g, center distance %.3f mm" % (
                teeth, "starts" if dst["kind"] == "Worm" else "teeth", ratio,
                G.center_distance(src, dst))
            if beta is not None:
                text += "<br>Helix angle set to %.3f°" % beta
            if dst["kind"] not in ("Worm",) and teeth < G.min_teeth(dst):
                text += "<br><span style='color:#d35400'>Below %d teeth the tips may touch the roots</span>" % G.min_teeth(dst)
        self.result.setText(text)
        return True

    def accept(self):
        if not self._apply():
            return False
        if self.make_body.isChecked():
            G.make_body(self.mate)
            self.doc.recompute()
        params().SetBool("GearMakeBody", self.make_body.isChecked())
        return self._finish(True)

    def reject(self):
        return self._finish(False)


def _selected_gear():
    for sel in Gui.Selection.getSelection():
        g = G.gear_of(sel)
        if g is not None:
            return g
    return None


class CommandGear:
    def GetResources(self):
        return {"Pixmap": icon("APD_Gear.svg"), "MenuText": "Gear",
                "ToolTip": ("Create a gear: spur, helical, double helical, worm or worm wheel "
                            "layers stacked on one shaft, with hub, bore, set screws and nut "
                            "traps. With a gear selected, edits it (double-click does the same)")}

    def Activated(self):
        if Gui.Control.activeDialog():
            App.Console.PrintWarning("Close the open task dialog first\n")
            return
        g = _selected_gear()
        Gui.Control.showDialog(GearTaskPanel(g if g is not None and G.is_gear(g) else None))

    def IsActive(self):
        return App.ActiveDocument is not None


class CommandGearMesh:
    def GetResources(self):
        return {"Pixmap": icon("APD_GearMesh.svg"), "MenuText": "Mesh gear",
                "ToolTip": ("Select a gear, then generate the gear, rack, worm or worm wheel that "
                            "meshes with one of its layers, sized by teeth, ratio or center "
                            "distance and placed around it")}

    def Activated(self):
        if Gui.Control.activeDialog():
            App.Console.PrintWarning("Close the open task dialog first\n")
            return
        g = _selected_gear()
        if g is None or not G.is_gear(g):
            QtGui.QMessageBox.information(Gui.getMainWindow(), "Mesh gear",
                                          "Select a gear (or its Body) first.")
            return
        Gui.Selection.clearSelection()
        Gui.Control.showDialog(MeshTaskPanel(g))

    def IsActive(self):
        return App.ActiveDocument is not None


Gui.addCommand("APD_Gear", CommandGear())
Gui.addCommand("APD_GearMesh", CommandGearMesh())
