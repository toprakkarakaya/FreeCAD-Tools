# Belts & Pulleys workbench: GUI initialization.
# FreeCAD executes this file without __file__, so paths come from the BeltsWB package.


class BeltsWorkbench(Workbench):
    MenuText = "Belts & Pulleys"
    ToolTip = "Timing belts (GT2, HTD, T, MXL, XL), pulleys and a belt drive calculator"

    def __init__(self):
        import BeltsWB

        self.__class__.Icon = BeltsWB.icon("Belts.svg")

    def Initialize(self):
        import BeltsWB.commands  # noqa: F401  registers the Belts_* commands

        self.tools = ["Belts_Calculator", "Belts_Belt", "Belts_Pulley", "Belts_PrintableCopy"]
        self.appendToolbar("Belts & Pulleys", self.tools)
        self.appendMenu("&Belts", self.tools)

    def ContextMenu(self, recipient):
        if recipient == "Tree":
            self.appendContextMenu("", ["Belts_PrintableCopy"])

    def Activated(self):
        pass

    def Deactivated(self):
        pass

    def GetClassName(self):
        return "Gui::PythonWorkbench"


Gui.addWorkbench(BeltsWorkbench())
