"""Talk to the live Blender session over the Blender Lab MCP add-on socket.

The add-on needs a GUI Blender session. Start one with `forge scene gui`; this client never
launches or rebuilds Blender. It speaks the add-on's socket protocol when an already visible
session is ready, at the endpoint the registered provider names (`forge.live.provider`).

Protocol, read off the add-on's `mcp_to_blender_server.py` (v1.0.3): one
NUL-terminated JSON request `{"type": "execute", "code": ..., "strict_json":
bool}` in, one NUL-terminated JSON reply `{"status": "ok"|"error", "result":
..., "message": ..., "stdout": ...}` out. `result` is the snippet's `result`
variable; anything the snippet prints comes back as `stdout`.

Internal; run it through `forge scene health|code|shot|swap|import-mesh`:
    python scripts/mcp.py health [--source <file.blend>]
    python scripts/mcp.py code path/to/snippet.py
    python scripts/mcp.py shot out/live.png [max_px]  # UI/debug only, never evidence
    python scripts/mcp.py swap <object> --from <file.blend|mesh> [--object <name>]
    python scripts/mcp.py import-mesh <glb|obj|fbx> --tiles W [--decimate N] [--fill-holes]
                                      [--collection <name>]
    python scripts/mcp.py port                        # this session's endpoint port

Before the first request that may edit the open scene (`call(..., mutating=True)`: `code`,
`swap`, `import-mesh`, and the session server's `execute_blender_code`), Blender saves one Zstd
compressed copy of the open file (`CHECKPOINT`), once per Blender process and open file, to the
`checkpoints` folder beside `forge.bl.gui_idle.recovery_dir()`. It is a rollback point the agent
restores by hand; nothing reloads it.
"""

from __future__ import annotations

import json
import socket
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    # The session server (`blender_mcp_session.py`) appends the engine root after its own packages.
    sys.path.insert(0, str(ROOT))
from forge import live  # noqa: E402

TIMEOUT = 600.0
CHECKPOINT_DIR = "checkpoints"
"""The folder, beside `forge.bl.gui_idle.recovery_dir()`, the pre-session checkpoints go to."""


def configured_provider(path: Path | None = None):
    """Reject another provider's transport before making a socket call."""
    try:
        return live.provider(path)
    except live.Unsupported as exc:
        raise RuntimeError(str(exc)) from exc


def health(*, timeout: float = 2.0, expected_source: str | None = None):
    """One read-only request proves the protocol and responding scene identity."""
    provider = configured_provider()
    source = (
        "import bpy,os\n"
        "result={'pid':os.getpid(),'binary':bpy.app.binary_path,"
        "'path':bpy.data.filepath,'scene':bpy.context.scene.name,"
        "'object_count':len(bpy.context.scene.objects),'dirty':bpy.data.is_dirty,"
        "'background':bpy.app.background,'blender_version':bpy.app.version_string}"
    )
    reply = call(source, timeout=timeout, strict_json=True,
                 endpoint=(provider["host"], provider["port"]))
    try:
        identity = reply["result"]
        if (not isinstance(identity["pid"], int) or not isinstance(identity["scene"], str)
                or not isinstance(identity["path"], str) or identity["background"]):
            raise ValueError("expected a responding GUI Blender process")
        if expected_source and not live.same_source(identity["path"], expected_source):
            raise ValueError(f"wrong open source: {identity['path'] or 'an unsaved scene'!r}, "
                             f"expected {str(expected_source)!r}")
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError(f"Blender MCP identity check failed: {exc}. "
                           "Check the configured provider and add-on. Do not retry another protocol.") from exc
    return {**provider, **identity}


def call(source: str, *, timeout: float = TIMEOUT, strict_json: bool = False, endpoint=None,
         mutating: bool = False):
    """Run one snippet and return the add-on's reply, raising on a reported error. A `mutating`
    snippet runs after the session's checkpoint (`checkpoint`); the reply names a checkpoint this
    call saved, or why it could not, under `forge_checkpoint`."""
    note = checkpoint_note(endpoint=endpoint, timeout=timeout) if mutating else None
    msg = _send(source, timeout=timeout, strict_json=strict_json, endpoint=endpoint)
    if note:
        msg["forge_checkpoint"] = note
    return msg


def _send(source: str, *, timeout: float, strict_json: bool, endpoint):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    deadline = time.monotonic() + timeout
    try:
        provider = configured_provider() if endpoint is None else None
        s.connect(endpoint or (provider["host"], provider["port"]))
        request = {"type": "execute", "code": source, "strict_json": strict_json}
        s.sendall(json.dumps(request).encode("utf-8") + b"\0")
        buf = bytearray()
        while b"\0" not in buf:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("MCP response deadline exceeded")
            s.settimeout(remaining)
            chunk = s.recv(65536)
            if not chunk:
                break
            buf.extend(chunk)
    finally:
        s.close()

    try:
        msg = json.loads(bytes(buf).partition(b"\0")[0].decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise RuntimeError(f"MCP closed without a complete JSON response: {exc}") from exc
    if not isinstance(msg, dict):
        raise RuntimeError("MCP returned a non-object response")
    if msg.get("status") != "ok":
        raise RuntimeError("\n".join(str(msg.get(k)) for k in ("message", "stdout") if msg.get(k)) or msg)
    return msg


CHECKPOINT = '''
import sys, types
from datetime import datetime
import bpy
_state = sys.modules.get("_forge_checkpoint")
if _state is None:
    _state = sys.modules["_forge_checkpoint"] = types.ModuleType("_forge_checkpoint")
    _state.saved = {}
_source = bpy.data.filepath
if _source in _state.saved:
    result = {"checkpoint": _state.saved[_source], "source": _source, "saved": False}
else:
    if ROOT not in sys.path:
        sys.path.append(ROOT)
    from forge.bl import gui_idle
    _folder = gui_idle.recovery_dir().parent / FOLDER
    _folder.mkdir(parents=True, exist_ok=True)
    _target = _folder / gui_idle.recovery_name(_source, datetime.now())
    bpy.ops.wm.save_as_mainfile(filepath=str(_target), copy=True, compress=True)
    if not _target.is_file():
        raise OSError(f"{_target} was not written")
    gui_idle.prune(_folder)
    _state.saved[_source] = str(_target)
    result = {"checkpoint": str(_target), "source": _source, "saved": True}
'''
"""Inside Blender: save the open file's pre-session checkpoint unless this process already saved
one for it. `save_as_mainfile(copy=True, compress=True)` leaves the open file, its path and its
dirty state as they were."""


def checkpoint_source() -> str:
    return f"ROOT = {str(ROOT)!r}\nFOLDER = {CHECKPOINT_DIR!r}\n" + CHECKPOINT


def checkpoint(*, endpoint=None, timeout: float = TIMEOUT) -> dict | None:
    """Save the session's checkpoint if it has none yet; the add-on's `result`, None if it sent
    none."""
    info = _send(checkpoint_source(), timeout=timeout, strict_json=True,
                 endpoint=endpoint).get("result")
    return info if isinstance(info, dict) else None


def checkpoint_note(*, endpoint=None, timeout: float = TIMEOUT) -> str | None:
    """A line naming the checkpoint just saved, or why none could be; None when one was already
    saved. A failure warns and never stops the edit."""
    try:
        info = checkpoint(endpoint=endpoint, timeout=timeout)
    except (OSError, RuntimeError, TimeoutError) as exc:
        return f"WARNING no pre-session checkpoint: {exc}"
    if info and info.get("saved"):
        return f"pre-session checkpoint saved to {info['checkpoint']}"
    return None


def require_session():
    """Require an existing responsive GUI; never start a second Blender process."""
    try:
        return health(timeout=2.0)
    except (OSError, RuntimeError, TimeoutError) as exc:
        raise RuntimeError(
            f"Blender MCP health check failed: {exc}. Run `forge setup --live` to see which "
            "live-authoring prerequisite is missing; `forge scene gui` starts a visible Blender."
        ) from exc


def code(src: str) -> str:
    """Run Python inside the live session and return what it printed.

    `print` is the way to get measurements out -- object counts, bounding
    boxes, material names.
    """
    reply = call(src, mutating=True)
    _report_checkpoint(reply)
    return reply.get("stdout", "")


def _report_checkpoint(reply: dict) -> None:
    if reply.get("forge_checkpoint"):
        print(f"[forge] {reply['forge_checkpoint']}", file=sys.stderr)


SHOT = '''
import bpy
path, max_size = {path!r}, {max_size!r}
win = next(w for w in bpy.context.window_manager.windows
           if any(a.type == "VIEW_3D" for a in w.screen.areas))
area = max((a for a in win.screen.areas if a.type == "VIEW_3D"), key=lambda a: a.width * a.height)
with bpy.context.temp_override(window=win, area=area):
    bpy.ops.screen.screenshot_area(filepath=path)
image = bpy.data.images.load(path, check_existing=False)
try:
    w, h = image.size
    k = min(1.0, max_size / max(w, h))
    if k < 1.0:
        image.scale(max(1, round(w * k)), max(1, round(h * k)))
        image.save()
    result = {{"filepath": path, "size": list(image.size)}}
finally:
    bpy.data.images.remove(image)
'''


def screenshot(path: str, max_size: int = 768):
    """Grab a UI/debug viewport, capped at 768 px; never review evidence.

    **The path is resolved here, against this repo, before it is sent.** The
    add-on writes the file from inside Blender, so a relative path lands
    against *Blender's* working directory -- which is wherever the GUI was
    launched from, not the repo. A success reply for a file that never
    appeared where the caller is looking leaves the caller reading whatever
    stale PNG sits at that name; a stale file looks exactly like a fresh
    viewport. A returned `filepath` is not evidence the pixels are new --
    check the mtime, which is why this prints it.
    """
    path = str(Path(path).expanduser().resolve())
    max_size = min(768, max(1, int(max_size)))
    started_ns = time.time_ns()
    res = call(SHOT.format(path=path, max_size=max_size), strict_json=True)["result"]
    p = Path(path)
    if p.exists():
        age = time.time() - p.stat().st_mtime
        res = dict(res, age_seconds=round(age, 1))
        if p.stat().st_mtime_ns < started_ns:
            res["STALE"] = (
                f"{path} is {age:.0f}s old -- the add-on reported success but "
                f"did not write here. Do not trust this image.")
    else:
        res = dict(res, STALE=f"{path} does not exist despite a success reply")
    return res


def scene(*, timeout: float = TIMEOUT):
    info = call("import bpy\nscene = bpy.context.scene\n"
                "result = {'name': scene.name, 'object_count': len(scene.objects)}",
                timeout=timeout, strict_json=True).get("result")
    if (not isinstance(info, dict) or not isinstance(info.get("name"), str)
            or not isinstance(info.get("object_count"), int)):
        raise RuntimeError("MCP returned invalid scene information")
    return info


SWAP = '''
import bpy
from pathlib import Path

target = bpy.data.objects.get(ARGS["object"])
if target is None or target.type != "MESH":
    raise ValueError(f"no mesh object named {ARGS['object']!r} in the open file")
source, pick = ARGS["source"], ARGS["source_object"]
if source.lower().endswith(".blend"):
    path = Path(source)
    if not path.is_file():
        raise FileNotFoundError(f"no .blend at {path}")
    if bpy.data.filepath and Path(bpy.data.filepath).resolve() == path.resolve():
        raise ValueError("--from names the open file; name the mesh or object instead")
    with bpy.data.libraries.load(str(path), link=False) as (found, wanted):
        objects, meshes = list(found.objects), list(found.meshes)
        pick = pick or (target.name if target.name in objects else None)
        if pick is not None:
            if pick not in objects:
                raise ValueError(f"{path.name} has no object {pick!r}; it has {objects[:20]}")
            wanted.objects = [pick]
        elif len(meshes) == 1:
            wanted.meshes = list(meshes)
        else:
            raise ValueError(f"{path.name} has {len(meshes)} meshes; name the object with "
                             f"--object (objects: {objects[:20]})")
    if wanted.objects:
        loaded = wanted.objects[0]
        if loaded is None or loaded.type != "MESH":
            raise ValueError(f"{pick!r} in {path.name} is not a mesh object")
        mesh = loaded.data
        bpy.data.objects.remove(loaded)
    else:
        mesh = wanted.meshes[0]
    origin = f"{path.name}:{pick or mesh.name}"
else:
    found = bpy.data.objects.get(source)
    mesh = found.data if found is not None and found.type == "MESH" else bpy.data.meshes.get(source)
    if mesh is None:
        raise ValueError(f"{source!r} is neither a .blend nor a mesh or mesh object in the open file")
    if mesh == target.data:
        raise ValueError(f"{source!r} is already {target.name}'s mesh")
    mesh = mesh.copy()
    origin = source
old = target.data
before = {"matrix": [list(r) for r in target.matrix_world],
          "modifiers": [m.name for m in target.modifiers]}
slots = [(slot.link, slot.material) for slot in target.material_slots]
kept = list(old.materials)
mesh.materials.clear()
for material in kept:
    mesh.materials.append(material)
target.data = mesh
for slot, (link, material) in zip(target.material_slots, slots):
    slot.link = link
    if link == "OBJECT":
        slot.material = material
count = max(1, len(kept))
clamped = 0
for polygon in mesh.polygons:
    if polygon.material_index >= count:
        polygon.material_index = 0
        clamped += 1
warnings = []
if clamped:
    warnings.append(f"{clamped} face(s) named a material slot past the {count} kept; set to slot 0")
if len(target.vertex_groups) and not any(v.groups for v in mesh.vertices):
    warnings.append("the object has vertex groups the new mesh carries no weights for")
if old.shape_keys is not None:
    warnings.append("the old mesh's shape keys did not carry over")
after = {"matrix": [list(r) for r in target.matrix_world],
         "modifiers": [m.name for m in target.modifiers]}
result = {"object": target.name, "from": origin, "old_mesh": old.name, "new_mesh": mesh.name,
          "old_mesh_users": old.users, "vertices": [len(old.vertices), len(mesh.vertices)],
          "faces": [len(old.polygons), len(mesh.polygons)],
          "materials": [m.name if m else None for m in mesh.materials],
          "transform_kept": before["matrix"] == after["matrix"],
          "modifiers_kept": before["modifiers"] == after["modifiers"], "warnings": warnings}
'''
"""Inside Blender: replace one object's mesh in place (`forge scene swap`). The object keeps its
transform, modifiers and material slots, materials included, so only the geometry changes. The
replaced mesh stays in the file, without users once nothing else uses it."""


IMPORT_MESH = '''
import bmesh
import bpy
from mathutils import Matrix, Vector
from pathlib import Path

path = Path(ARGS["path"])
if not path.is_file():
    raise FileNotFoundError(f"no mesh file at {path}")
kind = path.suffix.lower()
OPS = {".glb": ("import_scene.gltf",), ".gltf": ("import_scene.gltf",),
       ".obj": ("wm.obj_import",), ".fbx": ("wm.fbx_import", "import_scene.fbx")}
if kind not in OPS:
    raise ValueError(f"import-mesh reads .glb, .gltf, .obj or .fbx, not {kind}")
importer = None
for name in OPS[kind]:
    group, op = name.split(".")
    candidate = getattr(getattr(bpy.ops, group), op)
    try:
        candidate.get_rna_type()
    except (AttributeError, KeyError, RuntimeError):
        continue
    importer = candidate
    break
if importer is None:
    raise RuntimeError(f"this Blender has no {kind} importer")
seen = {key: set(getattr(bpy.data, key)) for key in ("objects", "materials", "images")}
windows = bpy.context.window_manager.windows
if len(windows):
    with bpy.context.temp_override(window=windows[0], screen=windows[0].screen):
        outcome = importer(filepath=str(path))
else:
    outcome = importer(filepath=str(path))
if "FINISHED" not in outcome:
    raise RuntimeError(f"importing {path.name} returned {sorted(outcome)}")
new = [o for o in bpy.data.objects if o not in seen["objects"]]
meshes = [o for o in new if o.type == "MESH"]
if not meshes:
    raise ValueError(f"{path.name} holds no mesh object")
bpy.context.view_layer.update()
world = {o.name: o.matrix_world.copy() for o in meshes}
for o in meshes:
    if o.data.users > 1:
        o.data = o.data.copy()
    for modifier in [m for m in o.modifiers if m.type == "ARMATURE"]:
        o.modifiers.remove(modifier)
    o.parent = None
    o.data.transform(world[o.name], shape_keys=True)
    if world[o.name].determinant() < 0:
        o.data.flip_normals()
    o.matrix_world = Matrix.Identity(4)
removed = sorted(f"{o.name} ({o.type})" for o in new if o.type != "MESH")
for o in [o for o in new if o.type != "MESH"]:
    bpy.data.objects.remove(o)


def triangles(objects):
    total = 0
    for o in objects:
        o.data.calc_loop_triangles()
        total += len(o.data.loop_triangles)
    return total


decimated = None
if ARGS["decimate"] is not None:
    before = triangles(meshes)
    ratio = ARGS["decimate"] if ARGS["decimate"] < 1 else min(1.0, ARGS["decimate"] / max(1, before))
    for o in meshes:
        modifier = o.modifiers.new("FORGE_Decimate", "DECIMATE")
        modifier.ratio = ratio
        evaluated = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
        reduced = bpy.data.meshes.new_from_object(evaluated)
        o.modifiers.remove(modifier)
        previous = o.data
        o.data = reduced
        name = previous.name
        bpy.data.meshes.remove(previous)
        reduced.name = name
    decimated = {"ratio": round(ratio, 6), "triangles": [before, triangles(meshes)]}


def bounds(objects):
    points = [v.co for o in objects for v in o.data.vertices]
    if not points:
        raise ValueError(f"{path.name} holds no vertices")
    return (Vector([min(p[i] for p in points) for i in range(3)]),
            Vector([max(p[i] for p in points) for i in range(3)]))


lo, hi = bounds(meshes)
span = max(hi.x - lo.x, hi.y - lo.y)
if span <= 0:
    raise ValueError(f"{path.name} has no footprint to scale")
scale = ARGS["tiles"] / span
centre = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z))
normal = Matrix.Diagonal((scale, scale, scale, 1.0)) @ Matrix.Translation(-centre)
for o in meshes:
    o.data.transform(normal, shape_keys=True)

stripped = sorted({m.name for o in meshes for m in o.data.materials if m})
for o in meshes:
    o.data.materials.clear()
for material in [m for m in bpy.data.materials if m not in seen["materials"] and not m.users]:
    bpy.data.materials.remove(material)
for image in [i for i in bpy.data.images if i not in seen["images"] and not i.users]:
    bpy.data.images.remove(image)

name = ARGS["collection"] or f"Import_{path.stem}"
collection = bpy.data.collections.get(name)
if collection is None:
    collection = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(collection)
for o in meshes:
    for other in list(o.users_collection):
        if other != collection:
            other.objects.unlink(o)
    if o.name not in collection.objects:
        collection.objects.link(o)
    o["forge_import"] = path.name

report = []
for o in sorted(meshes, key=lambda o: o.name):
    bm = bmesh.new()
    try:
        bm.from_mesh(o.data)
        filled = 0
        if ARGS["fill_holes"]:
            boundary = [e for e in bm.edges if e.is_boundary]
            if boundary:
                filled = len(bmesh.ops.holes_fill(bm, edges=boundary, sides=0)["faces"])
            bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
            bm.to_mesh(o.data)
            o.data.update()
        row = {"object": o.name, "mesh": o.data.name, "vertices": len(bm.verts),
               "faces": len(bm.faces),
               "non_manifold_edges": sum(not e.is_manifold for e in bm.edges),
               "boundary_edges": sum(e.is_boundary for e in bm.edges),
               "wire_edges": sum(e.is_wire for e in bm.edges),
               "loose_vertices": sum(not v.link_edges for v in bm.verts)}
        if ARGS["fill_holes"]:
            row["holes_filled"] = filled
        report.append(row)
    finally:
        bm.free()
lo, hi = bounds(meshes)
result = {"file": str(path), "collection": collection.name, "objects": report,
          "removed_objects": removed, "stripped_materials": stripped,
          "scale": round(scale, 6), "tiles": ARGS["tiles"],
          "bounds": [[round(x, 5) for x in lo], [round(x, 5) for x in hi]],
          "non_manifold_edges": sum(r["non_manifold_edges"] for r in report),
          "triangles": triangles(meshes), "decimated": decimated,
          "fill_holes": bool(ARGS["fill_holes"])}
'''
"""Inside Blender: import a generated or scanned mesh (`forge scene import-mesh`). It keeps only
mesh objects, bakes their transforms, scales the whole import uniformly so its wider footprint
side spans `tiles`, puts the footprint centre at the origin and its lowest point on Z=0, strips
the materials it brought (and their images), files the objects in one collection and reports each
object's non-manifold, boundary and wire edges. `decimate` (a ratio below 1, else a target
triangle count) and `fill_holes` are opt-in: they change topology an intentional opening or a
clean UV layout depends on."""


def _with_args(body: str, args: dict) -> str:
    return f"import json\nARGS = json.loads({json.dumps(args)!r})\n" + body


def swap_source(target: str, source: str, source_object: str | None = None) -> str:
    """The `SWAP` snippet for one object. A `.blend` source path is resolved here, against this
    repo, before it is sent, as `screenshot` does."""
    if ":" in source and not source.lower().endswith(".blend"):
        from forge import library_assets
        asset = library_assets.resolve_library_asset(source)
        source, source_object = str(asset.blend), source_object or asset.object
    if source.lower().endswith(".blend"):
        source = str(Path(source).expanduser().resolve())
    return _with_args(SWAP, {"object": target, "source": source, "source_object": source_object})


def import_mesh_source(path: str, tiles: float, *, decimate: float | None = None,
                       fill_holes: bool = False, collection: str | None = None) -> str:
    """The `IMPORT_MESH` snippet for one file, its path resolved here."""
    if not tiles > 0:
        raise ValueError("--tiles must be a positive width in tiles")
    if decimate is not None and not decimate > 0:
        raise ValueError("--decimate takes a ratio below 1 or a target triangle count")
    return _with_args(IMPORT_MESH, {"path": str(Path(path).expanduser().resolve()),
                                    "tiles": float(tiles), "decimate": decimate,
                                    "fill_holes": bool(fill_holes), "collection": collection})


def _helper(source: str) -> dict:
    reply = call(source, strict_json=True, mutating=True)
    _report_checkpoint(reply)
    return reply.get("result")


def swap(target: str, source: str, source_object: str | None = None) -> dict:
    return _helper(swap_source(target, source, source_object))


def import_mesh(path: str, tiles: float, **options) -> dict:
    return _helper(import_mesh_source(path, tiles, **options))


def _helper_main(what: str, argv: list[str]) -> int:
    import argparse
    parser = argparse.ArgumentParser(prog=f"forge scene {what}")
    if what == "swap":
        parser.add_argument("object", help="the mesh object in the open file to change")
        parser.add_argument("--from", dest="source", required=True,
                            help="a .blend, or a mesh or mesh object in the open file")
        parser.add_argument("--object", dest="source_object",
                            help="the object in the --from .blend; default the same name, or its "
                                 "only mesh")
        args = parser.parse_args(argv)
        require_session()
        result = swap(args.object, args.source, args.source_object)
    else:
        parser.add_argument("path", help="a .glb, .gltf, .obj or .fbx")
        parser.add_argument("--tiles", type=float, required=True,
                            help="the width in tiles the wider footprint side is scaled to")
        parser.add_argument("--decimate", type=float,
                            help="opt-in: a ratio below 1, or a target triangle count")
        parser.add_argument("--fill-holes", action="store_true",
                            help="opt-in: cap every open boundary, intentional openings included")
        parser.add_argument("--collection", help="default Import_<file stem>")
        args = parser.parse_args(argv)
        try:
            source = import_mesh_source(args.path, args.tiles, decimate=args.decimate,
                                        fill_holes=args.fill_holes, collection=args.collection)
        except ValueError as exc:
            parser.error(str(exc))
        require_session()
        result = _helper(source)
    print(json.dumps(result, indent=2))
    return 0


def main(argv=None):
    import argparse
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("swap", "import-mesh"):
        return _helper_main(argv[0], argv[1:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", default="health", choices=("ping", "health", "code", "shot", "port"))
    parser.add_argument("path", nargs="?")
    parser.add_argument("max_px", nargs="?", type=int, default=768)
    parser.add_argument("--source", help="require this exact open .blend for health")
    args = parser.parse_args(argv)
    what = args.command
    if what == "port":
        print(configured_provider()["port"])
    elif what in ("ping", "health"):
        print(json.dumps(health(expected_source=args.source), indent=2))
    elif what == "code":
        require_session()
        if not args.path:
            parser.error("code requires a snippet file")
        with open(args.path, encoding="utf-8") as fh:
            print(code(fh.read()))
    elif what == "shot":
        if not args.path:
            parser.error("shot requires an output path")
        print(screenshot(args.path, args.max_px))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2)
