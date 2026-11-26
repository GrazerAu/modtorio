"""The mounting check (STANDARD-construction.md section 3, K9), without Blender.

The default style stands a unit on feet, slim legs, saddles, a cradle or a container on the
ground, never on a bedplate, slab or deck under the whole footprint or under several units. This
module finds a solid near the ground that spans more than one unit or most of the footprint, then
judges it against the effective `mounting.*` rules (`forge.construction.effective`): it fails under
the default style, and passes only under a declared exception, which must name a solid the check
flags. A low solid under at most one unit is a review checklist item, not a failure: the standard
leaves single-vessel bedplates to review because a geometric test cannot tell one from a sump or
a foot flange.

A solid is `{name, bounds, ground_area, unit, role}`: world bounds `((x0, y0, z0), (x1, y1, z1))`,
the plan area of its downward faces on the ground (`ground_area`), the unit it belongs to
(`forge_unit` tag) and its tagged role. `forge.bl.construction.solids` reads them from a scene.
"""
from __future__ import annotations

from math import sqrt

from .construction import BUILD, Rules


def ground_area(vertices, faces, *, ground: float = 0.0, tolerance: float = 0.03) -> float:
    """Plan area of the faces that face down and lie within `tolerance` of the ground."""
    total = 0.0
    for face in faces:
        pts = [vertices[i] for i in face]
        if len(pts) < 3 or any(p[2] > ground + tolerance for p in pts):
            continue
        n = [0.0, 0.0, 0.0]
        for a, b in zip(pts, pts[1:] + pts[:1]):
            n[0] += (a[1] - b[1]) * (a[2] + b[2])
            n[1] += (a[2] - b[2]) * (a[0] + b[0])
            n[2] += (a[0] - b[0]) * (a[1] + b[1])
        length = sqrt(sum(c * c for c in n))
        if length > 0 and n[2] / length < -0.7:
            total += -n[2] / 2.0
    return total


def _overlap(a, b) -> float:
    """Plan overlap area of two `(x0, y0, x1, y1)` boxes."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return w * h if w > 0 and h > 0 else 0.0


def _plan(bounds):
    (x0, y0, _), (x1, y1, _) = bounds
    return (x0, y0, x1, y1)


def _area(box) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def units(solids) -> dict:
    """Each tagged unit's plan box, the union of its solids'."""
    out = {}
    for s in solids:
        if s.get('unit'):
            box = _plan(s['bounds'])
            old = out.get(s['unit'], box)
            out[s['unit']] = (min(old[0], box[0]), min(old[1], box[1]),
                              max(old[2], box[2]), max(old[3], box[3]))
    return out


def check(solids, footprint, rules: Rules) -> dict:
    """Flag bedplates and slabs; fail them under the default style or a missing exception.

    `footprint` is the entity's `(width, height)` in tiles, centred on the origin."""
    solids = list(solids)
    w, h = footprint
    site = (-w / 2.0, -h / 2.0, w / 2.0, h / 2.0)
    site_area = _area(site)
    plans = units(solids)
    flagged, review, failures, accepted = [], [], [], []
    for s in solids:
        name = s['name']
        (x0, y0, z0), (x1, y1, z1) = s['bounds']
        box = _plan(s['bounds'])
        area = _area(box)
        span = max(x1 - x0, y1 - y0)
        if (z0 > rules.value('mounting.ground_tolerance', name)
                or s.get('role') in rules.value('mounting.container_roles', name)
                or area < rules.value('mounting.min_area', name) or span <= 0
                or z1 - z0 > rules.value('mounting.max_height_ratio', name) * span
                or s.get('ground_area', 0.0) < rules.value('mounting.min_fill', name) * area):
            continue
        share = _overlap(box, site) / site_area if site_area else 0.0
        reach = rules.value('mounting.unit_overlap', name)
        under = sorted(u for u, ubox in plans.items() if u != s.get('unit')
                       and _area(ubox) > 0 and _overlap(box, ubox) >= reach * _area(ubox))
        row = {'object': name, 'footprint_share': round(share, 3), 'units': under,
               'height': round(z1 - z0, 4), 'span': round(span, 4)}
        reasons = []
        if share >= rules.value('mounting.footprint_share', name):
            reasons.append('most of the footprint')
        if len(under) > 1:
            reasons.append('more than one unit')
        if not reasons:
            review.append({**row, 'item': 'a low solid under at most one unit: review whether it '
                                          'is a bedplate (K9)'})
            continue
        row['reasons'] = reasons
        flagged.append(row)
        value, origin, override = rules.lookup('mounting.bedplate', name)
        if value is True:
            rules.value('mounting.bedplate', name)
            accepted.append({**row, 'origin': origin, 'reason': override.reason})
        else:
            failures.append({**row, 'rule': 'mounting.bedplate', 'origin': origin,
                             'expected': 'feet, legs, saddles, a cradle or a container on the '
                                         'ground (section 3)'})
    names = {row['object'] for row in flagged}
    for o in rules.overrides:
        if o.rule == 'mounting.bedplate' and o.origin == BUILD:
            for obj in o.objects:
                if obj not in names:
                    failures.append({'object': obj, 'rule': 'mounting.bedplate', 'origin': BUILD,
                                     'found': 'not a flagged solid',
                                     'expected': 'an exception names a solid the check flags'})
    return {'status': 'FAIL' if failures else 'PASS', 'flagged': flagged, 'accepted': accepted,
            'failures': failures, 'review': review, 'units': sorted(plans),
            'overrides': rules.report()}
