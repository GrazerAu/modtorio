"""Disposable warm-session diagnostics and production-camera evidence."""
import hashlib
import json
from math import radians
from pathlib import Path
import bpy
from mathutils import Matrix, Vector
from forge.bl.digest import object_digest
from forge.bl.scene_audit import _material_fingerprint
from forge import entities
from forge.review import source_identity, validate_camera_contract


def identity():
    bpy.context.view_layer.update()
    sc=bpy.context.scene
    dg=bpy.context.evaluated_depsgraph_get()
    meshes=[(o.name,object_digest(o,dg)) for o in sorted(sc.objects,key=lambda o:o.name) if o.type=='MESH']
    rows={'meshes':meshes,'materials':[(m.name,_material_fingerprint(m)) for m in bpy.data.materials],
          'objects':[(o.name,list(v for row in o.matrix_world for v in row),o.hide_render,o.hide_viewport, [m.name if m else None for m in getattr(o.data,'materials',[])],
                      (o.data.type,o.data.energy,tuple(o.data.color)) if o.type=='LIGHT' else None)
                     for o in sorted(sc.objects,key=lambda o:o.name)],'frame':sc.frame_current}
    return {'sha256':hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest(),
            'object_count':len(sc.objects),'evaluated_mesh_count':len(meshes)}


def state():
    s=bpy.context.scene
    return (identity(),s.camera.name if s.camera else None,
            tuple(v for row in s.camera.matrix_world for v in row) if s.camera else (),
            s.camera.data.ortho_scale if s.camera else None,s.render.engine,s.frame_current,
            s.render.filepath,s.render.resolution_x,s.render.resolution_y,s.render.resolution_percentage,
            s.render.film_transparent,s.cycles.samples,bpy.data.filepath)


def diagnostic():
    dg=bpy.context.evaluated_depsgraph_get()
    points=[tuple(o.evaluated_get(dg).matrix_world @ Vector(c)) for o in bpy.context.scene.objects
            if o.type=='MESH' for c in o.evaluated_get(dg).bound_box]
    views=[]
    for w in bpy.context.window_manager.windows:
        for a in w.screen.areas:
            if a.type=='VIEW_3D':
                s=a.spaces.active
                views.append(dict(window=w.as_pointer(),area=a.as_pointer(),shading=s.shading.type,
                                  perspective=s.region_3d.view_perspective,clip=[s.clip_start,s.clip_end],local=bool(s.local_view)))
    return dict(views=views,bounds=[[min(p[i] for p in points) for i in range(3)],
                                  [max(p[i] for p in points) for i in range(3)]] if points else [])


def _viewport_capture():
    bpy.ops.render.opengl(write_still=True,view_context=False)


def _project(sc, cam, point):
    from bpy_extras.object_utils import world_to_camera_view
    p = world_to_camera_view(sc, cam, Vector(point))
    return [p.x * sc.render.resolution_x, (1.0 - p.y) * sc.render.resolution_y]


def inspection(directory, build, max_size=768, preview_samples=None,
               induce_failure=False):
    """Render the configured Factorio passes once through ``FORGE_Camera``.

    The returned PNGs are deliberately raw.  Pillow lives in system Python,
    not Blender's interpreter, so ``scripts/review.py`` performs the exact
    shipping-style pass post-processing, compositing, grid and crop there.
    """
    import importlib
    from forge.bl import render as render_mod
    from forge.bl import rig
    from forge.contract import geometry

    original = bpy.context.scene
    window = bpy.context.window
    if not window or not original.camera:
        raise RuntimeError('requires live window and production camera')
    camera = original.camera
    mod = entities.load(build)
    spec = mod.SPEC
    derived = geometry(spec)
    if spec.projection.tilt_deg != 45.0:
        raise RuntimeError('canonical inspection requires the 45-degree production projection')
    camera_state = dict(
        name=camera.name,
        type=camera.data.type,
        rotation_mode=camera.rotation_mode,
        rotation_x=camera.rotation_euler.x,
        rotation_y=camera.rotation_euler.y,
        rotation_z=camera.rotation_euler.z,
        sensor_fit=camera.data.sensor_fit,
        shift_x=camera.data.shift_x,
        shift_y=camera.data.shift_y,
        ortho_scale=camera.data.ortho_scale,
        resolution=[original.render.resolution_x, original.render.resolution_y],
        pixel_aspect_x=original.render.pixel_aspect_x,
        pixel_aspect_y=original.render.pixel_aspect_y,
    )
    validate_camera_contract(camera_state, dict(
        name=rig.CAM,
        type='ORTHO',
        rotation_mode='XYZ',
        rotation_x=radians(spec.projection.tilt_deg),
        rotation_y=0.0,
        rotation_z=0.0,
        sensor_fit='HORIZONTAL',
        shift_x=0.0,
        shift_y=0.0,
        ortho_scale=derived.ortho_scale,
        resolution=[derived.res_x, derived.res_y],
        pixel_aspect_x=1.0,
        pixel_aspect_y=1.0,
    ))

    before = state()
    scene = original.copy()
    cloned_camera = camera.copy()
    cloned_camera.data = camera.data.copy()
    scene.collection.objects.link(cloned_camera)
    scene.camera = cloned_camera
    result = {}
    out = Path(directory).resolve()
    out.mkdir(parents=True, exist_ok=True)
    try:
        window.scene = scene
        source_w, source_h = original.render.resolution_x, original.render.resolution_y
        target = min(768, max(512, int(max_size)))
        ratio = target / max(source_w, source_h)
        scene.render.resolution_percentage = 100
        scene.render.resolution_x = max(1, round(source_w * ratio))
        scene.render.resolution_y = max(1, round(source_h * ratio))
        scene.render.image_settings.file_format = 'PNG'
        scene.render.image_settings.color_mode = 'RGBA'
        scene.render.film_transparent = True
        scene.render.engine = 'CYCLES'
        if preview_samples is not None:
            scene.cycles.samples = int(preview_samples)
        if induce_failure:
            raise RuntimeError('induced review failure')

        paths = {}
        for name in spec.passes:
            path = out / ('evidence-' + name + '.png')
            scene.render.filepath = str(path)
            with render_mod._entity_pass(name, spec):
                bpy.ops.render.render(write_still=True)
            paths[name] = str(path)

        origin = _project(scene, cloned_camera, (0.0, 0.0, 0.0))
        x_tile = _project(scene, cloned_camera, (1.0, 0.0, 0.0))
        y_tile = _project(scene, cloned_camera, (0.0, 1.0, 0.0))
        matrix = [v for row in cloned_camera.matrix_world for v in row]
        camera_identity = dict(camera_state, matrix=matrix,
                               tilt_deg=spec.projection.tilt_deg, yaw_deg=0.0)
        camera_identity['sha256'] = hashlib.sha256(
            json.dumps(camera_identity, sort_keys=True).encode()).hexdigest()
        result = dict(
            raw_passes=paths,
            frame=scene.frame_current,
            engine=scene.render.engine,
            footprint=list(spec.tiles),
            camera=camera_identity,
            projection=dict(
                formula='u=x; v=cos(tilt)*y on z=0',
                origin_px=origin,
                x_tile_px=[x_tile[0]-origin[0], x_tile[1]-origin[1]],
                y_tile_px=[y_tile[0]-origin[0], y_tile[1]-origin[1]],
                ground_squash=spec.projection.ground_squash,
                displayed_width_to_depth=(1.0/spec.projection.ground_squash),
            ),
            settings=dict(
                width=scene.render.resolution_x,
                height=scene.render.resolution_y,
                source_width=source_w,
                source_height=source_h,
                samples=scene.cycles.samples,
                quality='preview' if preview_samples is not None else 'final',
                transparent=scene.render.film_transparent,
                full_derived_frame=True,
            ),
            pass_composition=dict(
                order=[name for name in spec.draw_order() if name in paths],
                base='straight alpha',
                shadow='black RGB with shadow-catcher alpha, under base',
                mechanism='shipping normal-blend working hardware over the fixed body',
                glow='shipping luminance alpha with additive RGB',
                smoke='shipping normal-blend alpha over the working body',
                **{t.name: (f'{t.channel} recipe tint in its preview colour: greyscale lit surface, '
                            'normal blend over the body before the glow' if t.mode == 'lit' else
                            f'{t.channel} recipe tint in its preview colour: greyscale glow, '
                            'additive after the glow')
                   for t in spec.tint_passes},
            ),
            tint_preview=list(spec.tint_preview),
            tint_mode=spec.tint_mode,
            tints={t.name: dict(preview=list(t.preview), mode=t.mode)
                   for t in spec.tint_passes},
        )
    finally:
        window.scene = original
        bpy.data.scenes.remove(scene)
        data = cloned_camera.data
        bpy.data.objects.remove(cloned_camera, do_unlink=True)
        bpy.data.cameras.remove(data)
        if state() != before:
            raise RuntimeError('production state restoration failed')
        result['state_restored'] = True
    return result


def render(path,view='canonical',beauty=False,size=768,induce_failure=False):
    """Render an explicitly diagnostic view; never use it as review evidence."""
    if view not in ('canonical','side'): raise ValueError('unknown review view')
    original=bpy.context.scene;w=bpy.context.window
    if not w or not original.camera: raise RuntimeError('requires live window and production camera')
    before=state();sc=original.copy();cam=original.camera.copy();cam.data=original.camera.data.copy()
    sc.collection.objects.link(cam);sc.camera=cam
    capture=dict(status='not_attempted',fallback=False);result={}
    try:
        w.scene=sc
        if view=='side': cam.matrix_world=Matrix.Rotation(1.5707963267948966,4,'Z') @ cam.matrix_world
        sc.render.resolution_percentage=100
        size=min(768,max(1,int(size)))
        sc.render.resolution_x=size
        sc.render.resolution_y=max(1,round(size*original.render.resolution_y/original.render.resolution_x))
        sc.render.filepath=str(Path(path).resolve())
        sc.render.image_settings.file_format='PNG';sc.render.image_settings.color_mode='RGBA'
        sc.render.film_transparent=True;sc.cycles.samples=16
        if beauty: sc.render.engine='CYCLES'
        if not beauty:
            sc.render.engine='BLENDER_WORKBENCH'
            sc.display.shading.light='STUDIO';sc.display.shading.color_type='SINGLE'
            sc.display.shading.single_color=(.65,.65,.65)
        bpy.context.view_layer.update()
        if induce_failure: raise RuntimeError('induced review failure')
        if not beauty:
            area=next((a for a in w.screen.areas if a.type=='VIEW_3D' and not a.spaces.active.local_view),None)
            if area:
                space=area.spaces.active;old=space.region_3d.view_perspective
                try:
                    space.region_3d.view_perspective='CAMERA'
                    region=next(r for r in area.regions if r.type=='WINDOW')
                    with bpy.context.temp_override(window=w,area=area,region=region):
                        bpy.ops.wm.redraw_timer(type='DRAW_WIN_SWAP',iterations=1)
                        _viewport_capture()
                    capture['status']='captured'
                except Exception as exc: capture['status']='failed: '+str(exc)
                finally: space.region_3d.view_perspective=old
            else: capture['status']='no_eligible_view3d'
            valid=False
            if Path(path).exists() and capture['status']=='captured':
                image=bpy.data.images.load(str(Path(path).resolve()),check_existing=False)
                try:
                    px=list(image.pixels)
                    values=[max(px[i:i+3]) for i in range(0,len(px),4) if px[i+3]>.01]
                    valid=sum(v>.05 for v in values)>=4 and bool(values) and max(values)-min(values)>.03
                finally: bpy.data.images.remove(image)
            if not valid:
                capture['fallback']=True
                bpy.ops.render.render(write_still=True)
        else: bpy.ops.render.render(write_still=True)
        from bpy_extras.object_utils import world_to_camera_view
        dg=bpy.context.evaluated_depsgraph_get()
        projected=[world_to_camera_view(sc,cam,o.evaluated_get(dg).matrix_world @ Vector(c))
                   for o in sc.objects if o.type=='MESH' and not o.name.startswith('FORGE_')
                   for c in o.evaluated_get(dg).bound_box]
        if not projected: raise RuntimeError('missing asset bounds')
        width,height=sc.render.resolution_x,sc.render.resolution_y
        region=[max(0,int(min(p.x for p in projected)*width)),
                max(0,int((1-max(p.y for p in projected))*height)),
                min(width,int(max(p.x for p in projected)*width)+1),
                min(height,int((1-min(p.y for p in projected))*height)+1)]
        result=dict(asset_region=region,view=view,diagnostic=True,
                    pass_name='beauty' if beauty else 'geometry',engine=sc.render.engine,
                    frame=sc.frame_current,settings=dict(width=sc.render.resolution_x,height=sc.render.resolution_y,
                    samples=sc.cycles.samples,camera_matrix=list(v for row in cam.matrix_world for v in row),
                    camera_scale=cam.data.ortho_scale,transparent=sc.render.film_transparent),capture=capture)
        result['pass']=result.pop('pass_name')
    finally:
        w.scene=original
        bpy.data.scenes.remove(sc)
        data=cam.data;bpy.data.objects.remove(cam,do_unlink=True);bpy.data.cameras.remove(data)
        if state()!=before: raise RuntimeError('production state restoration failed')
        result['state_restored']=True
    return result
