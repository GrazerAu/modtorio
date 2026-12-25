"""Construction declarations, closed-solid topology and the construction rules, without Blender.

The rules (BRIEF C4, STANDARD-construction.md) are Forge's default construction style, held in
`construction.toml` and, once they exist, the material files' `[construction.<form>]` tables.
`effective(build)` resolves them under the standard's rule authority: a build's review.json
exception beats its project's style-profile override, which beats the library default. `check`
judges tagged part records against those rules; `forge.bl.construction.records` reads the records
from a scene and `forge.bl.parts.tags` writes them.
"""
from collections import defaultdict
from dataclasses import dataclass, field
from math import atan2, cos, sin, tau, sqrt
from pathlib import Path
import json
import tomllib


AUTO = 'auto'
"""The `manufacture` and `joint_reason` of a part `default_parts` declared."""
SOLID_COLLECTIONS = frozenset(('body', 'moving'))
ASSEMBLY_COLLECTIONS = frozenset(('props', 'glow'))


def _collection_key(name):
    """A collection name without Blender's `.001` duplicate suffix, lower-cased."""
    stem, dot, tail = name.rpartition('.')
    return (stem if dot and tail.isdigit() else name).lower()


def default_kind(row):
    """`solid` or `assembly` for one scene object row (`default_parts`)."""
    if row['name'].startswith('FORGE_') or row.get('effect_only'):
        return 'assembly'
    if row.get('tag') == 'solid':
        return 'solid'
    keys = {_collection_key(c) for c in row.get('collections', ())}
    if keys & SOLID_COLLECTIONS:
        return 'solid'
    return 'assembly'


def default_parts(rows):
    """The `construction_parts` a scene declares when review.json names none (D2: A).

    `rows` are the visible mesh objects, each `{'name', 'collections', 'tag', 'effect_only'}`:
    `collections` every collection the object sits in, its parents included, `tag` its
    `forge_construction` property. A mesh in a `Body` or `Moving` collection, or tagged `solid`,
    is a `solid` whose closed topology the review measures; the rig (`FORGE_`), working-state
    effects and everything else, `Props` and `Glow` included, is an `assembly`. Both carry
    `manufacture` and `joint_reason` `auto`."""
    groups = {'solid': [], 'assembly': []}
    for row in rows:
        groups[default_kind(row)].append(row['name'])
    parts = []
    for kind, names in groups.items():
        if names:
            part = {'id': f'{AUTO}:{kind}', 'kind': kind, 'manufacture': AUTO,
                    'objects': sorted(names)}
            if kind == 'assembly':
                part['joint_reason'] = AUTO
            parts.append(part)
    return parts


def resolve_parts(explicit, rows, select):
    """The declaration `forge.bl.construction.evaluate` measures: the explicit review.json parts,
    then `default_parts` over every row none of them selects. `select(part)` lists the object
    names one explicit part selects. Without an explicit declaration every row is defaulted."""
    explicit = list(validate_declaration(explicit) or ())
    taken = {name for part in explicit for name in select(part)}
    parts = explicit + default_parts(r for r in rows if r['name'] not in taken)
    return validate_declaration(parts) if parts else []


def validate_declaration(parts):
    """Check an explicit `construction_parts` declaration. None, the field left out, is valid:
    the review then measures `default_parts`."""
    if parts is None:
        return None
    if not isinstance(parts,list) or not parts:
        raise ValueError('construction_parts must declare the manufactured parts and assemblies')
    ids=set()
    for part in parts:
        if not isinstance(part,dict) or not isinstance(part.get('id'),str) or not part['id'] or part['id'] in ids:
            raise ValueError('construction part ids must be unique nonempty strings')
        ids.add(part['id'])
        if part.get('kind') not in ('solid','assembly') or not isinstance(part.get('manufacture'),str) or not part['manufacture'].strip():
            raise ValueError('each construction part needs its kind and manufacture explanation')
        selectors=[key for key in ('objects','prefix','collection') if key in part]
        if len(selectors)!=1:
            raise ValueError('each construction part needs one object selector')
        value=part[selectors[0]]
        if selectors[0]=='objects':
            valid=isinstance(value,list) and bool(value) and all(isinstance(n,str) and n for n in value)
        else:
            valid=isinstance(value,str) and bool(value)
        if not valid:
            raise ValueError('invalid construction object selector')
        if part['kind']=='assembly' and not part.get('joint_reason'):
            raise ValueError('an assembly needs a physical joint_reason')
    return parts


def revolution(profile,segments=64):
    """A cyclic lathe profile with shared seam vertices and single axis poles."""
    profile=list(profile)
    if len(profile)>1 and profile[-1]==profile[0]:
        profile.pop()
    if len(profile)<3 or segments<3 or any(r<0 for r,_ in profile):
        raise ValueError('a closed revolution needs a valid profile and at least three segments')
    verts=[];stations=[]
    for radius,y in profile:
        ring=[]
        for i in range(1 if radius==0 else segments):
            angle=tau*i/segments
            ring.append(len(verts));verts.append((radius*cos(angle),y,radius*sin(angle)))
        stations.append(ring)
    faces=[]
    for a,b in zip(stations,stations[1:]+stations[:1]):
        if len(a)==len(b)==1:
            continue
        for i in range(segments):
            j=(i+1)%segments
            if len(a)==1:
                faces.append((a[0],b[j],b[i]))
            elif len(b)==1:
                faces.append((a[i],a[j],b[0]))
            else:
                faces.append((a[i],a[j],b[j],b[i]))
    return verts,faces


def topology_metrics(vertices,faces,tolerance=1e-7,*,mirrored=False):
    """When a world transform reflects vertices, carry its parity into the face winding."""
    vertices=[tuple(v) for v in vertices];faces=[tuple(f) for f in faces]
    if mirrored:
        # Keep the fan anchor for non-planar polygons. Inward meshes still fail.
        faces = [face[:1] + face[:0:-1] for face in faces]
    edges=defaultdict(list);neighbors=defaultdict(set);used=set();degenerate=0;volume=0
    for face in faces:
        if len(face)<3 or len(set(face))!=len(face):
            degenerate+=1
        normal=[0.,0.,0.]
        for a,b in zip(face,face[1:]+face[:1]):
            used.update((a,b));neighbors[a].add(b);neighbors[b].add(a)
            edges[tuple(sorted((a,b)))].append(1 if a<b else -1)
            p,q=vertices[a],vertices[b]
            for k in range(3):
                normal[k]+=(p[(k+1)%3]-q[(k+1)%3])*(p[(k+2)%3]+q[(k+2)%3])
        if sqrt(sum(n*n for n in normal))<tolerance*tolerance:
            degenerate+=1
        if len(face)>=3:
            a=vertices[face[0]]
            for i in range(1,len(face)-1):
                b,c=vertices[face[i]],vertices[face[i+1]]
                volume+=(a[0]*(b[1]*c[2]-b[2]*c[1])+a[1]*(b[2]*c[0]-b[0]*c[2])+a[2]*(b[0]*c[1]-b[1]*c[0]))/6
    pending=set(range(len(vertices)));components=0
    while pending:
        stack=[pending.pop()];components+=1
        while stack:
            for other in neighbors[stack.pop()]:
                if other in pending:
                    pending.remove(other);stack.append(other)
    quantized=[tuple(round(x/tolerance) for x in v) for v in vertices]
    metrics={'vertices':len(vertices),'faces':len(faces),'surface_components':components,
             'boundary_edges':sum(len(e)==1 for e in edges.values()),
             'nonmanifold_edges':sum(len(e)!=2 for e in edges.values()),
             'inconsistent_edges':sum(len(e)==2 and sum(e)!=0 for e in edges.values()),
             'degenerate_faces':degenerate,'coincident_vertices':len(vertices)-len(set(quantized)),
             'loose_vertices':len(vertices)-len(used),'signed_volume':volume}
    metrics['closed_single_solid']=bool(faces) and components==1 and volume>tolerance**3 and not any(metrics[k] for k in
        ('nonmanifold_edges','inconsistent_edges','degenerate_faces','coincident_vertices','loose_vertices'))
    return metrics


# ------------------------------------------------------------------------- construction rules

RULES = Path(__file__).with_name('construction.toml')
MATERIALS = Path(__file__).with_name('materials')
PROSE = frozenset(('seam', 'spacing', 'edge', 'readable', 'part', 'evidence', 'note'))
"""Table keys that carry the standard's prose: reported, never judged, never overridden."""
TECHNICAL = ('construction_topology', 'dependencies', 'render', 'export', 'contract', 'connection',
             'connections', 'source', 'clean-source', 'registration')
"""Checks no artistic exception can name: source integrity and export (rule authority)."""
FORMS = frozenset(('min', 'max', 'base', 'per_r', 'below_r', 'small', 'large', 'of', 'factor',
                   'below', 'default'))
LIBRARY, PROJECT, BUILD = 'library', 'project', 'build'
CONTACTS = {'strap': 'style.strap_contacts', 'band': 'style.band_contacts'}


class RuleError(ValueError):
    """A rule file, override or exception that cannot be resolved."""


@dataclass(frozen=True)
class Library:
    """The library defaults: cross-material style, mounting and one table per (material, form)."""
    style: dict
    mounting: dict
    forms: dict
    owners: dict

    def defaults(self) -> dict:
        """Every named default, rule name to value; prose is not a rule."""
        out = {f'style.{k}': v for k, v in self.style.items() if k not in PROSE}
        out.update({f'mounting.{k}': v for k, v in self.mounting.items() if k not in PROSE})
        for (material, form), table in self.forms.items():
            out.update({f'{material}.{form}.{k}': v for k, v in table.items() if k not in PROSE})
        return out


def library(rules: Path = RULES, materials: Path | None = MATERIALS) -> Library:
    """The `[style]` and `[mounting]` defaults in `rules`, and each material file's
    `[construction.<form>]` tables in `materials`: one owner per rule."""
    data = tomllib.loads(Path(rules).read_text(encoding='utf-8'))
    if 'material' in data:
        raise RuleError(f'{Path(rules).name} holds material tables; they belong in the material '
                        f'files as [construction.<form>]')
    forms, owners = {}, {}
    if materials is not None and Path(materials).is_dir():
        for path in sorted(Path(materials).glob('*.toml')):
            body = tomllib.loads(path.read_text(encoding='utf-8'))
            material = body.get('id', path.stem)
            for form, table in body.get('construction', {}).items():
                forms[(material, form)] = dict(table)
                owners[(material, form)] = path.name
    return Library(dict(data.get('style', {})), dict(data.get('mounting', {})), forms, owners)


@dataclass(frozen=True)
class Override:
    """A project override or a build exception of one named default."""
    rule: str
    value: object
    reason: str
    origin: str
    objects: tuple = ()


class Rules:
    """Effective construction rules: build exceptions, then project overrides, then the library."""

    def __init__(self, lib: Library, overrides=()):
        self.library = lib
        self.defaults = lib.defaults()
        rank = {BUILD: 0, PROJECT: 1}
        # A build exception naming objects is narrower than one that does not.
        self.overrides = tuple(sorted(overrides, key=lambda o: (rank[o.origin], not o.objects)))
        self.used = defaultdict(set)

    def lookup(self, rule: str, obj: str | None = None):
        """`(value, origin, override)` of `rule` for object `obj`; KeyError for an unnamed rule."""
        if rule not in self.defaults:
            raise KeyError(rule)
        for o in self.overrides:
            if o.rule == rule and (not o.objects or obj in o.objects):
                return o.value, o.origin, o
        return self.defaults[rule], LIBRARY, None

    def value(self, rule: str, obj: str | None = None):
        value, origin, _ = self.lookup(rule, obj)
        if origin != LIBRARY and obj is not None:
            self.used[rule].add(obj)
        return value

    def origin(self, rule: str, obj: str | None = None) -> str:
        return self.lookup(rule, obj)[1]

    def has_form(self, material, form) -> bool:
        return (material, form) in self.library.forms

    def rule_for(self, key: str, tables) -> str | None:
        """The rule judging size `key` of a part: in its own table, else its host's."""
        for material, form in tables:
            name = f'{material}.{form}.{key}'
            if name in self.defaults:
                return name
        return None

    def default_for(self, material, form, key, dims=None, host=None):
        """The size a helper uses for an unset `key`, or None when the rule states none."""
        tables = [(material, form)] + ([tuple(host)] if host else [])
        rule = self.rule_for(key, tables)
        if rule is None:
            return None
        value = self.value(rule)
        if isinstance(value, bool) or not isinstance(value, (int, float, dict)):
            return None
        if not isinstance(value, dict):
            return value
        if 'default' in value:
            return value['default']
        r = (dims or {}).get('host_r')
        if r is None:
            return None
        if 'below_r' in value:
            return value['small'] if r < value['below_r'] else value['large']
        if 'base' in value or 'per_r' in value:
            return max(value.get('min', float('-inf')),
                       value.get('base', 0.0) + value.get('per_r', 0.0) * r)
        return None

    def problems(self, record: dict) -> list:
        """What `check` fails on this one record, without contacts or groups."""
        return _record(record, self, {}, [])[0]

    def report(self) -> list:
        """Each override in force: its value, the default it replaces, origin, reason and use."""
        return [{'rule': o.rule, 'value': o.value, 'default': self.defaults[o.rule],
                 'origin': o.origin, 'reason': o.reason, 'objects': list(o.objects),
                 'applied_to': sorted(self.used.get(o.rule, ()))} for o in self.overrides]


def _same_shape(value, default) -> bool:
    if isinstance(default, bool) or isinstance(value, bool):
        return isinstance(value, bool) and isinstance(default, bool)
    if isinstance(default, (int, float)):
        return isinstance(value, (int, float))
    if isinstance(default, list):
        return isinstance(value, list) and all(isinstance(v, str) for v in value)
    if isinstance(default, dict):
        return isinstance(value, dict) and bool(value) and set(value) <= FORMS
    return isinstance(value, type(default))


def override(entry, origin: str, defaults: dict) -> Override:
    """One validated override; RuleError for anything the rule authority does not allow."""
    if not isinstance(entry, dict) or not isinstance(entry.get('rule'), str):
        raise RuleError(f'a construction {origin} override is {{rule, value, reason}}: {entry!r}')
    rule = entry['rule']
    extra = set(entry) - {'rule', 'value', 'reason', 'objects'}
    if extra:
        raise RuleError(f'{rule}: unknown override fields {sorted(extra)}')
    if rule.split('.')[0] in TECHNICAL:
        raise RuleError(f'{rule}: an artistic exception cannot waive a source-integrity or '
                        f'export check')
    if rule not in defaults:
        raise RuleError(f'{rule} is not a named construction default')
    reason = entry.get('reason')
    if not isinstance(reason, str) or not reason.strip():
        raise RuleError(f'{rule}: an override needs its reason')
    if 'value' not in entry or not _same_shape(entry['value'], defaults[rule]):
        raise RuleError(f'{rule}: {entry.get("value")!r} cannot replace {defaults[rule]!r}')
    objects = entry.get('objects', [])
    if not isinstance(objects, list) or not all(isinstance(o, str) and o for o in objects):
        raise RuleError(f'{rule}: objects must be a list of object names')
    if origin == PROJECT and objects:
        raise RuleError(f'{rule}: a project override applies to every build; name objects in a '
                        f'build exception')
    return Override(rule, entry['value'], reason, origin, tuple(objects))


def project_overrides(build: str) -> list:
    """The `construction_overrides` of the build's project style profile, or none."""
    from . import style

    try:
        name = style.consumer_of_build(build.replace('-', '_'))
    except KeyError:
        return []
    found = style.consumer(name).get('construction_overrides', [])
    if not isinstance(found, list):
        raise RuleError(f'{name}: construction_overrides must be a list')
    return found


def build_exceptions(build: str) -> list:
    """The `construction_exceptions` of the build's review declaration, or none."""
    from . import entities, paths

    try:
        path = paths.review_config(build)
    except (entities.UnknownBuild, paths.NoBundle):
        return []
    if not path.is_file():
        return []
    found = json.loads(path.read_text(encoding='utf-8')).get('construction_exceptions', [])
    if not isinstance(found, list):
        raise RuleError(f'{path}: construction_exceptions must be a list')
    return found


def effective(build: str | None = None, *, project=None, exceptions=None,
              lib: Library | None = None) -> Rules:
    """The construction rules in force for `build`. `project` and `exceptions` replace the
    overrides read from its style profile and review.json."""
    lib = lib or library()
    if build is not None:
        project = project_overrides(build) if project is None else project
        exceptions = build_exceptions(build) if exceptions is None else exceptions
    defaults = lib.defaults()
    return Rules(lib, [override(e, PROJECT, defaults) for e in project or ()]
                 + [override(e, BUILD, defaults) for e in exceptions or ()])


_ACTIVE: 'Rules | None' = None


def activate(rules: 'Rules | str | None' = None) -> Rules:
    """Make part helpers use and enforce `rules`: a Rules, a build id, or None for the library.

    With no active rules, helpers keep their historical defaults and only tag what they build, so
    approved procedural builds reproduce unchanged; a build that adopts C4 activates its rules."""
    global _ACTIVE
    _ACTIVE = rules if isinstance(rules, Rules) else effective(rules)
    return _ACTIVE


def deactivate() -> None:
    global _ACTIVE
    _ACTIVE = None


def active() -> 'Rules | None':
    return _ACTIVE


def _near(actual, target, tolerance, exact) -> bool:
    if exact:
        return actual == target
    return abs(actual - target) <= tolerance * abs(target) + 1e-9


def judge(key: str, value, actual, dims: dict, tolerance: float):
    """`(ok, expected)` for size `key` against rule `value`, or None when it cannot be judged."""
    exact = key.endswith('_count')
    if (isinstance(value, (bool, str, list)) or isinstance(actual, bool)
            or not isinstance(actual, (int, float))):
        return None
    if isinstance(value, (int, float)):
        return _near(actual, value, tolerance, exact), value
    if 'below' in value:
        ref = dims.get(value['below'])
        return None if ref is None else (actual < ref, f"below {value['below']} {ref:g}")
    if 'of' in value:
        ref = dims.get(value['of'])
        if ref is None:
            return None
        target = value['factor'] * ref
        return _near(actual, target, tolerance, exact), target
    if 'below_r' in value or 'base' in value or 'per_r' in value:
        r = dims.get('host_r')
        if r is None:
            return None
        if 'below_r' in value:
            target = value['small'] if r < value['below_r'] else value['large']
            return actual == target, target
        target = max(value.get('min', float('-inf')),
                     value.get('base', 0.0) + value.get('per_r', 0.0) * r)
        return _near(actual, target, tolerance, exact), target
    lo, hi = value.get('min'), value.get('max')
    if lo is None and hi is None:
        return None
    ok = (lo is None or actual >= lo - 1e-9) and (hi is None or actual <= hi + 1e-9)
    return ok, {k: v for k, v in (('min', lo), ('max', hi)) if v is not None}


def _failure(rules, rule, obj, found, expected, **extra) -> dict:
    return {'object': obj, 'rule': rule, 'found': found, 'expected': expected,
            'origin': rules.origin(rule, obj), **extra}


def _record(rec: dict, rules: Rules, by_name: dict, unjudged: list):
    """`(failures, supported)` for one part record."""
    name, material, form = rec['name'], rec.get('material'), rec.get('form')
    kind, dims, host = rec.get('kind'), dict(rec.get('dims') or {}), rec.get('host')
    tables = [(material, form)] + ([tuple(host)] if host else [])
    supported = rules.has_form(material, form)
    out = []
    if supported:
        tolerance = rules.value('style.tolerance', name)
        rule = f'{material}.{form}.fasteners'
        if kind and rule in rules.defaults:
            allowed = rules.value(rule, name)
            if kind not in allowed:
                out.append(_failure(rules, rule, name, kind, allowed))
        for key, actual in sorted(dims.items()):
            rule = None if key == 'host_r' else rules.rule_for(key, tables)
            if rule is None:
                continue
            verdict = judge(key, rules.value(rule, name), actual, dims, tolerance)
            if verdict is None:
                unjudged.append({'object': name, 'rule': rule, 'found': actual})
            elif not verdict[0]:
                out.append(_failure(rules, rule, name, actual, verdict[1]))
    contacts = rec.get('contacts')
    if kind and contacts:
        # A fastener through a body whose form allows no such fastener: a rivet through lead.
        for other in contacts:
            o = by_name.get(other) or {}
            rule = f"{o.get('material')}.{o.get('form')}.fasteners"
            if o.get('kind') or rule not in rules.defaults:
                continue
            allowed = rules.value(rule, name)
            if kind not in allowed:
                out.append(_failure(rules, rule, name, kind, allowed, through=other))
    need = CONTACTS.get(rec.get('role')) or ('style.bolt_contacts' if kind == 'bolt' else None)
    if need and contacts is not None:
        solids = sorted(c for c in contacts if not (by_name.get(c) or {}).get('kind'))
        least = rules.value(need, name)
        if len(solids) < least:
            out.append(_failure(rules, need, name, len(solids), {'min': least}, touches=solids))
    return out, supported


def _sub(a, b):
    return [x - y for x, y in zip(a, b)]


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def _norm(a):
    return sqrt(_dot(a, a))


def _cv(values) -> float:
    mean = sum(values) / len(values)
    if mean <= 0:
        return float('inf')
    return sqrt(sum((v - mean) ** 2 for v in values) / len(values)) / mean


def spread(centres) -> float:
    """Coefficient of variation of the gaps between neighbours along a group; 0 is even.

    A group whose members sit about equally far from their centroid is a ring, its gaps the
    angles between members in turn round it; any other group is a row, its gaps the distances
    between members in turn along its longest extent. Gaps in turn, not nearest-neighbour gaps:
    bolts bunched in pairs have equal nearest gaps and still read as uneven."""
    pts = [list(map(float, p)) for p in centres]
    n = len(pts)
    c = [sum(p[i] for p in pts) / n for i in range(3)]
    rel = [_sub(p, c) for p in pts]
    radii = [_norm(r) for r in rel]
    if min(radii) > 0 and _cv(radii) < 0.2:
        u = [x / radii[0] for x in rel[0]]
        q = max(rel, key=lambda r: _norm(_cross(u, r)))
        normal = _cross(u, q)
        if _norm(normal) <= 1e-12:
            return float('inf')
        normal = [x / _norm(normal) for x in normal]
        v = _cross(normal, u)
        angles = sorted(atan2(_dot(r, v), _dot(r, u)) for r in rel)
        gaps = [b - a for a, b in zip(angles, angles[1:])] + [angles[0] + tau - angles[-1]]
    else:
        a, b = max(((p, q) for p in pts for q in pts), key=lambda pq: _norm(_sub(*pq)))
        axis = _sub(b, a)
        order = sorted(pts, key=lambda p: _dot(p, axis))
        gaps = [_norm(_sub(q, p)) for p, q in zip(order, order[1:])]
    return _cv(gaps)


def _groups(records, rules: Rules, failures: list, unjudged: list) -> None:
    """Count and spacing of each fastener group: a bolt ring, a peg pair, a rivet row."""
    groups = defaultdict(list)
    for rec in records:
        if rec.get('group') and rec.get('kind'):
            groups[rec['group']].append(rec)
    for group, members in sorted(groups.items()):
        first = members[0]
        kind, host = first['kind'], first.get('host')
        tables = [(first.get('material'), first.get('form'))] + ([tuple(host)] if host else [])
        if not rules.has_form(*tables[0]):
            continue
        names = sorted(m['name'] for m in members)
        rule = rules.rule_for(f'{kind}_count', tables)
        if rule is not None:
            verdict = judge(f'{kind}_count', rules.value(rule, group), len(members),
                            dict(first.get('dims') or {}), 0.0)
            if verdict is None:
                unjudged.append({'object': group, 'rule': rule, 'found': len(members)})
            elif not verdict[0]:
                failures.append(_failure(rules, rule, group, len(members), verdict[1],
                                         members=names))
        rule = rules.rule_for(f'{kind}_even', tables)
        centres = [m['centre'] for m in members if m.get('centre') is not None]
        if rule is not None and rules.value(rule, group) is True and len(centres) >= 3:
            limit = rules.value('style.even_spread', group)
            found = spread(centres)
            if found > limit:
                failures.append(_failure(rules, rule, group, round(found, 4), {'max': limit},
                                         members=names))


def check(records, rules: Rules, integrity: dict | None = None) -> dict:
    """Judge tagged part records against the effective rules.

    A record is `{name, material, form, role, kind, dims, host, group, contacts, centre}`; only
    `name` is required. Untagged records, and records whose (material, form) has no rules, are
    unsupported coverage, never a pass. `integrity` maps technical checks (source integrity,
    topology, export) to their results; one that did not pass fails this check whatever the
    overrides say."""
    records = list(records)
    by_name = {r['name']: r for r in records}
    failures, unsupported, unjudged, judged = [], [], [], 0
    for rec in records:
        if not rec.get('role') and not rec.get('material'):
            unsupported.append({'object': rec['name'], 'reason': 'untagged'})
            continue
        found, supported = _record(rec, rules, by_name, unjudged)
        failures += found
        if supported:
            judged += 1
        else:
            unsupported.append({'object': rec['name'], 'reason':
                                f"no rules for {rec['material']}.{rec.get('form')}"
                                if rec.get('material') else 'no material and form tag'})
    _groups(records, rules, failures, unjudged)
    blocked = {name: result for name, result in (integrity or {}).items()
               if not isinstance(result, dict) or result.get('status') != 'PASS'}
    status = ('FAIL' if failures or blocked else 'UNSUPPORTED' if unsupported else 'PASS')
    return {'status': status, 'judged': judged, 'failures': failures, 'blocked': blocked,
            'unsupported': unsupported, 'unjudged': unjudged, 'overrides': rules.report()}
