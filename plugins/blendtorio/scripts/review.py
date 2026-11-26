"""Produce canonical production-camera review evidence from the warm scene."""
import argparse,json,sys,time,traceback
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from forge.review import image_metrics,compatible_baseline
from forge.review import affine_point as _affine_point,draw_grid as _draw_grid
from forge.review import GAME_GRID_FORMULA,game_ground
from mcp import code


def remote(src):
    source="import bpy,json\nfrom forge.bl import review\n"+src
    wrapped="import sys,traceback\ntry:\n"+"\n".join("    "+line for line in source.splitlines())
    wrapped+="\nexcept BaseException:\n    traceback.print_exc(file=sys.stdout)"
    reply=code(wrapped)
    output=reply.get('result','') if isinstance(reply,dict) else str(reply)
    for line in output.splitlines():
        if line.startswith('FORGE_REVIEW_JSON='): return json.loads(line.partition('=')[2])
    raise RuntimeError('missing_result: '+str(reply))


def _composite_passes(raw_passes,path,order,tints=None):
    """Apply shipping post rules in `order`, the capture's `EntitySpec.draw_order()`, so the
    composite stacks the layers as the generated Lua does. `tints` maps each tint pass to its
    `preview` colour, which stands in for the recipe colour, and its `mode`: a lit tint draws in
    normal blend, a glow tint adds as the glow does."""
    import numpy as np
    from PIL import Image
    from forge.lights import is_tint
    from forge.sheet import _over,_post,recipe_tinted
    tints=tints or {}
    loaded={name:np.array(Image.open(p).convert('RGBA')) for name,p in raw_passes.items()}
    def add(composed,glow):
        composed[:,:,:3]=np.clip(composed[:,:,:3].astype(np.int16)+glow[:,:,:3].astype(np.int16),0,255)
        composed[:,:,3]=np.maximum(composed[:,:,3],glow[:,:,3])
    composed=None
    for name in order:
        if name not in loaded:
            continue
        if is_tint(name):
            tint=tints.get(name) or {'preview':(1.0,1.0,1.0),'mode':'glow'}
            lit=tint['mode']=='lit'
            layer=recipe_tinted(_post(name,loaded[name],1.0,tint['mode']),tint['preview'])
        else:
            lit,layer=name!='glow',_post(name,loaded[name],1.0)
        if composed is None:
            composed=layer.copy()
        elif lit:
            composed=_over(layer,composed)
        else:
            add(composed,layer)
    Image.fromarray(composed.astype(np.uint8),'RGBA').save(path)
    return path


def _content_box(image):
    return image.convert('RGBA').getchannel('A').getbbox() or (0,0,image.width,image.height)


def _inspection_crop(image,transform,footprint,margin_tiles=.25):
    """Retain rendered pixels, the whole footprint, origin and a tile margin."""
    width,depth=footprint
    points=[_affine_point(transform,x,y) for x in (-width/2,width/2)
            for y in (-depth/2,depth/2)]+[tuple(transform['origin_px'])]
    asset=_content_box(image)
    tile_span=max(sum(v*v for v in transform['x_tile_px'])**.5,
                  sum(v*v for v in transform['y_tile_px'])**.5)
    pad=max(2,round(tile_span*margin_tiles))
    left=max(0,int(min(asset[0],*(p[0] for p in points)))-pad)
    top=max(0,int(min(asset[1],*(p[1] for p in points)))-pad)
    right=min(image.width,int(max(asset[2],*(p[0] for p in points))+.999)+pad)
    bottom=min(image.height,int(max(asset[3],*(p[1] for p in points))+.999)+pad)
    return (left,top,right,bottom)


def _fresh(path,started_ns=0,region=None):
    metrics=image_metrics(path,started_ns=started_ns,region=region)
    if not metrics['valid']: raise RuntimeError('invalid image: '+str(metrics))
    return metrics


def _pass_fresh(path,name,started_ns):
    """Validate pass evidence without mistaking black shadow RGB for emptiness."""
    import hashlib
    from PIL import Image
    path=Path(path);metrics=image_metrics(path,started_ns=started_ns)
    if metrics.get('reason') in ('missing','stale'):
        raise RuntimeError('invalid '+name+' pass: '+str(metrics))
    if name=='shadow' and not metrics['valid']:
        with Image.open(path) as image:
            coverage=sum(a>0 for a in image.convert('RGBA').getchannel('A').getdata())
        metrics.update(valid=coverage>=4,reason='foreground_alpha',alpha_pixels=coverage,
                       sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                       mtime_ns=path.stat().st_mtime_ns)
    if not metrics['valid']: raise RuntimeError('invalid '+name+' pass: '+str(metrics))
    return metrics


def _identity(build):
    initial=remote("import importlib\nimportlib.reload(review)\nprint('FORGE_REVIEW_JSON='+json.dumps(dict(scene=review.identity(),diagnostic=review.diagnostic(),source=review.source_identity())))")
    ownership=remote("print('FORGE_REVIEW_JSON='+json.dumps(dict(build=bpy.context.scene.get('_forge_review_build'),source=bpy.context.scene.get('_forge_review_source'),scene=bpy.context.scene.get('_forge_review_scene'))))")
    if (ownership['build']!=build or ownership['source']!=initial['source']['sha256']
            or ownership['scene']!=initial['scene']['sha256']):
        raise ValueError('live build/source provenance missing or stale; reload current source first')
    return initial


def capture_inspection(build,directory,revision='live',*,derivatives=True,preview_samples=None):
    """Render once and derive every canonical inspection image from it."""
    from PIL import Image
    directory=Path(directory).resolve();directory.mkdir(parents=True,exist_ok=True)
    initial=_identity(build);raw_dir=directory/'evidence';started=time.time_ns()
    capture=remote(f"print('FORGE_REVIEW_JSON='+json.dumps(review.inspection({str(raw_dir)!r},{build!r},max_size=768,preview_samples={preview_samples!r})))")
    raw_metrics={name:_pass_fresh(path,name,started)
                 for name,path in capture['raw_passes'].items()}
    composite_path=directory/'evidence-composite.png'
    _composite_passes(capture['raw_passes'],composite_path,capture['pass_composition']['order'],
                      capture.get('tints'))
    composite_metrics=_fresh(composite_path,started)
    # The camera foreshortens ground depth; the game's tiles are square. Draw the game's.
    ground=game_ground(capture['projection'],capture['footprint'])
    with Image.open(composite_path) as source:
        placement=_draw_grid(source,ground,capture['footprint'])
        placement_path=directory/'placement.png';placement.save(placement_path)
        crop=_inspection_crop(source,ground,capture['footprint'])
        if derivatives:
            inspect_path=directory/'inspect.png';placement.crop(crop).save(inspect_path)
            game_path=directory/'game-size.png';game=placement.copy()
            game.thumbnail((128,128),Image.Resampling.LANCZOS);game.save(game_path)
    grid=dict(formula=GAME_GRID_FORMULA,world_to_image=ground,
              camera_ground=dict(formula=capture['projection']['formula'],
                                 origin_px=capture['projection']['origin_px'],
                                 x_tile_px=capture['projection']['x_tile_px'],
                                 y_tile_px=capture['projection']['y_tile_px']),
              interval_tiles=1,footprint=capture['footprint'],displayed_width_to_depth=1.0,
              footprint_outline='bold',entity_origin=ground['origin_px'],
              post_process_only=True)
    composition=dict(capture['pass_composition'],raw_passes={
        name:dict(path=path,freshness=raw_metrics[name])
        for name,path in capture['raw_passes'].items()},
        composite=dict(path=str(composite_path),freshness=composite_metrics))
    common=dict(build=build,revision=revision,view='canonical',engine=capture['engine'],
                frame=capture['frame'],camera=capture['camera'],settings=capture['settings'],
                source=initial['source'],scene=initial['scene'],composition=composition,
                state_restored=capture['state_restored'])
    placement_metrics=_fresh(placement_path,started)
    images=[dict(common,kind='placement',path=str(placement_path),
                 output_hash=placement_metrics['sha256'],freshness=placement_metrics,
                 grid=grid,crop_rectangle=None,**{'pass':'composite'})]
    if derivatives:
        inspect_metrics=_fresh(inspect_path,started);inspect_grid=dict(grid)
        inspect_grid['entity_origin']=[grid['entity_origin'][0]-crop[0],grid['entity_origin'][1]-crop[1]]
        inspect_grid['world_to_image']=dict(grid['world_to_image'],origin_px=inspect_grid['entity_origin'])
        images.append(dict(common,kind='inspect',path=str(inspect_path),
                           output_hash=inspect_metrics['sha256'],freshness=inspect_metrics,
                           parent_hash=placement_metrics['sha256'],grid=inspect_grid,
                           crop_rectangle=list(crop),**{'pass':'composite'}))
        game_metrics=_fresh(game_path,started)
        images.append(dict(common,kind='game-size',path=str(game_path),
                           output_hash=game_metrics['sha256'],freshness=game_metrics,
                           parent_hash=placement_metrics['sha256'],crop_rectangle=None,
                           **{'pass':'composite'}))
    return dict(scene=initial['scene'],source=initial['source'],diagnostic=initial['diagnostic'],
                camera=capture['camera'],composition=composition,images=images)


def _diagnostic(directory,view,beauty):
    path=directory/('diagnostic-'+('beauty' if beauty else view)+'.png');started=time.time_ns()
    item=remote(f"print('FORGE_REVIEW_JSON='+json.dumps(review.render({str(path)!r},view={view!r},beauty={beauty!r})))")
    item.update(path=str(path),freshness=_fresh(path,started),evidence=False)
    return item


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('build');p.add_argument('--revision',required=True);p.add_argument('--out',required=True)
    p.add_argument('--baseline');p.add_argument('--inspect',action='store_true',help='also emit inspect.png and game-size.png')
    p.add_argument('--side',action='store_true',help='emit diagnostic-side.png')
    p.add_argument('--beauty',action='store_true',help='emit diagnostic-beauty.png')
    p.add_argument('--json',action='store_true')
    a=p.parse_args();directory=Path(a.out).resolve();directory.mkdir(parents=True,exist_ok=True)
    log=directory/'review.log';start=time.monotonic()
    result=dict(status='failed',build=a.build,revision=a.revision,log_path=str(log))
    try:
        baseline=None
        if a.baseline:
            baseline=json.loads(Path(a.baseline).read_text(encoding='utf-8'))
            if not isinstance(baseline.get('images'),list) or not baseline['images']:
                raise ValueError('baseline missing provenance: images manifest required')
        result.update(capture_inspection(a.build,directory,a.revision,derivatives=a.inspect))
        result['diagnostics']=[]
        if a.side: result['diagnostics'].append(_diagnostic(directory,'side',False))
        if a.beauty: result['diagnostics'].append(_diagnostic(directory,'canonical',True))
        canonical=result['images'][0]
        if baseline:
            base=baseline['images'][0];compatible_baseline(canonical,base)
            if image_metrics(base['path']).get('sha256')!=base['output_hash']:
                raise ValueError('baseline hash mismatch')
            from PIL import Image
            path=directory/'comparison.png'
            with Image.open(base['path']) as left,Image.open(canonical['path']) as right:
                combined=Image.new('RGBA',(left.width+right.width,max(left.height,right.height)))
                combined.paste(left,(0,0));combined.paste(right,(left.width,0));combined.save(path)
            result['comparison']=dict(path=str(path),baseline_revision=base['revision'])
        result['status']='success';log.write_text(json.dumps(result,indent=2),encoding='utf-8')
    except Exception as exc:
        result['detail']=str(exc);log.write_text(traceback.format_exc(),encoding='utf-8')
    result['duration']=round(time.monotonic()-start,3)
    manifest=directory/'manifest.json';manifest.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result if a.json else dict(status=result['status'],manifest=str(manifest),log_path=str(log))))
    return int(result['status']!='success')

if __name__=='__main__': raise SystemExit(main())

