"""Flush Pocket tool: task panel and command."""

import FreeCAD as App
import FreeCADGui as Gui
import Part
from PySide import QtCore, QtGui

from . import geometry as G
from . import icon, params
from . import profiles as P
from .preview import Preview

TOL = 1e-4


def _spin(minimum, maximum, step, decimals=3, suffix=" mm"):
    s = QtGui.QDoubleSpinBox()
    s.setRange(minimum, maximum)
    s.setSingleStep(step)
    s.setDecimals(decimals)
    s.setSuffix(suffix)
    s.setKeyboardTracking(False)
    return s


def _resolve(doc_name, obj_name, sub):
    """Selection entry -> (leaf object, element name)."""
    doc = App.getDocument(doc_name)
    obj = doc.getObject(obj_name) if doc else None
    if obj is None:
        return None, None
    leaf = obj
    if sub:
        try:
            resolved = obj.resolve(sub)
            if resolved and resolved[0] is not None:
                leaf = resolved[0]
        except Exception:
            pass
    if leaf.isDerivedFrom("PartDesign::Body") and leaf.Tip is not None:
        leaf = leaf.Tip
    return leaf, G.element_name(sub)


SYNTHETIC_CATEGORY = "(This pocket)"


class FlushPocketTaskPanel:
    """Creates a flush pocket, or edits one when given parts from G.find_parts()."""

    def __init__(self, parts=None):
        self.parts = parts
        self.doc = parts["pocket"].Document if parts else App.ActiveDocument
        self.profiles = P.load_profiles()
        self.synthetic = None     # edit mode: profile entry for values matching no profile
        self.following = False    # angles are filled in from an angled hole
        self.auto_back = None     # depth on the other side filled in for it
        self.preview = None
        self._reset_source()
        self._build_ui()
        if parts:
            self._load_from_parts()
        else:
            self._load_settings()
            self._take_initial_selection()
        Gui.Selection.addObserver(self)
        try:
            self.preview = Preview()
        except Exception as e:  # preview is optional
            App.Console.PrintWarning("Flush Pocket: no preview (%s)\n" % e)
        self._refresh()

    # ------------------------------------------------------------------ UI

    def _build_ui(self):
        form = QtGui.QWidget()
        form.setWindowTitle("Edit Flush Pocket" if self.parts else "Flush Pocket")
        form.setWindowIcon(QtGui.QIcon(icon("APD_FlushPocket.svg")))
        layout = QtGui.QVBoxLayout(form)

        # -- placement
        place = QtGui.QGroupBox("Positions")
        pl = QtGui.QVBoxLayout(place)
        self.source_label = QtGui.QLabel()
        self.source_label.setWordWrap(True)
        pl.addWidget(self.source_label)
        self.point_list = QtGui.QListWidget()
        self.point_list.setSelectionMode(QtGui.QAbstractItemView.ExtendedSelection)
        self.point_list.setMinimumHeight(90)
        pl.addWidget(self.point_list)
        row = QtGui.QHBoxLayout()
        self.remove_btn = QtGui.QPushButton("Remove")
        self.remove_btn.clicked.connect(self._remove_points)
        self.clear_btn = QtGui.QPushButton("Clear")
        self.clear_btn.clicked.connect(self._clear)
        row.addWidget(self.remove_btn)
        row.addWidget(self.clear_btn)
        pl.addLayout(row)
        self.message = QtGui.QLabel()
        self.message.setWordWrap(True)
        self.message.setStyleSheet("color: #c0392b;")
        self.message.hide()
        pl.addWidget(self.message)
        layout.addWidget(place)

        # -- profile
        prof = QtGui.QGroupBox("Profile")
        grid = QtGui.QGridLayout(prof)
        self.category_combo = QtGui.QComboBox()
        self.profile_combo = QtGui.QComboBox()
        self.category_combo.currentIndexChanged.connect(self._on_category)
        self.profile_combo.currentIndexChanged.connect(self._on_profile)
        grid.addWidget(QtGui.QLabel("Type"), 0, 0)
        grid.addWidget(self.category_combo, 0, 1)
        grid.addWidget(QtGui.QLabel("Size"), 1, 0)
        grid.addWidget(self.profile_combo, 1, 1)
        self.profile_info = QtGui.QLabel()
        grid.addWidget(self.profile_info, 2, 0, 1, 2)
        manage = QtGui.QPushButton(QtGui.QIcon(icon("APD_ProfileManager.svg")), "Manage profiles...")
        manage.clicked.connect(self._manage_profiles)
        grid.addWidget(manage, 3, 0, 1, 2)
        layout.addWidget(prof)

        # -- settings
        sett = QtGui.QGroupBox("Settings")
        form_layout = QtGui.QFormLayout(sett)
        self.size_offset = _spin(-100, 100, 0.05)
        self.size_offset.setToolTip("Added to the diameter / across-flats size (both sides of rectangles). Negative shrinks.")
        self.rotation = _spin(-360, 360, 15, 2, " °")
        self.rotation.setToolTip("Rotation of square, hexagon and rectangle profiles")
        self.depth = _spin(0, 10000, 0.1)
        self.depth.setToolTip("Pocket depth (filled in from the profile when it changes)")
        self.depth_offset = _spin(-100, 100, 0.05)
        self.depth_offset.setToolTip("Added to the depth, e.g. 0.2 to sink heads slightly below the surface")
        self.back_depth = _spin(0, 10000, 0.5)
        self.back_depth.setToolTip("Also extend the pocket this far the other way, out of the surface, "
                                   "e.g. to clear material standing above the point")
        self.chamfer = _spin(0, 100, 0.1)
        self.chamfer.setToolTip("45\u00b0 chamfer around the pocket rim so parts slide in easily (0 = none)")
        self.reversed = QtGui.QCheckBox("Reversed")
        self.reversed.setToolTip("Pocket in the opposite direction")
        form_layout.addRow("Size offset", self.size_offset)
        form_layout.addRow("Depth", self.depth)
        form_layout.addRow("Depth offset", self.depth_offset)
        form_layout.addRow("Depth other side", self.back_depth)
        form_layout.addRow("Entry chamfer", self.chamfer)
        form_layout.addRow("", self.reversed)
        self.result_label = QtGui.QLabel()
        self.result_label.setWordWrap(True)
        form_layout.addRow(self.result_label)
        for w in (self.size_offset, self.rotation, self.depth, self.depth_offset, self.back_depth,
                  self.chamfer):
            w.valueChanged.connect(self._refresh)
        self.reversed.toggled.connect(self._refresh)
        layout.addWidget(sett)

        # -- offset and angle from the picked points
        place_group = QtGui.QGroupBox("Offset and angle")
        pf = QtGui.QFormLayout(place_group)
        self.offset_x = _spin(-10000, 10000, 0.5)
        self.offset_y = _spin(-10000, 10000, 0.5)
        self.offset_z = _spin(-10000, 10000, 0.5)
        self.offset_x.setToolTip("Move the pockets from their points along the face X axis")
        self.offset_y.setToolTip("Move the pockets from their points along the face Y axis")
        self.offset_z.setToolTip("Move the pockets along their axis (positive = out of the surface)")
        self.angle_x = _spin(-89, 89, 5, 4, " \u00b0")
        self.angle_y = _spin(-89, 89, 5, 4, " \u00b0")
        self.angle_x.setToolTip("Tilt the pocket axis about the face X axis, around the point")
        self.angle_y.setToolTip("Tilt the pocket axis about the face Y axis (after X)")
        self.rotation.setToolTip("Rotation of square, hexagon and rectangle profiles about the pocket axis")
        self.along_hole = QtGui.QCheckBox("Along the hole axis")
        self.along_hole.setChecked(True)
        self.along_hole.setToolTip(
            "The picked hole goes through the face at an angle: tilt the pocket along the hole, so "
            "the screw head seats square to the screw, and cut far enough the other way to clear "
            "the face around it. Off: pocket square to the face")
        self.along_hole.toggled.connect(self._refresh)
        self.along_hole.hide()
        pf.addRow(self.along_hole)
        pf.addRow("Offset X", self.offset_x)
        pf.addRow("Offset Y", self.offset_y)
        pf.addRow("Offset Z", self.offset_z)
        pf.addRow("Angle X", self.angle_x)
        pf.addRow("Angle Y", self.angle_y)
        pf.addRow("Angle Z", self.rotation)
        for w in (self.offset_x, self.offset_y, self.offset_z, self.angle_x, self.angle_y):
            w.valueChanged.connect(self._refresh)
        layout.addWidget(place_group)

        # -- hole
        self.hole_group = QtGui.QGroupBox("Hole")
        self.hole_group.setCheckable(True)
        self.hole_group.setChecked(False)
        self.hole_group.setToolTip("Also cut a round hole at each position (e.g. bolt clearance)")
        hole_layout = QtGui.QFormLayout(self.hole_group)
        self.hole_diameter = _spin(0, 1000, 0.1)
        self.hole_diameter.setToolTip("Hole diameter (filled in from the profile when it has one)")
        self.hole_depth = _spin(0, 10000, 0.5)
        self.hole_depth.setToolTip("Hole depth, measured from the bottom of the pocket")
        self.hole_through = QtGui.QCheckBox("Through all")
        hole_layout.addRow("Diameter", self.hole_diameter)
        hole_layout.addRow("Depth below pocket", self.hole_depth)
        hole_layout.addRow("", self.hole_through)
        self.hole_group.toggled.connect(self._refresh)
        self.hole_through.toggled.connect(self._refresh)
        for w in (self.hole_diameter, self.hole_depth):
            w.valueChanged.connect(self._refresh)
        layout.addWidget(self.hole_group)

        help_label = QtGui.QLabel(
            "Click on a planar face to place pockets. Click a circular edge or hole wall "
            "to use its center (also where a hole goes through an inclined face), or a vertex / near a line end to use that corner. On a "
            "sketch, pick points, line ends or circles, or select the whole sketch. "
            "Pockets stay linked to what you picked, so they follow it when it moves."
        )
        help_label.setWordWrap(True)
        layout.addWidget(help_label)
        if self.parts:
            standard = QtGui.QPushButton("Open standard Pocket dialog")
            standard.setToolTip("Edit %s with the PartDesign Pocket dialog instead"
                                % self.parts["pocket"].Label)
            standard.clicked.connect(self._open_standard_dialog)
            layout.addWidget(standard)
        layout.addStretch()

        self.form = form

    # ------------------------------------------------------------- profiles

    def _fill_categories(self, keep=None):
        self.category_combo.blockSignals(True)
        self.category_combo.clear()
        self.category_combo.addItems(P.categories(self.profiles))
        idx = self.category_combo.findText(keep) if keep else -1
        self.category_combo.setCurrentIndex(max(0, idx))
        self.category_combo.blockSignals(False)
        self._on_category()

    def _on_category(self, *_):
        cat = self.category_combo.currentText()
        keep = self.profile_combo.currentText()
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        for i, p in enumerate(self.profiles):
            if p["category"] == cat:
                self.profile_combo.addItem(p["name"], i)
        idx = self.profile_combo.findText(keep)
        self.profile_combo.setCurrentIndex(max(0, idx))
        self.profile_combo.blockSignals(False)
        self._on_profile()

    def _on_profile(self, *_):
        p = self.current_profile()
        if p:
            self.depth.blockSignals(True)
            self.depth.setValue(p["depth"])
            self.depth.blockSignals(False)
            if p.get("hole", 0.0) > 0:
                self.hole_diameter.blockSignals(True)
                self.hole_diameter.setValue(p["hole"])
                self.hole_diameter.blockSignals(False)
        self._refresh()

    def current_profile(self):
        idx = self.profile_combo.currentData()
        if idx is None or not 0 <= idx < len(self.profiles):
            return None
        return self.profiles[idx]

    def _manage_profiles(self):
        from .profile_manager import open_manager

        current = self.current_profile()
        if open_manager(self.form, current):
            self.profiles = P.load_profiles()
            if self.synthetic:
                self.profiles.insert(0, self.synthetic)
            self._fill_categories(self.category_combo.currentText())

    # ------------------------------------------------------------- settings

    def _load_settings(self):
        p = params()
        self._fill_categories(p.GetString("Category", ""))
        idx = self.profile_combo.findText(p.GetString("Profile", ""))
        if idx >= 0:
            self.profile_combo.setCurrentIndex(idx)
        self.size_offset.setValue(p.GetFloat("SizeOffset", 0.0))
        self.depth_offset.setValue(p.GetFloat("DepthOffset", 0.0))
        self.rotation.setValue(p.GetFloat("Rotation", 0.0))
        self.chamfer.setValue(p.GetFloat("Chamfer", 0.0))
        self.hole_group.setChecked(p.GetBool("Hole", False))
        self.hole_depth.setValue(p.GetFloat("HoleDepth", 5.0))
        self.hole_through.setChecked(p.GetBool("HoleThroughAll", True))
        if self.current_profile() is None or not self.current_profile().get("hole"):
            self.hole_diameter.setValue(p.GetFloat("HoleDiameter", 3.4))

    def _save_settings(self):
        p = params()
        p.SetString("Category", self.category_combo.currentText())
        p.SetString("Profile", self.profile_combo.currentText())
        p.SetFloat("SizeOffset", self.size_offset.value())
        p.SetFloat("DepthOffset", self.depth_offset.value())
        p.SetFloat("Rotation", self.rotation.value())
        p.SetFloat("Chamfer", self.chamfer.value())
        p.SetBool("Hole", self.hole_group.isChecked())
        p.SetFloat("HoleDiameter", self.hole_diameter.value())
        p.SetFloat("HoleDepth", self.hole_depth.value())
        p.SetBool("HoleThroughAll", self.hole_through.isChecked())

    def _load_from_parts(self):
        """Fill the panel from an existing flush pocket."""
        parts = self.parts
        spec = G.read_spec(parts)

        def same(p):
            return (p["shape"] == spec["shape"] and abs(p["size"] - spec["size"]) < 1e-6
                    and (spec["shape"] != "rectangle" or abs(p.get("length", 0.0) - spec["length"]) < 1e-6))

        profile = next((p for p in self.profiles if p["category"] == spec["category"]
                        and p["name"] == spec["profile_name"] and same(p)), None)
        profile = profile or next((p for p in self.profiles if same(p)), None)
        if profile is None:
            self.synthetic = {
                "category": SYNTHETIC_CATEGORY,
                "name": spec["profile_name"] or spec["label"] or "Current",
                "shape": spec["shape"], "size": spec["size"], "length": spec["length"],
                "depth": spec["depth"], "hole": spec["hole_diameter"],
            }
            self.profiles.insert(0, self.synthetic)
            profile = self.synthetic
        self._fill_categories(profile["category"])
        self.profile_combo.setCurrentIndex(max(0, self.profile_combo.findText(profile["name"])))

        # after the profile, since selecting one fills in its depth and hole diameter
        for widget, value in ((self.size_offset, spec["size_offset"]), (self.rotation, spec["rotation"]),
                              (self.depth, spec["depth"]), (self.depth_offset, spec["depth_offset"]),
                              (self.back_depth, spec["back_depth"]), (self.offset_x, spec["offset_x"]),
                              (self.offset_y, spec["offset_y"]), (self.offset_z, spec["offset_z"]),
                              (self.angle_x, spec["angle_x"]), (self.angle_y, spec["angle_y"]),
                              (self.chamfer, spec["chamfer"]), (self.hole_depth, spec["hole_depth"] or 5.0)):
            widget.setValue(value)
        if spec["hole"]:
            self.hole_diameter.setValue(spec["hole_diameter"])
        self.reversed.setChecked(spec["reversed"])
        self.hole_group.setChecked(spec["hole"])
        self.hole_through.setChecked(spec["hole_through_all"] if spec["hole"] else True)

        source = parts["source"]
        feature, face_name = None, None
        if source.AttachmentSupport:
            feature, subs = source.AttachmentSupport[0]
            subs = subs if isinstance(subs, (list, tuple)) else [subs]
            face_name = G.element_name(subs[0]) if subs else None
        if parts["points_owned"] and face_name:
            self.mode, self.feature, self.face_name = "face", feature, face_name
            self.face_pl = source.getGlobalPlacement()
            self.picked = G.read_points_picks(source)
            tilt = self._hole_tilt()
            if tilt:  # keep a pocket that was made square to the face (or tilted by hand)
                self.along_hole.setChecked(abs(tilt[0] - spec["angle_x"]) < 1e-3
                                           and abs(tilt[1] - spec["angle_y"]) < 1e-3)
        else:
            self.mode, self.sketch = "sketch", source
            self.sketch_pts = G.read_profile_points(parts["profile"], source)

    def _open_standard_dialog(self):
        from . import edit_hook

        name = self.parts["pocket"].Name
        self.reject()
        edit_hook.open_standard(self.doc, name)

    def spec(self):
        p = self.current_profile()
        return {
            "label": "%s %s" % (p["name"], p["category"].split(" (")[0]) if p else "",
            "category": p["category"] if p and p is not self.synthetic else "",
            "profile_name": p["name"] if p and p is not self.synthetic else "",
            "shape": p["shape"] if p else "circle",
            "size": p["size"] if p else 0.0,
            "length": p.get("length", 0.0) if p else 0.0,
            "size_offset": self.size_offset.value(),
            "rotation": self.rotation.value(),
            "depth": self.depth.value(),
            "depth_offset": self.depth_offset.value(),
            "reversed": self.reversed.isChecked(),
            "chamfer": self.chamfer.value(),
            "hole": self.hole_group.isChecked(),
            "hole_diameter": self.hole_diameter.value(),
            "hole_depth": self.hole_depth.value(),
            "hole_through_all": self.hole_through.isChecked(),
            "back_depth": self.back_depth.value(),
            "offset_x": self.offset_x.value(),
            "offset_y": self.offset_y.value(),
            "offset_z": self.offset_z.value(),
            "angle_x": self.angle_x.value(),
            "angle_y": self.angle_y.value(),
        }

    # -------------------------------------------------------------- sources

    def _hole_axis(self, ref):
        """Axis of the hole a pick is linked to, in the face plane's coordinates and out of
        the face; None if there is none (or it runs along the face)."""
        if ref is None or self.mode != "face":
            return None
        obj, element = ref
        try:
            wall = G.hole_wall(obj.Shape, element)
        except Exception:  # the element is gone
            return None
        if wall is None:
            return None
        axis = self.face_pl.Rotation.inverted().multVec(
            self._body_placement(obj).Rotation.multVec(wall.Surface.Axis)).normalize()
        if abs(axis.z) < 0.08:  # more than about 85 deg off the face normal
            return None
        return axis if axis.z > 0 else axis * -1

    def _hole_tilt(self):
        """Angles X/Y along the first picked hole, or None if it is square to the face."""
        axis = self._hole_axis(self.picked[0][1]) if self.picked else None
        if axis is None or axis.z > 1 - 1e-9:
            return None
        return G.axis_angles(axis)

    def _follow_hole(self):
        """Fill in the angles and the depth on the other side for an angled hole."""
        tilt = self._hole_tilt()
        self.along_hole.setVisible(tilt is not None)
        follow = tilt is not None and self.along_hole.isChecked()
        values = []
        if follow:
            values = [(self.angle_x, tilt[0]), (self.angle_y, tilt[1])]
        elif self.following:
            values = [(self.angle_x, 0.0), (self.angle_y, 0.0)]
        self._set_quietly(values)
        need = G.uphill_depth(self.spec()) if follow else 0.0
        back = self.back_depth.value()
        # keep a depth the user made larger (an edited pocket has the filled-in one already)
        if back < need or back == self.auto_back or abs(back - need) < 1e-3:
            self._set_quietly([(self.back_depth, need)])
            self.auto_back = self.back_depth.value() if follow else None
        self.following = follow
        self.angle_x.setEnabled(not follow)
        self.angle_y.setEnabled(not follow)

    @staticmethod
    def _set_quietly(values):
        for widget, value in values:
            widget.blockSignals(True)
            widget.setValue(value)
            widget.blockSignals(False)

    def _reset_source(self):
        self.mode = None          # None, "sketch" or "face"
        self.sketch = None        # sketch mode: source sketch
        self.sketch_pts = []      # sketch mode: [(element or None, local Vector)]
        self.feature = None       # face mode: feature owning the face
        self.face_name = None
        self.face_pl = None       # face mode: global placement of the face plane
        self.picked = []          # face mode: [(global Vector, (object, element) or None)]

    def frame(self):
        """Global placement of the plane the points/profiles live in."""
        if self.mode == "sketch":
            return self.sketch.getGlobalPlacement()
        if self.mode == "face":
            return self.face_pl
        return None

    def local_points(self):
        if self.mode == "sketch":
            return [pos for _, pos in self.sketch_pts]
        if self.mode == "face":
            inv = self.face_pl.inverse()
            return [inv.multVec(p) for p, _ in self.picked]
        return []

    def point_refs(self):
        """Element each point is linked to (or None), parallel to local_points()."""
        if self.mode == "sketch":
            return [e for e, _ in self.sketch_pts]
        if self.mode == "face":
            return [r[1] if r else None for _, r in self.picked]
        return []

    def _body_placement(self, obj):
        body = G.find_body(obj)
        return body.getGlobalPlacement() if body else obj.getGlobalPlacement()

    def _set_sketch(self, sketch, elements=None):
        if G.find_body(sketch) is None:
            return self._warn("Sketch '%s' is not inside a PartDesign Body" % sketch.Label)
        if self.mode == "face" and self.picked:
            return self._warn("Clear the points picked on the body first to use a sketch")
        if self.mode != "sketch" or self.sketch != sketch:
            self._reset_source()
            self.mode, self.sketch = "sketch", sketch
        new = G.sketch_points(sketch, elements)
        if elements is None:
            self.sketch_pts = new
            if not new:
                self._warn("Sketch '%s' contains no points or circles. Select vertices or "
                           "edges of it instead." % sketch.Label)
        else:
            known = {n for n, _ in self.sketch_pts if n}
            self.sketch_pts += [e for e in new if e[0] not in known]
        return True

    def _set_face(self, feature, face_name):
        if G.find_body(feature) is None:
            return self._warn("'%s' is not inside a PartDesign Body" % feature.Label)
        try:
            G.check_planar_face(feature, face_name)
            pl = self._body_placement(feature).multiply(G.face_placement(feature, face_name))
        except Exception as e:
            return self._warn(str(e))
        self._reset_source()
        self.mode, self.feature, self.face_name, self.face_pl = "face", feature, face_name, pl
        return True

    def _add_face_point(self, gp, ref=None):
        """Add a point in the face plane. Linked points (ref) off the plane are
        projected onto it, e.g. the far end of a through hole."""
        local = self.face_pl.inverse().multVec(gp)
        if ref is None and abs(local.z) > TOL:
            return self._warn("That point is not in the plane of %s.%s. Press Clear to start "
                              "on another face." % (self.feature.Label, self.face_name))
        projected = self.face_pl.multVec(App.Vector(local.x, local.y, 0))
        if any((projected - p).Length < TOL for p, _ in self.picked):
            return False
        self.picked.append((projected, ref))
        return True

    def _view_direction(self):
        try:
            return Gui.ActiveDocument.ActiveView.getViewDirection()
        except Exception:
            return App.Vector(0, 0, -1)

    def _planar_face_for(self, feature, element):
        """Name of the planar face next to a vertex / circular edge that faces the
        viewer most (for circles only faces perpendicular to the circle axis)."""
        shape = feature.Shape
        sub = shape.getElement(element)
        axis = sub.Curve.Axis if element.startswith("Edge") else None
        rot = self._body_placement(feature).Rotation
        view = self._view_direction()
        best, best_dot = None, None
        for face in shape.ancestorsOfType(sub, Part.Face):
            if not isinstance(face.Surface, Part.Plane):
                continue
            normal = face.normalAt(0, 0)
            if axis is not None and abs(abs(normal.dot(axis)) - 1) > 1e-6:
                continue
            d = rot.multVec(normal).dot(view)
            if best_dot is None or d < best_dot:
                index = next((i for i, f in enumerate(shape.Faces) if f.isSame(face)), None)
                if index is not None:
                    best, best_dot = "Face%d" % (index + 1), d
        return best

    def _other_end(self, obj, element):
        """True if a rim is the other end of a hole that is picked already: it has its point
        there, but lies on another face."""
        if self.mode != "face" or not element.startswith("Edge"):
            return False
        center = self._body_placement(obj).multVec(G.element_position(obj.Shape, element))
        wall = G.hole_wall(obj.Shape, element)
        if wall is None or abs(self.face_pl.inverse().multVec(center).z) < TOL:
            return False
        axis = self._body_placement(obj).Rotation.multVec(wall.Surface.Axis)
        return any(r and r[1].startswith("Edge") and (p - center).cross(axis).Length < TOL
                   and self._planar_face_for(obj, element) for p, r in self.picked)

    def _pick_before(self, obj, element, near):
        """Pick on what the edited pocket (or a later feature) made, as a pick on the body
        before the pocket, which is all the pocket can be placed on."""
        base = self.parts["pocket"].BaseFeature
        shape, rim = obj.Shape, False
        if element.startswith("Face") and isinstance(shape.getElement(element).Surface, Part.Plane):
            pos, face = near, G.same_element(base.Shape, shape, element, near)
        else:
            snapped = G.snap_element(shape, element, near)
            if snapped is None:
                return self._warn("Pick a planar face, a vertex, a line end, a circular edge or a hole wall")
            pos, ref = G.element_position(shape, snapped), G.same_element(base.Shape, shape, snapped)
            if ref:
                return self._handle_pick(base, ref, self._body_placement(obj).multVec(pos))
            rim = snapped.startswith("Edge")
            face = self._planar_face_for(obj, snapped)
            face = face and G.same_element(base.Shape, shape, face, pos)
        if face is None or pos is None:
            return self._warn("That is made by this pocket or a later feature, so the pocket cannot be "
                              "placed on it. To add another pocket there, cancel and start a new one.")
        used = self._handle_pick(base, face, self._body_placement(obj).multVec(pos))
        if used and rim:
            self._warn("This hole is made by the pocket you are editing (or later), so the position is "
                       "fixed, not linked to it. To add another pocket at this end, cancel and start "
                       "a new one.")
        return used

    def _handle_pick(self, obj, element, pnt):
        """Returns True if the pick was used."""
        if obj is None:
            return False
        near = None
        if pnt is not None:
            near = self._body_placement(obj).inverse().multVec(App.Vector(*pnt))

        if obj.isDerivedFrom("Sketcher::SketchObject"):
            if not element:
                return self._set_sketch(obj)
            snapped = G.snap_element(obj.Shape, element, near)
            if snapped is None:
                return self._warn("Pick sketch points, line ends or circles")
            return self._set_sketch(obj, [snapped])
        if not element or not hasattr(obj, "Shape"):
            return False

        if self.parts and (obj == self.parts["pocket"] or self.parts["pocket"] in obj.OutListRecursive):
            return self._pick_before(obj, element, near)
        shape = obj.Shape
        if element.startswith("Face"):
            face = shape.getElement(element)
            if isinstance(face.Surface, Part.Plane):
                if self.mode == "sketch" and self.sketch_pts:
                    return self._warn("Clear the sketch points first to pick on the body")
                if self.mode != "face" and not self._set_face(obj, element):
                    return False
                if pnt is not None:
                    return self._add_face_point(App.Vector(*pnt))
                return True

        snapped = G.snap_element(shape, element, near)
        if snapped is None:
            return self._warn("Nothing to place a pocket at: pick a planar face, a vertex, "
                              "a line end, a circular edge or a hole wall")
        if self.mode == "sketch" and self.sketch_pts:
            return self._warn("Clear the sketch points first to pick on the body")
        if self.mode == "face" and G.find_body(obj) != G.find_body(self.feature):
            return self._warn("That is in another body. Press Clear to start over.")
        if self._other_end(obj, snapped):
            if self.parts or len(self.picked) > 1:
                return self._warn("The pockets are on %s.%s. Press Clear to use the other end of the "
                                  "hole." % (self.feature.Label, self.face_name))
            self._reset_source()
        if self.mode != "face":
            face = self._planar_face_for(obj, snapped)
            if face is None:
                return self._warn("No planar face found next to this element; click the face first")
            if not self._set_face(obj, face):
                return False
        body_pl = self._body_placement(obj)
        plane = body_pl.inverse().multiply(self.face_pl)
        # the far rim of an angled hole is not above the near one: use the rim on the face
        snapped = G.rim_in_plane(shape, snapped, plane.Base, plane.Rotation.multVec(App.Vector(0, 0, 1)))
        added = self._add_face_point(body_pl.multVec(G.element_position(shape, snapped)), (obj, snapped))
        if added and len(self.picked) > 1:
            first, axis = self._hole_axis(self.picked[0][1]), self._hole_axis((obj, snapped))
            if first and axis and (first - axis).Length > 1e-6:
                self._warn("This hole runs in another direction than the first one, which sets the "
                           "angle of all pockets here. Make a separate flush pocket for it.")
        return added

    def _take_initial_selection(self):
        for sel in Gui.Selection.getSelectionEx("", 0):
            subs = list(sel.SubElementNames)
            points = list(sel.PickedPoints)
            if not subs:
                obj, _ = _resolve(sel.DocumentName, sel.ObjectName, "")
                self._handle_pick(obj, None, None)
            for i, sub in enumerate(subs):
                obj, element = _resolve(sel.DocumentName, sel.ObjectName, sub)
                pnt = points[i] if i < len(points) else None
                self._handle_pick(obj, element, pnt)
        Gui.Selection.clearSelection()

    # ---------------------------------------------------- selection observer

    def _alive(self):
        """False once the dialog was closed without accept/reject (e.g. by
        another dialog or by closing the document); then stop observing."""
        try:
            import shiboken6

            alive = shiboken6.isValid(self.form) and shiboken6.isValid(self.message)
        except ImportError:
            alive = True
        if alive and (self.doc is None or self.doc.Name not in App.listDocuments()):
            alive = False
        if not alive:
            self._cleanup()
        return alive

    def addSelection(self, doc_name, obj_name, sub, pnt):
        if not self._alive():
            return
        obj, element = _resolve(doc_name, obj_name, sub)
        self.message.hide()
        used = self._handle_pick(obj, element, pnt if sub else None)
        if used:
            self._refresh()
        QtCore.QTimer.singleShot(0, Gui.Selection.clearSelection)

    # ----------------------------------------------------------- list/edit

    def _warn(self, text):
        self.message.setText(text)
        self.message.show()
        return False

    def _remove_points(self):
        rows = sorted({i.row() for i in self.point_list.selectedIndexes()}, reverse=True)
        for r in rows:
            if self.mode == "sketch":
                del self.sketch_pts[r]
            elif self.mode == "face":
                del self.picked[r]
        if not self.local_points():
            self._reset_source()
        self._refresh()

    def _clear(self):
        self._reset_source()
        self.message.hide()
        self._refresh()

    def _refresh(self, *_):
        self._follow_hole()
        spec = self.spec()
        p = self.current_profile()
        self.rotation.setEnabled(spec["shape"] != "circle")
        self.profile_info.setText(P.describe(p) + ", depth %.2f mm" % p["depth"] if p else "No profiles")

        size = spec["size"] + spec["size_offset"]
        depth = spec["depth"] + spec["depth_offset"]
        length = spec["length"] + spec["size_offset"]
        if spec["shape"] == "circle":
            dims = "Ø%.3f mm" % size
        elif spec["shape"] == "rectangle":
            dims = "%.3f × %.3f mm" % (size, length)
        else:
            dims = "%.3f mm across flats" % size
        text = "<b>Pocket:</b> %s, %.3f mm deep" % (dims, depth)
        if spec["back_depth"] > 0:
            text += " + %.3f mm the other way" % spec["back_depth"]
        if spec["chamfer"] > 0:
            text += ", %.2f mm \u00d7 45\u00b0 chamfer" % spec["chamfer"]
        if spec["hole"]:
            text += "<br><b>Hole:</b> \u00d8%.3f mm, %s" % (
                spec["hole_diameter"],
                "through all" if spec["hole_through_all"]
                else "%.3f mm below the pocket" % spec["hole_depth"])
        frame_error = None
        try:
            G.validate_spec(spec)
            pocket_frame = G.pocket_frame(spec, self.local_points())
        except G.FlushPocketError as e:
            frame_error = e
        if frame_error is not None:
            text += "<br><span style='color:#c0392b'>%s</span>" % frame_error
            pocket_frame = App.Placement()
        self.result_label.setText(text)
        self.hole_depth.setEnabled(not spec["hole_through_all"])

        # source description + point list
        if self.mode == "sketch":
            self.source_label.setText("Points of sketch <b>%s</b>" % self.sketch.Label)
        elif self.mode == "face":
            self.source_label.setText("Points on <b>%s.%s</b> (keep clicking to add more)"
                                      % (self.feature.Label, self.face_name))
        else:
            self.source_label.setText("Click on the body (face, hole, vertex) or on a sketch.")

        self.point_list.clear()
        local = self.local_points()
        for i, (lp, ref) in enumerate(zip(local, self.point_refs())):
            text = "%d:  x %.3f   y %.3f" % (i + 1, lp.x, lp.y)
            if ref is None:
                text += "   (fixed)" if self.mode == "sketch" else ""
            elif ref.startswith("Edge"):
                text += "   (center of %s)" % ref
            else:
                text += "   (%s)" % ref
            self.point_list.addItem(text)
        self.remove_btn.setEnabled(bool(local))
        self.clear_btn.setEnabled(self.mode is not None)

        if self.preview:
            frame = self.frame()
            lines, markers = [], []
            if frame is not None:
                pocket = frame.multiply(pocket_frame)  # tilted/offset profile plane
                inv = pocket_frame.inverse()
                down = 1 if spec["reversed"] else -1  # pockets cut against the sketch normal
                for lp in local:
                    markers.append(frame.multVec(lp))
                    q = inv.multVec(lp)
                    c = App.Vector(q.x + spec["offset_x"], q.y + spec["offset_y"], 0)
                    outlines = [G.outline(spec["shape"], c, size, spec["rotation"], length)]
                    if spec["chamfer"] > 0:
                        c2 = 2 * spec["chamfer"]
                        outlines.append(G.outline(spec["shape"], c, size + c2, spec["rotation"], length + c2))
                    if spec["hole"]:
                        outlines.append(G.outline("circle", c, spec["hole_diameter"], 0))
                    # pocket axis, from the other-side extension to the bottom
                    outlines.append([c + App.Vector(0, 0, -down * spec["back_depth"]),
                                     c + App.Vector(0, 0, down * depth)])
                    lines += [[pocket.multVec(v) for v in o] for o in outlines if o]
            self.preview.update(lines, markers)

    # --------------------------------------------------------- task dialog

    def _cleanup(self):
        try:
            Gui.Selection.removeObserver(self)
        except Exception:
            pass  # already removed
        if self.preview:
            self.preview.remove()
            self.preview = None

    def accept(self):
        if not self.local_points():
            self._warn("No positions selected")
            return False
        if self.current_profile() is None:
            self._warn("No profile selected")
            return False

        spec = self.spec()
        if self.synthetic is not None and self.current_profile() is self.synthetic:
            spec["label"] = G.read_spec(self.parts)["label"]
        doc = self.doc
        parts = self.parts
        old_source = parts["source"] if parts else None
        doc.openTransaction("Edit Flush Pocket" if parts else "Flush Pocket")
        try:
            if self.mode == "face":
                body = G.find_body(self.feature)
                if parts and parts["points_owned"]:
                    source = G.fill_points_sketch(old_source, self.feature, self.face_name, self.picked)
                else:
                    source = G.create_points_sketch(body, self.feature, self.face_name, self.picked,
                                                    parts["pocket"].BaseFeature if parts else None)
                points = G.sketch_points(source)
            else:
                body = G.find_body(self.sketch)
                source, points = self.sketch, self.sketch_pts
            if parts and body != parts["body"]:
                raise G.FlushPocketError("Positions must be in the body of the edited pocket")
            created = G.build_flush_pocket(body, source, points, spec, parts)
            if parts and parts["points_owned"] and source != old_source:
                doc.removeObject(old_source.Name)  # replaced by a user sketch, now unused
            doc.recompute()
            for obj in created:
                if obj.isDerivedFrom("PartDesign::Feature") and (
                        not obj.isValid() or obj.Shape.isNull() or not obj.Shape.isValid()):
                    raise G.FlushPocketError(
                        "%s could not be computed. Try toggling 'Reversed' or check that "
                        "the profiles lie on the solid." % obj.Label)
        except Exception as e:
            doc.abortTransaction()
            doc.recompute()
            self._warn(str(e))
            return False

        first = created[1]
        for obj in [source] + created:
            obj.ViewObject.Visibility = False
        if first.BaseFeature is not None:
            first.BaseFeature.ViewObject.Visibility = False
        if body.Tip is not None:
            body.Tip.ViewObject.Visibility = True
        doc.commitTransaction()

        if not parts:
            self._save_settings()
        self._cleanup()
        Gui.Control.closeDialog()
        return True

    def reject(self):
        self._cleanup()
        Gui.Control.closeDialog()
        return True


class CommandFlushPocket:
    def GetResources(self):
        return {
            "Pixmap": icon("APD_FlushPocket.svg"),
            "MenuText": "Flush pocket",
            "ToolTip": (
                "Pocket circle, square or hexagon profiles (bolt heads, nuts, washers) "
                "at points clicked on a face or at the points of a sketch, optionally "
                "with a through hole and an entry chamfer. With a flush pocket selected in the "
                "tree, edits it (double-clicking one does the same)"
            ),
        }

    def Activated(self):
        if Gui.Control.activeDialog():
            App.Console.PrintWarning("Close the open task dialog first\n")
            return
        # With a flush pocket selected in the tree, edit it instead of creating a new one.
        from .edit_hook import selected_parts

        parts = selected_parts(G.find_parts)
        if parts:
            Gui.Selection.clearSelection()
        Gui.Control.showDialog(FlushPocketTaskPanel(parts))

    def IsActive(self):
        return App.ActiveDocument is not None


Gui.addCommand("APD_FlushPocket", CommandFlushPocket())
