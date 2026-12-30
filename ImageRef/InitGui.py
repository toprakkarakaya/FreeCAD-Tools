# SPDX-License-Identifier: LGPL-2.1-or-later
import os

import FreeCADGui as Gui


class ImageRefWorkbench(Gui.Workbench):
    MenuText = "ImageRef"
    ToolTip = "Place, resize and scale reference images on faces and sketches"

    def __init__(self):
        from ImageRefLib import ICON_DIR

        self.__class__.Icon = os.path.join(ICON_DIR, "ImageRef_Insert.svg")

    def Initialize(self):
        from ImageRefLib import gui

        gui.register()
        self.appendToolbar("ImageRef", gui.COMMANDS)
        self.appendMenu("ImageRef", gui.COMMANDS)

    def GetClassName(self):
        return "Gui::PythonWorkbench"


Gui.addWorkbench(ImageRefWorkbench())
