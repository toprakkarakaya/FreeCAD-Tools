# SPDX-License-Identifier: LGPL-2.1-or-later
"""Task panel for creating / editing Simple Assembly joints."""

import time

import FreeCAD as App
import FreeCADGui as Gui
import Part
from PySide import QtCore, QtGui

from . import drag, geometry, gui_observer, model, solver

Vector = App.Vector

HELP = (
    "Pick faces / edges / vertices on component 1 (click again to remove), press Lock, "
    "then pick on component 2. Several picks are averaged, e.g. 4 edges of a square give "
    "its center; a face plus a vertex puts the joint at the vertex. Constraints (Distance, "
    "Parallel, Perpendicular, Angle) use face normals and edge / axis directions; their "
    "free values start from the current positions."
)

PARAM_LABELS = {"Angle": "Angle", "Angle2": "Pitch", "Angle3": "Roll",
                "Distance": "Distance", "Distance2": "Distance Y", "Distance3": "Distance Z"}
CONSTRAINT_LABELS = {"Angle": "Rotation about Z", "Angle2": "Spin", "Distance": "X",
                     "Distance2": "Y", "Distance3": "Z"}


def help_label(text):
    """Small grey hint shown at the bottom of a task panel."""
    lbl = QtGui.QLabel(text)
    lbl.setWordWrap(True)
    font = lbl.font()
    font.setPointSizeF(max(6.0, font.pointSizeF() * 0.85))
    lbl.setFont(font)
    lbl.setStyleSheet("color: gray;")
    return lbl


FILTERS = [("Any", ""), ("Faces", "Face"), ("Edges", "Edge"), ("Vertices", "Vertex")]


# --------------------------------------------------------------------------
# 3D markers
# --------------------------------------------------------------------------


class FrameMarker:
    """Small RGB axis triad drawn on top of the scene."""

    def __init__(self, size):
        from pivy import coin

        self.root = coin.SoAnnotation()
        self.tf = coin.SoTransform()
        self.root.addChild(self.tf)
        pick = coin.SoPickStyle()
        pick.style = coin.SoPickStyle.UNPICKABLE
        self.root.addChild(pick)
        style = coin.SoDrawStyle()
        style.lineWidth = 3
        self.root.addChild(style)
        for color, end in (
            ((1.0, 0.1, 0.1), (size, 0, 0)),
            ((0.1, 0.8, 0.1), (0, size, 0)),
            ((0.2, 0.4, 1.0), (0, 0, size * 1.5)),
        ):
            sep = coin.SoSeparator()
            col = coin.SoBaseColor()
            col.rgb = color
            coords = coin.SoCoordinate3()
            coords.point.setValues(0, 2, [(0, 0, 0), end])
            sep.addChild(col)
            sep.addChild(coords)
            sep.addChild(coin.SoLineSet())
            self.root.addChild(sep)
        self.switch = coin.SoSwitch()
        self.switch.addChild(self.root)
        self.switch.whichChild = -1

    def set(self, plc):
        if plc is None:
            self.switch.whichChild = -1
            return
        self.tf.translation.setValue(plc.Base.x, plc.Base.y, plc.Base.z)
        q = plc.Rotation.Q
        self.tf.rotation.setValue(q[0], q[1], q[2], q[3])
        self.switch.whichChild = 0


class PickHighlight:
    """Draws picked elements (edges, face outlines, vertices) on top of the scene."""

    def __init__(self, color):
        from pivy import coin

        self.switch = coin.SoSwitch()
        root = coin.SoAnnotation()
        self.switch.addChild(root)
        pick = coin.SoPickStyle()
        pick.style = coin.SoPickStyle.UNPICKABLE
        root.addChild(pick)
        col = coin.SoBaseColor()
        col.rgb = color
        root.addChild(col)
        style = coin.SoDrawStyle()
        style.lineWidth = 4
        style.pointSize = 11
        root.addChild(style)
        lines = coin.SoSeparator()
        self.line_coords = coin.SoCoordinate3()
        self.line_set = coin.SoLineSet()
        lines.addChild(self.line_coords)
        lines.addChild(self.line_set)
        points = coin.SoSeparator()
        self.point_coords = coin.SoCoordinate3()
        self.point_set = coin.SoPointSet()
        points.addChild(self.point_coords)
        points.addChild(self.point_set)
        root.addChild(lines)
        root.addChild(points)
        self.switch.whichChild = -1

    @staticmethod
    def _polyline(edge):
        if not edge.Vertexes:  # infinite datum line
            c = edge.Curve
            return [c.Location - c.Direction * 50, c.Location + c.Direction * 50]
        try:
            return edge.discretize(Number=24)
        except Exception:
            return [v.Point for v in edge.Vertexes]

    def set(self, elems, plc):
        """elems: elements in component-local coords; plc: component global placement."""
        polylines, points = [], []
        for e in elems:
            if e.ShapeType == "Vertex":
                points.append(e.Point)
            else:
                for edge in (e.Edges if e.ShapeType == "Face" else [e]):
                    polylines.append(self._polyline(edge))
        if not polylines and not points:
            self.switch.whichChild = -1
            return
        flat = [plc.multVec(p) for line in polylines for p in line]
        self.line_coords.point.setNum(0)
        self.line_coords.point.setValues(0, len(flat), [(p.x, p.y, p.z) for p in flat])
        self.line_set.numVertices.setNum(0)
        self.line_set.numVertices.setValues(0, len(polylines), [len(l) for l in polylines])
        pts = [plc.multVec(p) for p in points]
        self.point_coords.point.setNum(0)
        self.point_coords.point.setValues(0, len(pts), [(p.x, p.y, p.z) for p in pts])
        self.point_set.numPoints = len(pts)
        self.switch.whichChild = 0


# --------------------------------------------------------------------------
# Widgets helpers
# --------------------------------------------------------------------------


def _spin(suffix, lo, hi, decimals=4):
    sb = QtGui.QDoubleSpinBox()
    sb.setRange(lo, hi)
    sb.setDecimals(decimals)
    sb.setSuffix(suffix)
    sb.setKeyboardTracking(False)
    return sb


class PickDeduper:
    """FreeCAD reports each 3D-view selection to observers more than once."""

    def __init__(self, window=0.3):
        self.window = window
        self.last = (None, 0.0)

    def is_repeat(self, *key):
        now = time.monotonic()
        repeat = key == self.last[0] and now - self.last[1] < self.window
        self.last = (key, now)
        return repeat


class _Side:
    """Picks of one joint side (one component)."""

    def __init__(self, index):
        self.index = index  # 1 or 2
        self.comp = None
        self.subs = []
        self.locked = False
        self.changed = False
        self.warning = ""  # problem with the picks, shown under Status


class _SelectionGate:
    """Only lets the 3D view pre-select / select the active side's element type."""

    def __init__(self, panel):
        self.panel = panel

    def allow(self, doc, obj, sub):
        kind = self.panel.active_filter()
        if not kind:
            return True
        name = (sub or "").split(".")[-1]
        return not name or name.startswith(kind)


class SideBox:
    def __init__(self, panel, side):
        self.panel = panel
        self.side = side
        self.box = QtGui.QGroupBox()
        lay = QtGui.QVBoxLayout(self.box)
        row = QtGui.QHBoxLayout()
        self.title = QtGui.QLabel()
        self.filter_cb = QtGui.QComboBox()
        for text, _ in FILTERS:
            self.filter_cb.addItem(text)
        self.filter_cb.setToolTip("Which kind of element can be picked for this component")
        row.addWidget(self.title, 1)
        row.addWidget(QtGui.QLabel("Pick:"))
        row.addWidget(self.filter_cb)
        lay.addLayout(row)
        self.list = QtGui.QListWidget()
        self.list.setSelectionMode(QtGui.QAbstractItemView.ExtendedSelection)
        self.list.setMaximumHeight(90)
        lay.addWidget(self.list)
        row = QtGui.QHBoxLayout()
        self.remove_btn = QtGui.QPushButton("Remove")
        self.clear_btn = QtGui.QPushButton("Clear")
        self.lock_btn = QtGui.QPushButton()
        for b in (self.remove_btn, self.clear_btn, self.lock_btn):
            row.addWidget(b)
        lay.addLayout(row)
        self.remove_btn.clicked.connect(lambda: panel.remove_selected(side.index))
        self.clear_btn.clicked.connect(lambda: panel.clear_side(side.index))
        self.lock_btn.clicked.connect(lambda: panel.toggle_lock(side.index))
        self.filter_cb.currentIndexChanged.connect(lambda *a: panel.sync_selection())

    def filter_kind(self):
        return FILTERS[self.filter_cb.currentIndex()][1]

    def refresh(self, active):
        side = self.side
        comp = side.comp.Label if side.comp is not None else "<i>pick geometry</i>"
        state = "locked" if side.locked else ("<b>picking</b>" if active else "waiting")
        self.title.setText("<b>Component {}</b>: {} &nbsp;({})".format(side.index, comp, state))
        self.box.setStyleSheet("QGroupBox { border: 2px solid #3a8ee6; }" if active else "")
        self.list.clear()
        for sub in side.subs:
            self.list.addItem(geometry.element_label(sub))
        editable = not side.locked
        self.list.setEnabled(editable)
        self.remove_btn.setEnabled(editable and bool(side.subs))
        self.clear_btn.setEnabled(bool(side.subs))
        self.filter_cb.setEnabled(editable)
        self.lock_btn.setText("Edit picks" if side.locked else "Lock component {}".format(side.index))
        self.lock_btn.setEnabled(side.locked or bool(side.subs))


# --------------------------------------------------------------------------
# Task panel
# --------------------------------------------------------------------------


class JointTaskPanel:
    def __init__(self, joint, is_new, preselection=None):
        self.joint = joint
        self.doc = joint.Document
        self.assembly = model.assembly_of(joint)
        self.is_new = is_new
        self._loading = False
        self._dedupe = PickDeduper()
        if not is_new:
            self.doc.openTransaction("Edit joint")
        gui_observer.suspend()

        self.sides = [_Side(1), _Side(2)]
        for side in self.sides:
            ref = getattr(joint, "Reference{}".format(side.index))
            side.comp = model.ref_component(ref)
            side.subs = model.ref_subs(ref) if side.comp is not None else []
            side.locked = bool(side.subs)
        self.active = self._first_unlocked()

        self.form = self._build_form()
        self._load()

        self.markers = []
        self.highlights = []
        self._scene = None
        try:
            self._scene = Gui.ActiveDocument.ActiveView.getSceneGraph()
            size = self._marker_size()
            for _ in range(2):
                m = FrameMarker(size)
                self._scene.addChild(m.switch)
                self.markers.append(m)
            for color in ((0.1, 0.85, 0.2), (1.0, 0.55, 0.0)):
                h = PickHighlight(color)
                self._scene.addChild(h.switch)
                self.highlights.append(h)
        except Exception:
            self._scene = None

        for root, sub, pnt in preselection or []:
            self._pick(root, sub, auto_advance=True)
        # pre-selected geometry on two components: lock both and solve right away
        if self.active == 2 and self.sides[0].locked and self.sides[1].subs:
            self.toggle_lock(2)

        self.gate = _SelectionGate(self)
        Gui.Selection.addObserver(self, 0)
        self.sync_selection()
        self._refresh()

    # -- UI --------------------------------------------------------------

    def _build_form(self):
        w = QtGui.QWidget()
        w.setWindowTitle("Simple Assembly joint")
        lay = QtGui.QVBoxLayout(w)

        form = QtGui.QFormLayout()
        self.type_cb = QtGui.QComboBox()
        self.type_cb.addItems(model.JOINT_TYPES)
        form.addRow("Joint type", self.type_cb)
        self.c_dist = _spin(" mm", -1e6, 1e6)
        self.c_angle = _spin(" °", 0, 180)
        self.c_dist_lbl = QtGui.QLabel("Distance")
        self.c_angle_lbl = QtGui.QLabel("Angle")
        form.addRow(self.c_dist_lbl, self.c_dist)
        form.addRow(self.c_angle_lbl, self.c_angle)
        lay.addLayout(form)

        self.side_boxes = [SideBox(self, s) for s in self.sides]
        for sb in self.side_boxes:
            lay.addWidget(sb.box)

        self.swap_btn = QtGui.QPushButton("Swap components")
        lay.addWidget(self.swap_btn)

        self.reversed_cb = QtGui.QCheckBox("Reversed (align frames instead of mating)")
        lay.addWidget(self.reversed_cb)

        motion = QtGui.QGroupBox("Motion")
        mform = QtGui.QFormLayout(motion)
        self.params = {
            "Angle": _spin(" °", -3600, 3600),
            "Angle2": _spin(" °", -3600, 3600),
            "Angle3": _spin(" °", -3600, 3600),
            "Distance": _spin(" mm", -1e6, 1e6),
            "Distance2": _spin(" mm", -1e6, 1e6),
            "Distance3": _spin(" mm", -1e6, 1e6),
        }
        self.param_labels = {}
        for name in model.ALL_PARAMS:
            lbl = QtGui.QLabel(PARAM_LABELS[name])
            self.param_labels[name] = lbl
            mform.addRow(lbl, self.params[name])
        self.no_motion_lbl = QtGui.QLabel("<i>Fixed joint: no motion parameters</i>")
        mform.addRow(self.no_motion_lbl)
        lay.addWidget(motion)

        off = QtGui.QGroupBox("Additional offset (in joint frame of component 1)")
        oform = QtGui.QFormLayout(off)
        self.off = {
            "x": _spin(" mm", -1e6, 1e6),
            "y": _spin(" mm", -1e6, 1e6),
            "z": _spin(" mm", -1e6, 1e6),
            "yaw": _spin(" °", -360, 360),
            "pitch": _spin(" °", -360, 360),
            "roll": _spin(" °", -360, 360),
        }
        for key, text in (("x", "X"), ("y", "Y"), ("z", "Z (gap)"), ("yaw", "Yaw (about Z)"),
                          ("pitch", "Pitch"), ("roll", "Roll")):
            oform.addRow(text, self.off[key])
        lay.addWidget(off)

        upd = QtGui.QGroupBox("Origin offsets")
        uform = QtGui.QVBoxLayout(upd)
        self.auto_cb = QtGui.QCheckBox("Update offsets automatically on recompute")
        self.update_btn = QtGui.QPushButton("Update offsets from picked geometry now")
        self.offsets_lbl = QtGui.QLabel()
        self.offsets_lbl.setWordWrap(True)
        uform.addWidget(self.auto_cb)
        uform.addWidget(self.update_btn)
        uform.addWidget(self.offsets_lbl)
        lay.addWidget(upd)

        self.status_lbl = QtGui.QLabel()
        self.status_lbl.setWordWrap(True)
        lay.addWidget(self.status_lbl)
        lay.addStretch(1)
        lay.addWidget(help_label(HELP))

        self.type_cb.currentIndexChanged.connect(self._on_widget_changed)
        self.reversed_cb.toggled.connect(self._on_widget_changed)
        self.auto_cb.toggled.connect(self._on_widget_changed)
        for sb in list(self.params.values()) + list(self.off.values()) + [self.c_dist, self.c_angle]:
            sb.valueChanged.connect(self._on_widget_changed)
        self.swap_btn.clicked.connect(self._on_swap)
        self.update_btn.clicked.connect(self._on_update)
        return w

    def _load(self):
        self._loading = True
        j = self.joint
        self.type_cb.setCurrentIndex(max(0, model.JOINT_TYPES.index(j.JointType)))
        self.reversed_cb.setChecked(j.Reversed)
        self.auto_cb.setChecked(j.AutoUpdate)
        self.c_dist.setValue(j.ConstraintDistance.Value)
        self.c_angle.setValue(j.ConstraintAngle.Value)
        for name, sb in self.params.items():
            sb.setValue(getattr(j, name).Value)
        ypr = j.Offset.Rotation.toEuler()
        for key, val in zip(("x", "y", "z", "yaw", "pitch", "roll"),
                            (j.Offset.Base.x, j.Offset.Base.y, j.Offset.Base.z) + tuple(ypr)):
            self.off[key].setValue(val)
        self._loading = False

    def _update_param_visibility(self):
        j = self.joint
        used = model.joint_params(j)
        labels = CONSTRAINT_LABELS if model.is_constraint(j) else PARAM_LABELS
        for name in model.ALL_PARAMS:
            self.params[name].setVisible(name in used)
            self.param_labels[name].setVisible(name in used)
            self.param_labels[name].setText(labels.get(name, name))
        self.no_motion_lbl.setVisible(not used)
        for w in (self.c_dist, self.c_dist_lbl):
            w.setVisible(j.JointType == "Distance")
        for w in (self.c_angle, self.c_angle_lbl):
            w.setVisible(j.JointType == "Angle")

    def _refresh(self):
        j = self.joint
        for sb in self.side_boxes:
            sb.refresh(self.active == sb.side.index)
        self._update_param_visibility()

        def fmt(p):
            ypr = p.Rotation.toEuler()
            return "({:.3f}, {:.3f}, {:.3f}) mm, ypr ({:.2f}, {:.2f}, {:.2f})°".format(
                p.Base.x, p.Base.y, p.Base.z, *ypr)

        self.offsets_lbl.setText("Offset1: {}<br>Offset2: {}".format(fmt(j.Offset1), fmt(j.Offset2)))
        status = j.Status or "OK"
        warnings = ["Component {}: {}".format(s.index, s.warning) for s in self.sides if s.warning]
        color = "green" if status == "OK" and not warnings else "darkorange"
        self.status_lbl.setText("<span style='color:{}'>Status: {}</span>".format(
            color, "<br>".join([status] + warnings)))
        self._update_markers()

    def _marker_size(self):
        try:
            bb = Part.getShape(self.assembly).BoundBox
            return max(5.0, bb.DiagonalLength * 0.08)
        except Exception:
            return 10.0

    def _update_markers(self):
        if not self.markers:
            return
        asm_plc = model.global_placement(self.assembly)
        for side, m, h in zip(self.sides, self.markers, self.highlights or [None, None]):
            if side.comp is None or not side.subs:
                m.set(None)
                if h is not None:
                    h.set([], None)
                continue
            comp_plc = asm_plc.multiply(side.comp.Placement)
            m.set(comp_plc.multiply(getattr(self.joint, "Offset{}".format(side.index))))
            if h is not None:
                elems = [geometry.element_shape(side.comp, sub) for sub in side.subs]
                h.set([e for e in elems if e is not None], comp_plc)

    # -- sides -----------------------------------------------------------

    def _first_unlocked(self):
        for side in self.sides:
            if not side.locked:
                return side.index
        return None

    def active_filter(self):
        if self.active is None:
            return ""
        return self.side_boxes[self.active - 1].filter_kind()

    def _apply_side(self, side):
        """Write a side's picks to the joint and recompute its frame from them."""
        j = self.joint
        k = side.index
        side.warning = ""
        if side.comp is None or not side.subs:
            setattr(j, "Reference{}".format(k), None)
            setattr(j, "Signature{}".format(k), "")
            return
        setattr(j, "Reference{}".format(k), (side.comp, list(side.subs)))
        res = geometry.frame_from_reference(side.comp, side.subs, None, True)
        side.warning = res.message if res.placement is not None else ""
        if res.placement is None:
            self._message(res.message)
            return
        setattr(j, "Offset{}".format(k), res.placement)
        setattr(j, "Signature{}".format(k), geometry.sig_dumps(res.signature))
        side.subs = list(res.subs)

    def _both_ready(self):
        return all(s.locked and s.subs for s in self.sides)

    def toggle_lock(self, index):
        side = self.sides[index - 1]
        if side.locked:
            side.locked = False
            self.active = index
        else:
            if not side.subs:
                return
            side.locked = True
            if side.changed:
                self._apply_side(side)
                side.changed = False
            self.active = self._first_unlocked()
            if self._both_ready():
                model.set_status(self.joint, "OK")
                self._fit_constraint()
                self._solve()
        self.sync_selection()
        self._refresh()

    def clear_side(self, index):
        side = self.sides[index - 1]
        side.subs = []
        side.comp = None
        side.locked = False
        side.changed = True
        self.active = index
        self._apply_side(side)
        self.sync_selection()
        self._refresh()

    def remove_selected(self, index):
        side = self.sides[index - 1]
        box = self.side_boxes[index - 1]
        rows = sorted({box.list.row(it) for it in box.list.selectedItems()}, reverse=True)
        for r in rows:
            del side.subs[r]
        self._after_edit(side)

    def _after_edit(self, side):
        if not side.subs:
            side.comp = None
        side.changed = True
        self._apply_side(side)
        self._refresh()

    # -- model updates ---------------------------------------------------

    def _write_widgets(self):
        j = self.joint
        jtype = self.type_cb.currentText()
        if j.JointType != jtype:
            j.JointType = jtype
        j.Reversed = self.reversed_cb.isChecked()
        j.AutoUpdate = self.auto_cb.isChecked()
        j.ConstraintDistance = self.c_dist.value()
        j.ConstraintAngle = self.c_angle.value()
        for name, sb in self.params.items():
            setattr(j, name, sb.value())
        o = self.off
        j.Offset = App.Placement(
            Vector(o["x"].value(), o["y"].value(), o["z"].value()),
            App.Rotation(o["yaw"].value(), o["pitch"].value(), o["roll"].value()),
        )

    def _solve(self):
        if self.assembly is None:
            return
        res = solver.solve(self.assembly, moved_joint=self.joint)
        self.doc.recompute()
        if res.conflicts:
            App.Console.PrintWarning("Simple Assembly: {}\n".format(res.summary()))
        self._load()  # the solver may have set Reversed and the motion values of this joint
        self._refresh()

    def _fit_constraint(self):
        """Constraints start from the current positions, so the parts move as little as possible.

        A Slider fixes its rotation here, once (see model.define_rotation). Reversed is chosen the same way: faces that point the same way now stay so.
        """
        j = self.joint
        comp1, comp2 = model.ref_component(j.Reference1), model.ref_component(j.Reference2)
        if comp1 is None or comp2 is None:
            return
        if j.JointType == "Slider":
            model.define_rotation(j)
            drag.apply_obey(j, True, comp2.Placement)
            self._load()
            return
        if not model.is_constraint(j):
            return

        def turn(rev):
            j.Reversed = rev
            err, _ = solver.loop_error(j, comp1.Placement, comp2.Placement)
            return sum(e * e for e in err[3:])

        cur = j.Reversed
        keep, flip = turn(cur), turn(not cur)
        j.Reversed = cur if keep <= flip + 1e-9 else not cur
        drag.apply_obey(j, True, comp2.Placement)
        self._load()

    def _on_widget_changed(self, *args):
        if self._loading:
            return
        type_changed = self.joint.JointType != self.type_cb.currentText()
        self._write_widgets()
        if self._both_ready():
            if type_changed:
                self._fit_constraint()
            self._solve()
        else:
            self._refresh()

    def _on_swap(self):
        j = self.joint
        a, b = self.sides
        a.comp, b.comp = b.comp, a.comp
        a.subs, b.subs = b.subs, a.subs
        a.locked, b.locked = b.locked, a.locked
        a.changed, b.changed = b.changed, a.changed
        if self.active is not None:
            self.active = 3 - self.active
        j.Reference1, j.Reference2 = j.Reference2, j.Reference1
        j.Offset1, j.Offset2 = j.Offset2, j.Offset1
        j.Signature1, j.Signature2 = j.Signature2, j.Signature1
        if self._both_ready():
            self._solve()
        self.sync_selection()
        self._refresh()

    def _on_update(self):
        self.joint.Proxy.update_offsets(self.joint)
        self._solve()

    # -- selection -------------------------------------------------------

    def sync_selection(self):
        """Clear FreeCAD's selection (picks are drawn by PickHighlight) and set the gate.

        Picked elements are deliberately not re-selected: FreeCAD delivers some
        selection notifications late, which would feed back into the picks.
        """
        try:
            Gui.Selection.removeSelectionGate()
        except Exception:
            pass
        Gui.Selection.clearSelection()
        if self.active is not None and getattr(self, "gate", None) is not None:
            Gui.Selection.addSelectionGate(self.gate)

    def addSelection(self, doc_name, obj_name, sub, pnt):
        if doc_name != self.doc.Name or self._dedupe.is_repeat(obj_name, sub):
            return
        self._pick(self.doc.getObject(obj_name), sub)
        QtCore.QTimer.singleShot(0, self.sync_selection)

    def _pick(self, root, sub, auto_advance=False):
        if self.active is None:
            self._message("Both components are locked. Press 'Edit picks' to change one.")
            return
        r = model.resolve_selection(root, sub, self.assembly)
        if r is None:
            self._message("Selection is not a component of {}".format(self.assembly.Label))
            return
        _, comp, rest, _ = r
        prefix, name, _ = geometry.split_sub(rest)
        if name:
            shape = geometry.parent_shape(comp, prefix)
            elem = geometry.get_element(shape, name) if shape is not None else None
        else:  # whole object: datum line / plane, origin axis, sketch with one line...
            elem = geometry.whole_object_element(comp, prefix)
        if elem is None:
            self._message("Please pick a face, edge, vertex, datum or origin axis / plane")
            return

        side = self.sides[self.active - 1]
        other = self.sides[2 - self.active]
        if auto_advance and side.comp is not None and side.comp != comp:
            self.toggle_lock(side.index)
            if self.active is None:
                return
            side, other = self.sides[self.active - 1], self.sides[2 - self.active]
        kind = self.active_filter()
        if kind and elem.ShapeType != kind:
            self._message("Component {} accepts only {} (see 'Pick:').".format(
                side.index, {"Face": "faces", "Edge": "edges", "Vertex": "vertices"}[kind]))
            return
        if other.comp == comp:
            self._message("{} is already component {}. Pick on a different component.".format(
                comp.Label, other.index))
            return
        if side.comp is not None and side.comp != comp:
            self._message("Component {} is {}. Press 'Lock component {}' to continue with the "
                          "next component, or 'Clear' to start over.".format(
                              side.index, side.comp.Label, side.index))
            return

        element_sub = prefix + name
        if element_sub in side.subs:
            side.subs.remove(element_sub)  # clicking a picked element removes it
        else:
            side.subs.append(element_sub)
        side.comp = comp
        self._after_edit(side)

    def _message(self, text):
        self.status_lbl.setText("<span style='color:darkorange'>{}</span>".format(text))

    # -- dialog ----------------------------------------------------------

    def getStandardButtons(self):
        return QtGui.QDialogButtonBox.Ok | QtGui.QDialogButtonBox.Cancel

    def _cleanup(self):
        try:
            Gui.Selection.removeObserver(self)
        except Exception:
            pass
        try:
            Gui.Selection.removeSelectionGate()
        except Exception:
            pass
        Gui.Selection.clearSelection()
        if self._scene is not None:
            for m in self.markers + self.highlights:
                self._scene.removeChild(m.switch)
        self.markers = []
        self.highlights = []
        gui_observer.resume()

    def _close(self):
        Gui.Control.closeDialog()
        if Gui.ActiveDocument is not None and Gui.ActiveDocument.getInEdit() is not None:
            Gui.ActiveDocument.resetEdit()

    def accept(self):
        if not all(s.subs for s in self.sides):
            QtGui.QMessageBox.warning(
                self.form, "Simple Assembly", "Pick geometry on two different components first.")
            return False
        for side in self.sides:
            if side.changed:
                self._apply_side(side)
                side.changed = False
            side.locked = True
        self._write_widgets()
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
