"""Analysis workbench package: material library and mass properties."""

import os

PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
WB_DIR = os.path.dirname(PACKAGE_DIR)
ICON_DIR = os.path.join(WB_DIR, "Resources", "icons")

PARAM_PATH = "User parameter:BaseApp/Preferences/Mod/Analysis"


def icon(name):
    return os.path.join(ICON_DIR, name)


def params():
    import FreeCAD

    return FreeCAD.ParamGet(PARAM_PATH)
