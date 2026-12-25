"""Rebuild an existing procedural build in a live GUI Blender session.

This tool is for procedural build scripts. New or revised authored models live in
saved `.blend` files and are edited visibly in Blender. It requires a running
MCP session and never launches Blender.

Why this exists
---------------

`blender -b -P run.py -- --build X --stage render` spawns its **own** Blender
process. It never touches the GUI session, so rendering does not update what
you are looking at -- the two share a repo and nothing else. That is by design:
the GUI is the authoring loop, headless is the shipping path. But it means a
GUI left open across a working session drifts, silently, and a stale viewport
looks exactly like a fresh one. A crusher session found a GUI still holding
`SprayBar` and a whole `PIPEWORK` collection five revisions after they were
deleted.

The trap that makes it worse: Python caches modules. Re-running
`entities.load("my-building")` in a long-lived session returns the *old*
module object out of `sys.modules` and no amount of re-running it helps. So do
not reload only the build -- **every** `forge.*` module it imports is cached
too, and `forge.bl.parts.masonry`, `forge.bl.bm` and `forge.bl.mod` all change
as often as the build does. This purges the whole tree by prefix.

This is destructive to the live scene: it deletes every object, collection,
mesh and material before rebuilding. That is the point -- a partial rebuild
leaves orphans from parts that no longer exist, which is the same stale-view
failure in a subtler form. It refuses saved files and unknown scratch scenes before gates or rebuilding;
only Forge-owned scratch scenes are replaced without explicit --force.

An authored build (one whose SPEC declares a `.blend` source) is never rebuilt: its reload only
confirms that the responding Blender has the declared source open, and refuses any other file
whatever the flags (`check_source`).

Internal; run it through `forge scene reload`:
    forge scene reload my_building
    forge scene reload my_building --inspect out/live-review
    forge scene reload my_building --force   # discard edits
    forge scene reload my_belt --belt north      # one belt row
    forge scene reload my_underground --gate        # asserts, live
    forge scene reload my_underground --preview out/live_prev.png

`--belt <direction>` rebuilds through the `belt_animation_set` path instead:
`build_belt(BELT, direction)` under the belt camera, which is a 2 x 2 tile frame
centred on the tile origin rather than a footprint plus margins. Looking at a
belt row under the *building* rig shows the right geometry in the wrong frame,
which is exactly the kind of thing that reads as fine and is not.

The hybrid loop (2026-08-08)
----------------------------
`--gate` and `--preview` exist so the edit loop can run through the LIVE
session at seconds per iteration, with the same authority as the headless
stages -- not a parallel judgment that can drift:

* **`--gate` runs the pipeline's own asserts in-session.** A structure build
  goes through `forge.bl.structure_render.geometry_set` (every cell, the same
  aperture/containment/placement asserts as `--stage structure-geometry`); a
  belt build replays the `--stage belt-geometry` row loop; a plain building's
  asserts already ran inside `build()` during the rebuild. What `blender -b`
  answers in ~20 s of process launch, the warm session answers in ~2.
* **`--preview` is a real Cycles base frame through `FORGE_Camera`** at preview
  samples, written where you say -- what the sprite will actually look like,
  at screenshot-ish cost. The viewport lies about tone, light and scale; this
  does not. It is still NOT the shipping render: full sheets, packing and
  composites stay headless.

The discipline that keeps the hybrid honest: nothing born in the live session
ships. Experiment over MCP freely; the moment something looks right it goes
into the build's source, and this script IS the proof that source reproduces
scene.
"""

from __future__ import annotations

import sys
from pathlib import Path

from mcp import code as mcp_code, screenshot, require_session
import contextlib
import io
import json
import time
import traceback
import uuid
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from forge import entities, live, paths  # noqa: E402
from forge.sources import paths as source_paths  # noqa: E402


class Refused(RuntimeError):
    """The responding Blender holds a file this reload must not replace."""


def declared_sources(build: str) -> tuple[Path, ...]:
    """The `.blend` files a build declares as its source; none for a procedural build."""
    module = entities.load(build)
    spec = getattr(module, "SPEC", None)
    if spec is None:
        return ()
    return source_paths(spec.source, entities.source_root(module))


def check_source(build: str, session: dict, declared: tuple[Path, ...], force: bool) -> str | None:
    """Confirm the open file before anything is sent that replaces the scene.

    An authored build (one declaring a `.blend`) is edited in its source and never rebuilt
    here: rebuilding it would empty the open master's scene. Its reload confirms that the
    responding Blender has a declared source open, returning the confirmation, and refuses any
    other file; `--force` does not change that. A procedural build is rebuilt only into an
    unsaved scene; a saved file is refused unless `force` discards it. Returns None when the
    rebuild may go ahead."""
    opened = session.get("path") or ""
    shown = opened or "an unsaved scene"
    if declared:
        match = next((path for path in declared if live.same_source(opened, path)), None)
        if match is None:
            raise Refused(f"REFUSED: {build} is authored in {', '.join(map(str, declared))}; the "
                          f"responding Blender has {shown} open. Open the declared source.")
        edits = " with unsaved edits" if session.get("dirty") else ""
        return (f"source confirmed: {match} is open in Blender pid {session.get('pid')}{edits}. "
                f"{build} is authored there, so reload rebuilds nothing; save the source and "
                "review it with forge review.")
    if opened and not force:
        raise Refused(f"REFUSED: {build} is procedural and the responding Blender has the saved "
                      f"file {opened} open. Save your work and open a new scene, or pass --force "
                      "to replace it.")
    return None


def code(source):
    wrapped = "import sys, traceback\ntry:\n" + "\n".join("    " + line for line in source.splitlines())
    wrapped += "\nexcept BaseException:\n    traceback.print_exc(file=sys.stdout)\n    print('FORGE_EXEC_FAILED')"
    result = mcp_code(wrapped)
    if 'FORGE_EXEC_FAILED' in str(result):
        raise RuntimeError(str(result))
    return result


LOAD_FRESH = '''
def _forge_load_fresh(build):
    # Purge the module cache by prefix, then import the build again. Reloading only the build
    # module gets the new SPEC and every old generator underneath it: forge.bl.parts.masonry,
    # forge.bl.bm and the project's _shared code change as often as the build does.
    import sys
    from forge import entities
    for name in [m for m in sys.modules
                 if m == "forge" or m.startswith("forge.") or entities.is_build_module(m)]:
        del sys.modules[name]
    from forge import entities
    return entities.load(build)
'''
"""Defines `_forge_load_fresh` in the live session; sent ahead of each snippet that loads a
build. `tests/test_reload_live.py` runs this text against a changed fixture build."""


SNIPPET = '''
import bpy, sys

FORCE = {force!r}

# Defense in depth after the pre-gate ownership guard in main().
if bpy.data.filepath and bpy.data.is_dirty and not FORCE:
    print("REFUSED: {{}} has unsaved changes. Save it, or pass --force."
          .format(bpy.data.filepath))
else:
    before = len(bpy.data.objects)

    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    for col in list(bpy.data.collections):
        bpy.data.collections.remove(col)
    # Orphaned data blocks keep old materials alive, and a material that
    # outlives its build is how a rebuilt object comes back wearing last
    # revision's albedo.
    for coll in (bpy.data.meshes, bpy.data.materials, bpy.data.node_groups,
                 bpy.data.curves, bpy.data.armatures):
        for block in list(coll):
            if block.users == 0:
                coll.remove(block)

    import importlib
    mod = _forge_load_fresh({build!r})
    rig = importlib.import_module("forge.bl.rig")
    BELT = {belt!r}
    if BELT:
        br = importlib.import_module("forge.bl.belt_render")
        mod.build_belt(mod.BELT, BELT)
        br.apply(mod.BELT, mod.SPEC)
    else:
        mod.build(mod.SPEC)
        rig.apply(mod.SPEC)

    bpy.context.scene["_forge_live_owned"] = True
    from forge.bl.review import identity, source_identity
    import json
    bpy.context.scene["_forge_review_build"] = {build!r}
    bpy.context.scene["_forge_review_source"] = source_identity()["sha256"]
    bpy.context.scene["_forge_review_scene"] = identity()["sha256"]
    print("FORGE_RELOAD_ID=" + json.dumps(identity()))
    meshes = sum(1 for o in bpy.data.objects if o.type == "MESH")
    print("rebuilt {build}: {{}} objects ({{}} meshes), was {{}}"
          .format(len(bpy.data.objects), meshes, before))
'''


# The same purge runs before the gate: a gate run against cached modules is a gate run against
# last revision's code.
GATE_SNIPPET = '''
import bpy, sys, importlib

mod = _forge_load_fresh({build!r})
try:
    if hasattr(mod, "STRUCTURE"):
        sr = importlib.import_module("forge.bl.structure_render")
        sr.geometry_set(mod.STRUCTURE, mod)
        print("GATE PASS: every cell built and asserted")
    elif hasattr(mod, "BELT"):
        beltmod = importlib.import_module("forge.belt")
        for row, direction in enumerate(beltmod.BELT_DIRECTIONS):
            for ob in list(bpy.data.objects):
                bpy.data.objects.remove(ob, do_unlink=True)
            mod.build_belt(mod.BELT, direction)
            print("row {{:>2}} {{:<16}} ok".format(row, direction))
        print("GATE PASS: all rows present the frozen section")
    else:
        print("GATE: building path -- the asserts live inside build() and "
              "run on the rebuild itself")
except (SystemExit, AssertionError, Exception) as e:
    import traceback
    traceback.print_exc(file=sys.stdout)
    print("GATE FAILED: {{}}: {{}}".format(type(e).__name__, e))
'''

# A real Cycles frame through FORGE_Camera, at preview samples. The rig was
# applied by the rebuild, so engine, camera, sun and resolution are already
# the shipping ones -- only the sample count is turned down.
PREVIEW_SNIPPET = '''
import bpy
sc = bpy.context.scene
old_path, old_samples = sc.render.filepath, sc.cycles.samples
sc.render.filepath = {path!r}
sc.cycles.samples = {samples}
try:
    bpy.ops.render.render(write_still=True)
    print("preview -> " + {path!r})
finally:
    sc.render.filepath, sc.cycles.samples = old_path, old_samples
'''


def _capture_inspection(build, path):
    """Capture the canonical three-output inspection after a source rebuild."""
    import review as review_cli
    directory = Path(path).expanduser().resolve()
    result = review_cli.capture_inspection(build, directory, 'live', derivatives=True)
    manifest = directory / 'manifest.json'
    manifest.write_text(json.dumps(dict(status='success', build=build, **result), indent=2),
                        encoding='utf-8')
    return dict(placement=str(directory/'placement.png'),
                inspect=str(directory/'inspect.png'),
                game_size=str(directory/'game-size.png'), manifest=str(manifest))


def _main(argv: list[str], report=None) -> int:
    args = [a for a in argv[1:] if not a.startswith("--")]
    if not args:
        raise SystemExit("usage: python scripts/reload_live.py <build> "
                         "[--gate] [--preview PATH] [--inspect OUT] [--shot PATH] [--force] "
                         "[--belt DIRECTION]")
    build = args[0]
    force = "--force" in argv
    belt = None
    if "--belt" in argv:
        i = argv.index("--belt")
        belt = argv[i + 1] if len(argv) > i + 1 else "east"

    declared = declared_sources(build)
    confirmed = check_source(build, require_session(), declared, force)
    if declared:
        print(confirmed)
        if report is not None:
            report["action"] = "confirmed"
        return 0
    # Gates also replace objects: refuse unrelated scenes before either path.
    print(code("""import bpy
if not FORCE and (not bpy.context.scene.get('_forge_live_owned', False)
                  or bpy.data.filepath):
    raise RuntimeError('REFUSED: unrelated or saved scene; save work and use --force to replace it.')
""".replace("FORCE", repr(force))))

    # Gate FIRST: it churns the scene cell by cell, and the display rebuild
    # below restores the canonical view afterwards, so the window never ends
    # a gate run showing whichever cell happened to be last.
    gated = "--gate" in argv
    if gated:
        out = str(code(LOAD_FRESH + GATE_SNIPPET.format(build=build)))
        print(out)
        if "GATE FAILED" in out:
            print("(display rebuild skipped -- fix the gate first)")
            return 1

    print(code(LOAD_FRESH + SNIPPET.format(build=build, force=force, belt=belt)))
    if report is not None:
        report["action"] = "rebuilt"

    if "--preview" in argv:
        i = argv.index("--preview")
        path = argv[i + 1] if len(argv) > i + 1 else str(paths.out_dir() / "live_preview.png")
        path = str(Path(path).expanduser().resolve())
        samples = 24
        print(code(PREVIEW_SNIPPET.format(path=path, samples=samples)))

    if "--inspect" in argv:
        i = argv.index("--inspect")
        out = argv[i + 1] if len(argv) > i + 1 else str(paths.out_dir("live-review"))
        print(json.dumps(_capture_inspection(build, out)))

    if "--shot" in argv:
        i = argv.index("--shot")
        out = argv[i + 1] if len(argv) > i + 1 else str(paths.out_dir() / "live.png")
        print(screenshot(out))
    return 0


def main(argv):
    directory=paths.logs_dir()
    directory.mkdir(parents=True,exist_ok=True)
    log=directory/("reload-"+uuid.uuid4().hex+".log")
    buffer=io.StringIO();start=time.monotonic();failure=None
    result=dict(build=argv[1] if len(argv)>1 else None,status="failed",log_path=str(log))
    try:
        with contextlib.redirect_stdout(buffer),contextlib.redirect_stderr(buffer):
            rc=_main(argv, result)
        result['status']='success' if rc==0 else 'nonzero_exit'
        result['assertions']='passed' if rc==0 else 'failed'
        if rc==0:
            reply=mcp_code("import json\nfrom forge.bl.review import identity,source_identity\nprint('FORGE_RESULT='+json.dumps(dict(scene=identity(),source=source_identity())))")
            output=reply.get('result','') if isinstance(reply,dict) else str(reply)
            rows=[line.partition('=')[2] for line in output.splitlines() if line.startswith('FORGE_RESULT=')]
            if not rows: raise RuntimeError('missing_result: '+str(reply))
            result.update(json.loads(rows[-1]))
    except BaseException as exc:
        failure=exc
        traceback.print_exc(file=buffer)
        refusal=next((line for line in str(exc).splitlines() if 'REFUSED:' in line),None)
        result['status']=('refused' if refusal else
                          'no_session' if isinstance(exc.__cause__, ConnectionRefusedError) else
                          'timeout' if isinstance(exc,TimeoutError) else
                          'missing_result' if 'missing_result:' in str(exc) else 'failed')
        if refusal:
            result['reason']=refusal[refusal.index('REFUSED:'):]
        rc=2 if refusal else 1
    log.write_text(buffer.getvalue()+'\n'+json.dumps(result,indent=2),encoding='utf-8')
    if 'source' in result:
        result['source']={key:value for key,value in result['source'].items() if key!='files'}
    result.update(returncode=rc,duration=round(time.monotonic()-start,3))
    if failure is not None and '--json' not in argv and '--structured' not in argv:
        raise failure
    print(json.dumps(result) if '--json' in argv else
          f"reload {result['build']}: {result['status']} ({result['duration']}s); log {log}"
          + (f"\n{result['reason']}" if 'reason' in result else ""))
    return rc


if __name__ == "__main__":
    raise SystemExit(main(sys.argv + ["--structured"]))
