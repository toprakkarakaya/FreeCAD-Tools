# SPDX-License-Identifier: LGPL-2.1-or-later
"""Re-solves Simple Assemblies after document recomputes (AutoSolve)."""

import FreeCAD as App
from PySide import QtCore

from . import model, solver

_suspended = 0
_observer = None


def suspend():
    global _suspended
    _suspended += 1


def resume():
    global _suspended
    _suspended = max(0, _suspended - 1)


class _DocObserver:
    def __init__(self):
        self.busy = False
        self.pending = set()

    def slotRecomputedDocument(self, doc):
        if self.busy or _suspended or not model.assemblies(doc):
            return
        if doc.Name in self.pending:
            return
        self.pending.add(doc.Name)
        # defer: never modify placements from inside the recompute notification
        QtCore.QTimer.singleShot(0, lambda name=doc.Name: self._solve(name))

    def _solve(self, name):
        self.pending.discard(name)
        if self.busy or _suspended:
            return
        doc = App.listDocuments().get(name)
        if doc is None:
            return
        self.busy = True
        try:
            if solver.solve_all(doc, only_auto=True):
                doc.recompute()
        except Exception as e:
            App.Console.PrintError("Simple Assembly: auto-solve failed: {}\n".format(e))
        finally:
            self.busy = False


def install():
    global _observer
    if _observer is None:
        _observer = _DocObserver()
        App.addDocumentObserver(_observer)
