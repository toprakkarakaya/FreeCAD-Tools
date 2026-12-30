# Analysis workbench: non-GUI initialization.
# The material observer runs in console mode too, so scripts that set
# obj.AnalysisMaterial get the material data filled in.
try:
    import AnalysisWB.observer  # noqa: F401
except Exception as e:
    FreeCAD.Console.PrintWarning("Analysis: material observer not installed (%s)\n" % e)
