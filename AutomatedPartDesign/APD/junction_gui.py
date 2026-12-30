"""Junction tool: task panel, view provider and commands."""

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

from . import icon, params
from . import junction as J
from .flush_pocket_gui import _spin
from .profile_manager import open_manager

SYNTHETIC_CATEGORY = "(This junction)"

PROFILE_SCHEMA = {
    "title": "Junction Profiles",
    "icon": "APD_JunctionProfiles.svg",
    "columns": (
        ("category", "Category", "text"),
        ("name", "Name", "text"),
        ("shape", "Socket", J.SHAPE_LABELS),
        ("size", "Size / Width (mm)", "number"),
        ("height", "Height (mm)", "number"),
        ("outer", "Outside", J.SHAPE_LABELS),
        ("wall", "Wall (mm)", "number"),
        ("stop", "Stop (mm)", "number"),
        ("length", "Length (mm)", "number"),
        ("lip", "Stop lip (mm)", "number"),
    ),
    "rectangle_only": ("height",),
    "new": {"name": "New", "size": 20.0, "height": 0.0, "outer": "circle", "wall": 2.5,
            "stop": 15.0, "length": 30.0, "lip": 1.5},
    "hint": (
        "Socket is the shape of the inserted pipe/rod; Size is its diameter (circle), side "
        "(square) or width (rectangle), Height only applies to rectangles. Outside is the "
        "shape of the outer wall, independent of the socket. Wall is the wall thickness "
        "around the socket, Stop how deep the pipe/rod goes in from the tip, Length the "
        "distance from the junction center to the tip. Stop lip (hollow junctions) is the "
        "shoulder the pipe stops against: the passage to the center is the socket shrunk "
        "by it on every side, 0 = no stop lip (solid junctions ignore it). Enter nominal sizes; adjust them per junction "
        "with the clearance and offsets in the tool."
    ),
    "load": J.load_profiles,
    "save": J.store_profiles,
    "defaults": J.default_profiles,
    "validate": J.validate_profile,
}


def _bare(profile):
    return {k: v for k, v in profile.items() if k != "rotate"}


class JunctionTaskPanel:
    """Creates a junction, or edits one (obj). Changes recompute live; Cancel undoes them."""

    def __init__(self, obj=None, editing=False):
        self.editing = editing
        self.doc = obj.Document if obj else App.ActiveDocument
        self.doc.openTransaction("Edit Junction" if obj else "Junction")
        self.synthetic = []  # profiles stored in the part that match no library profile
        self.origin = {}  # synthetic name -> (category, name) stored in the part
        self._load_library()
        spec = J.read_spec(obj) if obj else self._default_spec()
        if obj:
            self._add_synthetic(spec)
        self._build_ui()
        self._load(spec)
        self.obj = obj or J.make_junction(self.doc, self.spec())
        if not obj:
            ViewProviderJunction(self.obj.ViewObject)
        body = J.body_of(self.obj)
        if body:
            self.as_body.setChecked(True)
            self.as_body.setEnabled(False)
            self.as_body.setText("Base of PartDesign body '%s'" % body.Label)
        else:
            self.as_body.setChecked(not obj and params().GetBool("JunctionMakeBody", True))
        self.timer = QtCore.QTimer()
        self.timer.setSingleShot(True)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self._apply)
        self._apply()

    # ------------------------------------------------------------- profiles

    def _load_library(self):
        self.profiles = (J.load_profiles() or J.default_profiles()) + self.synthetic

    def _default_spec(self):
        p = params()
        want = (p.GetString("JunctionCategory", ""), p.GetString("JunctionProfile", ""))
        prof = next((q for q in self.profiles if (q["category"], q["name"]) == want), self.profiles[0])
        names = dict(J.PRESETS)["L corner (elbow)"].split()
        return {"mode": p.GetString("JunctionMode", "Hollow"),
                "clearance": p.GetFloat("JunctionClearance", 0.0),
                "stop_lip": p.GetBool("JunctionStopLip", True),
                "center": p.GetBool("JunctionCenterZone", True),
                "ribs": p.GetBool("JunctionRibs", False),
                "rib_thickness": p.GetFloat("JunctionRibThickness", 2.0),
                "rib_end": p.GetFloat("JunctionRibEndDistance", 0.0),
                "offsets": {key: p.GetFloat("Junction%sOffset" % key.capitalize(), 0.0)
                            for key, _ in J.OFFSETS},
                "arms": [dict(prof, rotate=False) if a[0] in names else None for a in J.ARMS]}

    def _add_synthetic(self, spec):
        for a in spec["arms"]:
            if not a or self._find(a) is not None:
                continue
            p = dict(_bare(a), category=SYNTHETIC_CATEGORY)
            taken = {q["name"] for q in self.synthetic}
            base, n = p["name"], 2
            while p["name"] in taken:
                p["name"], n = "%s %d" % (base, n), n + 1
            self.synthetic.append(p)
            self.origin[p["name"]] = (a["category"], a["name"])
            self._load_library()

    def _find(self, profile):
        """Index of the profile with these values, preferring the same category and name."""
        def values(q):
            return {k: v for k, v in q.items() if k not in ("category", "name", "rotate")}

        p = _bare(profile)
        exact = next((i for i, q in enumerate(self.profiles) if q == p), None)
        if exact is not None:
            return exact
        return next((i for i, q in enumerate(self.profiles) if values(q) == values(p)), None)

    # ------------------------------------------------------------------ UI

    def _build_ui(self):
        form = QtGui.QWidget()
        form.setWindowTitle("Edit Junction" if self.editing else "Junction")
        form.setWindowIcon(QtGui.QIcon(icon("APD_Junction.svg")))
        layout = QtGui.QVBoxLayout(form)

        arms = QtGui.QGroupBox("Arms")
        grid = QtGui.QGridLayout(arms)
        self.preset = QtGui.QComboBox()
        self.preset.addItem("Custom")
        self.preset.addItems([name for name, _ in J.PRESETS])
        self.preset.activated.connect(self._on_preset)
        grid.addWidget(QtGui.QLabel("Junction"), 0, 0)
        grid.addWidget(self.preset, 0, 1, 1, 3)
        grid.addWidget(QtGui.QLabel("Type"), 1, 1)
        grid.addWidget(QtGui.QLabel("Size"), 1, 2)
        self.arm_checks, self.arm_cats, self.arm_sizes, self.arm_rotate = [], [], [], []
        for i, (label, *_axes) in enumerate(J.ARMS):
            check = QtGui.QCheckBox(label)
            cat = QtGui.QComboBox()
            size = QtGui.QComboBox()
            for combo in (cat, size):
                combo.setSizeAdjustPolicy(QtGui.QComboBox.AdjustToMinimumContentsLengthWithIcon)
                combo.setMinimumContentsLength(8)
            rotate = QtGui.QCheckBox("90°")
            rotate.setToolTip("Turn a rectangular socket/outside 90° around the arm")
            check.toggled.connect(self._on_arms)
            cat.currentIndexChanged.connect(lambda _i, k=i: self._on_category(k))
            size.currentIndexChanged.connect(self._schedule)
            rotate.toggled.connect(self._schedule)
            for col, w in enumerate((check, cat, size, rotate)):
                grid.addWidget(w, i + 2, col)
            self.arm_checks.append(check)
            self.arm_cats.append(cat)
            self.arm_sizes.append(size)
            self.arm_rotate.append(rotate)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 1)
        row = QtGui.QHBoxLayout()
        same = QtGui.QPushButton("Same profile for all arms")
        same.setToolTip("Give every arm the profile of the first ticked arm")
        same.clicked.connect(self._same_for_all)
        manage = QtGui.QPushButton(QtGui.QIcon(icon("APD_JunctionProfiles.svg")), "Manage profiles...")
        manage.clicked.connect(self._manage_profiles)
        row.addWidget(same)
        row.addWidget(manage)
        grid.addLayout(row, len(J.ARMS) + 2, 0, 1, 4)
        layout.addWidget(arms)

        inside = QtGui.QGroupBox("Inside")
        fl = QtGui.QFormLayout(inside)
        self.mode = QtGui.QComboBox()
        self.mode.addItem("Hollow: passages connect the pipes", "Hollow")
        self.mode.addItem("Solid: rods stop at the socket floor", "Solid")
        self.mode.currentIndexChanged.connect(self._on_lip)
        self.stop_lip = QtGui.QCheckBox("Stop lip")
        self.stop_lip.setToolTip("Hollow: pipes stop against a lip at the stop distance. Untick "
                                 "to make the passages as wide as the sockets (pipes can slide "
                                 "through). Profiles with stop lip 0 never get one.")
        self.stop_lip.toggled.connect(self._on_lip)
        fl.addRow("Mode", self.mode)
        fl.addRow("", self.stop_lip)
        layout.addWidget(inside)

        struct = QtGui.QGroupBox("Structure")
        sl = QtGui.QFormLayout(struct)
        self.center = QtGui.QCheckBox("Center zone")
        self.center.setToolTip("Fill the center where the arms meet. Untick to keep only the arm "
                               "sleeves (hold them together with ribs)")
        self.ribs = QtGui.QCheckBox("Ribs between arms")
        self.ribs.setToolTip("Triangular ribs between every two perpendicular arms, in the plane "
                             "of their axes, from the center out to both tips")
        self.rib_thickness = _spin(0.1, 1000, 0.5)
        self.rib_thickness.setValue(2.0)
        self.rib_thickness.setToolTip("Thickness of the ribs")
        self.center.toggled.connect(self._schedule)
        self.ribs.toggled.connect(self._on_ribs)
        self.rib_thickness.valueChanged.connect(self._schedule)
        self.rib_end = _spin(0, 10000, 0.5)
        self.rib_end.setToolTip("How far before the arm tips the ribs end (0 = at the tips)")
        self.rib_end.valueChanged.connect(self._schedule)
        sl.addRow("", self.center)
        sl.addRow("", self.ribs)
        sl.addRow("Rib thickness", self.rib_thickness)
        sl.addRow("Rib end distance from tips", self.rib_end)
        layout.addWidget(struct)

        self.as_body = QtGui.QCheckBox("Make it a PartDesign body")
        self.as_body.setToolTip("Put the junction in a PartDesign Body as its base feature, so "
                                "you can attach sketches to it and add pockets, fillets, "
                                "chamfers, flush pockets...; they follow when the junction is "
                                "edited. Move the body to place it.")
        layout.addWidget(self.as_body)

        offs = QtGui.QGroupBox("Offsets (added to every arm's profile)")
        ol = QtGui.QFormLayout(offs)
        self.clearance = _spin(-1000, 1000, 0.05)
        self.clearance.setToolTip("Added to the socket diameter/width/height "
                                  "(e.g. 0.2-0.4 for 3D printing)")
        ol.addRow("Clearance (socket size)", self.clearance)
        tips = {"wall": "Added to the wall thickness",
                "stop": "Added to the stop distance (socket depth)",
                "length": "Added to the length from the center to the arm tip",
                "lip": "Added to the stop lip (hollow junctions)"}
        self.offsets = {}
        for key, label in J.OFFSETS:
            spin = _spin(-1000, 1000, 0.5 if key in ("stop", "length") else 0.1)
            spin.setToolTip(tips[key] + "; negative values reduce it. Totals that go "
                            "negative are refused before the junction is generated.")
            ol.addRow(label, spin)
            self.offsets[key] = spin
        for spin in [self.clearance] + list(self.offsets.values()):
            spin.valueChanged.connect(self._schedule)
        layout.addWidget(offs)
        self.offsets["lip"].setToolTip("Added to the stop lip of arms whose profile has one; "
                                       "negative values reduce it, a total of 0 removes it. "
                                       "Negative totals are refused before the junction is "
                                       "generated.")

        self.result = QtGui.QLabel()
        self.result.setWordWrap(True)
        layout.addWidget(self.result)
        layout.addStretch()
        self.form = form
        self._fill_categories()

    def _fill_categories(self):
        cats = J.categories(self.profiles)
        for cat in self.arm_cats:
            keep = cat.currentText()
            cat.blockSignals(True)
            cat.clear()
            cat.addItems(cats)
            cat.setCurrentIndex(max(0, cat.findText(keep)))
            cat.blockSignals(False)
        for k in range(len(J.ARMS)):
            self._on_category(k)

    def _on_category(self, k):
        cat, size = self.arm_cats[k].currentText(), self.arm_sizes[k]
        keep = size.currentText()
        size.blockSignals(True)
        size.clear()
        for i, p in enumerate(self.profiles):
            if p["category"] == cat:
                size.addItem(p["name"], i)
                size.setItemData(size.count() - 1, J.describe(p), QtCore.Qt.ToolTipRole)
        size.setCurrentIndex(max(0, size.findText(keep)))
        size.blockSignals(False)
        self._schedule()

    def _arm_profile(self, k):
        i = self.arm_sizes[k].currentData()
        return self.profiles[i] if i is not None and 0 <= i < len(self.profiles) else None

    def _select(self, k, profile):
        """Show the profile in arm k, by values first, then by category and name."""
        i = self._find(profile)
        if i is None:
            i = next((j for j, q in enumerate(self.profiles)
                      if (q["category"], q["name"]) == (profile.get("category"), profile["name"])), None)
        if i is None:
            return
        self.arm_cats[k].setCurrentIndex(max(0, self.arm_cats[k].findText(self.profiles[i]["category"])))
        self.arm_sizes[k].setCurrentIndex(max(0, self.arm_sizes[k].findData(i)))

    def _load(self, spec):
        self.mode.setCurrentIndex(max(0, self.mode.findData(spec["mode"])))
        self.clearance.setValue(spec["clearance"])
        self.stop_lip.setChecked(spec.get("stop_lip", True))
        self.center.setChecked(spec.get("center", True))
        self.ribs.setChecked(spec.get("ribs", False))
        self.rib_thickness.setValue(spec.get("rib_thickness", 2.0))
        self.rib_end.setValue(spec.get("rib_end", 0.0))
        self._on_ribs()
        for key, spin in self.offsets.items():
            spin.setValue((spec.get("offsets") or {}).get(key, 0.0))
        fallback = next((a for a in spec["arms"] if a), self.profiles[0])
        for k, a in enumerate(spec["arms"]):
            self.arm_checks[k].setChecked(bool(a))
            self._select(k, a or fallback)
            self.arm_rotate[k].setChecked(bool(a and a.get("rotate")))
        self._on_lip()
        self._on_arms()

    def spec(self):
        arms = []
        for k, check in enumerate(self.arm_checks):
            p = self._arm_profile(k) if check.isChecked() else None
            if p and p["category"] == SYNTHETIC_CATEGORY:  # keep the part's own label
                p = dict(p, **dict(zip(("category", "name"), self.origin[p["name"]])))
            arms.append(dict(p, rotate=self.arm_rotate[k].isChecked()) if p else None)
        return {"mode": self.mode.currentData(), "clearance": self.clearance.value(),
                "stop_lip": self.stop_lip.isChecked(), "center": self.center.isChecked(),
                "ribs": self.ribs.isChecked(), "rib_thickness": self.rib_thickness.value(),
                "rib_end": self.rib_end.value(),
                "offsets": {key: spin.value() for key, spin in self.offsets.items()}, "arms": arms}

    # -------------------------------------------------------------- arms

    def _on_ribs(self, *_):
        self.rib_thickness.setEnabled(self.ribs.isChecked())
        self.rib_end.setEnabled(self.ribs.isChecked())
        self._schedule()

    def _on_lip(self, *_):
        hollow = self.mode.currentData() == "Hollow"
        self.stop_lip.setEnabled(hollow)
        self.offsets["lip"].setEnabled(hollow and self.stop_lip.isChecked())
        self._schedule()

    def _on_preset(self, index):
        if index == 0:
            return
        names = J.PRESETS[index - 1][1].split()
        for check, (label, *_axes) in zip(self.arm_checks, J.ARMS):
            check.blockSignals(True)
            check.setChecked(label in names)
            check.blockSignals(False)
        self._on_arms()

    def _on_arms(self, *_):
        on = {label for check, (label, *_axes) in zip(self.arm_checks, J.ARMS) if check.isChecked()}
        match = next((i + 1 for i, (_, names) in enumerate(J.PRESETS) if set(names.split()) == on), 0)
        self.preset.setCurrentIndex(match)
        for k, check in enumerate(self.arm_checks):
            for w in (self.arm_cats[k], self.arm_sizes[k], self.arm_rotate[k]):
                w.setEnabled(check.isChecked())
        self._schedule()

    def _same_for_all(self):
        first = next((k for k, c in enumerate(self.arm_checks) if c.isChecked()), 0)
        p = self._arm_profile(first)
        if p:
            for k in range(len(J.ARMS)):
                self._select(k, p)

    def _manage_profiles(self):
        current = [self._arm_profile(k) for k in range(len(J.ARMS))]
        first = next((p for c, p in zip(self.arm_checks, current) if c.isChecked() and p), None)
        if not open_manager(self.form, first, PROFILE_SCHEMA):
            return
        self._load_library()
        self._fill_categories()
        for k, p in enumerate(current):
            if p:
                self._select(k, p)
        self._schedule()

    # -------------------------------------------------------------- refresh

    def _schedule(self, *_):
        if hasattr(self, "timer"):
            self.timer.start()

    def _apply(self):
        spec = self.spec()
        errors = J.check(spec)  # before any geometry: profile + offset totals must make sense
        if not errors:
            try:
                shape, warnings = J.build(spec)
            except Exception as e:  # geometry kernel failures too
                errors = [str(e)]
        if errors:
            self.result.setText("<span style='color:#c0392b'><b>Not generated:</b><br>%s</span>"
                                % "<br>".join(errors))
            return False
        J.write_spec(self.obj, spec)
        self.obj.Shape = shape  # what execute() would compute; saves building it twice
        self.obj.purgeTouched()
        if self.obj.InList:  # a body and its features build on it: update them
            for o in self.obj.InList:
                o.touch()
            self.doc.recompute()
        used = []
        for (label, *_axes), a in zip(J.ARMS, spec["arms"]):
            if a:
                used.append("<b>%s</b> %s %s: %s" % (label, a["category"], a["name"],
                                                     J.describe(J.effective(a, spec))))
        extras = ([] if spec["center"] else ["no center zone"]) + (
            ["ribs %g mm, ending %g mm before the tips" % (spec["rib_thickness"], spec["rib_end"])]
            if spec["ribs"] else [])
        text = "%s, %d arm%s%s<br>%s" % (spec["mode"], len(used), "" if len(used) == 1 else "s",
                                         "".join(", " + x for x in extras), "<br>".join(used))
        for w in warnings:
            text += "<br><span style='color:#d35400'>%s</span>" % w
        self.result.setText(text)
        return True

    # ---------------------------------------------------------- task dialog

    def getStandardButtons(self):
        return QtGui.QDialogButtonBox.Ok | QtGui.QDialogButtonBox.Cancel

    def _close(self):
        self.timer.stop()
        if self.editing:
            Gui.getDocument(self.doc.Name).resetEdit()
        else:
            Gui.Control.closeDialog()

    def accept(self):
        if not self._apply():
            return False
        if self.as_body.isEnabled() and self.as_body.isChecked():
            body = J.make_body(self.obj)
            self.obj.ViewObject.Visibility = False
            self.doc.recompute()
            try:
                Gui.getDocument(self.doc.Name).ActiveView.setActiveObject("pdbody", body)
            except Exception:
                pass  # no 3D view: the body just is not active
        self.doc.commitTransaction()
        if not self.editing:
            p = params()
            p.SetString("JunctionMode", self.mode.currentData())
            p.SetFloat("JunctionClearance", self.clearance.value())
            p.SetBool("JunctionStopLip", self.stop_lip.isChecked())
            p.SetBool("JunctionMakeBody", self.as_body.isChecked())
            p.SetBool("JunctionCenterZone", self.center.isChecked())
            p.SetBool("JunctionRibs", self.ribs.isChecked())
            p.SetFloat("JunctionRibThickness", self.rib_thickness.value())
            p.SetFloat("JunctionRibEndDistance", self.rib_end.value())
            for key, spin in self.offsets.items():
                p.SetFloat("Junction%sOffset" % key.capitalize(), spin.value())
            first = next((a for a in self.spec()["arms"] if a), None)
            if first and first["category"] != SYNTHETIC_CATEGORY:
                p.SetString("JunctionCategory", first["category"])
                p.SetString("JunctionProfile", first["name"])
        self._close()
        return True

    def reject(self):
        self.timer.stop()
        self.doc.abortTransaction()
        self.doc.recompute()
        self._close()
        return True


class ViewProviderJunction:
    def __init__(self, vobj):
        vobj.Proxy = self

    def attach(self, vobj):
        self.Object = vobj.Object

    def getIcon(self):
        return icon("APD_Junction.svg")

    def setEdit(self, vobj, mode=0):
        if mode != 0:
            return None  # transform etc.
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
        Gui.Control.showDialog(JunctionTaskPanel(vobj.Object, editing=True))
        return True

    def unsetEdit(self, vobj, mode=0):
        if mode != 0:
            return None
        Gui.Control.closeDialog()
        return True

    def doubleClicked(self, vobj):
        Gui.getDocument(vobj.Object.Document.Name).setEdit(vobj.Object, 0)
        return True

    def dumps(self):
        return None

    def loads(self, state):
        return None


class CommandJunction:
    def GetResources(self):
        return {
            "Pixmap": icon("APD_Junction.svg"),
            "MenuText": "Pipe junction",
            "ToolTip": ("Create a pipe/rod junction with up to 6 arms (L corner, T, cross, "
                        "3-way corner, ...): round, square or rectangular sockets, hollow or "
                        "with solid stops, as a PartDesign body to build on. With a junction "
                        "(or its body) selected, edits it"),
        }

    def Activated(self):
        if Gui.Control.activeDialog():
            App.Console.PrintWarning("Close the open task dialog first\n")
            return
        for sel in Gui.Selection.getSelection():
            junction = J.find_junction(sel)
            if junction:
                Gui.Selection.clearSelection()
                Gui.getDocument(junction.Document.Name).setEdit(junction, 0)
                return
        Gui.Control.showDialog(JunctionTaskPanel())

    def IsActive(self):
        return App.ActiveDocument is not None


Gui.addCommand("APD_Junction", CommandJunction())


class CommandJunctionProfiles:
    def GetResources(self):
        return {
            "Pixmap": icon("APD_JunctionProfiles.svg"),
            "MenuText": "Junction profiles...",
            "ToolTip": "Create, edit or remove the pipe/rod profiles used by the Pipe junction tool",
        }

    def Activated(self):
        open_manager(None, None, PROFILE_SCHEMA)

    def IsActive(self):
        return True


Gui.addCommand("APD_JunctionProfiles", CommandJunctionProfiles())
