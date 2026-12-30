"""Belt and pulley geometry.

The belt lies in the XY plane and is extruded along Z (its width); pulleys turn
about Z. A belt is built along a path, its pitch line. Points next to the path are
given by (s, y): arc length s along the path and offset y to its left. Teeth are
always on the left; closed paths run counter-clockwise, so the teeth point inward.

The math (paths, drive calculation, compact layouts) needs no FreeCAD; the shape
builders import Part when called.
"""

import math
from bisect import bisect_right

TWO_PI = 2 * math.pi


# ---------------------------------------------------------------- paths

class Segment:
    """A line (k == 0) or a circular arc of curvature k (> 0 turns left)."""

    __slots__ = ("x", "y", "heading", "length", "k")

    def __init__(self, x, y, heading, length, k):
        self.x, self.y, self.heading, self.length, self.k = x, y, heading, length, k

    def state(self, u):
        """(x, y, heading) at distance u from the start."""
        h = self.heading + self.k * u
        if self.k == 0:
            return self.x + u * math.cos(h), self.y + u * math.sin(h), h
        r = 1 / self.k
        cx = self.x - r * math.sin(self.heading)
        cy = self.y + r * math.cos(self.heading)
        return cx + r * math.sin(h), cy - r * math.cos(h), h

    def point(self, u, y=0.0):
        px, py, h = self.state(u)
        return px - y * math.sin(h), py + y * math.cos(h)


class Path:
    """Turtle-built chain of lines and arcs."""

    def __init__(self, x=0.0, y=0.0, heading=0.0, closed=False):
        self.closed = closed
        self.segments, self.starts = [], []
        self.length = 0.0
        self._state = (x, y, heading)

    def line(self, length):
        return self._add(length, 0.0)

    def arc(self, radius, sweep):
        """Arc of `radius` turning by `sweep` radians, positive to the left."""
        return self._add(radius * abs(sweep), math.copysign(1 / radius, sweep))

    def _add(self, length, k):
        if length > 1e-12:
            seg = Segment(*self._state, length, k)
            self.segments.append(seg)
            self.starts.append(self.length)
            self.length += length
            self._state = seg.state(length)
        return self

    def locate(self, s):
        if self.closed:
            s %= self.length
        i = min(max(bisect_right(self.starts, s) - 1, 0), len(self.segments) - 1)
        return self.segments[i], s - self.starts[i]

    def point(self, s, y=0.0):
        seg, u = self.locate(s)
        return seg.point(u, y)

    def min_radius(self, side):
        """Smallest arc radius among arcs turning toward `side` (+1 left, -1 right)."""
        radii = [1 / abs(g.k) for g in self.segments if g.k * side > 0]
        return min(radii) if radii else math.inf


# ---------------------------------------------------------------- drive math

def pitch_radius(teeth, pitch):
    return teeth * pitch / TWO_PI


def drive_length(r1, r2, center):
    """Pitch length of a closed belt around two pulleys of pitch radii r1, r2."""
    phi = math.asin((r1 - r2) / center)
    return r1 * (math.pi + 2 * phi) + r2 * (math.pi - 2 * phi) + 2 * center * math.cos(phi)


def solve_center(r1, r2, length):
    """Center distance at which a belt of pitch `length` fits the two pulleys."""
    lo = abs(r1 - r2) * (1 + 1e-12) + 1e-9
    if drive_length(r1, r2, lo) >= length:
        raise ValueError("belt of %.2f mm is too short for these pulleys" % length)
    hi = length / 2
    for _ in range(200):
        mid = (lo + hi) / 2
        if drive_length(r1, r2, mid) < length:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-11:
            break
    return (lo + hi) / 2


class Drive:
    """Two pulleys, pulley 1 at the origin and pulley 2 at (center, 0)."""

    def __init__(self, pitch, teeth1, teeth2, center):
        self.pitch, self.teeth1, self.teeth2, self.center = pitch, teeth1, teeth2, center
        self.r1 = pitch_radius(teeth1, pitch)
        self.r2 = pitch_radius(teeth2, pitch)
        if center <= abs(self.r1 - self.r2):
            raise ValueError("center distance too small for these pulleys")
        self.phi = math.asin((self.r1 - self.r2) / center)
        self.span = center * math.cos(self.phi)
        self.length = drive_length(self.r1, self.r2, center)

    @classmethod
    def from_belt(cls, pitch, teeth1, teeth2, belt_teeth):
        r1, r2 = pitch_radius(teeth1, pitch), pitch_radius(teeth2, pitch)
        return cls(pitch, teeth1, teeth2, solve_center(r1, r2, belt_teeth * pitch))

    @property
    def wrap1(self):
        return math.pi + 2 * self.phi

    @property
    def wrap2(self):
        return math.pi - 2 * self.phi

    def teeth_in_mesh(self):
        """Teeth engaged on the smaller pulley."""
        if self.r1 <= self.r2:
            return self.wrap1 / TWO_PI * self.teeth1
        return self.wrap2 / TWO_PI * self.teeth2

    def path(self):
        """Counter-clockwise pitch line, starting at the upper tangent point of pulley 1."""
        a1 = math.pi / 2 - self.phi
        path = Path(self.r1 * math.cos(a1), self.r1 * math.sin(a1), a1 + math.pi / 2,
                    closed=True)
        path.arc(self.r1, self.wrap1).line(self.span).arc(self.r2, self.wrap2).line(self.span)
        return path

    def pulley_angles(self):
        """Rotations (radians) that put pulley grooves under the teeth of path()."""
        rot1 = math.pi / 2 - self.phi
        s2 = self.r1 * self.wrap1 + self.span
        rot2 = -(math.pi / 2 - self.phi) - s2 / self.r2
        return rot1 % (TWO_PI / self.teeth1), rot2 % (TWO_PI / self.teeth2)


# ---------------------------------------------------------------- compact layouts

def _rows(total, max_row, rows, turns_for):
    """Pick the number of rows and the row length for a meander of length `total`.

    turns_for(n) is the length taken by the turns of an n-row meander; the row
    length is (total - turns_for(n)) / per_row(n), returned by turns_for as a pair."""
    if rows > 0:
        turns, per = turns_for(rows)
        length = (total - turns) / per
        if length < 0:
            raise ValueError("belt too short for %d rows" % rows)
        return rows, length
    n = 1
    while True:
        turns, per = turns_for(n)
        length = (total - turns) / per
        if length < 0:
            raise ValueError("belt too short for a %.1f mm row length" % max_row)
        if length <= max_row + 1e-9:
            return n, length
        n += 1


def open_meander(length, max_row, rows, r_teeth, r_back):
    """Open belt folded into an S meander.

    Rows run along X and stack up along Y. Turns with the teeth inside use radius
    r_teeth, turns with the back inside r_back. Returns (path, rows, row_length)."""
    def turns_for(n):
        k = n - 1
        return math.pi * (r_teeth * ((k + 1) // 2) + r_back * (k // 2)), n

    n, row = _rows(length, max_row, rows, turns_for)
    path = Path()
    for i in range(n):
        path.line(row)
        if i < n - 1:
            if i % 2 == 0:
                path.arc(r_teeth, math.pi)
            else:
                path.arc(r_back, -math.pi)
    return path, n, row


def closed_meander(length, max_row, rows, half_gap, r_center):
    """Closed belt flattened into two strands and folded into an S meander.

    The strands lie at +-half_gap around a meandering center line whose turns
    have radius r_center; the teeth face the center line. Returns
    (path, rows, row_length) where row_length is the straight length of a row."""
    def turns_for(n):
        return TWO_PI * half_gap + TWO_PI * r_center * (n - 1), 2 * n

    n, row = _rows(length, max_row, rows, turns_for)
    center = []
    for i in range(n):
        center.append(("line", row))
        if i < n - 1:
            center.append(("turn", math.pi if i % 2 == 0 else -math.pi))
    path = Path(0.0, -half_gap, 0.0, closed=True)
    for kind, v in center:  # right side of the center line, forward
        if kind == "line":
            path.line(v)
        else:
            path.arc(r_center + math.copysign(half_gap, v), v)
    path.arc(half_gap, math.pi)
    for kind, v in reversed(center):  # left side, backward
        if kind == "line":
            path.line(v)
        else:
            path.arc(r_center - math.copysign(half_gap, v), -v)
    path.arc(half_gap, math.pi)
    return path, n, row


def ring(length):
    """Closed belt as a circle, teeth inside. Returns (path, turns, radius)."""
    r = length / TWO_PI
    return Path(r, 0.0, math.pi / 2, closed=True).arc(r, TWO_PI), 1, r


def spiral(length, r_start, spacing):
    """Open belt coiled into a spiral from the inside out, teeth facing the center.

    Built from half circles whose radius grows by spacing / 2 each, so neighbouring
    turns are `spacing` apart. Returns (path, turns, outer radius)."""
    path = Path(r_start, 0.0, math.pi / 2)
    left, r = length, r_start
    while left > 1e-12:
        sweep = min(math.pi, left / r)
        path.arc(r, sweep)
        left -= r * sweep
        if left > 1e-12:
            r += spacing / 2
    return path, math.ceil(len(path.segments) / 2), r


# ---------------------------------------------------------------- shapes

def _vec(p, z=0.0):
    import FreeCAD as App

    return App.Vector(p[0], p[1], z)


class _ToothFrame:
    """A tooth placed rigidly on the path: its center line is the path normal at s_c.

    land() measures template points against the path segment under the tooth (taken
    as a full line or circle): their offset y from the pitch line and their arc
    length position s."""

    def __init__(self, path, s_c):
        self.s_c = s_c
        g, u = path.locate(s_c)
        self.k = g.k
        self.ox, self.oy, h = g.state(u)
        self.tx, self.ty = math.cos(h), math.sin(h)
        self.nx, self.ny = -self.ty, self.tx
        if self.k:
            self.cx, self.cy = self.ox + self.nx / self.k, self.oy + self.ny / self.k
            self.a0 = math.atan2(self.oy - self.cy, self.ox - self.cx)

    def place(self, x, y):
        """Template point (x relative to the tooth center, y) in path coordinates."""
        return (self.ox + x * self.tx + y * self.nx, self.oy + x * self.ty + y * self.ny)

    def land(self, q):
        dx, dy = q[0] - self.ox, q[1] - self.oy
        if self.k == 0:
            return dx * self.nx + dy * self.ny, self.s_c + dx * self.tx + dy * self.ty
        r = 1 / abs(self.k)
        vx, vy = q[0] - self.cx, q[1] - self.cy
        rho = math.hypot(vx, vy)
        da = (math.atan2(vy, vx) - self.a0 + math.pi) % TWO_PI - math.pi
        return (r - rho if self.k > 0 else rho - r), self.s_c + da / self.k


def _crossing(frame, pts, y_land, start, step):
    """Walk the placed tooth outline from `start` (the tip) by `step` until it dips to
    the land line. Returns (point, s, index of the last point above the land) or None."""
    prev = start
    i = start + step
    while 0 <= i < len(pts):
        y, s = frame.land(pts[i])
        if y <= y_land + 1e-12:
            yp, sp = frame.land(pts[prev])
            t = (yp - y_land) / (yp - y) if yp != y else 1.0
            q = (pts[prev][0] + t * (pts[i][0] - pts[prev][0]),
                 pts[prev][1] + t * (pts[i][1] - pts[prev][1]))
            return q, sp + t * (s - sp), prev
        prev = i
        i += step
    return None


def toothed_edges(path, prof, count, scale=1.0):
    """Edges of the toothed side: `count` teeth of profile `prof` along the path.

    The teeth keep their exact shape (scaled along the belt by `scale`): each one is
    placed rigidly at its pitch position, square to the path, and trimmed where it
    meets the land line. The land between teeth follows the path as exact lines and
    arcs. Where the land bulges toward the teeth (teeth on the outside of a bend) the
    root fillets would float above it, so those teeth use straight flanks down to the
    land instead. Each tooth is one B-spline within pitch / 1000 of the true outline:
    few B-splines with few poles keep the booleans on pulleys fast."""
    import Part

    pitch = prof.pitch * scale
    y_land = prof.pld
    xc = pitch / 2
    templates = []
    for outline in (prof.outline(), prof.sharp_tooth()):
        pts = [((x - prof.pitch / 2) * scale, y) for x, y in outline]
        top = max(range(len(pts)), key=lambda j: pts[j][1])
        templates.append((pts, top))

    def spline(pts):
        curve = Part.BSplineCurve()
        curve.approximate(Points=[_vec(p) for p in pts], DegMin=3, DegMax=3,
                          Tolerance=pitch * 1e-3)
        return curve.toShape()

    teeth = []  # (s_start, start point, outline points, s_end, end point)
    for i in range(count):
        frame = _ToothFrame(path, i * pitch + xc)
        for pts, top in templates:
            placed = [frame.place(x, y) for x, y in pts]
            left = _crossing(frame, placed, y_land, top, -1)
            right = _crossing(frame, placed, y_land, top, 1)
            if left and right:
                break
        else:
            raise ValueError("cannot place tooth %d on the belt path" % (i + 1))
        (qa, sa, ia), (qb, sb, ib) = left, right
        inner = [q for q in placed[ia:ib + 1]
                 if math.dist(q, qa) > 1e-6 and math.dist(q, qb) > 1e-6]
        teeth.append((sa, qa, [qa] + inner + [qb], sb, qb))

    total = path.length
    bounds = sorted(set(path.starts[1:] + ([total] if path.closed else [])))

    def land(s0, p0, s1, p1):
        """Land edges from p0 (at s0) to p1 (at s1 >= s0), split at path segment ends."""
        if s1 - s0 < 1e-4:
            raise ValueError("teeth overlap: the bend is too tight for this tooth profile "
                             "(raise MinBendRadius or use more pulley teeth)")
        cuts = [b + n * total for n in (0, 1) for b in bounds if s0 + 1e-7 < b + n * total < s1 - 1e-7]
        stations = [(s0, p0)] + [(c, path.point(c, y_land)) for c in sorted(set(cuts))] + [(s1, p1)]
        edges = []
        for (sa, a), (sb, b) in zip(stations, stations[1:]):
            g, _ = path.locate((sa + sb) / 2)
            if g.k == 0 or sb - sa < 1e-4:
                edges.append(Part.LineSegment(_vec(a), _vec(b)).toShape())
            else:
                mid = path.point((sa + sb) / 2, y_land)
                edges.append(Part.Arc(_vec(a), _vec(mid), _vec(b)).toShape())
        return edges

    edges = []
    if not path.closed:
        edges += land(0.0, path.point(0.0, y_land), teeth[0][0], teeth[0][1])
    for i, (sa, qa, pts, sb, qb) in enumerate(teeth):
        edges.append(spline(pts))
        if i + 1 < count:
            edges += land(sb, qb, teeth[i + 1][0], teeth[i + 1][1])
        elif path.closed:
            edges += land(sb, qb, teeth[0][0] + total, teeth[0][1])
        else:
            edges += land(sb, qb, total, path.point(total, y_land))
    return edges


def offset_edges(path, y):
    """The path offset by y to its left, as exact lines and arcs."""
    import Part

    segs = path.segments
    pts = [_vec(g.point(0.0, y)) for g in segs]
    pts.append(pts[0] if path.closed else _vec(segs[-1].point(segs[-1].length, y)))
    edges = []
    for i, g in enumerate(segs):
        a, b = pts[i], pts[i + 1]
        if g.k == 0:
            edges.append(Part.LineSegment(a, b).toShape())
        else:
            radius = 1 / abs(g.k) - math.copysign(y, g.k)
            if radius < 1e-4:
                raise ValueError("a bend is too tight for the belt thickness")
            if g.length * abs(g.k) > TWO_PI - 1e-9:  # a whole circle (Circle layout): two halves
                half = _vec(g.point(g.length / 2, y))
                edges.append(Part.Arc(a, _vec(g.point(g.length / 4, y)), half).toShape())
                edges.append(Part.Arc(half, _vec(g.point(3 * g.length / 4, y)), b).toShape())
            else:
                edges.append(Part.Arc(a, _vec(g.point(g.length / 2, y)), b).toShape())
    return edges


def belt_shape(path, prof, teeth, width, scale=1.0):
    """Solid belt along `path` with `teeth` teeth; scale shortens it along its length."""
    import FreeCAD as App
    import Part

    inner = toothed_edges(path, prof, teeth, scale)
    outer = offset_edges(path, -prof.back)
    if path.closed:
        face = Part.makeFace([Part.Wire(outer), Part.Wire(inner)], "Part::FaceMakerBullseye")
    else:
        t0, t1 = inner[0].Vertexes[0].Point, inner[-1].Vertexes[-1].Point
        b0, b1 = outer[0].Vertexes[0].Point, outer[-1].Vertexes[-1].Point
        edges = inner + [Part.LineSegment(t1, b1).toShape()] + outer[::-1] \
            + [Part.LineSegment(b0, t0).toShape()]
        face = Part.Face(Part.Wire(edges))
    return face.extrude(App.Vector(0, 0, width))


def pulley_face(prof, teeth, clearance):
    """Toothed pulley cross-section centered at the origin, a groove centered at
    angle pi / teeth (the first land starts at angle 0)."""
    import Part

    r = pitch_radius(teeth, prof.pitch)
    path = Path(r, 0.0, math.pi / 2, closed=True).arc(r, TWO_PI)
    edges = toothed_edges(path, prof.groove(clearance), teeth)
    return Part.Face(Part.Wire(edges))


def revolved(radius, z0, z1, chamfer0=0.0, chamfer1=0.0):
    """Cylinder from z0 to z1 with its outer circular edges chamfered."""
    import FreeCAD as App
    import Part

    pts = [(0.0, z0), (radius - chamfer0, z0), (radius, z0 + chamfer0),
           (radius, z1 - chamfer1), (radius - chamfer1, z1), (0.0, z1)]
    vs = []
    for r, z in pts:
        v = App.Vector(r, 0, z)
        if not vs or (v - vs[-1]).Length > 1e-9:
            vs.append(v)
    face = Part.Face(Part.makePolygon(vs + [vs[0]]))
    return face.revolve(App.Vector(0, 0, 0), App.Vector(0, 0, 1), 360)


def chamfer_tool(radius, z0, z1, chamfer0, chamfer1):
    """Solid that chamfers the circular edges at z0 and z1 of a toothed section of
    outer radius `radius` by intersection. Its faces stay clear of the tooth lands
    (coincident faces make booleans slow and fragile)."""
    import FreeCAD as App
    import Part

    out = 1.0
    r_top = radius + out
    # 45 degree cones from the chamfer starts; clipped where they meet
    pts = [(0.0, z0), (radius - chamfer0, z0)] if chamfer0 else [(0.0, z0 - out), (r_top, z0 - out)]
    a = z0 + chamfer0 + out if chamfer0 else None   # z where the bottom cone reaches r_top
    b = z1 - chamfer1 - out if chamfer1 else None   # z where the top cone leaves r_top
    if a is not None and b is not None and a > b:
        zm = (z0 - (radius - chamfer0) + z1 + (radius - chamfer1)) / 2
        pts.append((radius - chamfer0 + zm - z0, zm))
    else:
        pts.append((r_top, a if a is not None else z0 - out))
        pts.append((r_top, b if b is not None else z1 + out))
    pts += [(radius - chamfer1, z1), (0.0, z1)] if chamfer1 else [(r_top, z1 + out), (0.0, z1 + out)]
    vs = []
    for r, z in pts:
        v = App.Vector(r, 0, z)
        if not vs or (v - vs[-1]).Length > 1e-9:
            vs.append(v)
    face = Part.Face(Part.makePolygon(vs + [vs[0]]))
    return face.revolve(App.Vector(0, 0, 0), App.Vector(0, 0, 1), 360)


def bore_face(shape, diameter, flat=0.0, key_width=0.0, key_depth=0.0):
    """2D bore cross-section at z = 0.

    shape: Round, D-Flat, Double-D, Hexagon, Square, Keyway, Key.
    diameter is the round diameter, or the size across flats for Hexagon/Square;
    flat is the distance from the axis to the flat (D-Flat, Double-D)."""
    import FreeCAD as App
    import Part

    r = diameter / 2
    circle = Part.Face(Part.Wire(Part.makeCircle(r)))

    def box(x0, x1, y0, y1):
        return Part.Face(Part.makePolygon([App.Vector(x0, y0, 0), App.Vector(x1, y0, 0),
                                           App.Vector(x1, y1, 0), App.Vector(x0, y1, 0),
                                           App.Vector(x0, y0, 0)]))

    if shape == "Round":
        return circle
    if shape in ("D-Flat", "Double-D"):
        if not 0 < flat < r:
            raise ValueError("flat distance must be between 0 and the bore radius")
        face = circle.cut(box(flat, r + 1, -r - 1, r + 1))
        if shape == "Double-D":
            face = face.cut(box(-r - 1, -flat, -r - 1, r + 1))
        return face
    if shape in ("Hexagon", "Square"):
        n = 6 if shape == "Hexagon" else 4
        rc = r / math.cos(math.pi / n)
        a0 = 0.0 if n == 6 else math.pi / 4
        pts = [App.Vector(rc * math.cos(a0 + i * TWO_PI / n), rc * math.sin(a0 + i * TWO_PI / n), 0)
               for i in range(n)]
        return Part.Face(Part.makePolygon(pts + [pts[0]]))
    if shape == "Keyway":
        if key_width <= 0 or key_depth <= 0:
            raise ValueError("key width and depth must be positive")
        return circle.fuse(box(0, r + key_depth, -key_width / 2, key_width / 2)).removeSplitter()
    if shape == "Key":
        if key_width <= 0 or not 0 < key_depth < r:
            raise ValueError("key width must be positive and key height below the bore radius")
        return circle.cut(box(r - key_depth, r + 1, -key_width / 2, key_width / 2))
    raise ValueError("unknown bore shape %s" % shape)
