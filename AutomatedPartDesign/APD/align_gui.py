"""Align tool: task panel and command."""

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

from . import align as A
from . import icon, params
from .flush_pocket_gui import _spin
from .preview import Preview

SLOTS = ("Element to move", "Target (stays)")


def _clean(sub):
    """'Body.Box.;g3;SKT.Face6' -> 'Body.Box.Face6' (drop mapped element names)."""
    return ".".join(t for t in (sub or "").split(".") if t and not t.startswith(";"))


class AlignTaskPanel:
    def __init__(self):
        self.doc = App.ActiveDocument
        self.faces = [None, None]  # (root object, subname)
        self.active = 0
        self.preview = None
        self._build_ui()
        p = params()
        self.facing.setCurrentIndex(p.GetInt("AlignFacingMode", 0))
        for sel in Gui.Selection.getSelectionEx("", 0):
            for sub in sel.SubElementNames:
                if self.active < 2:
                    self._pick(sel.DocumentName, sel.ObjectName, sub)
        Gui.Selection.clearSelection()
        Gui.Selection.addObserver(self)
        try:
            self.preview = Preview()
        except Exception as e:  # preview is optional
            App.Console.PrintWarning("Align: no preview (%s)\n" % e)
        self._refresh()

    def _build_ui(self):
        form = QtGui.QWidget()
        form.setWindowTitle("Align")
        form.setWindowIcon(QtGui.QIcon(icon("APD_Align.svg")))
        layout = QtGui.QVBoxLayout(form)

        faces = QtGui.QGroupBox("Elements")
        grid = QtGui.QGridLayout(faces)
        self.face_labels, self.pick_buttons = [], []
        for i, name in enumerate(SLOTS):
            label = QtGui.QLabel()
            label.setWordWrap(True)
            button = QtGui.QPushButton("Pick")
            button.clicked.connect(lambda _=False, i=i: self._set_active(i))
            grid.addWidget(QtGui.QLabel(name), i, 0)
            grid.addWidget(label, i, 1)
            grid.addWidget(button, i, 2)
            self.face_labels.append(label)
            self.pick_buttons.append(button)
        swap = QtGui.QPushButton("Swap")
        swap.setToolTip("Move the other object instead")
        swap.clicked.connect(self._swap)
        grid.addWidget(swap, 2, 2)
        grid.setColumnStretch(1, 1)
        self.message = QtGui.QLabel()
        self.message.setWordWrap(True)
        self.message.setStyleSheet("color: #c0392b;")
        self.message.hide()
        grid.addWidget(self.message, 3, 0, 1, 3)
        layout.addWidget(faces)

        opts = QtGui.QGroupBox("Alignment")
        fl = QtGui.QFormLayout(opts)
        self.mover = QtGui.QComboBox()
        self.mover.setToolTip("Object whose position and orientation change. Containers move "
                              "everything in them; binders inside them move along")
        self.facing = QtGui.QComboBox()
        self.facing.addItems(["Auto", "Opposite", "Same direction"])
        self.facing.setToolTip("Auto: faces end up opposed (touching); edges, circles and axes "
                               "take whichever direction needs the smaller turn")
        self.gap = _spin(-10000, 10000, 0.5)
        self.gap.setToolTip("Distance from the target along its normal (along the line/axis)")
        self.angle = _spin(-360, 360, 15, 2, " °")
        self.angle.setToolTip("Rotation about the target normal / line / axis")
        self.centers = QtGui.QCheckBox("Align centers")
        self.centers.setToolTip("Also slide the centers onto each other. Off: only the smallest "
                                "move, so earlier alignments in other directions are kept")
        fl.addRow("Move", self.mover)
        fl.addRow("Facing", self.facing)
        fl.addRow("Gap", self.gap)
        fl.addRow("Rotation", self.angle)
        fl.addRow("", self.centers)
        layout.addWidget(opts)

        self.result = QtGui.QLabel()
        self.result.setWordWrap(True)
        layout.addWidget(self.result)
        help_label = QtGui.QLabel(
            "Click the face, edge or vertex to move, then the one to align it to. Planes go onto "
            "planes, lines and axes (straight/circular edges, cylinders) onto lines, points onto "
            "points, and mixed pairs (a vertex onto a face, an edge into a plane...) take the "
            "smallest move. Only the placement of the moved object changes; repeat with other "
            "faces to fix the remaining directions.")
        help_label.setWordWrap(True)
        layout.addWidget(help_label)
        layout.addStretch()

        self.mover.currentIndexChanged.connect(self._refresh)
        self.facing.currentIndexChanged.connect(self._refresh)
        for w in (self.gap, self.angle):
            w.valueChanged.connect(self._refresh)
        self.centers.toggled.connect(self._refresh)
        self.form = form

    # ------------------------------------------------------------ picking

    def _warn(self, text):
        self.message.setText(text)
        self.message.show()
        return False

    def _set_active(self, i):
        self.active = i
        self._refresh()

    def _swap(self):
        self.faces.reverse()
        self._fill_movers()
        self._refresh()

    def _pick(self, doc_name, obj_name, sub):
        doc = App.getDocument(doc_name)
        root = doc.getObject(obj_name) if doc else None
        sub = _clean(sub)
        if root is None or not sub.split(".")[-1].startswith(("Face", "Edge", "Vertex")):
            return self._warn("Pick a face, edge or vertex")
        try:
            A.element(A.element_shape(root, sub))
        except A.AlignError as e:
            return self._warn(str(e))
        if self.active == 0 and not A.candidates(root, sub):
            return self._warn("Nothing that holds this face can be moved")
        self.message.hide()
        self.faces[self.active] = (root, sub)
        if self.active == 0:
            self._fill_movers()
        self.active = 1 if self.active == 0 else 2  # 2: both picked, further picks ignored
        return True

    def _fill_movers(self):
        self.mover.blockSignals(True)
        self.mover.clear()
        if self.faces[0]:
            for obj, path in A.candidates(*self.faces[0]):
                self.mover.addItem(obj.Label, (obj.Name, path))
        self.mover.blockSignals(False)

    def addSelection(self, doc_name, obj_name, sub, pnt):
        try:
            import shiboken6

            if not shiboken6.isValid(self.form):
                return self._cleanup()
        except ImportError:
            pass
        if self.active < 2 and self._pick(doc_name, obj_name, sub):
            self._refresh()
        QtCore.QTimer.singleShot(0, Gui.Selection.clearSelection)

    # ------------------------------------------------------------ result

    def _move(self):
        """(object, path, global move Placement); raises AlignError."""
        if None in self.faces:
            raise A.AlignError("")
        root = self.faces[0][0]
        name, path = self.mover.currentData()
        move = A.transform(A.element_shape(*self.faces[0]), A.element_shape(*self.faces[1]),
                           ("auto", "opposite", "same")[self.facing.currentIndex()],
                           self.gap.value(), self.angle.value(), self.centers.isChecked())
        return root.Document.getObject(name), path, move

    def _refresh(self, *_):
        for i, (label, button) in enumerate(zip(self.face_labels, self.pick_buttons)):
            face = self.faces[i]
            label.setText("<b>%s.%s</b>" % (face[0].Label, face[1]) if face else "—")
            button.setText("Picking..." if self.active == i else "Pick")
        lines, markers = [], []
        try:
            obj, path, move = self._move()
            r = move.Rotation
            text = "Moves <b>%s</b> by %.3f mm, turns it %.2f°" % (
                obj.Label, move.Base.Length, abs(r.Angle) * 57.29577951308232)
            binders = A.synced_binders(obj)
            if binders:
                text += "<br>Binders moved along: %s" % ", ".join(b.Label for b in binders)
            shapes = [A.element_shape(*f) for f in self.faces]
            m, t = A.element(shapes[0]), A.element(shapes[1])
            text = "%s onto %s<br>%s" % (*A.pairing(m, t), text)
            for e in shapes[0].Edges:
                lines.append([move.multVec(p) for p in e.discretize(Deflection=0.05)])
            markers = [move.multVec(m["point"]), t["point"]]
        except A.AlignError as e:
            text = "<span style='color:#c0392b'>%s</span>" % e if str(e) else \
                "Click the %s." % SLOTS[min(self.active, 1)].split(" (")[0].lower()
        except Exception as e:  # e.g. the picked object was deleted
            text = "<span style='color:#c0392b'>%s</span>" % e
        self.result.setText(text)
        if self.preview:
            self.preview.update(lines, markers)

    # ------------------------------------------------------------ dialog

    def _cleanup(self):
        try:
            Gui.Selection.removeObserver(self)
        except Exception:
            pass  # already removed
        if self.preview:
            self.preview.remove()
            self.preview = None

    def accept(self):
        try:
            obj, path, move = self._move()
        except A.AlignError as e:
            self._warn(str(e) or "Pick both faces first")
            return False
        doc = obj.Document
        doc.openTransaction("Align")
        try:
            A.apply(self.faces[0][0], path, obj, move)
            doc.recompute()
        except Exception as e:
            doc.abortTransaction()
            doc.recompute()
            self._warn(str(e))
            return False
        doc.commitTransaction()
        p = params()
        p.SetInt("AlignFacingMode", self.facing.currentIndex())
        self._cleanup()
        Gui.Control.closeDialog()
        return True

    def reject(self):
        self._cleanup()
        Gui.Control.closeDialog()
        return True


class CommandAlign:
    def GetResources(self):
        return {
            "Pixmap": icon("APD_Align.svg"),
            "MenuText": "Align",
            "ToolTip": ("Move an object so one of its faces, edges or vertices lies on another, "
                        "with the smallest change of its placement (no constraint). Works with "
                        "bodies, parts, links and sub-shape binders"),
        }

    def Activated(self):
        if Gui.Control.activeDialog():
            App.Console.PrintWarning("Close the open task dialog first\n")
            return
        Gui.Control.showDialog(AlignTaskPanel())

    def IsActive(self):
        return App.ActiveDocument is not None


Gui.addCommand("APD_Align", CommandAlign())
