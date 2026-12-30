# Run (from the ImageRef folder): QT_QPA_PLATFORM=offscreen freecad tests/test_gui.py
# Prints "test_gui: all passed" or a traceback, then exits.
import os, sys, tempfile, traceback
sys.path.insert(0, os.getcwd())
import FreeCAD as App
import FreeCADGui as Gui
import Part


def run():
    from PySide import QtGui, QtWidgets
    from ImageRefLib import gui, core
    from pivy import coin
    import math
    V = App.Vector
    gui.register()

    png = os.path.join(tempfile.mkdtemp(), "ref.png")
    img = QtGui.QImage(200, 100, QtGui.QImage.Format_RGB32)
    img.fill(0x3366aa)
    assert img.save(png)
    QtWidgets.QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (png, ""))

    doc = App.newDocument("T")
    body = doc.addObject("PartDesign::Body", "Body")
    body.Placement.Base = V(50, 0, 0)
    sk = body.newObject("Sketcher::SketchObject", "Sketch")
    sk.AttachmentSupport = [(body.Origin.OriginFeatures[3], "")]
    sk.MapMode = "FlatFace"
    pts = [V(0, 0, 0), V(40, 0, 0), V(40, 20, 0), V(0, 20, 0)]
    for a, b in zip(pts, pts[1:] + pts[:1]):
        sk.addGeometry(Part.LineSegment(a, b))
    pad = body.newObject("PartDesign::Pad", "Pad")
    pad.Profile, pad.Length = sk, 10
    doc.recompute()
    top = next(n for n, f in enumerate(pad.Shape.Faces, 1)
               if f.normalAt(0, 0).isEqual(V(0, 0, 1), 1e-9) and f.CenterOfMass.z > 9)

    # Insert on a face: centred on it, fitted inside, aspect 0.5, just above it
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(doc.Name, "Body", f"Pad.Face{top}")
    Gui.runCommand("ImageRef_Insert")
    im = doc.getObject("ImageRef")
    assert im and abs(im.YSize.Value / im.XSize.Value - 0.5) < 1e-6, im
    assert abs(im.XSize.Value - 36) < 1e-6, im.XSize  # 0.9 * 40, height 18 <= 0.9*20
    assert im.Placement.Base.isEqual(V(70, 10, 10 + gui.FACE_GAP), 1e-6), im.Placement
    QtWidgets.QApplication.processEvents()
    assert Gui.Control.activeDialog(), "edit panel should open after insert"
    Gui.Control.activeTaskDialog().reject()
    assert doc.getObject("ImageRef"), "cancelling the edit panel must keep the inserted image"

    # Edit panel: right edge tab drag with keep aspect -> height follows, left edge fixed
    p = gui.EditPanel(im)
    Gui.Control.showDialog(p)
    left = im.Placement.Base.x - im.XSize.Value / 2
    p.on_start("tab")
    p.tab.translation = (2, 0, 0)
    p.tab.scaleFactor = (20, 9, 1)  # half-size 18 -> 20, right edge moved
    p.on_finish()
    assert abs(im.XSize.Value - 40) < 1e-6 and abs(im.YSize.Value - 20) < 1e-6, (im.XSize, im.YSize)
    assert abs(im.Placement.Base.x - im.XSize.Value / 2 - left) < 1e-6
    assert abs(p.width.value() - 40) < 1e-6
    assert p.tab.translation.getValue()[0] == 0, "finish re-bases the draggers"
    # move handle: drags in the image plane, size unchanged
    before = im.Placement.Base
    p.on_start("move")
    k = p.hxf.scaleFactor.getValue()[0]
    p.move.translation = (5 / k, -3 / k, 0)
    p.on_finish()
    assert im.Placement.Base.isEqual(before + V(5, -3, 0), 1e-6), im.Placement
    assert abs(im.XSize.Value - 40) < 1e-6
    # rotate handle: spins about the image centre, rotate field follows
    p.on_start("rot")
    p.rot.rotation = coin.SbRotation(coin.SbVec3f(0, 0, 1), math.radians(30))
    p.on_finish()
    assert im.Placement.Base.isEqual(before + V(5, -3, 0), 1e-6)
    assert im.Placement.Rotation.isSame(App.Rotation(V(0, 0, 1), 30), 1e-6), im.Placement
    assert abs(p.rotate.value() - 30) < 1e-6
    p.height.setValue(10)  # typed height, aspect kept
    assert abs(im.XSize.Value - 20) < 1e-6
    p.rotate.setValue(90)
    assert im.Placement.Rotation.multVec(V(1, 0, 0)).isEqual(V(0, 1, 0), 1e-6)
    p.offset.setValue(5)
    assert abs(im.Placement.Base.z - (15 + gui.FACE_GAP)) < 1e-6
    p.keep.setChecked(False)
    p.width.setValue(30)
    assert abs(im.YSize.Value - 10) < 1e-6
    p.on_reset()
    assert abs(im.YSize.Value - 15) < 1e-6
    p.opacity.setValue(40)
    assert im.ViewObject.Transparency == 60
    p.reject()
    assert abs(im.XSize.Value - 36) < 1e-6 and im.ViewObject.Transparency == 0, "cancel restores"
    assert not Gui.Control.activeDialog()

    p = gui.EditPanel(im)
    Gui.Control.showDialog(p)
    p.width.setValue(10)
    p.accept()
    assert abs(im.XSize.Value - 10) < 1e-6, "OK keeps edits"

    # Place on sketch: centred on the sketch geometry, just behind its plane, keeping size
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(doc.Name, "ImageRef")
    Gui.Selection.addSelection(doc.Name, "Body", "Sketch.")
    assert Gui.Command.get("ImageRef_PlaceOn").isActive()
    Gui.runCommand("ImageRef_PlaceOn")
    assert abs(im.XSize.Value - 10) < 1e-6
    assert im.Placement.Base.isEqual(V(70, 10, gui.SKETCH_GAP), 1e-6), im.Placement

    # Insert into a sketch with geometry: covers the sketch, centred on it
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(doc.Name, "Body", "Sketch.")
    Gui.runCommand("ImageRef_Insert")
    QtWidgets.QApplication.processEvents()
    Gui.Control.activeTaskDialog().accept()
    im2 = doc.getObject("ImageRef001")
    assert abs(im2.XSize.Value - 48) < 1e-6, im2.XSize  # 1.2 * 40
    assert im2.Placement.Base.isEqual(V(70, 10, gui.SKETCH_GAP), 1e-6), im2.Placement

    # Scale by two points: click two spots, enter the real distance
    view = Gui.ActiveDocument.ActiveView
    view.viewTop()
    view.fitAll()
    picker = gui.PointPicker(im2, "Scale by two points", gui.ScalePointsCommand.scale)
    centre = im2.getGlobalPlacement().Base
    a, b = centre + V(-10, 0, 0), centre + V(10, 0, 0)
    pa, pb = view.getPointOnViewport(a), view.getPointOnViewport(b)
    QtWidgets.QInputDialog.getDouble = staticmethod(lambda *a, **k: (40.0, True))
    picker.on_click({"State": "DOWN", "Button": "BUTTON1", "Position": tuple(pa)})
    picker.on_click({"State": "DOWN", "Button": "BUTTON1", "Position": tuple(pb)})
    measured = (picker.points[1] - picker.points[0]).Length
    picker.ask()
    factor = 40.0 / measured
    assert abs(im2.XSize.Value - 48 * factor) < 1e-6, (im2.XSize, factor)
    assert abs(factor - 2) < 0.1, factor  # pixel rounding of the clicks
    # the first clicked point stays where it was
    assert (im2.getGlobalPlacement().Base - picker.points[0]).isEqual(
        (centre - picker.points[0]) * factor, 1e-6)
    assert picker.node is None

    # Align line to axis: picked edge tilted 20 deg -> becomes horizontal, first point fixed
    gpl = im2.getGlobalPlacement()
    p1 = gpl.multVec(V(-5, -2, 0))
    p2 = p1 + gpl.Rotation.multVec(App.Rotation(V(0, 0, 1), 20).multVec(V(10, 0, 0)))
    asked = []
    choose = lambda default: asked.append(default) or default
    gui.AlignLineCommand.align(im2, p1, p2, choose=choose)
    assert asked == ["h"], asked
    new = im2.getGlobalPlacement()
    q1, q2 = (new.multVec(gpl.inverse().multVec(p)) for p in (p1, p2))
    assert q1.isEqual(p1, 1e-6) and abs((q2 - q1).normalize().dot(V(1, 0, 0))) > 1 - 1e-9, (q1, q2)
    # vertical choice against a selected sketch's axes (sketch rotated 30 deg in its plane)
    ref = App.Rotation(V(0, 0, 1), 30)
    gui.AlignLineCommand.align(im2, q1, q2, ref, choose=lambda d: "v")
    new2 = im2.getGlobalPlacement()
    r1, r2 = (new2.multVec(new.inverse().multVec(p)) for p in (q1, q2))
    assert abs((r2 - r1).normalize().dot(ref.multVec(V(0, 1, 0)))) > 1 - 1e-9
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(doc.Name, im2.Name)
    assert Gui.Command.get("ImageRef_AlignLine").isActive()

    # Insert while a sketch is open: goes on that sketch, no edit panel over the sketcher
    Gui.Selection.clearSelection()
    Gui.ActiveDocument.setEdit(sk)
    Gui.runCommand("ImageRef_Insert")
    QtWidgets.QApplication.processEvents()
    im3 = doc.getObject("ImageRef002")
    assert im3.Placement.Base.isEqual(V(70, 10, gui.SKETCH_GAP), 1e-6), im3.Placement
    assert Gui.ActiveDocument.getInEdit().Object == sk
    Gui.ActiveDocument.resetEdit()

    Gui.activateWorkbench("ImageRefWorkbench")
    for c in gui.COMMANDS:
        assert Gui.Command.get(c), c


out = os.environ.get("IMAGEREF_TEST_OUT")
try:
    run()
    msg = "test_gui: all passed\n"
except Exception:
    msg = traceback.format_exc()
if out:
    open(out, "w").write(msg)
print(msg)
os._exit(0)
