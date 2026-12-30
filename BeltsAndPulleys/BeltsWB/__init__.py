"""Belts & Pulleys workbench package: timing belts, pulleys and a belt drive calculator."""

import os

PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
WB_DIR = os.path.dirname(PACKAGE_DIR)
ICON_DIR = os.path.join(WB_DIR, "Resources", "icons")


def icon(name):
    return os.path.join(ICON_DIR, name)
