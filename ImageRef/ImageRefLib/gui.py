# SPDX-License-Identifier: LGPL-2.1-or-later
"""ImageRef commands and task panels."""
import math
import os

import FreeCAD as App
import FreeCADGui as Gui
import Part
from PySide import QtCore, QtGui, QtWidgets
from pivy import coin

from . import ICON_DIR, core

V = App.Vector
COMMANDS = ["ImageRef_Insert", "ImageRef_Edit", "ImageRef_PlaceOn", "ImageRef_ScalePoints", "ImageRef_AlignLine"]
SKETCH_GAP = -0.01  # image sits just behind a sketch so sketch lines draw on top
FACE_GAP = 0.01  # and just above a face to avoid z-fighting


def is_image(obj):
    return obj is not None and obj.isDerivedFrom("Image::ImagePlane")


def is_sketch(obj):
    return obj is not None and obj.isDerivedFrom("Part::Part2DObject")


def selection():
    """Return {'image': obj, 'face': global face, 'sketch': (obj, global placement)} from the selection."""
    found = {}
    for sel in Gui.Selection.getSelectionEx("", 0):
        for sub in sel.SubElementNames or [""]:
            obj = sel.Object.getSubObject(sub, 1) if sub else sel.Object
            gpl = sel.Object.getSubObject(sub, 3) if sub else sel.Object.getGlobalPlacement()
            if is_image(obj):
                found.setdefault("image", obj)
            elif sub.split(".")[-1].startswith("Face"):
                found.setdefault("face", Part.getShape(sel.Object, sub, needSubElement=True))
            elif is_sketch(obj):
                found.setdefault("sketch", (obj, gpl))
    return found


def sketch_in_edit():
    gdoc = Gui.ActiveDocument
    vp = gdoc.getInEdit() if gdoc else None
    return vp.Object if vp and is_sketch(vp.Object) else None


def target_placement(found, ratio, size):
    """Placement and size for an image dropped on the selected face/sketch (or None)."""
    if "face" in found:
        gpl, w, h = core.face_frame(found["face"])
        return core.lift(gpl, FACE_GAP), core.fit(ratio, 0.9 * w, 0.9 * h)
    if "sketch" in found:
        sk, gpl = found["sketch"]
        if not sk.Shape.isNull() and sk.Shape.BoundBox.DiagonalLength > 0:
            # centre on the sketch geometry and cover it with some margin
            local = sk.Shape.copy()
            local.transformShape(sk.Placement.inverse().toMatrix())
            bb = local.BoundBox
            gpl = App.Placement(gpl.multVec(V(bb.Center.x, bb.Center.y, 0)), gpl.Rotation)
            size = core.fit(ratio, 1.2 * max(bb.XLength, bb.YLength / ratio), 1e12)
        return core.lift(gpl, SKETCH_GAP), size
    return None


def apply(obj, gpl, size):
    obj.XSize, obj.YSize = size
    core.set_global_placement(obj, gpl)


def size_of(obj):
    return obj.XSize.Value, obj.YSize.Value


def file_ratio(obj):
    img = QtGui.QImage(obj.ImageFile)
    return img.height() / img.width() if img.width() else None


def icon(name):
    return os.path.join(ICON_DIR, name + ".svg")


class InsertCommand:
    def GetResources(self):
        return {"Pixmap": icon("ImageRef_Insert"), "MenuText": "Insert image",
                "ToolTip": "Insert a reference image. Select a face or sketch first (or have a "
                           "sketch open) to place it there, otherwise it goes on the XY plane."}

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            Gui.getMainWindow(), "Insert reference image", "",
            "Images (*.png *.jpg *.jpeg *.bmp *.gif *.svg *.tif *.tiff *.webp);;All files (*)")
        if not path:
            return
        found = selection()
        editing = sketch_in_edit()
        if editing:
            found = {"sketch": (editing, editing.getGlobalPlacement())}
        doc = App.ActiveDocument
        doc.openTransaction("Insert image")
        obj = doc.addObject("Image::ImagePlane", "ImageRef")
        obj.Label = os.path.splitext(os.path.basename(path))[0]
        obj.ImageFile = path  # sets XSize/YSize from pixels and DPI
        x, y = size_of(obj)
        placed = target_placement(found, y / x, (x, y))
        if placed:
            apply(obj, *placed)
        doc.commitTransaction()
        doc.recompute()
        if not editing and not Gui.Control.activeDialog():
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(obj)
            # open after this command's own transaction has closed, so Cancel can't undo the insert
            QtCore.QTimer.singleShot(0, lambda: Gui.Control.showDialog(EditPanel(obj)))


class EditCommand:
    def GetResources(self):
        return {"Pixmap": icon("ImageRef_Edit"), "MenuText": "Edit image",
                "ToolTip": "Resize and move the selected image with the mouse: drag corners to "
                           "scale, edge tabs to stretch, the middle to move."}

    def IsActive(self):
        return "image" in selection() and not Gui.Control.activeDialog()

    def Activated(self):
        Gui.Control.showDialog(EditPanel(selection()["image"]))


class PlaceOnCommand:
    def GetResources(self):
        return {"Pixmap": icon("ImageRef_PlaceOn"), "MenuText": "Place on face/sketch",
                "ToolTip": "Select an image and a face or sketch: moves the image onto it, "
                           "keeping its size."}

    def IsActive(self):
        found = selection()
        return "image" in found and ("face" in found or "sketch" in found)

    def Activated(self):
        found = selection()
        obj = found["image"]
        x, y = size_of(obj)
        gpl, _ = target_placement(found, y / x, (x, y))
        doc = obj.Document
        doc.openTransaction("Place image")
        apply(obj, gpl, (x, y))
        doc.commitTransaction()
        doc.recompute()


class ScalePointsCommand:
    def GetResources(self):
        return {"Pixmap": icon("ImageRef_ScalePoints"), "MenuText": "Scale by two points",
                "ToolTip": "Click two points on the selected image and enter their real "
                           "distance; the image is scaled about the first point. Esc cancels."}

    def IsActive(self):
        return ("image" in selection() and not Gui.Control.activeDialog()
                and hasattr(Gui.ActiveDocument.ActiveView, "getSceneGraph"))

    def Activated(self):
        PointPicker(selection()["image"], "Scale by two points", self.scale)

    @staticmethod
    def scale(obj, p1, p2):
        measured = (p2 - p1).Length
        if measured < core.EPS:
            return
        real, ok = QtWidgets.QInputDialog.getDouble(
            Gui.getMainWindow(), "Scale by two points",
            f"Measured {measured:.3f} mm. Real distance between the points (mm):",
            measured, 1e-6, 1e9, 3)
        if ok:
            gpl, x, y = core.scale_about(obj.getGlobalPlacement(), *size_of(obj), p1,
                                         real / measured)
            obj.Document.openTransaction("Scale image")
            apply(obj, gpl, (x, y))
            obj.Document.commitTransaction()
            obj.Document.recompute()


def ask_axis(default):
    """Ask which axis to align to: returns "h", "v" or None (cancel)."""
    box = QtWidgets.QMessageBox(Gui.getMainWindow())
    box.setWindowTitle("Align line to axis")
    box.setText("Rotate the image so the picked line becomes:")
    h = box.addButton("Horizontal", QtWidgets.QMessageBox.AcceptRole)
    v = box.addButton("Vertical", QtWidgets.QMessageBox.AcceptRole)
    box.addButton(QtWidgets.QMessageBox.Cancel)
    box.setDefaultButton(h if default == "h" else v)
    box.exec()
    return {h: "h", v: "v"}.get(box.clickedButton())


class AlignLineCommand:
    def GetResources(self):
        return {"Pixmap": icon("ImageRef_AlignLine"), "MenuText": "Align line to axis",
                "ToolTip": "Click two points along a straight edge in the selected image; the "
                           "image rotates about the first point so that edge becomes horizontal "
                           "or vertical. Also select a sketch or face to use its axes, otherwise "
                           "vertical is global Z (global Y on level planes). Esc cancels."}

    def IsActive(self):
        return ScalePointsCommand.IsActive(self)

    def Activated(self):
        found = selection()
        if "sketch" in found:
            ref = found["sketch"][1].Rotation
        elif "face" in found:
            ref = core.face_frame(found["face"])[0].Rotation
        else:
            ref = None
        PointPicker(found["image"], "Align line to axis", lambda o, a, b: self.align(o, a, b, ref))

    @staticmethod
    def align(obj, p1, p2, ref=None, choose=None):
        """Rotate obj about p1 so p1-p2 lies along ref's X or Y (or the plane_axes default)."""
        gpl = obj.getGlobalPlacement()
        if ref is None:
            axes = core.plane_axes(gpl.Rotation.multVec(V(0, 0, 1)))
        else:
            axes = ref.multVec(V(1, 0, 0)), ref.multVec(V(0, 1, 0))
        angles = {k: core.line_angle(gpl, p1, p2, a) for k, a in zip("hv", axes)}
        if None in angles.values():
            return
        axis = (choose or ask_axis)(min(angles, key=lambda k: abs(angles[k])))
        if axis:
            obj.Document.openTransaction("Align image")
            core.set_global_placement(obj, core.rotate_about(gpl, p1, angles[axis]))
            obj.Document.commitTransaction()
            obj.Document.recompute()


class PointPicker:
    """Collect two clicks on an image plane, then call on_done(obj, p1, p2)."""

    def __init__(self, obj, title, on_done):
        self.obj = obj
        self.title = title
        self.on_done = on_done
        self.view = Gui.ActiveDocument.ActiveView
        self.points = []
        self.coords = coin.SoCoordinate3()
        self.node = coin.SoSeparator()
        style = coin.SoDrawStyle()
        style.pointSize = 9
        style.lineWidth = 2
        colour = coin.SoBaseColor()
        colour.rgb = (1, 0.1, 0.1)
        self.markers = coin.SoMarkerSet()
        self.markers.markerIndex = Gui.getMarkerIndex("CROSS", 9)
        self.line = coin.SoLineSet()
        for n in (coin.SoPickStyle(), colour, style, self.coords, self.markers, self.line):
            self.node.addChild(n)
        self.node.getChild(0).style = coin.SoPickStyle.UNPICKABLE
        self.line.numVertices = 0
        self.view.getSceneGraph().addChild(self.node)
        self.cb_mouse = self.view.addEventCallback("SoMouseButtonEvent", self.on_click)
        self.cb_key = self.view.addEventCallback("SoKeyboardEvent", self.on_key)
        self.message(f"{title}: click the first point on the image (Esc cancels)")

    def message(self, text):
        Gui.getMainWindow().statusBar().showMessage(text)

    def ray_point(self, pos):
        on_plane = self.view.getPoint(*pos)
        if self.view.getCameraType() == "Perspective":
            cam = V(*self.view.getCameraNode().position.getValue().getValue())
            direction = on_plane - cam
        else:
            direction = self.view.getViewDirection()
        return core.ray_plane(on_plane, direction, self.obj.getGlobalPlacement())

    def on_key(self, info):
        if info["State"] == "DOWN" and info["Key"] == "ESCAPE":
            QtCore.QTimer.singleShot(0, self.finish)

    def on_click(self, info):
        if info["State"] != "DOWN" or info["Button"] != "BUTTON1" or len(self.points) > 1:
            return
        p = self.ray_point(info["Position"])
        if p is None:
            return
        self.points.append(p)
        self.coords.point.setValues(0, len(self.points), [tuple(q) for q in self.points])
        if len(self.points) == 1:
            self.message(f"{self.title}: click the second point")
            return
        self.line.numVertices = 2
        # leave the coin callback before opening a modal dialog
        QtCore.QTimer.singleShot(0, self.ask)

    def ask(self):
        self.message("")
        try:
            self.on_done(self.obj, *self.points)
        finally:
            self.finish()

    def finish(self):
        if self.node is None:
            return
        self.view.removeEventCallback("SoMouseButtonEvent", self.cb_mouse)
        self.view.removeEventCallback("SoKeyboardEvent", self.cb_key)
        self.view.getSceneGraph().removeChild(self.node)
        self.node = None
        self.message("")


def spin(lo, hi, suffix, decimals=3):
    box = QtWidgets.QDoubleSpinBox()
    box.setRange(lo, hi)
    box.setDecimals(decimals)
    box.setSuffix(suffix)
    box.setKeyboardTracking(False)
    return box


def arrows_node(rgb):
    """Four-way move arrow in handle units (spans about +-3)."""
    sep = coin.SoSeparator()
    colour = coin.SoBaseColor()
    colour.rgb = rgb
    sep.addChild(colour)
    for w, h in ((4.6, 0.5), (0.5, 4.6)):
        bar = coin.SoCube()
        bar.width, bar.height, bar.depth = w, h, 0.1
        sep.addChild(bar)
    for angle in (0, 90, 180, 270):
        tip = coin.SoSeparator()
        turn = coin.SoRotationXYZ()
        turn.axis, turn.angle = coin.SoRotationXYZ.Z, math.radians(angle)
        shift = coin.SoTranslation()
        shift.translation = (0, 2.6, 0)
        cone = coin.SoCone()
        cone.bottomRadius, cone.height = 0.8, 1.4
        for n in (turn, shift, cone):
            tip.addChild(n)
        sep.addChild(tip)
    return sep


class EditPanel:
    """Task panel editing an image plane with three coin draggers.

    All draggers start each drag from self.frame (the image's global placement at the last
    rebase): a SoTabPlaneDragger (resize/stretch, also moves when its plane is dragged), a
    SoTranslate2Dragger (move handle) and a SoRotateDiscDragger (rotate handle). Every drag
    finish and every typed edit re-bases, so the next drag starts from zeroed draggers.

    Dragger callbacks must go through view.addDraggerCallback: pivy's own add*Callback run
    without the GIL when the event comes from the Qt loop, and segfault FreeCAD.
    """

    HANDLE = 0.04  # move/rotate handle size as a fraction of the image's larger side

    def __init__(self, obj):
        self.obj = obj
        self.doc = obj.Document
        self.vobj = obj.ViewObject
        self.old_transparency = self.vobj.Transparency
        self.doc.openTransaction("Edit image")
        self.busy = False
        x, y = size_of(obj)
        self.ratio = y / x
        self.tab_start = None

        self.form = QtWidgets.QWidget()
        self.form.setWindowTitle("Edit image")
        lay = QtWidgets.QFormLayout(self.form)
        hint = QtWidgets.QLabel("Drag the corner tabs to scale, edge tabs to stretch, the orange "
                                "arrows to move (Shift locks an axis) and the blue knob to rotate.")
        hint.setWordWrap(True)
        lay.addRow(hint)
        self.keep = QtWidgets.QCheckBox("Keep aspect ratio")
        self.keep.setChecked(True)
        self.width, self.height = spin(1e-3, 1e7, " mm"), spin(1e-3, 1e7, " mm")
        self.rotate = spin(-3600, 3600, " °", 2)
        self.offset = spin(-1e6, 1e6, " mm")
        self.opacity = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.opacity.setRange(0, 100)
        self.opacity.setValue(100 - self.old_transparency)
        reset = QtWidgets.QPushButton("Reset to image aspect ratio")
        lay.addRow(self.keep)
        lay.addRow("Width", self.width)
        lay.addRow("Height", self.height)
        lay.addRow("Rotate in plane", self.rotate)
        lay.addRow("Offset along normal", self.offset)
        lay.addRow("Opacity", self.opacity)
        lay.addRow(reset)
        self.last = {"rotate": 0.0, "offset": 0.0}

        self.keep.toggled.connect(self.on_keep)
        self.width.valueChanged.connect(lambda v: self.on_size(v, None))
        self.height.valueChanged.connect(lambda v: self.on_size(None, v))
        self.rotate.valueChanged.connect(self.on_rotate)
        self.offset.valueChanged.connect(self.on_offset)
        self.opacity.valueChanged.connect(lambda v: setattr(self.vobj, "Transparency", 100 - v))
        reset.clicked.connect(self.on_reset)

        # resize/stretch: tab dragger in the image frame
        self.xf = coin.SoTransform()
        self.tab = coin.SoTabPlaneDragger()
        # move + rotate handles: their own frame at the image centre, scaled to handle size
        self.hxf = coin.SoTransform()
        self.move = coin.SoTranslate2Dragger()
        self.rot = coin.SoRotateDiscDragger()
        self.knob = coin.SoTranslation()  # rotate knob sits just beyond the top edge
        self.knob_line = []
        self.move.setPart("translator", arrows_node((1.0, 0.45, 0.05)))
        self.move.setPart("translatorActive", arrows_node((1.0, 0.85, 0.1)))
        self.rot.setPart("rotator", self.knob_node((0.2, 0.45, 1.0)))
        self.rot.setPart("rotatorActive", self.knob_node((1.0, 0.85, 0.1)))
        self.rot.setPart("feedback", coin.SoSeparator())
        self.rot.setPart("feedbackActive", coin.SoSeparator())

        self.node = coin.SoSeparator()
        tabs, handles = coin.SoSeparator(), coin.SoSeparator()
        tabs.addChild(self.xf)
        tabs.addChild(self.tab)
        handles.addChild(self.hxf)
        handles.addChild(self.move)
        handles.addChild(self.rot)
        self.node.addChild(tabs)
        self.node.addChild(handles)
        # the image shares the tab dragger's plane; make it unpickable so drags reach the handles
        self.nopick = coin.SoPickStyle()
        self.nopick.style = coin.SoPickStyle.UNPICKABLE
        self.vobj.RootNode.insertChild(self.nopick, 0)

        self.view = Gui.ActiveDocument.ActiveView
        self.callbacks = []
        for dragger, kind in ((self.tab, "tab"), (self.move, "move"), (self.rot, "rot")):
            for name, func in (("addStartCallback", lambda _d, k=kind: self.on_start(k)),
                               ("addValueChangedCallback", lambda _d, k=kind: self.on_change(k)),
                               ("addFinishCallback", lambda _d: self.on_finish())):
                cb = self.view.addDraggerCallback(dragger, name, func)
                self.callbacks.append((dragger, name, cb))
        self.view.getSceneGraph().addChild(self.node)
        self.dragging = None
        self.rebase(obj.getGlobalPlacement(), x, y)

    def knob_node(self, rgb):
        sep = coin.SoSeparator()
        colour = coin.SoBaseColor()
        colour.rgb = rgb
        line = coin.SoLineSet()
        coords = coin.SoCoordinate3()
        self.knob_line.append(coords)
        knob = coin.SoSeparator()
        knob.addChild(self.knob)
        knob.addChild(coin.SoSphere())
        for n in (colour, coords, line, knob):
            sep.addChild(n)
        return sep

    # -- state -------------------------------------------------------------
    def rebase(self, gpl, x, y):
        """Zero all draggers around image placement gpl / size x, y and write the image."""
        self.frame = gpl
        k = self.HANDLE * max(x, y)
        reach = y / 2 / k + 2.5  # knob distance from the centre, in handle units
        self.busy = True
        for xf in (self.xf, self.hxf):
            xf.translation = tuple(gpl.Base)
            xf.rotation = coin.SbRotation(*gpl.Rotation.Q)
        self.hxf.scaleFactor = (k, k, k)
        self.tab.translation = (0, 0, 0)
        self.tab.scaleFactor = (x / 2, y / 2, 1)
        self.move.translation = (0, 0, 0)
        self.rot.rotation = coin.SbRotation()
        self.knob.translation = (0, reach, 0)
        for coords in self.knob_line:
            coords.point.setValues(0, 2, [(0, 1.2, 0), (0, reach - 1, 0)])
        self.busy = False
        self.push(gpl, x, y)

    def push(self, gpl, x, y):
        """Write the image and the size fields."""
        self.live = (gpl, x, y)
        apply(self.obj, gpl, (x, y))
        for box, val in ((self.width, x), (self.height, y)):
            box.blockSignals(True)
            box.setValue(val)
            box.blockSignals(False)

    def current(self):
        return self.live

    # -- draggers ----------------------------------------------------------
    def on_start(self, kind):
        self.dragging = kind
        self.rot_base = self.last["rotate"]
        if kind == "tab":
            self.tab_start = (self.tab.translation.getValue().getValue(),
                              self.tab.scaleFactor.getValue().getValue())

    def on_change(self, kind):
        if self.busy or kind != self.dragging:
            return
        self.busy = True
        try:
            getattr(self, "drag_" + kind)()
        finally:
            self.busy = False

    def on_finish(self):
        if self.dragging:
            self.dragging = None
            self.rebase(*self.live)

    def drag_tab(self):
        t = self.tab.translation.getValue().getValue()
        s = self.tab.scaleFactor.getValue().getValue()
        t0, s0 = self.tab_start
        if self.keep.isChecked() and abs(s0[0]) > core.EPS and abs(s0[1]) > core.EPS:
            nt, ns = core.keep_aspect(t0, s0, t, s, self.ratio)
            self.tab.translation = (nt[0], nt[1], t[2])
            self.tab.scaleFactor = (ns[0], ns[1], 1)
            t, s = nt, ns
        gpl = self.frame.multiply(App.Placement(V(t[0], t[1], 0), App.Rotation()))
        self.hxf.translation = tuple(gpl.Base)  # handles follow the centre
        self.push(gpl, 2 * abs(s[0]), 2 * abs(s[1]))

    def drag_move(self):
        k = self.hxf.scaleFactor.getValue()[0]
        d = self.move.translation.getValue()
        offset = V(d[0] * k, d[1] * k, 0)
        self.tab.translation = tuple(offset)  # tab frame shares the image rotation
        _, x, y = self.live
        self.push(self.frame.multiply(App.Placement(offset, App.Rotation())), x, y)

    def drag_rot(self):
        r = App.Rotation(*self.rot.rotation.getValue().getValue())
        gpl = App.Placement(self.frame.Base, self.frame.Rotation.multiply(r))
        self.xf.rotation = coin.SbRotation(*gpl.Rotation.Q)
        angle = self.rot_base + math.degrees(r.Angle) * (1 if r.Axis.z >= 0 else -1)
        self.last["rotate"] = angle
        self.rotate.blockSignals(True)
        self.rotate.setValue(angle)
        self.rotate.blockSignals(False)
        _, x, y = self.live
        self.push(gpl, x, y)

    # -- typed edits -------------------------------------------------------
    def on_keep(self, on):
        if on:
            _, x, y = self.current()
            self.ratio = y / x

    def on_size(self, x, y):
        gpl, cx, cy = self.current()
        if x is None:
            x = y / self.ratio if self.keep.isChecked() else cx
        else:
            y = x * self.ratio if self.keep.isChecked() else cy
        if not self.keep.isChecked():
            self.ratio = y / x
        self.rebase(gpl, x, y)

    def on_rotate(self, value):
        gpl, x, y = self.current()
        delta, self.last["rotate"] = value - self.last["rotate"], value
        gpl = App.Placement(gpl.Base, gpl.Rotation.multiply(App.Rotation(V(0, 0, 1), delta)))
        self.rebase(gpl, x, y)

    def on_offset(self, value):
        gpl, x, y = self.current()
        delta, self.last["offset"] = value - self.last["offset"], value
        self.rebase(core.lift(gpl, delta), x, y)

    def on_reset(self):
        ratio = file_ratio(self.obj)
        if ratio:
            gpl, x, _ = self.current()
            self.ratio = ratio
            self.rebase(gpl, x, x * ratio)

    # -- task dialog -------------------------------------------------------
    def close(self):
        for dragger, name, cb in self.callbacks:
            self.view.removeDraggerCallback(dragger, name, cb)
        self.view.getSceneGraph().removeChild(self.node)
        self.vobj.RootNode.removeChild(self.nopick)
        Gui.Control.closeDialog()
        self.doc.recompute()

    def accept(self):
        self.doc.commitTransaction()
        self.close()
        return True

    def reject(self):
        self.doc.abortTransaction()
        self.vobj.Transparency = self.old_transparency
        self.close()
        return True

    def getStandardButtons(self):
        return QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel


def register():
    Gui.addCommand("ImageRef_Insert", InsertCommand())
    Gui.addCommand("ImageRef_Edit", EditCommand())
    Gui.addCommand("ImageRef_PlaceOn", PlaceOnCommand())
    Gui.addCommand("ImageRef_ScalePoints", ScalePointsCommand())
    Gui.addCommand("ImageRef_AlignLine", AlignLineCommand())
