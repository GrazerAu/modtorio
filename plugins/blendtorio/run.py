"""Headless entry point.

    blender -b -P run.py -- --build my_building --stage render
    blender -b -P run.py -- --build calib_tank --sweep 30,38,45,52,60
    blender -b -P run.py -- --build calib_tank --stage preview --open my.blend

A build module lives in a bundle's builds/ folder or in library/calibration/builds/ and exposes:

    SPEC = EntitySpec(...)
    def build(spec) -> None      # create objects; the rig is added separately

or an item (`forge.item`), alone or beside a SPEC:

    ITEM = ItemSpec(...)
    def build_item(ispec) -> None

or a resource's 8x8 ore sheet (`forge.resource`):

    RESOURCE = ResourceSpec(...)
    def build_resource(rspec) -> None   # only for a procedural source

The renderer never inspects the geometry -- the frame is decided by the spec,
so a build cannot silently change its own sprite dimensions.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import replace
import importlib
import json
import os
from pathlib import Path
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import bpy  # noqa: E402

from forge import entities, paths  # noqa: E402
from forge.bl.sources import clean_scene  # noqa: E402
from forge.contract import check_sheet, describe, geometry, shipping_mod  # noqa: E402
from forge.lua import wiring  # noqa: E402
from forge.sources import (  # noqa: E402
    BlendSource,
    ProceduralSource,
    VariantSource,
    master as source_master,
    paths as source_paths,
    with_master,
    sha256 as source_sha256,
    validate as validate_source,
)
from forge.views import (  # noqa: E402
    effective_footprint,
    output_names,
    resolve as resolve_views,
    same_source,
    source_yaw,
)


def _args(argv: list[str]) -> argparse.Namespace:
    tail = argv[argv.index("--") + 1:] if "--" in argv else []
    p = argparse.ArgumentParser(prog="forge")
    p.add_argument("--build", required=True, help="build id, or its module-style name")
    p.add_argument("--stage", default="render",
                   choices=["source", "render", "review-render", "preview", "turntable", "lua", "geometry",
                            "clearance", "occlusion", "efficiency", "digest",
                            "belt", "belt-geometry",
                            "structure", "structure-geometry",
                            "rotated", "rotated-geometry",
                            "item", "item-geometry",
                            "resource", "resource-geometry"])
    p.add_argument("--digest-frame", type=int, default=None,
                   help="digest stage: fingerprint only this frame. Default is "
                        "a spread across the build's cycle -- a fault does not "
                        "have to live on frame 1")
    p.add_argument("--tilt", type=float, default=None,
                   help="override the spec tilt, in degrees")
    p.add_argument("--sweep", default=None,
                   help="comma-separated tilts; renders one preview each")
    p.add_argument("--samples", type=int, default=128)
    p.add_argument("--directions", action="store_true",
                   help="permit an authorized multi-facing building body")
    p.add_argument("--sun-az", type=float, default=None,
                   help="override sun azimuth in degrees (calibration)")
    p.add_argument("--sun-el", type=float, default=None,
                   help="override sun elevation in degrees (calibration)")
    p.add_argument("--shadow-el", type=float, default=None,
                   help="override the shadow sun elevation in degrees (calibration)")
    p.add_argument("--out", default=str(paths.out_dir()))
    p.add_argument("--review-source", help="saved candidate for review-render only")
    p.add_argument("--review-sha256", help="expected candidate bytes for review-render only")
    p.add_argument("--review-frames", default="0", help="output frame indices supplied to saved-scene checks")
    p.add_argument("--loop-frames", default="", help="further output frame indices review-render renders, for the packet's loop.gif")
    p.add_argument("--review-layers-from", help=argparse.SUPPRESS)
    p.add_argument("--preview-facings", default="")
    p.add_argument("--preview-passes", default="")
    p.add_argument("--review-render-only", action="store_true",
                   help="review-render: render the frames without the checks and evidence, "
                        "for a review.json review_variants row the main review render checked")
    p.add_argument("--review-form", action="store_true",
                   help="review-render: capture clay and body-silhouette evidence before the frames")
    p.add_argument("--save-blend", default=None,
                   help="write the built scene to this .blend for hand editing")
    p.add_argument("--belt-rows", default=None,
                   help="belt stage: comma-separated direction names to render "
                        "instead of all 20. For proving the path cheaply -- the "
                        "shipped sheet needs every row")
    p.add_argument("--belt-passes", default="base,shadow",
                   help="belt stage: which passes to render. The shadow is one "
                        "frame per row against the base's sixteen, so "
                        "'shadow' alone re-does a shadow fix in 20 renders")
    p.add_argument("--structure-cells", default=None,
                   help="structure stage: comma-separated cells to render "
                        "instead of all of them, as `variant:direction` or a "
                        "bare direction. For proving the path cheaply -- the "
                        "shipped sheet needs every cell")
    p.add_argument("--structure-passes", default="base,shadow",
                   help="structure stage: which passes to render. The shadow is "
                        "one frame per cell, so 'shadow' alone re-does a shadow "
                        "fix at one render per cell")
    p.add_argument("--rotated-yaws", default=None,
                   help="rotated stage: comma-separated sprite INDICES to "
                        "render instead of all of them. For proving the path "
                        "cheaply -- the shipped sheet needs every yaw")
    p.add_argument("--rotated-directions", type=int, default=None,
                   help="rotated stages: override the spec's direction count. "
                        "For iterating at 16 before paying for 256; the frame "
                        "and shift barely move, the sheet layout does")
    p.add_argument("--rotated-time-frames", type=int, default=None,
                   help="rotated stages: override an animated spec's frame "
                        "count, for proving the path cheaply. Packing needs "
                        "the same value")
    p.add_argument("--rotated-passes", default=None,
                   help="rotated stage: which passes to render. The shadow has "
                        "its own frame and its own shift, so 'shadow' alone "
                        "re-does a shadow fix without touching the base")
    p.add_argument("--resource-rows", default=None,
                   help="resource stage: comma-separated richness-stage rows to render "
                        "instead of all eight; the other rows keep their last render")
    p.add_argument("--stride", type=int, default=1,
                   help="clearance stage: sample every Nth frame of the cycle")
    p.add_argument("--occl-target", default=None,
                   help="occlusion stage: name=glob|glob,name=glob -- share of "
                        "the sprite each named group of objects wins")
    p.add_argument("--occl-line", default=None,
                   help="occlusion stage: name=u,s0,s1;... -- who owns the "
                        "screen column at `u` over the y+z band [s0, s1]")
    p.add_argument("--object-budget", type=int, default=90,
                   help="efficiency stage: warn above this mesh-object count")
    p.add_argument("--triangle-budget", type=int, default=61000,
                   help="efficiency stage: warn above this evaluated triangle count")
    p.add_argument("--material-budget", type=int, default=24,
                   help="efficiency stage: warn above this material count")
    return p.parse_args(tail)


def _rotated_spec(mod, a: argparse.Namespace):
    """The build's ROTATED, with the CLI's direction-count override applied.

    `--rotated-directions 16` is the cheap loop: the envelope frame and the
    shift barely move between 16 and 256 (the sweep's extremes converge on the
    hull box's circumscribing circle), but the page layout and the file count
    move a lot, so 16 proves the path and 256 proves the numbers.
    """
    rspec = mod.ROTATED
    if a.rotated_directions is not None:
        rspec = rspec.at_directions(a.rotated_directions)
    if a.rotated_time_frames is not None:
        rspec = rspec.at_time_frames(a.rotated_time_frames)
    return rspec


def load_build(name: str):
    return entities.load(name, reload=True)


def _prepare(mod, spec, view=None) -> None:
    from forge.bl import sources as source_loader
    from forge.bl.render import apply_source_plane_alignment

    source_loader.prepare(
        mod, spec, entities.source_root(mod),
        variant=getattr(view, "source_variant", None),
    )
    apply_source_plane_alignment(view)
    _check_library_reads(mod, spec)


def _check_library_reads(mod, spec) -> None:
    """Stop when the prepared scene read any file that the render fingerprint misses.

    A receipt reuses raw frames whose fingerprint matches, so a texture outside it could
    change without a re-render. `forge.inputs.texture_inputs` says how a build names one, and
    `forge validate` records what a saved `.blend` reads."""
    from forge import inputs
    from forge.bl.sources import linked_libraries

    name = getattr(mod, "__name__", None)
    build = next((b.id for b in entities.index().values() if b.module == name), None)
    if build is None:
        return
    reads = inputs.scene_reads(bpy.data.images, linked_libraries(), bpy.path.abspath)
    try:
        missing = inputs.unfingerprinted(build, spec, reads)
    except inputs.DepsMismatch as exc:
        raise SystemExit(f"[forge] {exc}") from exc
    if missing:
        raise SystemExit(
            "[forge] the render fingerprint misses files this build read:\n  "
            + "\n  ".join(paths.display(p) for p in missing)
            + f"\nA saved .blend records what it reads: run `python scripts/forge.py validate "
              f"{build}`. A module that loads a texture set names it by a string literal; any "
              "other file goes in SPEC.external_inputs.")


def _view_spec(spec, view):
    if view is None:
        return spec
    return replace(spec, tiles=effective_footprint(spec.tiles, view.yaw_deg))


def _production_render(bl_render, mod, spec, outdir: str, *, samples: int,
                       allow_directions: bool, authored_views, view_rows,
                       clean_scene_fn=clean_scene, runtime_setup=None, frames=None, **preview_scope):
    """Render resolved authored views without losing their source selection.

    The low-level renderer still consumes the legacy ``directions`` shape for
    sheet naming and Lua compatibility.  Its contract re-check therefore must
    not try to resolve that synthesized, variant-less shape against the
    multi-source authority: every real source is selected by the validated
    authored ``view_rows`` immediately before its facing renders.

    Saved lighting and compositor settings hold only for a pinned saved file, so their
    stand-in is the variants' one file with no scene named.
    """
    render_spec = spec
    if authored_views is not None and isinstance(spec.source, VariantSource):
        stand_in = ProceduralSource("prepared_view_source")
        if spec.source_lighting == "preserve" or spec.source_compositor_passes is not None:
            stand_in = replace(source_master(spec.source), scene=None)
        render_spec = replace(spec, source=stand_in)
    return bl_render.render(
        render_spec, outdir, samples=samples,
        allow_directions=allow_directions,
        prepare_view=(lambda one: _prepare(mod, spec, one)),
        views=view_rows if authored_views is not None else None,
        clean_scene=clean_scene_fn,
        **({"runtime_setup": runtime_setup} if runtime_setup is not None else {}),
        **({"frames": frames} if frames is not None else {}), **preview_scope,
    )


def _review_render(bl_render, mod, spec, outdir: str, *, samples: int,
                   authored_views, view_rows, clean_scene_fn=clean_scene):
    """Render review evidence from the same resolved sources as production."""
    cardinal_keys = {view.factorio_key or view.name for view in view_rows}
    if authored_views is not None and cardinal_keys == {
        "north", "east", "south", "west",
    }:
        return bl_render.cardinal_evidence(
            spec, outdir, samples=samples, views=view_rows,
            prepare_view=(lambda one: _prepare(mod, spec, one)),
            clean_scene=clean_scene_fn,
        )
    return bl_render.turntable(spec, outdir, samples=samples)


@contextmanager
def _prepared_view(mod, spec, view=None):
    """Load one disposable source view and orient it for non-render gates."""
    from forge.bl.render import turned

    clean_scene()
    _prepare(mod, spec, view)
    with turned(source_yaw(view) if view is not None else 0.0):
        yield _view_spec(spec, view)


def _sweep_clearance(clearance, mod, spec, views, *, stride) -> None:
    """Sweep each distinct source scene among `views` once, or the build's one scene for None.

    An allow-list entry may earn its place in one view's scene only (a variant source), so
    staleness is judged across every scene swept."""
    used: set[int] = set()
    for group in ([(None,)] if views is None else same_source(views)):
        facings = [view.factorio_key or view.name for view in group if view is not None]
        label = f" ({', '.join(facings)})" if facings else ""
        print(f"[forge] clearance{label}")
        with _prepared_view(mod, spec, group[0]) as view_spec:
            if clearance.check(view_spec, mod, stride=stride, show_allowed=True, used=used):
                raise SystemExit(f"[forge] clearance{label} FAILED")
    if clearance.stale_entries(mod, used):
        raise SystemExit("[forge] clearance FAILED: stale allow-list entries")


def _review_failures(results, required, direction):
    """Each failed, missing or inconclusive required check, with enough detail to locate the
    broken part."""
    failures = []
    for name in required:
        result = results.get(name, {}) if isinstance(results, dict) else {}
        if (not isinstance(result, dict) or result.get('status') != 'PASS'
                or not result.get('measurements')):
            measurements = result.get('measurements', {}) if isinstance(result, dict) else {}
            detail = measurements.get('failures', measurements) if isinstance(measurements, dict) else measurements
            failures.append(f'required measured check missing, failed or inconclusive: '
                            f'{direction}/{name}: {json.dumps(detail, default=str)[:900]}')
    return failures


def _review_measurements(mod, spec, frames, config, direction, construction_result, grime_result,
                         connections_result=None):
    """Every required check's result for one view, and each failure among them. Split callbacks
    measure even after a scene check fails, so one review reports every failure. A legacy
    callback also captures images, so it is skipped after a scene failure. `connections_result`,
    the body and cover checks at the declared fluid places, is a scene check of the view it was measured in."""
    scene = {'construction_topology': construction_result, 'grime': grime_result}
    if connections_result is not None:
        scene['connections'] = connections_result
    required = [*scene, *config.get('required_checks', [])]
    callback = getattr(mod, 'review_checks', None)
    legacy = callback and not getattr(mod, 'review_evidence', None)
    if legacy and _review_failures(scene, list(scene), direction):
        skipped = {'status': 'NOT_RUN', 'measurements': {
            'failures': 'review_checks captures images, so it is skipped after a scene check fails'}}
        results = {name: skipped for name in required}
    else:
        if legacy:
            from forge.bl import rig
            rig._gpu()  # Legacy callbacks combine measurement and evidence.
        results = callback(spec, frames) if callback else {}
    if not isinstance(results, dict):
        raise ValueError(f'review_checks must return a result mapping: {direction}')
    results.update(scene)
    return results, _review_failures(results, required, direction)


def _connections_result(spec, records, declared, root):
    """The body check (`forge.connections.body_check`) and the pipe cover check (`forge.covers.check`)
    at every declared fluid place, as a review check result. `spec` is the build's own, since a
    project's cover script needs whole-tile sizes, and only the unturned view is measured. The cover
    problems come first: a report cuts a long list short."""
    from forge import connections, covers
    measured = connections.body_check(spec, records)
    found = covers.check(spec, records, declared.get('covers'), root, declared.get('cover_exceptions'))
    failures = [*(f'pipe cover: {problem}' for problem in found['problems']), *measured['problems']]
    return {'status': 'FAIL' if failures else 'PASS',
            'measurements': {'places': measured['places'], 'covers': found['places'],
                             'covers_accepted': found['accepted'], 'covers_by_eye': found['by_eye'],
                             'failures': failures}}


def _item_spec(mod, a: argparse.Namespace):
    """The build's ITEM, its source swapped for a review candidate when `--review-source` names
    one, and the root its source paths are relative to."""
    from forge import item as itemmod

    ispec = getattr(mod, "ITEM", None)
    if not isinstance(ispec, itemmod.ItemSpec):
        raise SystemExit(f"[item] {a.build} declares no ITEM = ItemSpec(...)")
    root = entities.source_root(mod)
    if a.review_source:
        if not a.review_sha256 or not isinstance(ispec.source, BlendSource):
            raise SystemExit("[item] a review candidate needs its digest and a BlendSource ITEM")
        candidate = Path(a.review_source).resolve()
        try:
            relative = candidate.relative_to(root.resolve()).as_posix()
        except ValueError:
            raise SystemExit(f"[item] the candidate must be inside the bundle {root}")
        if source_sha256(candidate) != a.review_sha256.upper():
            raise SystemExit("[item] the candidate's bytes differ from its review digest")
        ispec = replace(ispec, source=replace(ispec.source, path=relative,
                                              expected_sha256=a.review_sha256.upper()))
    problems = validate_source(ispec.source, root)
    if problems:
        raise SystemExit("[item] source rejected:\n  " + "\n  ".join(problems))
    return ispec, root


def _resource_spec(mod, a: argparse.Namespace):
    """The build's RESOURCE, checked, and the root its source paths are relative to."""
    from forge import resource

    rspec = getattr(mod, "RESOURCE", None)
    if not isinstance(rspec, resource.ResourceSpec):
        raise SystemExit(f"[resource] {a.build} declares no RESOURCE = ResourceSpec(...)")
    problems = resource.problems(rspec)
    if problems:
        raise SystemExit("[resource] spec rejected:\n  " + "\n  ".join(problems))
    root = entities.source_root(mod)
    problems = validate_source(rspec.source, root)
    if problems:
        raise SystemExit("[resource] source rejected:\n  " + "\n  ".join(problems))
    return rspec, root


def _resource_rows(a: argparse.Namespace) -> tuple[int, ...] | None:
    if not a.resource_rows:
        return None
    try:
        rows = tuple(sorted({int(r) for r in a.resource_rows.split(",") if r.strip()}))
    except ValueError:
        raise SystemExit(f"[resource] --resource-rows {a.resource_rows!r} is not row numbers")
    if not rows or not all(0 <= r < 8 for r in rows):
        raise SystemExit("[resource] --resource-rows names rows from 0 to 7")
    return rows


def _resource_only(mod, a: argparse.Namespace) -> None:
    """The stages a RESOURCE-only build has besides its own: source, as for a building."""
    from forge.bl import resource_render

    rspec, root = _resource_spec(mod, a)
    if a.stage == "source":
        for path in source_paths(rspec.source, root):
            print(f"[forge] source {paths.display(path)}")
        if isinstance(rspec.source, ProceduralSource):
            print(f"[forge] procedural builder {rspec.source.builder}")
        from forge.bl.sources import dependency_problems
        resource_render.prepare(mod, rspec, root)
        problems = dependency_problems()
        if problems:
            raise SystemExit("[forge] source rejected:\n  " + "\n  ".join(problems))
        return
    raise SystemExit(f"[resource] {a.build} declares only RESOURCE: its stages are resource, "
                     "resource-geometry and source, not " + a.stage)


def _item_only(mod, a: argparse.Namespace) -> None:
    """The stages an ITEM-only build has: source and digest as for a building, through its
    item path, and the item stages."""
    from forge.bl import item_render

    ispec, root = _item_spec(mod, a)
    if a.stage == "source":
        for path in source_paths(ispec.source, root):
            print(f"[forge] source {paths.display(path)}")
        if isinstance(ispec.source, ProceduralSource):
            print(f"[forge] procedural builder {ispec.source.builder}")
        from forge.bl.sources import dependency_problems
        problems = []
        for name, pose in ispec.poses():
            item_render.prepare(mod, ispec, root, pose)
            problems += [f"{name}: {error}" for error in dependency_problems()]
        if problems:
            raise SystemExit("[forge] source rejected:\n  " + "\n  ".join(problems))
        return
    if a.stage == "digest":
        item_render.digest(mod, ispec, root)
        return
    raise SystemExit(f"[item] {a.build} declares only ITEM: its stages are item, "
                     "item-geometry, source and digest, not " + a.stage)


def main() -> None:
    a = _args(sys.argv)
    from forge.bl import gpu_queue

    try:
        gpu_queue.check_stage_device(a.stage)
    except ValueError as exc:
        raise SystemExit(f"[forge] {exc}") from None
    mod = load_build(a.build)
    if a.stage == "item-geometry":
        # Build every pose and check it shows geometry, with no GPU spent (`forge.item`).
        from forge.bl import item_render

        clean_scene()
        ispec, root = _item_spec(mod, a)
        item_render.geometry_set(mod, ispec, root)
        return
    if a.stage == "item":
        # The item path: one still per pose and the review orbit, from `forge.item` and the
        # `item` camera profile; scripts/pack_item.py frames them into icons.
        from forge import item as itemmod
        from forge.bl import item_render

        clean_scene()
        ispec, root = _item_spec(mod, a)
        itemmod.mod_folder(ispec)  # refuse before rendering, not after
        item_render.render_set(mod, ispec, root, a.out, samples=a.samples)
        return
    if a.stage == "resource-geometry":
        # Check the 8x8 layout and render the Clusters proof (`forge.resource`).
        from forge.bl import resource_render

        clean_scene()
        rspec, root = _resource_spec(mod, a)
        resource_render.geometry_set(mod, rspec, root, a.out, samples=a.samples)
        return
    if a.stage == "resource":
        # Each of the 64 cells alone at 256 px; scripts/pack_resource.py packs the sheet.
        from forge import resource
        from forge.bl import resource_render

        clean_scene()
        rspec, root = _resource_spec(mod, a)
        resource.mod_folder(rspec)  # refuse before rendering, not after
        resource_render.render_set(mod, rspec, root, a.out, samples=a.samples,
                                   rows=_resource_rows(a))
        return
    if not hasattr(mod, "SPEC"):
        if hasattr(mod, "RESOURCE") and not hasattr(mod, "ITEM"):
            _resource_only(mod, a)
            return
        _item_only(mod, a)
        return
    spec = mod.SPEC
    declared_problems = check_sheet(spec)
    if declared_problems:
        raise SystemExit("[forge] spec rejected:\n  " + "\n  ".join(declared_problems))
    review_frames = render_frames = None
    preview_scope = {}
    if a.review_layers_from:
        if a.stage != "review-render" or a.review_render_only or a.review_form:
            raise SystemExit("layer replay requires a full review")
        preview_scope["replay"] = a.review_layers_from
    if a.preview_facings or a.preview_passes:
        if a.stage != "review-render" or not a.review_render_only or a.review_form:
            raise SystemExit("partial layers require a preview render")
        preview_scope = dict(preview_facings=a.preview_facings.split(",") if a.preview_facings else (),
                             preview_passes=a.preview_passes.split(",") if a.preview_passes else ())
    if a.stage == "review-render":
        if not a.review_source or not a.review_sha256:
            raise SystemExit("[forge] review-render requires source and digest")
        if source_master(spec.source) is None:
            raise SystemExit("[forge] review-render requires one saved .blend source")
        candidate = Path(a.review_source).resolve()
        try:
            relative = candidate.relative_to(entities.source_root(mod).resolve()).as_posix()
        except ValueError:
            raise SystemExit("[forge] candidate must be inside the build's source root")
        if candidate.suffix.lower() != ".blend" or not candidate.is_file():
            raise SystemExit("[forge] review source is not a saved .blend file")
        if source_sha256(candidate) != a.review_sha256.upper():
            raise SystemExit("[forge] review source digest changed before Blender loaded it")
        spec = replace(spec, source=with_master(spec.source, relative, a.review_sha256.upper()))
        from forge.bl.sources import dependency_problems, linked_libraries
        from forge.bl.construction import evaluate as construction_check
        from forge.bl.mat import grime_check
        construction_config=json.loads(paths.review_config(a.build).read_text(encoding='utf-8'))
        checks = {"source_sha256": a.review_sha256.upper(), "views": {}}
        # The checks read the review frames. The render adds the loop's frames for the packet's
        # loop.gif and renders no others.
        review_frames = tuple(int(frame) for frame in a.review_frames.split(","))
        render_frames = tuple(sorted({*review_frames,
                                      *(int(f) for f in a.loop_frames.split(",") if f)}))
        from forge.bl import rig
        from forge import connections
        fluid = [r for r in connections.from_review(spec, construction_config.get('connections', []))
                 if r.kind == 'fluid']
        body_view = connections.body_view(resolve_views(spec.views, spec.directions)) if fluid else None
        failures = []
        for view in () if a.review_render_only else resolve_views(spec.views, spec.directions):
            with _prepared_view(mod, spec, view):
                missing = dependency_problems()
                # Review files must be self-contained, even if an external is present.
                unpacked = [image.name for image in bpy.data.images
                            if image.source == "FILE" and not image.packed_file]
                linked = [library.filepath for library in linked_libraries()]
                if missing or unpacked or linked:
                    raise SystemExit("[forge] review source has external dependencies: "
                                     + repr(missing + unpacked + linked))
                bpy.context.view_layer.update()
                construction_result=construction_check(construction_config.get('construction_parts'))
                from forge import construction as rules_mod, mounting
                from forge.bl.construction import scene as construction_scene
                records, solids = construction_scene()
                rules = rules_mod.effective(a.build)
                # Informational: every build reports UNSUPPORTED today, so neither result is
                # a required check.
                extra = {'construction_rules': rules_mod.check(records, rules,
                             {'construction_topology': construction_result}),
                         'mounting': mounting.check(solids, spec.tiles, rules)}
                direction = view.factorio_key or view.name
                results, failed = _review_measurements(
                    mod, _view_spec(spec, view), review_frames, construction_config, direction,
                    construction_result, grime_check(),
                    _connections_result(spec, fluid, construction_config['connections'],
                                        entities.source_root(mod)) if view == body_view else None)
                failures += failed
                results.update(extra)
                checks["views"][view.factorio_key or view.name] = {
                    "frames": review_frames, "results": results}
        check_path = Path(a.out) / spec.id / "review-checks.json"
        check_path.parent.mkdir(parents=True, exist_ok=True)
        if failures:
            # Evidence capture and the review render cost GPU time; a failed check skips both,
            # and the caller reports every failure from the written results.
            checks["render_skipped"] = True
            check_path.write_text(json.dumps(checks, indent=2), encoding="utf-8")
            raise SystemExit("[forge] review checks failed:\n  " + "\n  ".join(failures))
        evidence = getattr(mod, 'review_evidence', None)
        if a.review_form:
            if not a.review_render_only:
                raise SystemExit("[forge] review-form requires --review-render-only")
            from forge.bl.evidence import form_stills

            for view in resolve_views(spec.views, spec.directions):
                with _prepared_view(mod, spec, view) as view_spec:
                    direction = view.factorio_key or view.name
                    form_stills(view_spec, Path(a.out) / "form" / direction,
                                construction_config["form_body_parts"],
                                construction_config["form_proof_parts"])
        if evidence and not a.review_render_only:
            for view in resolve_views(spec.views, spec.directions):
                with _prepared_view(mod, spec, view):
                    rig._gpu()
                    evidence(_view_spec(spec, view), review_frames)
        check_path.write_text(json.dumps(checks, indent=2), encoding="utf-8")
    elif a.review_source or a.review_sha256 or a.loop_frames or a.review_render_only or a.review_form:
        raise SystemExit("[forge] candidate source flags are review-render only")
    authored_views = spec.views
    authored = {"views": spec.views, "directions": spec.directions}
    view_rows = resolve_views(authored_views, spec.directions)
    if authored_views is not None:
        # Existing packers and emitters consume the stable output names. The
        # richer view rows stay beside the render operation and select source
        # variants/yaws without duplicating them in a build hook.
        spec = replace(spec, directions=output_names(authored_views), views=None)
    if a.tilt is not None:
        spec = spec.at_tilt(a.tilt)

    # Calibration overrides, applied BEFORE any stage dispatch.
    #
    # They used to sit below, next to the building render path, where every
    # early-returning branch -- belt, structure and both rotated stages --
    # silently ignored them. `forge.sun` is the one owner, so overriding it here
    # moves the rendered lamp AND the shadow frame `forge.rotated` derives; the
    # two reading different suns would put a rendered shadow outside the frame
    # sized to hold it.
    if a.sun_az is not None or a.sun_el is not None or a.shadow_el is not None:
        from forge import sun as sunmod

        sunmod.override(elevation_deg=a.sun_el, azimuth_deg=a.sun_az,
                        shadow_elevation_deg=a.shadow_el)
        print(f"[forge] sun override: azimuth {sunmod.SUN_AZIMUTH}, "
              f"elevation {sunmod.SUN_ELEVATION}, shadow {sunmod.SHADOW_ELEVATION}")

    if a.stage == "source":
        problems = validate_source(spec.source, entities.source_root(a.build))
        if problems:
            raise SystemExit("[forge] source rejected:\n  " + "\n  ".join(problems))
        for path in source_paths(spec.source, entities.source_root(a.build)):
            print(f"[forge] source {paths.display(path)}")
        if isinstance(spec.source, ProceduralSource):
            print(f"[forge] procedural builder {spec.source.builder}")
        from forge.bl.sources import dependency_problems
        for view in view_rows:
            with _prepared_view(mod, spec, view):
                dependency_errors = dependency_problems()
            if dependency_errors:
                name = view.factorio_key or view.name
                problems.extend(f"{name}: {error}" for error in dependency_errors)
        if problems:
            raise SystemExit("[forge] source rejected:\n  " + "\n  ".join(problems))
        return
    if a.stage == "geometry":
        print(describe(spec))
        return
    if a.stage == "lua":
        print(wiring(replace(spec, **authored)))
        return
    if a.stage == "clearance":
        # No rig, no render: the gate only needs the evaluated meshes. It runs
        # ahead of the render in `forge run` so a part driven through
        # another part fails in seconds rather than after a full sheet.
        from forge.bl import clearance

        _sweep_clearance(clearance, mod, spec, view_rows if authored_views is not None else None,
                         stride=a.stride)
        return
    if a.stage == "occlusion":
        # Diagnostic, never a pass/fail: it says which part drew which pixel.
        # No rig and no render -- ray_cast needs the evaluated meshes and
        # nothing else, and the projection is closed form.
        from forge.bl import occlusion

        view = view_rows[0] if authored_views is not None else None
        with _prepared_view(mod, spec, view) as view_spec:
            occlusion.report(view_spec,
                             targets=occlusion.parse_targets(a.occl_target or ""),
                             lines=occlusion.parse_lines(a.occl_line or ""))
        return
    if a.stage == "digest":
        # The clean-source acceptance gate's measurement (BRIEF.md s7). Builds
        # from nothing in this fresh process and prints a hash of the evaluated
        # geometry plus the derived contract. Two independent runs of this stage
        # must agree, or the build does not reproduce from source.
        from forge.bl import digest as digest_mod

        rows = view_rows if authored_views is not None else (None,)
        for view in rows:
            direction = getattr(view, "factorio_key", None) or getattr(view, "name", None)
            if direction:
                print(f"[forge] digest facing {direction}")
            with _prepared_view(mod, spec, view) as view_spec:
                frames = ([a.digest_frame] if a.digest_frame is not None
                          else digest_mod.frames_for(view_spec))
                digest_mod.report(view_spec, frames)
        return
    if a.stage == "efficiency":
        # Build once, then measure what source inspection cannot see: evaluated
        # triangles, independently duplicated meshes and equivalent node trees.
        from forge.bl import scene_audit

        view = view_rows[0] if authored_views is not None else None
        with _prepared_view(mod, spec, view):
            scene_audit.report(object_budget=a.object_budget,
                               triangle_budget=a.triangle_budget,
                               material_budget=a.material_budget)
        return

    if a.stage == "belt-geometry":
        # Build every direction row and run its placement asserts, with no GPU
        # spent. The handoff check -- does this row present the frozen
        # cross-section at every tile boundary it meets -- is the one the design
        # calls load-bearing, and it costs seconds here against minutes of
        # render. Run it before every belt render.
        from forge import belt as beltmod

        structure = beltmod.structure_spec(mod.BELT)
        jobs = [(mod.BELT, d, d) for d in beltmod.BELT_DIRECTIONS]
        if structure is not None:
            jobs += [(structure, d, f"belt-structure/{d}") for d in beltmod.STRUCTURE_STARTS]
        for row, (row_spec, direction, label) in enumerate(jobs):
            clean_scene()
            mod.build_belt(row_spec, direction)
            n = sum(len(o.data.vertices) for o in bpy.data.objects
                    if o.type == "MESH")
            print(f"[forge] row {row:>2} {label:<16} ok, {n:>5} verts")
        print(f"[forge] all {beltmod.DIRECTION_COUNT} rows present the "
              f"frozen section at every boundary they join")
        return

    if a.stage == "belt":
        # The belt_animation_set path: DIRECTION_COUNT rows x frames columns,
        # from `forge.belt` rather than `forge.contract`. The build supplies
        # BELT (a BeltSpec) and build_belt(bspec, direction).
        from forge import belt as beltmod
        from forge.bl import belt_render

        shipping_mod(mod.BELT)  # refuse before rendering, not after
        rows = tuple(a.belt_rows.split(",")) if a.belt_rows else None
        clean_scene()
        passes = tuple(a.belt_passes.split(","))
        belt_render.render_set(mod.BELT, mod, a.out, samples=a.samples,
                               directions=rows, passes=passes)
        if rows or set(passes) != {"base", "shadow"}:
            print(f"[forge] partial: {len(rows or beltmod.BELT_DIRECTIONS)} of "
                  f"{beltmod.DIRECTION_COUNT} rows, passes {passes} -- "
                  f"not a shippable sheet")
            return
        lua_path = os.path.join(a.out, mod.BELT.id, "belt.lua")
        os.makedirs(os.path.dirname(lua_path), exist_ok=True)
        text = beltmod.wiring(mod.BELT) + "\n"
        with open(lua_path, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(f"[forge] belt wiring -> {lua_path}")
        return

    if a.stage == "structure-geometry":
        # Build every cell and run its asserts, with no GPU spent. A structure's
        # frame is FIXED, so "the model does not fit" is a spec error that a
        # render would only show as a cropped silhouette -- catch it here, in
        # seconds. Run it before every structure render.
        from forge import structure as structmod
        from forge.bl import structure_render

        shipping_mod(mod.STRUCTURE)  # refuse before rendering, not after

        clean_scene()
        structure_render.geometry_set(
            mod.STRUCTURE, mod,
            cells=structmod.parse_cells(mod.STRUCTURE, a.structure_cells or ""))
        return

    if a.stage == "structure":
        # The `structure` path: one image per (variant, facing) cell, from
        # `forge.structure` rather than `forge.contract`. The build supplies
        # STRUCTURE (a StructureSpec) and build_structure(sspec, direction,
        # variant).
        from forge import structure as structmod
        from forge.bl import structure_render

        shipping_mod(mod.STRUCTURE)  # refuse before rendering, not after

        cells = structmod.parse_cells(mod.STRUCTURE, a.structure_cells or "")
        passes = tuple(a.structure_passes.split(","))
        clean_scene()
        structure_render.render_set(mod.STRUCTURE, mod, a.out,
                                    samples=a.samples, cells=cells,
                                    passes=passes)
        full = set(cells) == set(mod.STRUCTURE.cells())
        if not full or set(passes) != {"base", "shadow"}:
            print(f"[forge] partial: {len(cells)} of "
                  f"{len(mod.STRUCTURE.cells())} cells, passes {passes} -- "
                  f"not a shippable sheet")
            return
        lua_path = os.path.join(a.out, mod.STRUCTURE.id, "structure.lua")
        text = structmod.wiring(mod.STRUCTURE) + "\n"
        os.makedirs(os.path.dirname(lua_path), exist_ok=True)
        with open(lua_path, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(f"[forge] structure wiring -> {lua_path}")
        return

    if a.stage == "rotated-geometry":
        # Print the derived envelope, frame, shift and page layout, then build
        # the model ONCE and check it against the declared hull box, with no GPU
        # spent. One frame serves all N directions, so a model that overruns the
        # box clips on some yaws and not others -- and a contact sheet of 16 of
        # 256 will happily miss it. Run it before every rotated render.
        from forge.bl import rotated_render

        rspec = _rotated_spec(mod, a)
        clean_scene()
        rotated_render.geometry_set(rspec, mod)
        return

    if a.stage == "rotated":
        # The rotated path: N world yaws, ONE envelope frame and ONE shift for
        # all of them, from `forge.rotated` rather than `forge.contract`. The
        # build supplies ROTATED (a RotatedSpec) and build_rotated(rspec).
        from forge import rotated as rotmod
        from forge.bl import rotated_render
        from forge.lua import rotated_sidecar, rotated_wiring

        rspec = _rotated_spec(mod, a)
        shipping_mod(rspec)  # refuse before rendering, not after
        clean_scene()

        indices = (tuple(int(t) for t in a.rotated_yaws.split(","))
                   if a.rotated_yaws else None)
        passes = (tuple(a.rotated_passes.split(","))
                  if a.rotated_passes else None)
        rotated_render.render_set(rspec, mod, a.out, samples=a.samples,
                                  indices=indices, passes=passes)
        if indices is not None or (passes is not None
                                   and set(passes) != set(rspec.passes)):
            print(f"[forge] partial: {len(indices or ())} of "
                  f"{rspec.directions} yaw(s), passes "
                  f"{passes or rspec.passes} -- not a shippable sheet")
            return
        dest = os.path.join(a.out, rspec.id)
        os.makedirs(dest, exist_ok=True)
        lua_path = os.path.join(dest, "rotated.lua")
        text = rotated_wiring(rspec, motion=rotmod.read_motion(a.out, rspec)) + "\n"
        with open(lua_path, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(f"[forge] rotated wiring -> {lua_path}")
        if rspec.is_animated():
            # The fleet's sidecar shape is the line_length layout of a still
            # sweep; an animated sheet's stripes are in the wiring itself.
            return
        # One sidecar per sheet, the shape the fleet's graphics mod ships, so a
        # consumer wires the sheets without typing a single size.
        for name in rspec.passes:
            stem = rotmod.PASS_FILENAME[name].rpartition(".")[0]
            side = os.path.join(dest, f"{stem}.lua")
            with open(side, "w", encoding="utf-8") as fh:
                fh.write(rotated_sidecar(rspec, name) + "\n")
            print(f"[forge] rotated sidecar -> {side}")
        return

    from forge.bl import render as bl_render
    from forge.bl import rig

    if a.sweep:
        tilts = [float(t) for t in a.sweep.split(",")]
        for t in tilts:
            s = spec.at_tilt(t)
            clean_scene()
            _prepare(mod, s, view_rows[0] if authored_views is not None else None)
            path = os.path.join(a.out, "_sweep", f"{spec.id}_tilt{t:g}.png")
            bl_render.preview(s, path, samples=a.samples)
            g = geometry(s)
            print(f"[forge] tilt {t:g}: {g.res_x}x{g.res_y} px, "
                  f"ground x{s.projection.ground_squash:.4f}")
        return

    source_driven = authored_views is not None or not isinstance(spec.source, ProceduralSource)
    if not source_driven:
        clean_scene()
        _prepare(mod, spec)
    elif (a.stage == "preview" or a.save_blend or
          (a.stage == "turntable" and authored_views is None)):
        clean_scene()
        _prepare(mod, spec, view_rows[0])

    if a.save_blend:
        destination = Path(a.save_blend).resolve()
        if destination in source_paths(spec.source, entities.source_root(a.build)):
            raise SystemExit("[forge] refusing to save over a canonical source")
        os.makedirs(os.path.dirname(a.save_blend) or ".", exist_ok=True)
        from forge.bl import rig
        rig.apply(spec, samples=a.samples)
        bpy.ops.wm.save_as_mainfile(filepath=a.save_blend, compress=True)
        print(f"[forge] saved {a.save_blend}")

    if a.stage == "preview":
        bl_render.preview(
            spec, os.path.join(a.out, spec.id, "preview.png"), samples=a.samples
        )
    elif a.stage == "turntable":
        # Four cheap views for the review gate. Diagnostic only -- the composed
        # contact sheet is written by scripts/turntable.py in system Python,
        # because Blender's Python has no Pillow.
        _review_render(
            bl_render, mod, spec, a.out, samples=a.samples,
            authored_views=authored_views, view_rows=view_rows,
        )
    else:
        shipping_mod(spec)  # refuse before rendering, not after
        runtime_setup = {"schema": 1, "build": a.build,
                         "source_sha256": (source_master(spec.source).expected_sha256.upper()
                                           if source_master(spec.source) else None),
                         "views": {}}
        if source_driven:
            _production_render(
                bl_render, mod, spec, a.out, samples=a.samples,
                allow_directions=a.directions, authored_views=authored_views,
                view_rows=view_rows,
                runtime_setup=runtime_setup["views"], frames=render_frames, **preview_scope,
            )
        else:
            bl_render.render(
                spec, a.out, samples=a.samples, allow_directions=a.directions,
                runtime_setup=runtime_setup["views"], frames=render_frames, **preview_scope,
            )
        setup_path = Path(a.out) / spec.id / "render-setup.json"
        setup_path.parent.mkdir(parents=True, exist_ok=True)
        setup_path.write_text(json.dumps(runtime_setup, indent=2, sort_keys=True) + "\n",
                              encoding="utf-8", newline="\n")
        if a.preview_facings or a.preview_passes:
            return
        lua_path = os.path.join(a.out, spec.id, "wiring.lua")
        text = wiring(replace(spec, **authored)) + "\n"
        with open(lua_path, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(f"[forge] wiring -> {lua_path}")


if __name__ == "__main__":
    main()
