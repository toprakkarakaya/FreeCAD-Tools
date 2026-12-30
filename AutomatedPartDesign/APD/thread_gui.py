"""Thread tool: task panel and command."""

import math

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

from . import icon, params
from . import thread as T
from .flush_pocket_gui import _resolve, _spin
from .preview import Preview

V = App.Vector


def _local(obj, pnt):
    """Picked point (global) in the coordinates of obj's shape, or None."""
    if pnt is None:
        return None
    body = T.G.find_body(obj)
    pl = body.getGlobalPlacement() if body else App.Placement()  # Part objects: shape is global
    return pl.inverse().multVec(V(*pnt))


class ThreadTaskPanel:
    """Creates a thread on a cylindrical face, or edits one (parts from T.find_thread())."""

    def __init__(self, parts=None):
        self.parts = parts
        self.doc = parts["helix"].Document if parts else App.ActiveDocument
        self.feature, self.face, self.info = None, None, None
        self.near = None  # point on the face (feature coordinates) choosing the part of it
        self.preview = None
        self._build_ui()
        if parts:
            self._load(T.read_spec(parts))
            self._set_face(parts["feature"], parts["face"], auto_size=False, near=parts["near"])
        else:
            self._load_settings()
            for sel in Gui.Selection.getSelectionEx("", 0):
                points = list(sel.PickedPoints)
                for i, sub in enumerate(sel.SubElementNames):
                    obj, element = _resolve(sel.DocumentName, sel.ObjectName, sub)
                    if obj is not None and element and element.startswith("Face"):
                        self._set_face(obj, element, near=_local(obj, points[i] if i < len(points) else None))
            Gui.Selection.clearSelection()
        Gui.Selection.addObserver(self)
        try:
            self.preview = Preview()
        except Exception as e:  # preview is optional
            App.Console.PrintWarning("Thread: no preview (%s)\n" % e)
        self._refresh()

    # ------------------------------------------------------------------ UI

    def _build_ui(self):
        form = QtGui.QWidget()
        form.setWindowTitle("Edit Thread" if self.parts else "Thread")
        form.setWindowIcon(QtGui.QIcon(icon("APD_Thread.svg")))
        layout = QtGui.QVBoxLayout(form)

        surf = QtGui.QGroupBox("Surface")
        sl = QtGui.QVBoxLayout(surf)
        self.face_label = QtGui.QLabel()
        self.face_label.setWordWrap(True)
        sl.addWidget(self.face_label)
        self.message = QtGui.QLabel()
        self.message.setWordWrap(True)
        self.message.setStyleSheet("color: #c0392b;")
        self.message.hide()
        sl.addWidget(self.message)
        layout.addWidget(surf)

        thr = QtGui.QGroupBox("Thread")
        fl = QtGui.QFormLayout(thr)
        self.standard_combo = QtGui.QComboBox()
        self.standard_combo.addItems(list(T.STANDARDS))
        self.size_combo = QtGui.QComboBox()
        self.diameter = _spin(0.1, 1000, 0.1)
        self.diameter.setToolTip("Nominal (major) diameter, filled in from the size")
        self.pitch = _spin(0.05, 100, 0.05)
        self.pitch.setToolTip("Pitch, filled in from the size")
        self.clearance = _spin(-5, 5, 0.05)
        self.clearance.setToolTip("Extra gap between bolt and nut on the diameter: shrinks external "
                                  "threads, widens internal ones (e.g. 0.2-0.4 for 3D printing)")
        self.hand = QtGui.QComboBox()
        self.hand.addItems(["Right-hand", "Left-hand"])
        fl.addRow("Standard", self.standard_combo)
        fl.addRow("Size", self.size_combo)
        fl.addRow("Diameter", self.diameter)
        fl.addRow("Pitch", self.pitch)
        fl.addRow("Clearance", self.clearance)
        fl.addRow("Direction", self.hand)
        layout.addWidget(thr)

        ext = QtGui.QGroupBox("Extent")
        el = QtGui.QFormLayout(ext)
        self.start_combo = QtGui.QComboBox()
        self.start_combo.addItems(["End 1", "End 2"])
        self.start_combo.setToolTip("End of the cylindrical face the thread starts at (marked in the view)")
        flip = QtGui.QPushButton("Flip")
        flip.setToolTip("Start at the other end")
        flip.clicked.connect(lambda: self.start_combo.setCurrentIndex(1 - self.start_combo.currentIndex()))
        row = QtGui.QHBoxLayout()
        row.addWidget(self.start_combo, 1)
        row.addWidget(flip)
        self.offset = _spin(0, 10000, 0.5)
        self.offset.setToolTip("Distance from the start end to where the thread begins")
        self.length = _spin(0, 10000, 1)
        self.full_length = QtGui.QCheckBox("To the other end")
        self.run_out = QtGui.QCheckBox("Run out through open ends")
        self.run_out.setToolTip("Let the groove run one pitch past an open end (rod tip, through "
                                "hole) so the thread runs cleanly out of the end face. Ends at a "
                                "shoulder, hole bottom or junction hub are never overshot.")
        el.addRow("Start at", row)
        el.addRow("Offset", self.offset)
        el.addRow("Length", self.length)
        el.addRow("", self.full_length)
        el.addRow("", self.run_out)
        layout.addWidget(ext)

        self.result_label = QtGui.QLabel()
        self.result_label.setWordWrap(True)
        layout.addWidget(self.result_label)
        help_label = QtGui.QLabel(
            "Click a cylindrical face: a shaft gets an external thread, a hole an internal "
            "one. The face may have any diameter: material is added or removed first so the "
            "thread is complete; the face diameter only picks the default size. The preview shows the thread path, the dot marks the start end.")
        help_label.setWordWrap(True)
        layout.addWidget(help_label)
        layout.addStretch()

        self.standard_combo.currentIndexChanged.connect(self._on_standard)
        self.size_combo.currentIndexChanged.connect(self._on_size)
        for w in (self.diameter, self.pitch, self.clearance, self.offset, self.length):
            w.valueChanged.connect(self._refresh)
        for w in (self.hand, self.start_combo):
            w.currentIndexChanged.connect(self._refresh)
        for w in (self.full_length, self.run_out):
            w.toggled.connect(self._refresh)
        self.form = form
        self._on_standard()

    def _sizes(self):
        return T.STANDARDS[self.standard_combo.currentText()][1]

    def _on_standard(self, *_):
        keep = self.size_combo.currentText()
        self.size_combo.blockSignals(True)
        self.size_combo.clear()
        self.size_combo.addItems([s[0] for s in self._sizes()])
        self.size_combo.setCurrentIndex(max(0, self.size_combo.findText(keep)))
        self.size_combo.blockSignals(False)
        self._on_size()

    def _on_size(self, *_):
        i = self.size_combo.currentIndex()
        if 0 <= i < len(self._sizes()):
            _, d, p = self._sizes()[i]
            for w, v in ((self.diameter, d), (self.pitch, p)):
                w.blockSignals(True)
                w.setValue(v)
                w.blockSignals(False)
        self._refresh()

    def _pick_size(self):
        """Select the size of the current standard that fits the face best."""
        form, sizes = T.STANDARDS[self.standard_combo.currentText()]
        want = 2 * self.info["radius"]
        best = min(range(len(sizes)), key=lambda i: abs(
            T.face_diameter(form, self.info["internal"], sizes[i][1], sizes[i][2]) - want))
        self.size_combo.setCurrentIndex(best)

    # ------------------------------------------------------------- settings

    def _load_settings(self):
        p = params()
        idx = self.standard_combo.findText(p.GetString("ThreadStandard", ""))
        self.standard_combo.setCurrentIndex(max(0, idx))
        self.clearance.setValue(p.GetFloat("ThreadClearance", 0.0))
        self.run_out.setChecked(p.GetBool("ThreadRunOut", True))
        self.full_length.setChecked(True)
        self.length.setValue(10.0)

    def _save_settings(self):
        p = params()
        p.SetString("ThreadStandard", self.standard_combo.currentText())
        p.SetFloat("ThreadClearance", self.clearance.value())
        p.SetBool("ThreadRunOut", self.run_out.isChecked())

    def _load(self, spec):
        idx = self.standard_combo.findText(spec["standard"])
        if idx < 0:  # renamed standard, e.g. "ISO metric coarse (ISO 261)"
            base = spec["standard"].split(" (")[0]
            idx = next((i for i, n in enumerate(T.STANDARDS) if n.split(" (")[0] == base), -1)
        if idx >= 0:
            self.standard_combo.setCurrentIndex(idx)
            self.size_combo.setCurrentIndex(max(0, self.size_combo.findText(spec["size"])))
        # after the size, since selecting one fills in diameter and pitch
        self.diameter.setValue(spec["diameter"])
        self.pitch.setValue(spec["pitch"])
        self.clearance.setValue(spec["clearance"])
        self.hand.setCurrentIndex(1 if spec["left_handed"] else 0)
        self.start_combo.setCurrentIndex(spec["start_end"])
        self.offset.setValue(spec["offset"])
        self.length.setValue(spec["length"])
        self.full_length.setChecked(spec["full_length"])
        self.run_out.setChecked(spec["run_out"])

    def spec(self):
        form, sizes = T.STANDARDS[self.standard_combo.currentText()]
        i = self.size_combo.currentIndex()
        size = sizes[i] if 0 <= i < len(sizes) else None
        standard_values = size and abs(size[1] - self.diameter.value()) < 1e-6 \
            and abs(size[2] - self.pitch.value()) < 1e-6
        return {
            "standard": self.standard_combo.currentText(),
            "size": size[0] if standard_values else "%gx%g" % (self.diameter.value(), self.pitch.value()),
            "form": form,
            "internal": bool(self.info and self.info["internal"]),
            "diameter": self.diameter.value(),
            "pitch": self.pitch.value(),
            "clearance": self.clearance.value(),
            "start_end": self.start_combo.currentIndex(),
            "offset": self.offset.value(),
            "length": self.length.value(),
            "full_length": self.full_length.isChecked(),
            "run_out": self.run_out.isChecked(),
            "left_handed": self.hand.currentIndex() == 1,
        }

    # ------------------------------------------------------------ selection

    def _warn(self, text):
        self.message.setText(text)
        self.message.show()
        return False

    def _set_face(self, obj, face, auto_size=True, near=None):
        if self.parts and obj == self.parts["helix"]:
            return self._warn("Pick the face on the feature before the thread")
        if T.G.find_body(obj) is None and not obj.isDerivedFrom("Part::Feature"):
            return self._warn("'%s' is neither in a PartDesign Body nor a Part object" % obj.Label)
        try:
            info = T.cylinder_info(obj, face, near)
        except T.ThreadError as e:
            return self._warn(str(e))
        self.feature, self.face, self.info, self.near = obj, face, info, near
        self.message.hide()
        if auto_size:
            self.length.setValue(round(info["length"], 3))
            self._pick_size()
        return True

    def addSelection(self, doc_name, obj_name, sub, pnt):
        try:
            import shiboken6

            if not shiboken6.isValid(self.form):
                return self._cleanup()
        except ImportError:
            pass
        obj, element = _resolve(doc_name, obj_name, sub)
        if obj is not None and element and element.startswith("Face"):
            if self._set_face(obj, element, near=_local(obj, pnt)):
                self._refresh()
        else:
            self._warn("Pick a cylindrical face")
        QtCore.QTimer.singleShot(0, Gui.Selection.clearSelection)

    # -------------------------------------------------------------- refresh

    def _refresh(self, *_):
        spec = self.spec()
        self.length.setEnabled(not spec["full_length"])
        if self.info is None:
            self.face_label.setText("Click a cylindrical face (shaft or hole).")
            self.result_label.setText("")
            if self.preview:
                self.preview.update([], [])
            return
        info = self.info
        kind = "internal (hole)" if info["internal"] else "external (shaft)"
        self.face_label.setText("<b>%s.%s</b>: %s, Ø%.3f mm, %.3f mm long"
                                % (self.feature.Label, self.face, kind, 2 * info["radius"], info["length"]))
        if T.G.find_body(self.feature) is None:
            self.face_label.setText(self.face_label.text() + "<br>Not in a Body: OK makes it the base "
                                    "feature of one (or uses the Body it already is the base of).")
        want = 2 * T.thread_radius(spec)
        start, end = T.helix_range(spec, info)
        end = min(end, info["length"])  # the sweep overshoots a run-out end
        text = "<b>%s</b> %s, %.3f mm long, %s" % (
            spec["size"], "internal" if info["internal"] else "external",
            end - max(start, spec["offset"]), "left-hand" if spec["left_handed"] else "right-hand")
        text += "<br>%s diameter for this thread: Ø%.3f mm" % (
            "Hole (minor)" if info["internal"] else "Shaft (major)", want)
        if abs(want - 2 * info["radius"]) > 2e-4:
            grow = (info["radius"] > want / 2) == info["internal"]
            text += "<br>Face is Ø%.3f: material is %s to Ø%.3f along the thread first" % (
                2 * info["radius"], "added" if grow else "removed", want)
        try:
            T.validate_spec(spec, info)
        except T.ThreadError as e:
            text += "<br><span style='color:#c0392b'>%s</span>" % e
        self.result_label.setText(text)
        self._update_preview(spec, start, end)

    def _update_preview(self, spec, start, end):
        if not self.preview:
            return
        info = self.info
        body = T.G.find_body(self.feature)
        pl = body.getGlobalPlacement() if body else App.Placement()
        s = info["ends"][spec["start_end"]]
        o = info["ends"][1 - spec["start_end"]]
        axis = (o - s).normalize() if (o - s).Length > 1e-9 else info["axis"]
        x = axis.cross(V(0, 0, 1) if abs(axis.z) < 0.9 else V(1, 0, 0)).normalize()
        y = axis.cross(x)
        r = info["radius"]
        sign = -1 if spec["left_handed"] else 1
        a, b = max(start, spec["offset"]), end
        n = min(4000, max(24, int((b - a) / spec["pitch"] * 36)))
        path = []
        for k in range(n + 1):
            t = a + (b - a) * k / n
            phi = sign * 2 * math.pi * (t - a) / spec["pitch"]
            path.append(pl.multVec(s + axis * t + (x * math.cos(phi) + y * math.sin(phi)) * r))
        self.preview.update([path] if b > a else [], [pl.multVec(s)])

    # ---------------------------------------------------------- task dialog

    def _cleanup(self):
        try:
            Gui.Selection.removeObserver(self)
        except Exception:
            pass  # already removed
        if self.preview:
            self.preview.remove()
            self.preview = None

    def accept(self):
        if self.info is None:
            self._warn("Pick a cylindrical face first")
            return False
        doc = self.doc
        doc.openTransaction("Edit Thread" if self.parts else "Thread")
        outside = self.feature if T.G.find_body(self.feature) is None else None
        try:
            feature, near = self.feature, self.near
            if outside is not None:  # e.g. a junction
                feature = T.body_feature(outside, create=True)[1]
                if feature is None:
                    raise T.ThreadError("Cannot use %s as base feature of a Body" % outside.Label)
                if near is not None:
                    near = T.base_point(outside, feature, near)
            sketch, helix = T.build_thread(feature, self.face, self.spec(), self.parts, near)
            doc.recompute()
            if not helix.isValid() or helix.Shape.isNull() or not helix.Shape.isValid():
                raise T.ThreadError("The thread could not be computed (%s)" % helix.getStatusString())
        except Exception as e:
            doc.abortTransaction()
            doc.recompute()
            self._warn(str(e))
            return False
        body = T.G.find_body(helix)
        sketch.ViewObject.Visibility = False
        sizing_sketch = T.find_thread(helix)["sizing_sketch"]
        if sizing_sketch is not None:
            sizing_sketch.ViewObject.Visibility = False
        if outside is not None:
            outside.ViewObject.Visibility = False
        for obj in body.Group:
            if obj.isDerivedFrom("PartDesign::Feature"):
                obj.ViewObject.Visibility = obj == body.Tip
        doc.commitTransaction()
        if not self.parts:
            self._save_settings()
        self._cleanup()
        Gui.Control.closeDialog()
        return True

    def reject(self):
        self._cleanup()
        Gui.Control.closeDialog()
        return True


class CommandThread:
    def GetResources(self):
        return {
            "Pixmap": icon("APD_Thread.svg"),
            "MenuText": "Thread",
            "ToolTip": ("Cut a standard thread (ISO metric, UNC/UNF, trapezoidal) into a "
                        "cylindrical face: external on shafts, internal in holes. With a thread "
                        "selected, edits it (double-clicking one does the same)"),
        }

    def Activated(self):
        if Gui.Control.activeDialog():
            App.Console.PrintWarning("Close the open task dialog first\n")
            return
        from .edit_hook import selected_parts

        parts = selected_parts(T.find_thread)
        if parts:
            Gui.Selection.clearSelection()
        Gui.Control.showDialog(ThreadTaskPanel(parts))

    def IsActive(self):
        return App.ActiveDocument is not None


Gui.addCommand("APD_Thread", CommandThread())
