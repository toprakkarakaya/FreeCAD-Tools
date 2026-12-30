"""Geometry tests. Run with: freecadcmd tests/test_belts.py"""

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import FreeCAD as App  # noqa: E402

from BeltsWB import belt as B, geometry as G, profiles as P, pulley as PU  # noqa: E402


class DriveMath(unittest.TestCase):
    def test_solve_center_inverts_length(self):
        r1, r2 = G.pitch_radius(20, 2), G.pitch_radius(60, 2)
        for c in (40.0, 120.0, 500.0):
            self.assertAlmostEqual(G.solve_center(r1, r2, G.drive_length(r1, r2, c)), c, places=6)

    def test_equal_pulleys(self):
        r = G.pitch_radius(20, 2)
        self.assertAlmostEqual(G.drive_length(r, r, 100), 2 * math.pi * r + 200, places=9)

    def test_paths_have_belt_length(self):
        prof = P.PROFILES["GT2-2M"]
        drive = G.Drive.from_belt(2, 16, 30, 77)
        self.assertAlmostEqual(drive.path().length, 154, places=6)
        for closed in (True, False):
            for layout in ("Straight", "Compact", "Circle"):
                path, _, _ = B.layout_path(prof, 333, closed, layout, 120, 0, 0.8, 0)
                self.assertAlmostEqual(path.length, 666, places=6)

    def test_closed_paths_close(self):
        prof = P.PROFILES["HTD-5M"]
        for path in (G.Drive.from_belt(5, 20, 41, 120).path(),
                     B.layout_path(prof, 300, True, "Compact", 150, 0, 0.8, 0)[0]):
            last = path.segments[-1]
            end = last.state(last.length)
            self.assertAlmostEqual(end[0], path.segments[0].x, places=6)
            self.assertAlmostEqual(end[1], path.segments[0].y, places=6)

    def test_rows_fit(self):
        prof = P.PROFILES["GT2-2M"]
        _, rows, row = B.layout_path(prof, 500, False, "Compact", 180, 0, 0.8, 0)
        self.assertLessEqual(row, 180)
        _, rows2, _ = B.layout_path(prof, 500, False, "Compact", 180, rows - 1, 0.8, 0)
        self.assertEqual(rows2, rows - 1)


class Shapes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = App.newDocument("BeltsTest")

    @classmethod
    def tearDownClass(cls):
        App.closeDocument(cls.doc.Name)

    def check(self, obj):
        self.doc.recompute()
        self.assertEqual(obj.State, ["Up-to-date"], getattr(obj.Proxy, "last_error", ""))
        self.assertTrue(obj.Shape.isValid())
        self.assertEqual(len(obj.Shape.Solids), 1)
        return obj.Shape

    def test_belts(self):
        for name in P.PROFILES:
            for kw in (dict(Layout="Pulleys", Pulley1Teeth=20, Pulley2Teeth=33),
                       dict(Layout="Compact", MaxRowLength=60),
                       dict(Type="Open", Layout="Compact", MaxRowLength=60, Prestretch=2),
                       dict(Layout="Circle"),
                       dict(Type="Open", Layout="Circle")):
                with self.subTest(profile=name, **kw):
                    self.check(B.make(self.doc, Profile=name, Teeth=90, **kw))

    def test_pulleys(self):
        for bore in PU.BORES:
            for flanges in PU.SIDES:
                with self.subTest(bore=bore, flanges=flanges):
                    self.check(PU.make(self.doc, Teeth=24, BoreShape=bore, Flanges=flanges,
                                       Hub="Top" if flanges == "Bottom" else "Bottom",
                                       NutTrap=True))
        for name, prof in P.PROFILES.items():
            with self.subTest(profile=name):
                self.check(PU.make(self.doc, Profile=name, Teeth=max(prof.min_teeth, 16),
                                   HubDiameter=30, BoreDiameter=6))

    def test_belt_meshes_with_pulleys(self):
        """With the default groove clearance the belt clears the pulleys, also where
        it enters and leaves the wrap (there the straight teeth meet curved grooves)."""
        b = B.make(self.doc, Layout="Pulleys", Teeth=70, Pulley1Teeth=18, Pulley2Teeth=36)
        belt = self.check(b)
        for i, x in ((1, 0.0), (2, b.CenterDistance.Value)):
            p = PU.make(self.doc, Teeth=getattr(b, "Pulley%dTeeth" % i), Flanges="None",
                        Hub="None", BoreShape="None")
            shape = self.check(p).copy()
            shape.rotate(App.Vector(), App.Vector(0, 0, 1), getattr(b, "Pulley%dAngle" % i).Value)
            shape.translate(App.Vector(x, 0, 0))
            self.assertLess(belt.common(shape).Volume, 0.01)

    def test_teeth_keep_their_shape(self):
        """Teeth are rigid: on bends they are as wide as on straights."""
        prof = P.PROFILES["GT2-2M"]
        path, _, _ = B.layout_path(prof, 120, False, "Compact", 40, 0, 0.8, 0)
        teeth = [e for e in G.toothed_edges(path, prof, 120)
                 if e.Curve.TypeId == "Part::GeomBSplineCurve"]
        self.assertEqual(len(teeth), 120)
        widths = []
        for e in teeth:  # width 0.6 tooth heights below the tip, along the chord
            a, b = e.Vertexes[0].Point, e.Vertexes[-1].Point
            u = (b - a).normalize()
            pts = e.discretize(400)
            depth = [((p - a).cross(u)).Length for p in pts]
            top = max(depth)
            along = [(p - a).dot(u) for p, d in zip(pts, depth) if d >= top - 0.6 * prof.height]
            widths.append(max(along) - min(along))
        for w in widths:
            self.assertAlmostEqual(w, widths[0], delta=0.05)

    def test_pulley_body(self):
        """A pulley as a body's base feature: the body takes over placement, its
        expressions and the group slot, and PartDesign features build on the pulley."""
        import Part

        b = B.make(self.doc, Layout="Pulleys", Teeth=70, Pulley1Teeth=18, Pulley2Teeth=36)
        grp = self.doc.addObject("App::DocumentObjectGroup", "Drive")
        p = PU.make(self.doc, Teeth=36)
        p.setExpression(".Placement.Base.x", "%s.CenterDistance" % b.Name)
        grp.addObject(p)
        self.doc.recompute()
        body = PU.make_body(p)
        self.assertIs(PU.body_of(p), body)
        self.assertEqual(p.ExpressionEngine, [])
        self.assertIn(body, grp.Group)
        self.assertNotIn(p, grp.Group)
        sk = body.newObject("Sketcher::SketchObject", "Sk")
        sk.addGeometry(Part.Circle(App.Vector(6, 0, 0), App.Vector(0, 0, 1), 1))
        sk.Placement.Base.z = p.Shape.BoundBox.ZMax
        pocket = body.newObject("PartDesign::Pocket", "Pocket")
        pocket.Profile = sk
        pocket.Length = 3
        self.doc.recompute()
        self.assertAlmostEqual(body.Placement.Base.x, b.CenterDistance.Value, places=6)
        self.assertLess(pocket.Shape.Volume, p.Shape.Volume - 1)
        p.Teeth = 40  # editing the pulley updates the body's features
        self.doc.recompute()
        self.assertGreater(p.Shape.BoundBox.XLength, 24.0)
        self.assertAlmostEqual(body.Shape.BoundBox.XLength, p.Shape.BoundBox.XLength, places=3)
        self.assertTrue(body.Shape.isValid())

    def test_profile_switches_to_custom(self):
        p = PU.make(self.doc)
        p.ToothHeight = 0.8
        self.assertEqual(p.Profile, P.CUSTOM)
        p.Profile = "GT2-2M"
        self.assertAlmostEqual(p.ToothHeight.Value, 0.75)


# freecadcmd does not run scripts as __main__
if not __name__.startswith("tests."):
    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(case)
                               for case in (DriveMath, Shapes))
    unittest.TextTestRunner(verbosity=2).run(suite)
