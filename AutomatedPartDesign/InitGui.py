# Automated Part Design workbench: GUI initialization.
# FreeCAD executes this file without __file__, so paths come from the APD package.


class AutomatedPartDesignWorkbench(Workbench):
    MenuText = "Automated Part Design"
    ToolTip = "Automated PartDesign operations (flush pockets, threads, pipe junctions, gears, face alignment, ...)"

    def __init__(self):
        import APD

        self.__class__.Icon = APD.icon("AutomatedPartDesign.svg")

    def Initialize(self):
        import APD.align_gui  # noqa: F401  registers APD_Align
        import APD.flush_pocket_gui  # noqa: F401  registers APD_FlushPocket
        import APD.gear_gui  # noqa: F401  registers APD_Gear, APD_GearMesh
        import APD.junction_gui  # noqa: F401  registers APD_Junction
        import APD.profile_manager  # noqa: F401  registers APD_ProfileManager
        import APD.thread_gui  # noqa: F401  registers APD_Thread

        # Add new tools to this list as they are created.
        self.tools = ["APD_FlushPocket", "APD_Thread", "APD_Junction", "APD_Gear", "APD_GearMesh", "APD_Align"]
        self.utilities = ["APD_ProfileManager", "APD_JunctionProfiles"]
        self.appendToolbar("Automated Part Design", self.tools + self.utilities)
        self.appendMenu("&Automated Part Design", self.tools + ["Separator"] + self.utilities)

    def Activated(self):
        pass

    def Deactivated(self):
        pass

    def GetClassName(self):
        return "Gui::PythonWorkbench"


Gui.addWorkbench(AutomatedPartDesignWorkbench())

# Editing a flush pocket or thread opens its task panel, in any workbench.
try:
    import APD.edit_hook  # noqa: F401
except Exception as e:
    FreeCAD.Console.PrintWarning("Automated Part Design: edit hook not installed (%s)\n" % e)
