"""Measure declared physical parts in the evaluated saved Blender scene."""
import bpy
from ..construction import AUTO,resolve_parts,topology_metrics
from ..lights import effect_only


def _collections():
    """Each object's collections with their parents, by object name."""
    out={}
    def walk(col,parents):
        chain=parents+(col.name,)
        for ob in col.objects:
            out.setdefault(ob.name,set()).update(chain)
        for child in col.children:
            walk(child,chain)
    for child in bpy.context.scene.collection.children:
        walk(child,())
    return out


def rows(visible):
    """`forge.construction.default_parts` rows for the visible meshes."""
    owners=_collections()
    return [{'name':name,'collections':sorted(owners.get(name,())),
             'tag':ob.get('forge_construction'),'effect_only':effect_only(ob)}
            for name,ob in sorted(visible.items())]


def _select(part,visible):
    if 'objects' in part:
        return list(part['objects'])
    if 'prefix' in part:
        return sorted(n for n in visible if n.startswith(part['prefix']))
    col=bpy.data.collections.get(part['collection'])
    return sorted(o.name for o in col.all_objects if o.name in visible) if col else []


def evaluate(parts=None):
    """Measure `parts`, review.json `construction_parts`; None or the explicit parts leave the
    rest of the visible meshes to `forge.construction.default_parts`."""
    s=bpy.context.scene;dg=bpy.context.evaluated_depsgraph_get()
    visible={o.name:o for o in s.objects if o.type=='MESH' and not o.hide_render}
    explicit=parts
    parts=resolve_parts(explicit,rows(visible),lambda part:_select(part,visible))
    covered=set();groups={};failures=[];primary={}
    for part in parts:
        names=_select(part,visible)
        missing=[n for n in names if n not in visible]
        if not names or missing:
            failures.append({'part':part['id'],'missing':missing or ['empty selector']})
        rows_=[]
        for name in names:
            if name not in visible:
                continue
            covered.add(name)
            if part['kind']=='assembly':
                continue
            evaluated=visible[name].evaluated_get(dg);mesh=evaluated.to_mesh()
            try:
                metrics=topology_metrics([evaluated.matrix_world@v.co for v in mesh.vertices],
                                         [tuple(p.vertices) for p in mesh.polygons],
                                         mirrored=evaluated.matrix_world.is_negative)
            finally:
                evaluated.to_mesh_clear()
            rows_.append(metrics)
            if name.startswith('Crafted '):
                primary[name]=metrics
            if not metrics['closed_single_solid']:
                failures.append({'part':part['id'],'object':name,'metrics':metrics})
        groups[part['id']]={'kind':part['kind'],'manufacture':part['manufacture'],'objects':len(names),
                           'closed_solids':sum(r['closed_single_solid'] for r in rows_)}
    uncovered=sorted(n for n,o in visible.items() if o.get('forge_construction')=='solid' and n not in covered)
    failures += [{'undeclared_solid':name} for name in uncovered]
    return {'status':'FAIL' if failures else 'PASS','measurements':
            {'groups':groups,'failures':failures,'primary_solids':primary,'declared_visible_meshes':len(covered),
             'defaulted':explicit is None,
             'auto_parts':[p['id'] for p in parts if p['id'].startswith(AUTO+':')]}}


# ------------------------------------------------------------- construction tags and mounting

PAD = 0.002
"""Two parts closer than this, in tiles, touch: a bolt seated on its flange touches it."""


def _shown(ob) -> bool:
    """A rendered part of the entity: not the rig, not hidden, not only in hidden collections,
    not a glow-only or smoke-only effect (`forge.lights.effect_only`)."""
    return (ob.type in ('MESH', 'CURVE') and not ob.hide_render
            and not ob.name.startswith('FORGE_') and not effect_only(ob)
            and not (ob.users_collection and all(c.hide_render for c in ob.users_collection)))


def _world(ob, dg):
    """`(vertices, triangles)` of `ob`'s evaluated mesh in world space."""
    evaluated = ob.evaluated_get(dg)
    mesh = evaluated.to_mesh()
    try:
        mw = evaluated.matrix_world
        verts = [tuple(mw @ v.co) for v in mesh.vertices]
        mesh.calc_loop_triangles()
        tris = [tuple(t.vertices) for t in mesh.loop_triangles]
        faces = [tuple(p.vertices) for p in mesh.polygons]
    finally:
        evaluated.to_mesh_clear()
    return verts, tris, faces


def _bounds(verts):
    xs, ys, zs = zip(*verts)
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))


def _near_box(a, b, pad=PAD) -> bool:
    return all(a[0][i] - pad <= b[1][i] and b[0][i] - pad <= a[1][i] for i in range(3))


def _touches(a, b, pad=PAD) -> bool:
    """Whether two world meshes intersect or come within `pad`."""
    if a['tree'].overlap(b['tree']):
        return True
    small, big = (a, b) if len(a['verts']) <= len(b['verts']) else (b, a)
    for v in small['verts']:
        hit = big['tree'].find_nearest(v, pad)
        if hit[0] is not None:
            return True
    return False


def _geometry(dg):
    from mathutils.bvhtree import BVHTree

    out = {}
    for ob in bpy.context.scene.objects:
        if not _shown(ob):
            continue
        verts, tris, faces = _world(ob, dg)
        if not verts:
            continue
        out[ob.name] = {'ob': ob, 'verts': verts, 'faces': faces, 'bounds': _bounds(verts),
                        'tree': BVHTree.FromPolygons(verts, tris) if tris else None}
    return out


def records(geometry=None):
    """Each rendered part's construction record (`forge.construction.check`): its tag, centre and,
    for straps, bands and fasteners, the parts it touches. Untagged parts carry only their name."""
    from ..construction import CONTACTS
    from .parts import tags

    geometry = geometry or _geometry(bpy.context.evaluated_depsgraph_get())
    out = []
    for name, g in sorted(geometry.items()):
        rec = tags.read(g['ob'])
        lo, hi = g['bounds']
        rec['centre'] = [(a + b) / 2.0 for a, b in zip(lo, hi)]
        if (rec.get('kind') or rec.get('role') in CONTACTS) and g['tree'] is not None:
            rec['contacts'] = sorted(
                other for other, h in geometry.items()
                if other != name and h['tree'] is not None and _near_box(g['bounds'], h['bounds'])
                and _touches(g, h))
        out.append(rec)
    return out


def solids(geometry=None):
    """Each rendered part as the mounting check reads it (`forge.mounting.check`)."""
    from .. import mounting
    from .parts import tags

    geometry = geometry or _geometry(bpy.context.evaluated_depsgraph_get())
    out = []
    for name, g in sorted(geometry.items()):
        ob = g['ob']
        out.append({'name': name, 'bounds': g['bounds'], 'unit': ob.get(tags.UNIT),
                    'role': tags.read(ob).get('role'),
                    'ground_area': mounting.ground_area(g['verts'], g['faces'])})
    return out


def scene():
    """`(records, solids)` of the current scene, measured once."""
    geometry = _geometry(bpy.context.evaluated_depsgraph_get())
    return records(geometry), solids(geometry)
