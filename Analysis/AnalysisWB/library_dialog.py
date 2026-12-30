"""Dialog to browse, pick, create, edit and remove library materials."""

import json

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

from . import icon, materials as M

COL_CATEGORY, COL_NAME = 0, 1
COL_FIRST_PROP = 2
COL_DESCRIPTION = COL_FIRST_PROP + len(M.PROPERTIES)


def _header(p):
    return "%s\n[%s]" % (p.label, p.unit) if p.unit else p.label


class MaterialLibraryDialog(QtGui.QDialog):
    """With pick=True the dialog chooses a material: selected() after exec_()."""

    def __init__(self, parent=None, pick=False, select=None):
        super().__init__(parent or Gui.getMainWindow())
        self.pick = pick
        self.setWindowTitle("Choose Material" if pick else "Material Library")
        self.setWindowIcon(QtGui.QIcon(icon("Analysis_MaterialLibrary.svg")))
        self.resize(1200, 600)
        self._modified = False

        layout = QtGui.QVBoxLayout(self)

        filter_row = QtGui.QHBoxLayout()
        filter_row.addWidget(QtGui.QLabel("Filter:"))
        self.filter_edit = QtGui.QLineEdit()
        self.filter_edit.setPlaceholderText("Category, name or description")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.textChanged.connect(self._apply_filter)
        filter_row.addWidget(self.filter_edit)
        layout.addLayout(filter_row)

        headers = ["Category", "Name"] + [_header(p) for p in M.PROPERTIES] + ["Description"]
        self.table = QtGui.QTableWidget(0, len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        self.table.setSelectionBehavior(QtGui.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtGui.QAbstractItemView.SingleSelection)
        # When picking, double-click assigns; cells are edited with F2 or by typing.
        triggers = QtGui.QAbstractItemView.EditKeyPressed | QtGui.QAbstractItemView.AnyKeyPressed
        if not pick:
            triggers |= QtGui.QAbstractItemView.DoubleClicked
        self.table.setEditTriggers(triggers)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QtGui.QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COL_DESCRIPTION, QtGui.QHeaderView.Stretch)
        for col, p in enumerate(M.PROPERTIES, COL_FIRST_PROP):
            self.table.horizontalHeaderItem(col).setToolTip(p.tooltip)
        self.table.itemChanged.connect(self._item_changed)
        if pick:
            self.table.itemDoubleClicked.connect(self._double_clicked)
        layout.addWidget(self.table)

        self.default_label = QtGui.QLabel()
        layout.addWidget(self.default_label)
        hint = QtGui.QLabel(
            "%s a cell to edit it; leave a value empty if it is unknown. Values are "
            "typical room-temperature values: check them against your supplier's data. The "
            "default material (bold) is assigned to components without a material when an "
            "assembly is analysed." % ("Press F2 on" if pick else "Double-click")
            + (" Double-click a material to assign it." if pick else "")
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)

        buttons = QtGui.QHBoxLayout()
        for text, slot in (
            ("Add", self._add),
            ("Duplicate", self._duplicate),
            ("Remove", self._remove),
            ("Set as default", self._set_default),
            ("Import…", self._import),
            ("Export…", self._export),
        ):
            b = QtGui.QPushButton(text)
            b.clicked.connect(slot)
            buttons.addWidget(b)
        buttons.addStretch()
        reset = QtGui.QPushButton("Restore defaults")
        reset.clicked.connect(self._restore_defaults)
        buttons.addWidget(reset)
        layout.addLayout(buttons)

        if pick:
            box = QtGui.QDialogButtonBox(QtGui.QDialogButtonBox.Ok | QtGui.QDialogButtonBox.Cancel)
            box.button(QtGui.QDialogButtonBox.Ok).setText("Assign")
        else:
            box = QtGui.QDialogButtonBox(QtGui.QDialogButtonBox.Save
                                         | QtGui.QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout.addWidget(box)

        lib = M.load_library()
        self._default = lib.get("default", M.DEFAULT_MATERIAL_NAME)
        self._fill(lib["materials"])
        self._modified = False
        if select:
            self._select(select)
        elif pick:
            self._select(self._default)
        self._selected = None

    # -- table helpers ------------------------------------------------------

    def _fill(self, materials):
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for m in materials:
            self._append(m)
        self.table.blockSignals(False)
        self._update_default()

    def _append(self, m, row=None):
        if row is None:
            row = self.table.rowCount()
        self.table.blockSignals(True)
        self.table.insertRow(row)
        self.table.setItem(row, COL_CATEGORY, QtGui.QTableWidgetItem(m.get("category", "")))
        self.table.setItem(row, COL_NAME, QtGui.QTableWidgetItem(m.get("name", "")))
        props = m.get("properties", {})
        for col, p in enumerate(M.PROPERTIES, COL_FIRST_PROP):
            value = props.get(p.key)
            item = QtGui.QTableWidgetItem("" if value is None else "%g" % value)
            item.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            self.table.setItem(row, col, item)
        self.table.setItem(row, COL_DESCRIPTION, QtGui.QTableWidgetItem(m.get("description", "")))
        self.table.blockSignals(False)
        return row

    def _text(self, row, col):
        item = self.table.item(row, col)
        return item.text().strip() if item else ""

    def _material(self, row):
        props = {}
        for col, p in enumerate(M.PROPERTIES, COL_FIRST_PROP):
            text = self._text(row, col).replace(",", ".")
            if text:
                props[p.key] = float(text)  # validated in _item_changed / _collect
        return {
            "category": self._text(row, COL_CATEGORY),
            "name": self._text(row, COL_NAME),
            "description": self._text(row, COL_DESCRIPTION),
            "properties": props,
        }

    def _current_row(self):
        rows = self.table.selectionModel().selectedRows()
        return rows[0].row() if rows else -1

    def _select(self, name):
        for row in range(self.table.rowCount()):
            if self._text(row, COL_NAME) == name:
                self.table.selectRow(row)
                self.table.scrollToItem(self.table.item(row, COL_NAME),
                                        QtGui.QAbstractItemView.PositionAtCenter)
                return

    def _update_default(self):
        self.table.blockSignals(True)
        found = False
        for row in range(self.table.rowCount()):
            item = self.table.item(row, COL_NAME)
            is_default = item.text().strip() == self._default
            found = found or is_default
            font = item.font()
            font.setBold(is_default)
            item.setFont(font)
        self.table.blockSignals(False)
        self.default_label.setText(
            "Default material: <b>%s</b>%s" % (
                self._default, "" if found else " (not in the library, the first material is used)"))

    def _apply_filter(self, text):
        text = text.strip().lower()
        for row in range(self.table.rowCount()):
            hay = " ".join(self._text(row, c) for c in (COL_CATEGORY, COL_NAME, COL_DESCRIPTION))
            self.table.setRowHidden(row, bool(text) and text not in hay.lower())

    def _item_changed(self, item):
        self._modified = True
        col = item.column()
        if COL_FIRST_PROP <= col < COL_DESCRIPTION:
            text = item.text().strip().replace(",", ".")
            ok = True
            if text:
                try:
                    float(text)
                except ValueError:
                    ok = False
            item.setBackground(QtGui.QBrush() if ok else QtGui.QBrush(QtGui.QColor("#f4b6b6")))
        if col == COL_NAME:
            self._update_default()

    # -- buttons ------------------------------------------------------------

    def _add(self):
        row = self._current_row()
        category = self._text(row, COL_CATEGORY) if row >= 0 else "Custom"
        row = self._append({"category": category, "name": self._unique_name("New material"),
                            "properties": {}}, row + 1 if row >= 0 else None)
        self._modified = True
        self.filter_edit.clear()
        self.table.selectRow(row)
        self.table.editItem(self.table.item(row, COL_NAME))

    def _duplicate(self):
        row = self._current_row()
        if row < 0:
            return
        try:
            m = self._material(row)
        except ValueError:
            return
        m["name"] = self._unique_name(m["name"] + " copy")
        row = self._append(m, row + 1)
        self._modified = True
        self.table.selectRow(row)
        self.table.editItem(self.table.item(row, COL_NAME))

    def _remove(self):
        row = self._current_row()
        if row >= 0:
            self.table.removeRow(row)
            self._modified = True
            self._update_default()

    def _set_default(self):
        row = self._current_row()
        if row >= 0:
            self._default = self._text(row, COL_NAME)
            self._modified = True
            self._update_default()

    def _unique_name(self, base):
        existing = {self._text(r, COL_NAME) for r in range(self.table.rowCount())}
        name, n = base, 2
        while name in existing:
            name, n = "%s %d" % (base, n), n + 1
        return name

    def _import(self):
        path, _ = QtGui.QFileDialog.getOpenFileName(self, "Import materials", "",
                                                     "Material library (*.json)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            mats = data.get("materials", []) if isinstance(data, dict) else data
            good = [m for m in mats if isinstance(m, dict) and M.validate(m) is None]
        except (OSError, ValueError) as e:
            QtGui.QMessageBox.warning(self, "Import materials", str(e))
            return
        names = {self._text(r, COL_NAME): r for r in range(self.table.rowCount())}
        added = replaced = 0
        for m in good:
            m = {"category": m.get("category", ""), "name": m["name"],
                 "description": m.get("description", ""),
                 "properties": {k: float(v) for k, v in m["properties"].items()
                                if k in M.PROPERTY_BY_KEY}}
            if m["name"] in names:
                row = names[m["name"]]
                self.table.removeRow(row)
                self._append(m, row)
                replaced += 1
            else:
                names[m["name"]] = self._append(m)
                added += 1
        self._modified = True
        self._update_default()
        QtGui.QMessageBox.information(
            self, "Import materials", "%d added, %d replaced, %d skipped (invalid)."
            % (added, replaced, len(mats) - len(good)))

    def _export(self):
        try:
            lib = self._collect()
        except ValueError as e:
            QtGui.QMessageBox.warning(self, "Export materials", str(e))
            return
        path, _ = QtGui.QFileDialog.getSaveFileName(self, "Export materials", "materials.json",
                                                     "Material library (*.json)")
        if path:
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"version": 1, **lib}, f, indent=2, ensure_ascii=False)

    def _restore_defaults(self):
        if QtGui.QMessageBox.question(
            self, "Restore defaults",
            "Replace all materials with the built-in library? Your own materials are lost.",
        ) != QtGui.QMessageBox.Yes:
            return
        lib = M.default_library()
        self._default = lib["default"]
        self._fill(lib["materials"])
        self._modified = True

    def _double_clicked(self, item):
        self.accept()

    # -- result -------------------------------------------------------------

    def _collect(self):
        mats, seen = [], set()
        for row in range(self.table.rowCount()):
            try:
                m = self._material(row)
            except ValueError:
                raise ValueError("Row %d: a value is not a number" % (row + 1))
            err = M.validate(m)
            if err:
                raise ValueError("Row %d (%s): %s" % (row + 1, m["name"] or "unnamed", err))
            if m["name"] in seen:
                raise ValueError("The name '%s' is used twice" % m["name"])
            seen.add(m["name"])
            mats.append(m)
        if not mats:
            raise ValueError("The library is empty")
        return {"default": self._default, "materials": mats}

    def accept(self):
        if self.pick:
            row = self._current_row()
            if row < 0:
                QtGui.QMessageBox.warning(self, "Choose material", "Select a material.")
                return
            name = self._text(row, COL_NAME)
        if self._modified:
            try:
                lib = self._collect()
            except ValueError as e:
                QtGui.QMessageBox.warning(self, self.windowTitle(), str(e))
                return
            M.save_library(lib)
            from . import objects as O

            from . import massprops

            for obj in O.refresh_from_library(lib):
                App.Console.PrintMessage(
                    "Analysis: updated material data of %s\n" % obj.Label)
                if massprops.has_results(obj):
                    try:
                        massprops.compute(obj)
                    except Exception as e:
                        App.Console.PrintWarning("Analysis: %s: %s\n" % (obj.Label, e))
        if self.pick:
            self._selected = M.find(name)
        super().accept()

    def selected(self):
        return self._selected


def pick_material(select=None):
    """Show the library to choose a material; returns the material dict or None."""
    dlg = MaterialLibraryDialog(pick=True, select=select)
    if dlg.exec_() == QtGui.QDialog.Accepted:
        return dlg.selected()
    return None
