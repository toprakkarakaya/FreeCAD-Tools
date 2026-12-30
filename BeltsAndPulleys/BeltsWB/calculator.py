"""Belt drive calculator: two pulleys and a center distance in, a fitting belt out.

The belt needs a whole number of teeth, so the calculator picks one (nearest,
shorter or longer than the exact length, or a custom count) and reports the
center distance at which that belt fits. It can create the belt around the
pulleys, the pulleys themselves, and printable (compact) versions of the belt.
The created pulleys and printable belts follow the drive belt through expressions:
changing its teeth updates everything.
"""

import math

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

from . import belt as B, geometry as G, icon, profiles as P, pulley as PU

CHOICES = ["Nearest", "Shorter (tighter)", "Longer (looser)", "Custom"]


def _spin(lo, hi, val, suffix="", decimals=None):
    w = QtGui.QDoubleSpinBox() if decimals is not None else QtGui.QSpinBox()
    if decimals is not None:
        w.setDecimals(decimals)
    w.setRange(lo, hi)
    w.setValue(val)
    w.setSuffix(suffix)
    return w


class CalculatorPanel:
    def __init__(self):
        self.form = QtGui.QWidget()
        self.form.setWindowTitle("Belt drive calculator")
        self.form.setWindowIcon(QtGui.QIcon(icon("Belts_Calculator.svg")))
        layout = QtGui.QVBoxLayout(self.form)

        box = QtGui.QGroupBox("Drive")
        f = QtGui.QFormLayout(box)
        self.profile = QtGui.QComboBox()
        self.profile.addItems(list(P.PROFILES))
        self.teeth1 = _spin(4, 1000, 20)
        self.teeth2 = _spin(4, 1000, 20)
        self.center = _spin(1, 100000, 150, " mm", 3)
        self.width = _spin(0.5, 1000, 6, " mm", 2)
        f.addRow("Profile", self.profile)
        f.addRow("Pulley 1 teeth", self.teeth1)
        f.addRow("Pulley 2 teeth", self.teeth2)
        f.addRow("Center distance", self.center)
        f.addRow("Belt width", self.width)
        layout.addWidget(box)

        box = QtGui.QGroupBox("Belt")
        f = QtGui.QFormLayout(box)
        self.choice = QtGui.QComboBox()
        self.choice.addItems(CHOICES)
        self.teeth = _spin(2, 100000, 100)
        self.result = QtGui.QLabel()
        self.result.setWordWrap(True)
        self.result.setTextFormat(QtCore.Qt.RichText)
        f.addRow("Belt teeth", self.choice)
        f.addRow("", self.teeth)
        f.addRow(self.result)
        layout.addWidget(box)

        box = QtGui.QGroupBox("Create")
        v = QtGui.QVBoxLayout(box)
        self.make_drive = QtGui.QCheckBox("Belt around the pulleys")
        self.make_pulleys = QtGui.QCheckBox("Pulleys")
        self.make_compact = QtGui.QCheckBox("Closed belt for printing")
        self.make_open = QtGui.QCheckBox("Open belt of the same length, straight")
        self.make_open_compact = QtGui.QCheckBox("Open belt of the same length, for printing")
        for w, on in ((self.make_drive, True), (self.make_pulleys, True), (self.make_compact, True),
                      (self.make_open, False), (self.make_open_compact, False)):
            w.setChecked(on)
            v.addWidget(w)
        h = QtGui.QFormLayout()
        self.bore = _spin(0, 1000, 5, " mm", 2)
        h.addRow("Pulley bore", self.bore)
        v.addLayout(h)
        self.as_bodies = QtGui.QCheckBox("Pulleys as PartDesign bodies")
        self.as_bodies.setToolTip("Put each pulley in a PartDesign Body as its base feature, so "
                                  "you can add pockets, fillets, chamfers... on it")
        self.as_bodies.setChecked(PU.make_body_default())
        v.addWidget(self.as_bodies)
        layout.addWidget(box)

        box = QtGui.QGroupBox("Print layout")
        f = QtGui.QFormLayout(box)
        self.print_layout = QtGui.QComboBox()
        self.print_layout.addItems(["Compact", "Circle"])
        self.print_layout.setToolTip("Compact: folded in S shapes. Circle: closed belts as a ring, "
                                     "open belts as a spiral coil")
        self.max_row = _spin(10, 10000, 200, " mm", 1)
        self.max_row.setToolTip("Longest straight row: about the print bed size minus a margin")
        self.gap = _spin(0.1, 20, 0.8, " mm", 2)
        self.gap.setToolTip("Space between neighbouring rows and strands")
        self.stretch = _spin(0, 50, 0, " %", 2)
        self.stretch.setToolTip("Print the belt this much shorter so it is tensioned on the pulleys")
        f.addRow("Layout", self.print_layout)
        f.addRow("Max row length", self.max_row)
        f.addRow("Gap", self.gap)
        f.addRow("Prestretch", self.stretch)
        layout.addWidget(box)
        layout.addStretch()

        for w in (self.teeth1, self.teeth2, self.teeth, self.center, self.width, self.max_row,
                  self.gap, self.stretch):
            w.valueChanged.connect(self.update)
        self.profile.currentIndexChanged.connect(self.update)
        self.choice.currentIndexChanged.connect(self.update)
        self.print_layout.currentIndexChanged.connect(self.update)
        self.make_compact.toggled.connect(self.update)
        self.make_open_compact.toggled.connect(self.update)
        self.make_pulleys.toggled.connect(self.bore.setEnabled)
        self.make_pulleys.toggled.connect(self.as_bodies.setEnabled)
        self.update()

    # ------------------------------------------------------------ calculation

    def calc(self):
        """Drive for the chosen belt, plus the exact teeth count for the wanted center."""
        prof = P.PROFILES[self.profile.currentText()]
        z1, z2 = self.teeth1.value(), self.teeth2.value()
        r1, r2 = G.pitch_radius(z1, prof.pitch), G.pitch_radius(z2, prof.pitch)
        c = self.center.value()
        if c <= abs(r1 - r2):
            raise ValueError("Center distance must exceed %.2f mm" % abs(r1 - r2))
        exact = G.drive_length(r1, r2, c) / prof.pitch
        choice = self.choice.currentIndex()
        if choice == 3:
            n = self.teeth.value()
        elif choice == 1:
            n = math.floor(exact + 1e-9)
        elif choice == 2:
            n = math.ceil(exact - 1e-9)
        else:
            n = round(exact)
        return prof, exact, G.Drive.from_belt(prof.pitch, z1, z2, n), n

    def update(self, *_):
        custom = self.choice.currentIndex() == 3
        self.teeth.setEnabled(custom)
        try:
            prof, exact, drive, n = self.calc()
        except ValueError as e:
            self.result.setText("<span style='color:#c0392b'>%s</span>" % e)
            self.ok = False
            return
        self.ok = True
        if not custom:
            self.teeth.blockSignals(True)
            self.teeth.setValue(n)
            self.teeth.blockSignals(False)
        lines = [
            "Pitch diameters: %.3f / %.3f mm" % (2 * drive.r1, 2 * drive.r2),
            "Exact belt for %.2f mm: %.3f mm = %.2f teeth"
            % (self.center.value(), exact * prof.pitch, exact),
            "<b>Belt: %d teeth, %.1f mm</b>" % (n, n * prof.pitch),
            "<b>Center distance: %.3f mm</b> (%+.3f mm)" % (drive.center, drive.center - self.center.value()),
            "Wrap on the small pulley: %.1f°, %.1f teeth in mesh"
            % (math.degrees(min(drive.wrap1, drive.wrap2)), drive.teeth_in_mesh()),
        ]
        warnings = []
        if drive.teeth_in_mesh() < 6:
            warnings.append("Fewer than 6 teeth in mesh: the belt may skip under load.")
        if drive.center < drive.r1 + drive.r2 + 2 * prof.height:
            warnings.append("The pulleys overlap at this center distance.")
        small = min(self.teeth1.value(), self.teeth2.value())
        if small < prof.min_teeth:
            warnings.append("%s pulleys should have at least %d teeth." % (prof.name, prof.min_teeth))
        if self.make_compact.isChecked() or self.make_open_compact.isChecked():
            try:
                scale = 1 / (1 + self.stretch.value() / 100)
                layout = self.print_layout.currentText()
                for closed, check in ((True, self.make_compact), (False, self.make_open_compact)):
                    if not check.isChecked():
                        continue
                    _, rows, size = B.layout_path(prof, n, closed, layout, self.max_row.value(),
                                                  0, self.gap.value(), 0.0, scale)
                    kind = "Closed" if closed else "Open"
                    if layout == "Compact":
                        lines.append("%s print belt: %d row%s of %.1f mm"
                                     % (kind, rows, "" if rows == 1 else "s", size))
                    elif closed:
                        lines.append("Closed print belt: ring of %.1f mm pitch diameter" % (2 * size))
                    else:
                        lines.append("Open print belt: spiral of %d turns, about %.0f mm across"
                                     % (rows, 2 * (size + prof.thickness)))
            except ValueError as e:
                warnings.append(str(e))
        text = "<br>".join(lines)
        if warnings:
            text += "<br><span style='color:#c0392b'>%s</span>" % "<br>".join(warnings)
        self.result.setText(text)

    # ------------------------------------------------------------ creation

    def create(self):
        prof, _, drive, n = self.calc()
        doc = App.ActiveDocument or App.newDocument("BeltDrive")
        doc.openTransaction("Belt drive")
        try:
            self._create(doc, prof, drive, n)
        except Exception:
            doc.abortTransaction()
            raise
        doc.commitTransaction()
        if self.make_pulleys.isChecked():
            PU.set_make_body_default(self.as_bodies.isChecked())
        if App.GuiUp:
            Gui.SendMsgToActiveView("ViewFit")

    def _create(self, doc, prof, drive, n):
        width = self.width.value()
        z1, z2 = drive.teeth1, drive.teeth2
        group = doc.addObject("App::DocumentObjectGroup", "BeltDrive")
        group.Label = "%s drive %dT-%dT, %dT belt" % (prof.name, z1, z2, n)
        common = dict(Profile=prof.name, Width=width)
        printing = dict(MaxRowLength=self.max_row.value(), Gap=self.gap.value(),
                        Prestretch=self.stretch.value())

        master = None
        if self.make_drive.isChecked():
            master = B.make(doc, "DriveBelt", Teeth=n, Layout="Pulleys", Pulley1Teeth=z1,
                            Pulley2Teeth=z2, **common)
            group.addObject(master)

        if self.make_pulleys.isChecked():
            pulley_width = width + 1.0
            a1, a2 = drive.pulley_angles()
            for i, (z, x, angle) in enumerate(((z1, 0.0, a1), (z2, drive.center, a2)), 1):
                p = PU.make(doc, "Pulley%d" % i, Teeth=z, Width=pulley_width,
                            BoreShape="Round" if self.bore.value() > 0 else "None",
                            BoreDiameter=self.bore.value(), Profile=prof.name)
                p.Placement = App.Placement(App.Vector(x, 0, 0),
                                            App.Rotation(App.Vector(0, 0, 1), math.degrees(angle)))
                if master is not None:
                    p.setExpression("Teeth", "%s.Pulley%dTeeth" % (master.Name, i))
                    p.setExpression(".Placement.Rotation.Angle", "%s.Pulley%dAngle" % (master.Name, i))
                    if i == 2:
                        p.setExpression(".Placement.Base.x", "%s.CenterDistance" % master.Name)
                group.addObject(p)
                if self.as_bodies.isChecked():
                    PU.make_body(p)  # takes over the placement expressions and group slot
            if master is not None:  # center the belt on the toothed section
                master.Placement = App.Placement(App.Vector(0, 0, (pulley_width - width) / 2),
                                                 App.Rotation())

        printable = []
        for check, kind, layout, name in (
                (self.make_compact, "Closed", self.print_layout.currentText(), "PrintBelt"),
                (self.make_open, "Open", "Straight", "OpenBelt"),
                (self.make_open_compact, "Open", self.print_layout.currentText(), "PrintOpenBelt")):
            if check.isChecked():
                b = B.make(doc, name, Teeth=n, Type=kind, Layout=layout, **common, **printing)
                if master is not None:
                    b.setExpression("Teeth", "%s.Teeth" % master.Name)
                printable.append(b)
                group.addObject(b)

        doc.recompute()
        # lay the printable belts out below the drive
        y = -max(drive.r1, drive.r2) - 15
        for b in printable:
            bb = b.Shape.BoundBox
            b.Placement = App.Placement(App.Vector(-bb.XMin, y - bb.YMax, 0), App.Rotation())
            y -= bb.YLength + 10
        doc.recompute()

    # ------------------------------------------------------------ task dialog

    def getStandardButtons(self):
        return QtGui.QDialogButtonBox.Ok | QtGui.QDialogButtonBox.Cancel

    def accept(self):
        if not self.ok:
            return False
        try:
            self.create()
        except Exception as e:
            App.Console.PrintError("Belt drive calculator: %s\n" % e)
            QtGui.QMessageBox.warning(self.form, "Belt drive calculator", str(e))
            return False
        Gui.Control.closeDialog()
        return True

    def reject(self):
        Gui.Control.closeDialog()
        return True
