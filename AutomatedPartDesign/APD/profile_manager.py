"""Dialog to create, edit and remove profiles (pocket profiles, junction profiles, ...).

A schema describes one profile library:
    title, icon, hint   - window title, window icon file, help text under the table
    columns             - (key, label, kind): kind "text", "number" or a dict
                          {value: label} for a choice
    rectangle_only      - keys only editable when shape == "rectangle"
    new                 - field values for a new profile (category/shape come from the
                          selected row)
    load, save, defaults, validate - library functions
"""

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

from . import icon, profiles as P

POCKET = {
    "title": "Pocket Profiles",
    "icon": "APD_ProfileManager.svg",
    "columns": (
        ("category", "Category", "text"),
        ("name", "Name", "text"),
        ("shape", "Shape", P.SHAPE_LABELS),
        ("size", "Size / Width (mm)", "number"),
        ("length", "Length (mm)", "number"),
        ("depth", "Depth (mm)", "number"),
        ("hole", "Hole Ø (mm)", "number"),
    ),
    "rectangle_only": ("length",),
    "new": {"name": "New", "size": 5.0, "length": 0.0, "depth": 3.0, "hole": 0.0},
    "hint": (
        "Size is the diameter for circles and the across-flats (wrench) size for "
        "squares and hexagons, and the width for rectangles. Length is only used by "
        "rectangles. Depth is the default pocket depth, usually the "
        "head or nut height. Hole Ø is the default through-hole diameter "
        "(0 = none). Enter nominal values; add clearance with the "
        "offsets in the tool."
    ),
    "load": P.load_profiles,
    "save": P.save_profiles,
    "defaults": P.default_profiles,
    "validate": P.validate,
}


class ProfileManagerDialog(QtGui.QDialog):
    def __init__(self, parent=None, select=None, schema=POCKET):
        super().__init__(parent or Gui.getMainWindow())
        self.schema = schema
        self.columns = schema["columns"]
        self.col = {key: i for i, (key, _, _) in enumerate(self.columns)}
        self.setWindowTitle(schema["title"])
        self.setWindowIcon(QtGui.QIcon(icon(schema["icon"])))
        self.resize(max(920, 110 * len(self.columns)), 520)

        layout = QtGui.QVBoxLayout(self)

        filter_row = QtGui.QHBoxLayout()
        filter_row.addWidget(QtGui.QLabel("Filter:"))
        self.filter_edit = QtGui.QLineEdit()
        self.filter_edit.setPlaceholderText("Category or name")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.textChanged.connect(self._apply_filter)
        filter_row.addWidget(self.filter_edit)
        layout.addLayout(filter_row)

        self.table = QtGui.QTableWidget(0, len(self.columns))
        self.table.setHorizontalHeaderLabels([label for _, label, _ in self.columns])
        self.table.setSelectionBehavior(QtGui.QAbstractItemView.SelectRows)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        for col in range(len(self.columns)):
            header.setSectionResizeMode(col, QtGui.QHeaderView.Stretch if col == 0
                                        else QtGui.QHeaderView.ResizeToContents)
        layout.addWidget(self.table)

        hint = QtGui.QLabel(schema["hint"])
        hint.setWordWrap(True)
        layout.addWidget(hint)

        buttons = QtGui.QHBoxLayout()
        for text, slot in (
            ("Add", self._add),
            ("Duplicate", self._duplicate),
            ("Remove", self._remove),
            ("Move up", lambda: self._move(-1)),
            ("Move down", lambda: self._move(1)),
        ):
            b = QtGui.QPushButton(text)
            b.clicked.connect(slot)
            buttons.addWidget(b)
        buttons.addStretch()
        reset = QtGui.QPushButton("Restore defaults")
        reset.clicked.connect(self._restore_defaults)
        buttons.addWidget(reset)
        layout.addLayout(buttons)

        box = QtGui.QDialogButtonBox(QtGui.QDialogButtonBox.Save | QtGui.QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout.addWidget(box)

        self._fill(schema["load"]())
        if select:
            self._select(select)

    # -- table helpers ------------------------------------------------------

    def _fill(self, profiles):
        self.table.setRowCount(0)
        for p in profiles:
            self._insert_row(self.table.rowCount(), p)
        self._apply_filter()

    def _insert_row(self, row, p):
        self.table.insertRow(row)
        for col, (key, _, kind) in enumerate(self.columns):
            if kind == "text":
                self.table.setItem(row, col, QtGui.QTableWidgetItem(str(p.get(key, ""))))
            elif kind == "number":
                spin = QtGui.QDoubleSpinBox()
                spin.setDecimals(3)
                spin.setRange(0.0, 10000.0)
                spin.setSingleStep(0.1)
                spin.setValue(float(p.get(key, 0.0)))
                self.table.setCellWidget(row, col, spin)
            else:
                combo = QtGui.QComboBox()
                for value, label in kind.items():
                    combo.addItem(label, value)
                combo.setCurrentIndex(max(0, combo.findData(p.get(key))))
                self.table.setCellWidget(row, col, combo)
        shape = self.table.cellWidget(row, self.col["shape"])
        dependent = [self.table.cellWidget(row, self.col[k]) for k in self.schema["rectangle_only"]]

        def update(*_):
            for w in dependent:
                w.setEnabled(shape.currentData() == "rectangle")

        update()
        shape.currentIndexChanged.connect(update)

    def _row_profile(self, row):
        p = {}
        for col, (key, _, kind) in enumerate(self.columns):
            if kind == "text":
                item = self.table.item(row, col)
                p[key] = item.text().strip() if item else ""
            elif kind == "number":
                p[key] = self.table.cellWidget(row, col).value()
            else:
                p[key] = self.table.cellWidget(row, col).currentData()
        return p

    def _current_row(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        return rows[0] if rows else -1

    def _select(self, profile):
        for row in range(self.table.rowCount()):
            p = self._row_profile(row)
            if p["category"] == profile.get("category") and p["name"] == profile.get("name"):
                self.table.selectRow(row)
                self.table.scrollToItem(self.table.item(row, self.col["category"]))
                return

    def _apply_filter(self):
        needle = self.filter_edit.text().strip().lower()
        for row in range(self.table.rowCount()):
            p = self._row_profile(row)
            hay = (p["category"] + " " + p["name"]).lower()
            self.table.setRowHidden(row, bool(needle) and needle not in hay)

    def _edit_name(self, row):
        self.table.selectRow(row)
        self.table.editItem(self.table.item(row, self.col["name"]))

    # -- actions -------------------------------------------------------------

    def _add(self):
        row = self._current_row()
        base = self._row_profile(row) if row >= 0 else {"category": "Custom", "shape": "circle"}
        p = dict(self.schema["new"], category=base["category"], shape=base["shape"])
        new_row = row + 1 if row >= 0 else self.table.rowCount()
        self._insert_row(new_row, p)
        self.filter_edit.clear()
        self._edit_name(new_row)

    def _duplicate(self):
        row = self._current_row()
        if row < 0:
            return
        p = self._row_profile(row)
        p["name"] += " copy"
        self._insert_row(row + 1, p)
        self._edit_name(row + 1)

    def _remove(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        for row in rows:
            self.table.removeRow(row)

    def _move(self, step):
        row = self._current_row()
        target = row + step
        if row < 0 or not 0 <= target < self.table.rowCount():
            return
        p = self._row_profile(row)
        self.table.removeRow(row)
        self._insert_row(target, p)
        self.table.selectRow(target)

    def _restore_defaults(self):
        answer = QtGui.QMessageBox.question(
            self, "Restore defaults",
            "Replace all profiles in this list with the built-in defaults?\n"
            "(Nothing is saved until you press Save.)",
        )
        if answer == QtGui.QMessageBox.Yes:
            self.filter_edit.clear()
            self._fill(self.schema["defaults"]())

    def profiles(self):
        return [self._row_profile(r) for r in range(self.table.rowCount())]

    def accept(self):
        seen = set()
        for row, p in enumerate(self.profiles()):
            error = self.schema["validate"](p)
            key = (p["category"], p["name"])
            if error is None and key in seen:
                error = "Duplicate profile '%s / %s'" % key
            if error:
                self.filter_edit.clear()
                self.table.selectRow(row)
                QtGui.QMessageBox.warning(self, "Invalid profile", "Row %d: %s" % (row + 1, error))
                return
            seen.add(key)
        try:
            self.schema["save"](self.profiles())
        except OSError as e:
            QtGui.QMessageBox.critical(self, "Save failed", str(e))
            return
        super().accept()


def open_manager(parent=None, select=None, schema=POCKET):
    """Show the dialog modally. Returns True if profiles were saved."""
    dialog = ProfileManagerDialog(parent, select, schema)
    return dialog.exec() == QtGui.QDialog.Accepted


class CommandProfileManager:
    def GetResources(self):
        return {
            "Pixmap": icon("APD_ProfileManager.svg"),
            "MenuText": "Pocket profiles...",
            "ToolTip": "Create, edit or remove the predefined profiles used by the Flush Pocket tool",
        }

    def Activated(self):
        open_manager()

    def IsActive(self):
        return True


Gui.addCommand("APD_ProfileManager", CommandProfileManager())
