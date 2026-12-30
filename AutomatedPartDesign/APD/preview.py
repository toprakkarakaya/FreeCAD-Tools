"""Temporary Coin3D overlay showing pick markers and profile outlines."""

import FreeCADGui as Gui


class Preview:
    def __init__(self, line_color=(1.0, 0.45, 0.0), marker_color=(0.1, 0.6, 1.0)):
        from pivy import coin

        self.coin = coin
        self.view = None
        self.root = coin.SoSeparator()

        pick = coin.SoPickStyle()
        pick.style = coin.SoPickStyle.UNPICKABLE
        depth = coin.SoDepthBuffer()
        depth.test = False  # always draw on top of the coplanar face
        self.root.addChild(pick)
        self.root.addChild(depth)

        lines = coin.SoSeparator()
        color = coin.SoBaseColor()
        color.rgb = line_color
        style = coin.SoDrawStyle()
        style.lineWidth = 2
        self.line_coords = coin.SoCoordinate3()
        self.line_set = coin.SoLineSet()
        for node in (color, style, self.line_coords, self.line_set):
            lines.addChild(node)

        markers = coin.SoSeparator()
        mcolor = coin.SoBaseColor()
        mcolor.rgb = marker_color
        self.marker_coords = coin.SoCoordinate3()
        self.marker_set = coin.SoMarkerSet()
        self.marker_set.markerIndex = Gui.getMarkerIndex("CIRCLE_FILLED", 9)
        for node in (mcolor, self.marker_coords, self.marker_set):
            markers.addChild(node)

        self.root.addChild(lines)
        self.root.addChild(markers)

        gdoc = Gui.ActiveDocument
        view = gdoc.ActiveView if gdoc else None
        if view is not None and hasattr(view, "getSceneGraph"):
            self.view = view
            view.getSceneGraph().addChild(self.root)

    def update(self, polylines, markers):
        """polylines: list of lists of global Vectors; markers: global Vectors."""
        pts = [p for line in polylines for p in line]
        self.line_coords.point.setNum(0)
        self.line_coords.point.setValues(0, len(pts), [(p.x, p.y, p.z) for p in pts])
        self.line_set.numVertices.setNum(0)
        self.line_set.numVertices.setValues(0, len(polylines), [len(l) for l in polylines])

        self.marker_coords.point.setNum(0)
        self.marker_coords.point.setValues(0, len(markers), [(p.x, p.y, p.z) for p in markers])

    def remove(self):
        if self.view is not None:
            try:
                self.view.getSceneGraph().removeChild(self.root)
            except Exception:
                pass  # view already closed
            self.view = None
