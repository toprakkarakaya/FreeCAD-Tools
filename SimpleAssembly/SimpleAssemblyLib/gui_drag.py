# SPDX-License-Identifier: LGPL-2.1-or-later
"""Interactive drag tool (click a component, move the mouse, click to drop)."""

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

from . import drag, gui_observer, model, solver
from .gui_taskpanel import help_label

Vector = App.Vector

HELP = (
    "Click a part, move the mouse, click to drop; Esc cancels.<br>"
    "Obey: revolute rotates, slider slides, cylindrical rotates (Shift slides), planar "
    "moves (Shift rotates), ball rotates, fixed is locked.<br>"
    "Free: drag slides along the joint face, Ctrl changes the gap, Shift rotates."
)


class DragTaskPanel:
    def __init__(self, assembly):
        self.assembly = assembly
        self.doc = assembly.Document
        self.view = Gui.ActiveDocument.ActiveView
        self.grab = None
        gui_observer.suspend()

        self.form = QtGui.QWidget()
        self.form.setWindowTitle("Drag components")
        lay = QtGui.QVBoxLayout(self.form)
        self.obey_rb = QtGui.QRadioButton("Obey joints (change joint motion values)")
        self.free_rb = QtGui.QRadioButton("Free (change joint offsets)")
        self.obey_rb.setChecked(True)
        lay.addWidget(self.obey_rb)
        lay.addWidget(self.free_rb)
        self.status = QtGui.QLabel("Click a component to grab it.")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        lay.addStretch(1)
        lay.addWidget(help_label(HELP))
        self.obey_rb.toggled.connect(self._on_mode)

        self._cb = self.view.addEventCallback("SoEvent", self.on_event)

    # -- helpers ---------------------------------------------------------

    def mode(self):
        return drag.OBEY if self.obey_rb.isChecked() else drag.FREE

    def _say(self, text, warn=False):
        self.status.setText("<span style='color:darkorange'>{}</span>".format(text) if warn else text)

    def _ray(self, pos):
        p = self.view.getPoint(tuple(pos))
        if self.view.getCameraType() == "Orthographic":
            d = self.view.getViewDirection()
        else:
            c = self.view.getCameraNode().position.getValue().getValue()
            d = p - Vector(*c)
        d = Vector(d)
        d.normalize()
        return p, d

    def _pixel_size(self, pos):
        x, y = pos
        return max(1e-6, (self.view.getPoint((x + 1, y)) - self.view.getPoint((x, y))).Length)

    # -- events ----------------------------------------------------------

    def on_event(self, info):
        try:
            t = info.get("Type")
            if t == "SoLocation2Event" and self.grab is not None:
                self.on_move(info)
            elif t == "SoMouseButtonEvent" and info.get("Button") == "BUTTON1" and info.get("State") == "DOWN":
                if self.grab is None:
                    self.on_grab(info)
                else:
                    self.on_drop()
                QtCore.QTimer.singleShot(0, Gui.Selection.clearSelection)
            elif t == "SoKeyboardEvent" and info.get("Key") == "ESCAPE" and info.get("State") == "DOWN":
                self.cancel_grab()
        except Exception as e:
            App.Console.PrintError("Simple Assembly drag: {}\n".format(e))
            self.cancel_grab()

    def on_grab(self, info):
        pos = info["Position"]
        obj_info = self.view.getObjectInfo(tuple(pos))
        if not obj_info:
            return
        root, sub = _info_path(self.doc, obj_info)
        r = model.resolve_selection(root, sub, self.assembly)
        if r is None:
            self._say("That is not a component of {}.".format(self.assembly.Label), True)
            return
        comp = r[1]
        pick = Vector(obj_info["x"], obj_info["y"], obj_info["z"])
        self.start_grab(comp, pick, pos, info.get("ShiftDown", False), info.get("CtrlDown", False))

    def start_grab(self, comp, pick, pos, shift=False, ctrl=False, rebase=False):
        """Begin (or re-begin after a modifier change) dragging `comp`."""
        if comp in model.grounded_components(self.assembly):
            self._say("{} is grounded and cannot be dragged.".format(comp.Label), True)
            return False
        res = solver.solve(self.assembly, apply=False)
        joint, dragged_is_2 = res.parent.get(comp.Name, (None, False))
        gesture = self._gesture(joint, shift, ctrl)
        if gesture is None:
            self._say("{} is held by Fixed joint {}. Switch to Free mode to change its "
                      "offset.".format(comp.Label, joint.Label), True)
            return False
        if not rebase:
            self.doc.openTransaction("Drag component")
        g = model.global_placement(self.assembly)
        grab = {
            "comp": comp,
            "joint": joint,
            "is2": dragged_is_2,
            "gesture": gesture,
            "keys": (shift, ctrl),
            "G": g,
            "P0": comp.Placement,
            "pick": pick,
            "pos": tuple(pos),
            "ray": self._ray(pos),
        }
        if joint is not None:
            grab["F"] = g.multiply(drag.joint_frame(joint))
            grab["D"] = g.multiply(drag.dragged_frame(joint, dragged_is_2))
        self.grab = grab
        self._report()
        return True

    def _gesture(self, joint, shift, ctrl):
        if joint is None:
            return "screen_spin" if shift else "screen"
        if self.mode() == drag.FREE:
            return "spin" if shift else ("normal" if ctrl else "plane")
        plain, shifted = drag.OBEY_GESTURES.get(joint.JointType, (None, None))
        return shifted if shift else plain

    def on_move(self, info):
        g = self.grab
        keys = (info.get("ShiftDown", False), info.get("CtrlDown", False))
        if keys != g["keys"]:
            # modifier changed: continue from the current state with the new gesture
            moved = self._world_move(info["Position"])
            pick = moved.multVec(g["pick"])
            if not self.start_grab(g["comp"], pick, info["Position"], *keys, rebase=True):
                self.grab = g
            return
        self.apply(self._world_move(info["Position"]))

    def apply(self, world_move):
        """Move the grabbed component by `world_move` (from its grab placement)."""
        g = self.grab
        p_des = g["G"].inverse().multiply(world_move).multiply(g["G"]).multiply(g["P0"])
        joint = g["joint"]
        if joint is None:
            g["comp"].Placement = p_des
        elif self.mode() == drag.FREE:
            drag.apply_free(joint, g["is2"], p_des)
        else:
            drag.apply_obey(joint, g["is2"], p_des)
        solver.solve(self.assembly, moved_joint=joint)
        self._report()

    def _world_move(self, pos):
        g = self.grab
        gesture = g["gesture"]
        origin, direction = self._ray(pos)
        o0, d0 = g["ray"]
        dx = pos[0] - g["pos"][0]
        dy = pos[1] - g["pos"][1]
        if gesture in ("rotate", "spin"):
            axis = g["F"].Rotation.multVec(Vector(0, 0, 1))
            center = g["F"].Base if gesture == "rotate" else g["D"].Base
            h0 = drag.ray_plane(o0, d0, center, axis)
            h1 = drag.ray_plane(origin, direction, center, axis)
            if h0 is None or h1 is None:
                angle = dx * 0.5
            else:
                angle = drag.signed_angle(h0 - center, h1 - center, axis)
            return drag.rotation_about(center, axis, angle)
        if gesture in ("slide", "normal"):
            axis = g["F"].Rotation.multVec(Vector(0, 0, 1))
            point = g["F"].Base if gesture == "slide" else g["pick"]
            s0 = drag.ray_line_param(o0, d0, point, axis)
            s1 = drag.ray_line_param(origin, direction, point, axis)
            if s0 is None or s1 is None:
                s = dy * self._pixel_size(pos)
            else:
                s = s1 - s0
            return App.Placement(axis * s, App.Rotation())
        if gesture in ("plane", "screen"):
            if gesture == "plane":
                normal = g["F"].Rotation.multVec(Vector(0, 0, 1))
            else:
                normal = self.view.getViewDirection()
            h1 = drag.ray_plane(origin, direction, g["pick"], normal)
            if h1 is None:
                return App.Placement()
            v = h1 - g["pick"]
            return App.Placement(v - normal * v.dot(normal) / normal.dot(normal), App.Rotation())
        if gesture == "screen_spin":
            axis = self.view.getViewDirection()
            return drag.rotation_about(g["pick"], axis, -dx * 0.5)
        if gesture == "trackball":
            center = g["F"].Base
            normal = self.view.getViewDirection()
            h0 = drag.ray_plane(o0, d0, center, normal)
            h1 = drag.ray_plane(origin, direction, center, normal)
            if h0 is None or h1 is None or (h0 - center).Length < 1e-6 or (h1 - center).Length < 1e-6:
                return App.Placement()
            # lift the hits out of the plane so moving through the center stays smooth
            radius = max((g["pick"] - center).Length, 1.0)
            v0 = (h0 - center) - normal * radius
            v1 = (h1 - center) - normal * radius
            return App.Placement(Vector(), App.Rotation(v0, v1), center)
        return App.Placement()

    def _report(self):
        g = self.grab
        if g is None:
            return
        if g["joint"] is None:
            self._say("Moving {} (no joint places it).".format(g["comp"].Label))
            return
        j = g["joint"]
        self._say("Moving {} via {} ({}, {} mode, {}):<br>{}".format(
            g["comp"].Label, j.Label, j.JointType,
            "obey" if self.mode() == drag.OBEY else "free", g["gesture"],
            drag.joint_values_text(j)))

    def on_drop(self):
        if self.grab is None:
            return
        label = self.grab["comp"].Label
        self.grab = None
        self.doc.recompute()
        self.doc.commitTransaction()
        self._say("Dropped {}. Click another component to continue.".format(label))

    def cancel_grab(self):
        if self.grab is None:
            return
        self.grab = None
        self.doc.abortTransaction()
        self.doc.recompute()
        self._say("Move cancelled.")

    def _on_mode(self, *args):
        g = self.grab
        if g is not None:
            # restart the current grab with the new mode from where it is now
            self.cancel_grab()

    # -- dialog ----------------------------------------------------------

    def getStandardButtons(self):
        return QtGui.QDialogButtonBox.Close

    def _cleanup(self):
        if self.grab is not None:
            self.on_drop()
        try:
            self.view.removeEventCallback("SoEvent", self._cb)
        except Exception:
            pass
        gui_observer.resume()

    def reject(self):
        self._cleanup()
        Gui.Control.closeDialog()
        return True

    def accept(self):
        return self.reject()


def _info_path(doc, info):
    """(root object, sub-name path) from View3D.getObjectInfo()."""
    parent = info.get("ParentObject")
    if parent is not None:
        root = parent if not isinstance(parent, str) else doc.getObject(parent)
        return root, info.get("SubName", "")
    return doc.getObject(info.get("Object")), info.get("Component", "")
