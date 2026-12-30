"""Timing belt tooth profiles.

All dimensions in mm. A tooth is described in the cross-section of a straight belt:
x runs along the belt, y is the depth measured from the pitch line toward the teeth.

    pitch         tooth pitch
    pld           pitch line differential: pitch line to tooth land (root) line
    height        tooth height, land to tip
    thickness     total belt thickness, back to tooth tip
    base_width    tooth width at the land line (flanks extended, before the root fillets)
    flank_angle   flank angle from the belt normal in degrees (0 = parallel flanks)
    tip_radius    tip fillet radius (large values give a fully rounded tip)
    root_radius   fillet radius between flank and land
    min_teeth     smallest recommended pulley

The values are nominal approximations of the published profiles (curvilinear GT2/HTD
teeth are modelled as rounded teeth), good enough for 3D printed belts and pulleys.
The profile properties of each object can fine tune them.
"""

import math
from dataclasses import dataclass, replace

CUSTOM = "Custom"


@dataclass(frozen=True)
class Profile:
    name: str
    pitch: float
    pld: float
    height: float
    thickness: float
    base_width: float
    flank_angle: float = 0.0
    tip_radius: float = 0.0
    root_radius: float = 0.0
    min_teeth: int = 10

    @property
    def back(self):
        """Pitch line to belt back."""
        return self.thickness - self.height - self.pld

    def check(self):
        if self.pitch <= 0 or self.height <= 0:
            raise ValueError("pitch and tooth height must be positive")
        if self.pld < 0:
            raise ValueError("pitch line offset must not be negative")
        if not 0 < self.base_width < self.pitch:
            raise ValueError("tooth width must be between 0 and the pitch (%.3f mm)"
                             % self.pitch)
        if self.back <= 0:
            raise ValueError("belt thickness must exceed tooth height + pitch line offset "
                             "(%.3f mm)" % (self.height + self.pld))

    def groove(self, clearance):
        """The pulley groove: the tooth grown by `clearance` on flanks and tip."""
        if clearance == 0:
            return self
        return replace(self,
                       base_width=min(self.base_width + 2 * clearance, self.pitch * 0.98),
                       height=self.height + clearance,
                       tip_radius=max(self.tip_radius + clearance, 0.0))

    def outline(self, step=None):
        """One tooth period as [(x, y)] from (0, pld) to (pitch, pld), tooth centered."""
        p, h, pld = self.pitch, self.height, self.pld
        xc, wb = p / 2, self.base_width
        wt = max(wb - 2 * h * math.tan(math.radians(self.flank_angle)), 0.0)
        verts, radii = [(0.0, pld), (xc - wb / 2, pld)], [0.0, self.root_radius]
        if wt > 1e-6:
            verts += [(xc - wt / 2, pld + h), (xc + wt / 2, pld + h)]
            radii += [self.tip_radius, self.tip_radius]
        else:
            verts.append((xc, pld + h))
            radii.append(self.tip_radius)
        verts += [(xc + wb / 2, pld), (p, pld)]
        radii += [self.root_radius, 0.0]
        return sample(fillet_polyline(verts, radii), step or p / 40)

    def sharp_tooth(self, step=None):
        """The tooth alone, without root fillets, its flanks extended one tooth height
        below the land: [(x, y)] in the same coordinates as outline()."""
        p, h, pld = self.pitch, self.height, self.pld
        xc, wb = p / 2, self.base_width
        wt = max(wb - 2 * h * math.tan(math.radians(self.flank_angle)), 0.0)
        dx = (wb - wt) / 2  # flank run over the tooth height
        verts = [(xc - wb / 2 - dx, pld - h)]
        if wt > 1e-6:
            verts += [(xc - wt / 2, pld + h), (xc + wt / 2, pld + h)]
        else:
            verts.append((xc, pld + h))
        verts.append((xc + wb / 2 + dx, pld - h))
        radii = [0.0] + [self.tip_radius] * (len(verts) - 2) + [0.0]
        return sample(fillet_polyline(verts, radii), step or p / 40)


def fillet_polyline(verts, radii):
    """Round the inner corners of an open polyline.

    Returns segments ("line", a, b) and ("arc", center, radius, start_angle, sweep).
    Radii that do not fit are reduced so neighbouring fillets do not overlap."""
    n = len(verts)
    dirs, lens = [], []
    for a, b in zip(verts, verts[1:]):
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        lens.append(d)
        dirs.append(((b[0] - a[0]) / d, (b[1] - a[1]) / d) if d > 0 else (1.0, 0.0))

    turn, tang = [0.0] * n, [0.0] * n
    for i in range(1, n - 1):
        d1, d2 = dirs[i - 1], dirs[i]
        turn[i] = math.atan2(d1[0] * d2[1] - d1[1] * d2[0], d1[0] * d2[0] + d1[1] * d2[1])
        if radii[i] > 0 and abs(turn[i]) > 1e-9:
            tang[i] = radii[i] * math.tan(abs(turn[i]) / 2)
    scale = [1.0] * n
    for j in range(n - 1):  # segment j runs from vertex j to j + 1
        need = tang[j] + tang[j + 1]
        if need > lens[j]:
            f = lens[j] / need
            scale[j] = min(scale[j], f)
            scale[j + 1] = min(scale[j + 1], f)
    tang = [t * s for t, s in zip(tang, scale)]

    segs = []
    cur = verts[0]
    for i in range(1, n - 1):
        t = tang[i]
        if t <= 1e-12:
            segs.append(("line", cur, verts[i]))
            cur = verts[i]
            continue
        d1, d2 = dirs[i - 1], dirs[i]
        v = verts[i]
        t1 = (v[0] - d1[0] * t, v[1] - d1[1] * t)
        t2 = (v[0] + d2[0] * t, v[1] + d2[1] * t)
        r = t / math.tan(abs(turn[i]) / 2)
        side = 1.0 if turn[i] > 0 else -1.0
        c = (t1[0] - side * d1[1] * r, t1[1] + side * d1[0] * r)
        segs.append(("line", cur, t1))
        segs.append(("arc", c, r, math.atan2(t1[1] - c[1], t1[0] - c[0]), turn[i]))
        cur = t2
    segs.append(("line", cur, verts[-1]))
    return segs


def sample(segs, step):
    """Points along the segments, about `step` apart, without duplicates."""
    pts = []

    def add(p):
        if not pts or math.hypot(p[0] - pts[-1][0], p[1] - pts[-1][1]) > 1e-7:
            pts.append(p)

    for seg in segs:
        if seg[0] == "line":
            a, b = seg[1], seg[2]
            length = math.hypot(b[0] - a[0], b[1] - a[1])
            if length < 1e-9:
                continue
            k = max(1, math.ceil(length / step))
            add(a)
            for i in range(1, k + 1):
                add((a[0] + (b[0] - a[0]) * i / k, a[1] + (b[1] - a[1]) * i / k))
        else:
            _, c, r, a0, sweep = seg
            k = max(4, math.ceil(r * abs(sweep) / step))
            for i in range(k + 1):
                a = a0 + sweep * i / k
                add((c[0] + r * math.cos(a), c[1] + r * math.sin(a)))
    return pts


def min_bend_radius(prof):
    """Smallest pitch line radius with the teeth on the inside of the bend.

    Keeps adjacent teeth at least 30 % of the land width apart, so a belt printed
    in a tight curve does not have its teeth fused together."""
    p = prof.pitch
    keep = 0.3 * (p - prof.base_width)
    radius = prof.pld + prof.height
    for x, y in prof.outline():
        if y > prof.pld + 1e-9:
            room = p - 2 * abs(x - p / 2) - keep
            if room > 0:
                radius = max(radius, y * p / room)
    return radius


PROFILES = {p.name: p for p in [
    Profile("GT2-2M", 2.0, 0.254, 0.75, 1.38, 1.14, 3.0, 0.555, 0.15, 12),
    Profile("GT2-3M", 3.0, 0.381, 1.14, 2.41, 1.78, 3.0, 0.85, 0.25, 14),
    Profile("GT2-5M", 5.0, 0.5715, 1.93, 3.81, 3.00, 3.0, 1.45, 0.40, 18),
    Profile("HTD-3M", 3.0, 0.381, 1.17, 2.40, 1.80, 0.0, 0.90, 0.25, 10),
    Profile("HTD-5M", 5.0, 0.5715, 2.06, 3.60, 3.05, 0.0, 1.50, 0.43, 14),
    Profile("MXL", 2.032, 0.254, 0.51, 1.14, 1.14, 20.0, 0.13, 0.13, 12),
    Profile("XL", 5.08, 0.254, 1.27, 2.30, 2.57, 25.0, 0.38, 0.38, 10),
    Profile("T2.5", 2.5, 0.30, 0.70, 1.30, 1.50, 20.0, 0.20, 0.20, 10),
    Profile("T5", 5.0, 0.50, 1.20, 2.20, 2.65, 20.0, 0.40, 0.40, 10),
    Profile("T10", 10.0, 1.00, 2.50, 4.50, 5.30, 20.0, 0.60, 0.60, 12),
]}

NAMES = list(PROFILES) + [CUSTOM]
DEFAULT = "GT2-2M"
