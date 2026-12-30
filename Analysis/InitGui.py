# Analysis workbench: GUI initialization.
# FreeCAD executes this file without __file__, so paths come from the AnalysisWB package.


class AnalysisWorkbench(Workbench):
    MenuText = "Analysis"
    ToolTip = "Material library and mass properties (mass, CoG, inertia) of bodies and assemblies"

    def __init__(self):
        import AnalysisWB

        self.__class__.Icon = AnalysisWB.icon("Analysis.svg")

    def Initialize(self):
        import AnalysisWB.commands  # noqa: F401  registers the Analysis_* commands

        self.material_tools = ["Analysis_AssignMaterial", "Analysis_MassOverride",
                               "Analysis_MaterialLibrary"]
        self.analysis_tools = ["Analysis_MassProperties", "Analysis_ToggleCoG",
                               "Analysis_UpdateAll"]
        self.utilities = ["Analysis_RemoveData"]
        self.appendToolbar("Analysis Material", self.material_tools)
        self.appendToolbar("Analysis", self.analysis_tools)
        self.appendMenu("A&nalysis", self.material_tools + ["Separator"] + self.analysis_tools
                        + ["Separator"] + self.utilities)

    def ContextMenu(self, recipient):
        if recipient == "Tree":
            self.appendContextMenu("Analysis", self.material_tools[:2] + self.analysis_tools[:2])

    def Activated(self):
        pass

    def Deactivated(self):
        pass

    def GetClassName(self):
        return "Gui::PythonWorkbench"


Gui.addWorkbench(AnalysisWorkbench())

try:
    from AnalysisWB.preferences import PreferencePage as _AnalysisPreferencePage

    Gui.addPreferencePage(_AnalysisPreferencePage, "Analysis")
except Exception as e:
    FreeCAD.Console.PrintWarning("Analysis: preference page not installed (%s)\n" % e)
