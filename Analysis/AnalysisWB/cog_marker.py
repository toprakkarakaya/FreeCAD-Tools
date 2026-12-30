"""Center of gravity markers in the 3D view (not saved with the document)."""

import FreeCADGui as Gui

_markers = {}  # (doc name, object name) -> (scene graph root, node, translation)


def _key(obj):
    return (obj.Document.Name, obj.Name)


def _marker_index(style, fallback):
    try:
        return Gui.getMarkerIndex(style, 11)
    except Exception:
        return fallback


def _make(obj):
    from pivy import coin

    node = coin.SoAnnotation()  # drawn on top of the model
    color = coin.SoBaseColor()
    color.rgb = (0.95, 0.4, 0.05)
    node.addChild(color)
    trans = coin.SoTranslation()
    node.addChild(trans)
    coords = coin.SoCoordinate3()
    coords.point.setValue(0, 0, 0)
    node.addChild(coords)
    for style, fallback in (("CIRCLE_LINE", coin.SoMarkerSet.CIRCLE_LINE_9_9),
                            ("CROSS", coin.SoMarkerSet.CROSS_9_9)):
        markers = coin.SoMarkerSet()
        markers.markerIndex = _marker_index(style, fallback)
        node.addChild(markers)
    font = coin.SoFont()
    font.size = 12
    node.addChild(font)
    text = coin.SoText2()
    text.string = "  CoG " + obj.Label
    node.addChild(text)
    return node, trans


def _set_position(trans, obj):
    v = obj.CenterOfGravity
    trans.translation.setValue(v.x, v.y, v.z)


def is_shown(obj):
    return _key(obj) in _markers


def show(obj):
    view = Gui.getDocument(obj.Document.Name).ActiveView
    if not hasattr(view, "getSceneGraph"):
        return
    hide(obj)
    root = view.getSceneGraph()
    node, trans = _make(obj)
    _set_position(trans, obj)
    root.addChild(node)
    _markers[_key(obj)] = (root, node, trans)


def hide(obj):
    entry = _markers.pop(_key(obj), None)
    if entry:
        root, node, _ = entry
        try:
            root.removeChild(node)
        except Exception:
            pass  # view already closed


def update(obj):
    """Move a shown marker after the CoG was recalculated."""
    entry = _markers.get(_key(obj))
    if entry and "CenterOfGravity" in obj.PropertiesList:
        _set_position(entry[2], obj)
