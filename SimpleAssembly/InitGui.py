# SPDX-License-Identifier: LGPL-2.1-or-later
import os

import FreeCADGui as Gui


class SimpleAssemblyWorkbench(Gui.Workbench):
    MenuText = "Simple Assembly"
    ToolTip = "Origin-based assembly joints that survive feature edits"

    def __init__(self):
        from SimpleAssemblyLib import ICON_DIR

        self.__class__.Icon = os.path.join(ICON_DIR, "SimpleAssembly.svg")

    def Initialize(self):
        from SimpleAssemblyLib import gui_commands, gui_observer

        gui_commands.register()
        gui_observer.install()
        self.appendToolbar("Simple Assembly", gui_commands.COMMANDS)
        self.appendToolbar("Simple Assembly Joints", gui_commands.JOINT_COMMANDS)
        self.appendToolbar("Simple Assembly Gears", gui_commands.COUPLE_COMMANDS)
        self.appendToolbar("Simple Assembly Tools", gui_commands.TOOLS)
        self.appendMenu(
            "Simple Assembly",
            gui_commands.COMMANDS + ["Separator"] + gui_commands.JOINT_COMMANDS
            + ["Separator"] + gui_commands.TOOLS,
        )
        self.appendMenu(["Simple Assembly", "Gear couples"], gui_commands.COUPLE_COMMANDS)

    def Activated(self):
        pass

    def Deactivated(self):
        pass

    def GetClassName(self):
        return "Gui::PythonWorkbench"


Gui.addWorkbench(SimpleAssemblyWorkbench())


def _install_observer_on_load():
    # Documents containing Simple Assemblies may be opened while another
    # workbench is active; keep auto-solve working in that case too.
    try:
        from SimpleAssemblyLib import gui_observer

        gui_observer.install()
    except Exception:
        pass


_install_observer_on_load()
