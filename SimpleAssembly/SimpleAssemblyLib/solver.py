# SPDX-License-Identifier: LGPL-2.1-or-later
"""Sequential (kinematic tree) solver.

Starting from grounded components, every joint places the component on its
other side purely from origin placements and stored offsets:

    P2 = P1 * Offset1 * T * Offset2^-1        (T = model.joint_transform)
    P1 = P2 * Offset2 * T^-1 * Offset1^-1

No faces or edges are evaluated here, so feature edits cannot make the
solver fail.

Joints that close a loop (e.g. a Planar and a Distance on the same part, or
a four-bar linkage) are solved by adjusting the motion values of the tree
joints on the loop: damped least squares starting from the current values,
so values change as little as possible. A loop that cannot be closed is
flagged Conflict and the values are left alone.
"""

import math
from collections import deque

import FreeCAD as App

from . import model

CHECK_TOL = 1e-4
ROT_SCALE = 100.0  # mm per radian when weighing rotation errors against position errors


class SolveResult:
    def __init__(self):
        self.moved = []  # components whose placement changed
        self.conflicts = []  # joints that close a loop inconsistently
        self.skipped = []  # (joint, reason)
        self.floating = []  # names of ungrounded components used as fixed roots
        self.parent = {}  # comp name -> (joint that places it, comp is component 2 of it)

    def summary(self):
        parts = ["{} moved".format(len(self.moved))]
        if self.conflicts:
            parts.append("{} conflicting".format(len(self.conflicts)))
        if self.skipped:
            parts.append("{} skipped".format(len(self.skipped)))
        if self.floating:
            parts.append("{} cluster(s) without ground".format(len(self.floating)))
        return ", ".join(parts)


def _place_other(joint, known_is_1, known_plc, values=None):
    t = model.joint_transform(joint, values)
    if known_is_1:
        return known_plc.multiply(joint.Offset1).multiply(t).multiply(joint.Offset2.inverse())
    return known_plc.multiply(joint.Offset2).multiply(t.inverse()).multiply(joint.Offset1.inverse())


def loop_error(joint, p1, p2, rev=None):
    """How far `joint` is from fitting its components at p1 / p2.

    The joint's own free values are fitted first, so only the values it
    constrains count. rev: Reversed to assume instead of the stored one.
    Returns (error vector, fitted values).
    """
    m = (joint.Offset.inverse().multiply(p1.multiply(joint.Offset1).inverse()).multiply(p2)
         .multiply(joint.Offset2).multiply(model.joint_flip(joint, rev).inverse()))
    vals = model.fit_values(joint, m, rev)
    d = model.joint_motion(joint, vals, rev).inverse().multiply(m)
    # rotation error as axis * angle (radians): keeps a slope even 180 degrees away
    x, y, z, w = d.Rotation.Q
    if w < 0:
        x, y, z, w = -x, -y, -z, -w
    n = math.sqrt(x * x + y * y + z * z)
    k = ROT_SCALE * (2.0 if n < 1e-12 else 2.0 * math.atan2(n, w) / n)
    return [d.Base.x, d.Base.y, d.Base.z, k * x, k * y, k * z], vals


def _loop_fit(joint, p1, p2):
    """loop_error, letting the joint take either orientation: (error, values, reversed).

    In a loop the other joints already decide which way the picked faces /
    axes point (e.g. a Slider holds a block, a Cylindrical on two holes whose
    axes point the same way). Reversed follows them instead of causing a
    conflict.
    """
    err, vals = loop_error(joint, p1, p2)
    err2, vals2 = loop_error(joint, p1, p2, not joint.Reversed)
    if sum(e * e for e in err2) < sum(e * e for e in err) - 1e-12:
        return err2, vals2, not joint.Reversed
    return err, vals, joint.Reversed


def _fits(err):
    return (sum(e * e for e in err[:3]) ** 0.5 <= CHECK_TOL
            and sum(e * e for e in err[3:]) ** 0.5 <= CHECK_TOL * ROT_SCALE)


def _solve_linear(a, b):
    """Gaussian elimination with partial pivoting (no numpy: it can deadlock in FreeCAD)."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for k in range(n):
        piv = max(range(k, n), key=lambda i: abs(m[i][k]))
        if abs(m[piv][k]) < 1e-300:
            return None
        m[k], m[piv] = m[piv], m[k]
        for i in range(k + 1, n):
            f = m[i][k] / m[k][k]
            for c in range(k, n + 1):
                m[i][c] -= f * m[k][c]
    x = [0.0] * n
    for i in reversed(range(n)):
        x[i] = (m[i][n] - sum(m[i][c] * x[c] for c in range(i + 1, n))) / m[i][i]
    return x


def least_squares(f, x0, weights=None, tol=1e-20, iterations=60):
    """Minimize |f(x)|^2 from x0 (damped Gauss-Newton, numeric Jacobian).

    The damping is kept small, which makes each step the smallest (weighted)
    change of x that reduces the error: values not needed to close a loop
    stay put, and heavily weighted values change last.
    """
    w2 = [w * w for w in (weights or [1.0] * len(x0))]
    x = list(x0)
    r = f(x)
    cost = sum(e * e for e in r)
    lam = 1e-9
    h = 1e-6
    for _ in range(iterations):
        if cost < tol:
            break
        cols = []
        for k in range(len(x)):
            xk = list(x)
            xk[k] += h
            cols.append([(a - b) / h for a, b in zip(f(xk), r)])
        a = [[sum(ci * cj for ci, cj in zip(c1, c2)) + (lam * w2[i] if i == j else 0.0)
              for j, c2 in enumerate(cols)] for i, c1 in enumerate(cols)]
        g = [-sum(ci * ri for ci, ri in zip(c, r)) for c in cols]
        dx = _solve_linear(a, g)
        if dx is not None:
            xn = [a_ + b_ for a_, b_ in zip(x, dx)]
            rn = f(xn)
            cn = sum(e * e for e in rn)
            if cn < cost:
                x, r, cost = xn, rn, cn
                lam = max(lam * 0.1, 1e-12)
                continue
        lam *= 10.0
        if lam > 1e8:
            break
    return x


def _valid_couples(assembly):
    valid = []
    driven = {}
    for c in model.couples(assembly):
        if c.Suppressed:
            continue
        d1, d2 = c.Driver, c.Driven
        if d1 is None or d2 is None:
            model.set_status(c, "Pick the driver and driven joints")
        elif d1 == d2:
            model.set_status(c, "Driver and driven must be different joints")
        elif model.joint_kind(d1) is None or model.joint_kind(d2) is None:
            model.set_status(c, "Joints must be Revolute, Cylindrical or Slider")
        elif d2.Name in driven:
            model.set_status(c, "{} is already driven by {}".format(d2.Label, driven[d2.Name].Label))
        elif model.couple_factor(c) == 0:
            model.set_status(c, "Sizes must not be 0")
        else:
            driven[d2.Name] = c
            valid.append(c)
            model.set_status(c, "OK")
    return valid


def apply_couplings(assembly, moved_joint=None):
    """Set driven joint values from their drivers (gear trains included).

    moved_joint: a joint the user just changed; if it is driven by a couple,
    its drivers are updated first so the change sticks.
    """
    valid = _valid_couples(assembly)
    if moved_joint is not None:
        seen = set()
        cur = moved_joint
        while cur is not None and cur.Name not in seen:
            seen.add(cur.Name)
            c = next((c for c in valid if c.Driven == cur), None)
            if c is None:
                break
            model.set_joint_value(c.Driver, (model.joint_value(cur) - c.Phase) / model.couple_factor(c))
            cur = c.Driver
    for _ in range(len(valid) + 1):
        changed = False
        for c in valid:
            value = c.Phase + model.couple_factor(c) * model.joint_value(c.Driver)
            changed = model.set_joint_value(c.Driven, value) or changed
        if not changed:
            break


def solve(assembly, apply=True, moved_joint=None):
    res = SolveResult()
    if apply:
        apply_couplings(assembly, moved_joint)
    comps = model.components(assembly)
    names = {c.Name for c in comps}
    placement = {c.Name: c.Placement for c in comps}

    edges = {}  # comp name -> [(joint, other name, this is component 1)]
    active = []
    for j in model.joints(assembly):
        if j.Suppressed:
            continue
        c1 = model.ref_component(j.Reference1)
        c2 = model.ref_component(j.Reference2)
        if c1 is None or c2 is None:
            res.skipped.append((j, "incomplete references"))
            continue
        if c1.Name not in names or c2.Name not in names:
            res.skipped.append((j, "component is not part of this assembly"))
            continue
        if c1 == c2:
            res.skipped.append((j, "both references are on the same component"))
            continue
        active.append(j)
        edges.setdefault(c1.Name, []).append((j, c2.Name, True))
        edges.setdefault(c2.Name, []).append((j, c1.Name, False))

    grounded = [c.Name for c in model.grounded_components(assembly) if c.Name in names]
    fixed = {name: placement[name] for name in grounded}  # placements the solver keeps
    order = []  # (joint, known comp, placed comp, known comp is component 1), in placing order
    up = {}  # comp name -> (joint that places it, the comp it is placed from)
    loops = []  # joints whose components were both placed already
    used = set()

    def grow(queue):
        while queue:
            cur = queue.popleft()
            for j, other, cur_is_1 in edges.get(cur, []):
                if j.Name in used:
                    continue
                used.add(j.Name)
                if other in fixed or other in up:
                    loops.append(j)
                    continue
                up[other] = (j, cur)
                res.parent[other] = (j, cur_is_1)
                order.append((j, cur, other, cur_is_1))
                queue.append(other)

    grow(deque(grounded))
    # Clusters without a ground keep the first component of their oldest joint fixed.
    for j in active:
        root = model.ref_component(j.Reference1).Name
        if root not in fixed and root not in up:
            res.floating.append(root)
            fixed[root] = placement[root]
            grow(deque([root]))

    def place(values):
        out = dict(fixed)
        for j, cur, other, cur_is_1 in order:
            out[other] = _place_other(j, cur_is_1, out[cur], values.get(j.Name))
        return out

    def chain(name):
        out = set()
        while name in up:
            j, name = up[name]
            out.add(j.Name)
        return out

    def loop_ends(j):
        return model.ref_component(j.Reference1).Name, model.ref_component(j.Reference2).Name

    def errors(plc):
        return [_loop_fit(j, plc[a], plc[b]) for j, (a, b) in ((j, loop_ends(j)) for j in loops)]

    # Unknowns: motion values of the tree joints between the two ends of each loop.
    # Joints linked by gear couples keep the values the couples give them.
    coupled = {getattr(c, k).Name for c in model.couples(assembly) if not c.Suppressed
               for k in ("Driver", "Driven") if getattr(c, k) is not None}
    on_loop = set()
    for j in loops:
        a, b = loop_ends(j)
        on_loop |= chain(a) ^ chain(b)
    unknowns = [(j, p) for j, _, _, _ in order if j.Name in on_loop and j.Name not in coupled
                for p in model.joint_params(j)]
    # Changing a joint moves every component placed through it: prefer joints that move few.
    moves = {}
    for name in up:
        for jn in chain(name):
            moves[jn] = moves.get(jn, 0) + 1

    def values_of(unk, x):
        values = {}
        for (j, p), v in zip(unk, x):
            values.setdefault(j.Name, {})[p] = v
        return values

    def residual(unk):
        return lambda x: [e for err, _, _ in errors(place(values_of(unk, x))) for e in err]

    values = {}
    if loops and unknowns:
        # The joint being edited / dragged keeps its values if the loop can close without
        # them (e.g. driving the crank of a linkage); otherwise everything may adjust.
        held = [u for u in unknowns if moved_joint is None or u[0].Name != moved_joint.Name]
        attempts = ([held] if held and len(held) < len(unknowns) else []) + [unknowns]
        for unk in attempts:
            x0 = [getattr(j, p).Value for j, p in unk]
            # Starting exactly half a turn away is a peak of the error: also try turned around.
            # ponytail: one extra start; a part needing other turns may still report Conflict
            turned = [v + (180.0 if p.startswith("Angle") else 0.0) for v, (_, p) in zip(x0, unk)]
            for start in (x0, turned):
                x = least_squares(residual(unk), start, [moves[j.Name] for j, _ in unk])
                if all(_fits(err) for err, _, _ in errors(place(values_of(unk, x)))):
                    values = values_of(unk, x)  # a loop that cannot close leaves the values alone
                    break
            if values:
                break
    solved = place(values)
    for j, (err, vals, rev) in zip(loops, errors(solved)):
        if not _fits(err):
            res.conflicts.append(j)
        elif apply:
            if j.Reversed != rev:
                j.Reversed = rev
            if j.Name not in coupled:
                model.set_values(j, vals)  # show where the loop joint's free values ended up
    if apply:
        for j, _, _, _ in order:
            if j.Name in values:
                model.set_values(j, values[j.Name])

    for c in comps:
        new = solved.get(c.Name)
        if new is None or model._same_placement(c.Placement, new, 1e-9):
            continue
        if apply:
            c.Placement = new
        res.moved.append(c)

    conflicting = {j.Name for j in res.conflicts}
    skipped = {j.Name: why for j, why in res.skipped}
    for j in model.joints(assembly):
        if j.Name in conflicting:
            _set_solve_state(j, "Conflict: closes a loop that does not fit (check offsets)")
        elif j.Name in skipped:
            _set_solve_state(j, "Skipped: " + skipped[j.Name])
        else:
            _set_solve_state(j, None)
    return res


def _set_solve_state(joint, text):
    """Keep offset-update messages, replace solver messages."""
    status = joint.Status or ""
    base = status.split(" | ")[0] if not status.startswith(("Conflict", "Skipped")) else "OK"
    model.set_status(joint, base if text is None else (text if base == "OK" else base + " | " + text))


def solve_all(doc, only_auto=False):
    moved = False
    for asm in model.assemblies(doc):
        if only_auto and not getattr(asm, "AutoSolve", True):
            continue
        res = solve(asm)
        moved = moved or bool(res.moved)
        for j in res.conflicts:
            App.Console.PrintWarning("Simple Assembly: joint {} conflicts with the rest of {}\n".format(
                j.Label, asm.Label))
    return moved
