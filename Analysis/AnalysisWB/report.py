"""Mass properties report dialog."""

import html

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

from . import icon, massprops as MP


def _q(value, unit):
    return App.Units.Quantity(value, App.Units.Unit(unit)).UserString


def _vec(v):
    return "(%s, %s, %s)" % (_q(v.x, "mm"), _q(v.y, "mm"), _q(v.z, "mm"))


def _num(x):
    return "%.6g" % x


def _material_text(material, source):
    if material is None:
        return "—"
    return material + ("" if source == "own" else " (%s)" % source)


def result_html(r):
    p = r.props
    unit = MP.inertia_unit()
    f = MP.INERTIA_UNITS[unit]
    e = html.escape
    out = ["<h3>%s <small>(%s)</small></h3>" % (e(r.obj.Label), r.kind)]
    rows = [("Mass", _q(p.mass, "kg")), ("Volume", _q(p.volume, "mm^3")),
            ("Surface area", _q(p.area, "mm^2")), ("Center of gravity", _vec(p.cog))]
    if r.kind == "component":
        rows.insert(0, ("Material", _material_text(r.material, r.source)))
        if r.override is not None:
            rows[1] = ("Mass", "%s (mass override%s)" % (
                _q(p.mass, "kg"), "" if r.override is r.obj else " from " + r.override.Label))
            if r.material_mass is not None:
                rows.insert(2, ("Material mass", "%s (density × volume)"
                                % _q(r.material_mass, "kg")))
    else:
        rows.insert(0, ("Components", str(len(r.components))))
    out.append("<table cellspacing='0' cellpadding='3'>%s</table>" % "".join(
        "<tr><td><b>%s</b></td><td>%s</td></tr>" % (e(a), e(b)) for a, b in rows))

    if p.mass > 0:
        t = p.tensor
        ixy, ixz, iyz = p.products()
        out.append("<p><b>Inertia at the center of gravity, global axes</b> [%s]</p>" % unit)
        out.append(
            "<table border='1' cellspacing='0' cellpadding='3'>"
            "<tr><td>Ixx = %s</td><td>Ixy = %s</td><td>Ixz = %s</td></tr>"
            "<tr><td></td><td>Iyy = %s</td><td>Iyz = %s</td></tr>"
            "<tr><td></td><td></td><td>Izz = %s</td></tr></table>"
            % tuple(_num(x * f) for x in (t[0][0], ixy, ixz, t[1][1], iyz, t[2][2])))
        (i1, i2, i3), axes = p.principal()
        out.append("<p><b>Principal moments</b> [%s]</p><table cellspacing='0' cellpadding='3'>"
                   % unit)
        for name, value, axis in (("I1", i1, axes[0]), ("I2", i2, axes[1]), ("I3", i3, axes[2])):
            out.append("<tr><td>%s = %s</td><td>axis (%.4f, %.4f, %.4f)</td></tr>"
                       % (name, _num(value * f), axis.x, axis.y, axis.z))
        out.append("</table>")

    if r.components:
        out.append("<p><b>Components</b></p><table border='1' cellspacing='0' cellpadding='3'>"
                   "<tr><th>Component</th><th>Material</th><th>Mass</th><th>%</th>"
                   "<th>Volume</th><th>Center of gravity</th></tr>")
        for c in sorted(r.components, key=lambda c: -c.props.mass):
            share = 100.0 * c.props.mass / p.mass if p.mass > 0 else 0.0
            material = _material_text(c.material, c.source)
            if c.override is not None:
                material += "; mass override"
                if c.material_mass:
                    material += " (%.0f%% of material mass)" % (
                        100.0 * c.props.mass / c.material_mass)
            out.append("<tr><td>%s</td><td>%s</td><td>%s</td><td>%.1f</td><td>%s</td>"
                       "<td>%s</td></tr>" % (
                           e(" / ".join(c.path)), e(material), _q(c.props.mass, "kg"), share,
                           _q(c.props.volume, "mm^3"), _vec(c.props.cog)))
        out.append("</table>")
    for note in r.notes:
        out.append("<p style='color:#b05000'>%s</p>" % e(note))
    return "".join(out)


class ReportDialog(QtGui.QDialog):
    def __init__(self, results, parent=None):
        super().__init__(parent or Gui.getMainWindow())
        self.setWindowTitle("Mass Properties")
        self.setWindowIcon(QtGui.QIcon(icon("Analysis_MassProperties.svg")))
        self.resize(820, 640)
        layout = QtGui.QVBoxLayout(self)
        self.browser = QtGui.QTextBrowser()
        self.browser.setHtml("<hr>".join(result_html(r) for r in results))
        layout.addWidget(self.browser)
        box = QtGui.QDialogButtonBox(QtGui.QDialogButtonBox.Close)
        copy = box.addButton("Copy", QtGui.QDialogButtonBox.ActionRole)
        copy.clicked.connect(
            lambda: QtGui.QApplication.clipboard().setText(self.browser.toPlainText()))
        box.rejected.connect(self.reject)
        layout.addWidget(box)


_open = []  # keep non-modal dialogs alive


def show(results):
    dlg = ReportDialog(results)
    dlg.setAttribute(QtCore.Qt.WA_DeleteOnClose)
    _open.append(dlg)
    dlg.finished.connect(lambda _r: _open.remove(dlg) if dlg in _open else None)
    dlg.show()
