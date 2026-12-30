# Real mouse drags through Qt -> navigation style -> coin draggers (needs a display; the
# offscreen platform doesn't deliver these). A FreeCAD window opens briefly and closes itself.
# Run (from the ImageRef folder): QT_QPA_PLATFORM=xcb freecad tests/test_drag_display.py
# Prints "test_drag_display: all passed" or a traceback. A segfault means the dragger
# callbacks are running without the GIL again.
import faulthandler, math, os, sys, traceback
sys.path.insert(0, os.getcwd())
import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtWidgets

out_path = os.environ.get("IMAGEREF_TEST_OUT")
out = open(out_path, "w", buffering=1) if out_path else sys.stdout
faulthandler.enable(out)


def pump(ms=60):
    t = QtCore.QElapsedTimer()
    t.start()
    while t.elapsed() < ms:
        QtWidgets.QApplication.processEvents()


def run():
    from ImageRefLib import gui
    doc = App.newDocument("Drag")
    im = doc.addObject("Image::ImagePlane", "Img")
    im.ImageFile = os.path.join(App.getResourceDir(), "Mod/Material/Resources/images/default_image.png")
    doc.recompute()
    view = Gui.ActiveDocument.ActiveView
    view.viewTop()
    panel = gui.EditPanel(im)
    Gui.Control.showDialog(panel)
    pump(300)
    view.fitAll()
    pump(300)
    vp = view.graphicsView().viewport()

    def pixels(test):
        # project-to-screen helpers disagree with the drawn frame, so find handles by colour
        img = view.getViewer().grabFramebuffer()
        sx, sy = vp.width() / img.width(), vp.height() / img.height()
        return [(i * sx, j * sy) for j in range(0, img.height(), 2) for i in range(0, img.width(), 2)
                if test(QtGui.QColor(img.pixel(i, j)).getRgb())]

    def send(kind, pos, btn, btns):
        global_pos = QtCore.QPointF(vp.mapToGlobal(pos.toPoint()))
        ev = QtGui.QMouseEvent(kind, pos, global_pos, btn, btns, QtCore.Qt.NoModifier)
        QtWidgets.QApplication.sendEvent(vp, ev)
        pump()

    def drag(start, delta):
        left, none = QtCore.Qt.LeftButton, QtCore.Qt.NoButton
        pos = QtCore.QPointF(*start)
        send(QtCore.QEvent.MouseButtonPress, pos, left, left)
        for i in range(1, 6):
            pos = QtCore.QPointF(start[0] + delta[0] * i / 5, start[1] + delta[1] * i / 5)
            send(QtCore.QEvent.MouseMove, pos, none, left)
        send(QtCore.QEvent.MouseButtonRelease, pos, left, none)
        pump(200)

    is_tab = lambda c: c[1] > 200 and c[0] < 60 and c[2] < 60  # green tabs
    is_knob = lambda c: c[2] > 150 and c[0] < 110 and c[1] < 170 and c[2] - c[0] > 80  # blue knob

    # 1. corner tab: grow, keep aspect
    x0, y0 = im.XSize.Value, im.YSize.Value
    tabs = pixels(is_tab)
    corner = max(tabs, key=lambda q: q[0] - q[1])  # top-right
    drag((corner[0] - 1, corner[1] + 1), (40, -15))
    assert im.XSize.Value > x0 * 1.05, ("corner drag did not resize", im.XSize)
    assert abs(im.YSize.Value / im.XSize.Value - y0 / x0) < 1e-6, "aspect kept"
    assert panel.tab.translation.getValue()[0] == 0, "re-based after the drag"

    # 2. move arrows at the image centre
    tabs = pixels(is_tab)
    cx = (min(q[0] for q in tabs) + max(q[0] for q in tabs)) / 2
    cy = (min(q[1] for q in tabs) + max(q[1] for q in tabs)) / 2
    base, size = im.Placement.Base, im.XSize.Value
    drag((cx, cy), (30, 20))
    moved = im.Placement.Base - base
    assert moved.Length > 1 and abs(moved.z) < 1e-9, ("move handle did not move in-plane", moved)
    assert abs(im.XSize.Value - size) < 1e-9

    # 3. rotate knob
    knob = pixels(is_knob)
    assert knob, "rotate knob not drawn"
    kx = sum(q[0] for q in knob) / len(knob)
    ky = sum(q[1] for q in knob) / len(knob)
    centre = im.Placement.Base
    drag((kx, ky), (80, 0))
    angle = im.Placement.Rotation.Angle
    assert angle > 0.1, ("rotate knob did not rotate", im.Placement)
    assert im.Placement.Base.isEqual(centre, 1e-6), "rotation is about the centre"
    assert abs(abs(panel.rotate.value()) - math.degrees(angle)) < 0.01  # field shows 2 decimals

    panel.accept()
    out.write("test_drag_display: all passed\n")


def main():
    try:
        run()
    except Exception:
        out.write(traceback.format_exc())
    os._exit(0)


QtCore.QTimer.singleShot(1500, main)
