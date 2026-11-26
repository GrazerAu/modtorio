"""Talk to the live Blender session over the Blender Lab MCP add-on socket.

The add-on needs a GUI Blender session. Start one with `forge scene gui`; this client never
launches or rebuilds Blender. It speaks the add-on's socket protocol when an already visible
session is ready, at the endpoint the registered provider names (`forge.live.provider`).

Protocol, read off the add-on's `mcp_to_blender_server.py` (v1.0.3): one
NUL-terminated JSON request `{"type": "execute", "code": ..., "strict_json":
bool}` in, one NUL-terminated JSON reply `{"status": "ok"|"error", "result":
..., "message": ..., "stdout": ...}` out. `result` is the snippet's `result`
variable; anything the snippet prints comes back as `stdout`.

Internal; run it through `forge scene health|code|shot`:
    python scripts/mcp.py health [--source <file.blend>]
    python scripts/mcp.py code path/to/snippet.py
    python scripts/mcp.py shot out/live.png [max_px]  # UI/debug only, never evidence
    python scripts/mcp.py port                        # this session's endpoint port
"""

from __future__ import annotations

import json
import socket
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from forge import live  # noqa: E402

TIMEOUT = 600.0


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


def call(source: str, *, timeout: float = TIMEOUT, strict_json: bool = False, endpoint=None):
    """Run one snippet and return the add-on's reply, raising on a reported error."""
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
    return call(src).get("stdout", "")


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


def main(argv=None):
    import argparse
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
