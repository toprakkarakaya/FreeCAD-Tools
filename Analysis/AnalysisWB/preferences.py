"""Preferences page: Edit > Preferences > Analysis."""

from PySide import QtGui

from . import massprops as MP, params


class PreferencePage:
    def __init__(self, parent=None):
        self.form = QtGui.QWidget(parent)
        self.form.setWindowTitle("Analysis")
        layout = QtGui.QFormLayout(self.form)

        self.unit = QtGui.QComboBox()
        self.unit.addItems(list(MP.INERTIA_UNITS))
        layout.addRow("Moment of inertia unit:", self.unit)

        self.include_hidden = QtGui.QCheckBox("Include hidden components in assemblies")
        self.include_hidden.setToolTip(
            "Off: components hidden in the tree are left out of assembly mass properties. "
            "Objects consumed by other features (e.g. the base of a Cut) are always left out.")
        layout.addRow(self.include_hidden)

        self.update_components = QtGui.QCheckBox(
            "Store mass properties on each component when analysing an assembly")
        layout.addRow(self.update_components)

        self.show_report = QtGui.QCheckBox("Show the report after calculating")
        layout.addRow(self.show_report)

    def loadSettings(self):
        p = params()
        self.unit.setCurrentText(MP.inertia_unit())
        self.include_hidden.setChecked(p.GetBool("IncludeHidden", True))
        self.update_components.setChecked(p.GetBool("UpdateComponents", True))
        self.show_report.setChecked(p.GetBool("ShowReport", True))

    def saveSettings(self):
        p = params()
        p.SetString("InertiaUnit", self.unit.currentText())
        p.SetBool("IncludeHidden", self.include_hidden.isChecked())
        p.SetBool("UpdateComponents", self.update_components.isChecked())
        p.SetBool("ShowReport", self.show_report.isChecked())
