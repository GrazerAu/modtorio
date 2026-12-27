"""Run background Blender arguments or check new Python controllers before use."""
from __future__ import annotations

import ast
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from forge import gates, worker_admission as workers  # noqa: E402


def raw_launches(source):
    """Flag direct background commands, including aliases and named argument lists.

    Static review aid only. Computed commands and external scripts need manual review.
    """
    tree = ast.parse(source)
    names = {"subprocess": "subprocess"}
    commands = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update({a.asname or a.name: a.name for a in node.names if a.name == "subprocess"})
        if isinstance(node, ast.ImportFrom) and node.module == "subprocess":
            names.update({a.asname or a.name: "subprocess." + a.name for a in node.names})
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    commands.setdefault(target.id, []).append(node.value)

    def background(value, seen=()):
        if isinstance(value, ast.Name) and value.id not in seen:
            return any(background(v, (*seen, value.id)) for v in commands.get(value.id, ()))
        if isinstance(value, ast.BinOp) and isinstance(value.op, ast.Add):
            return background(value.left, seen) or background(value.right, seen)
        if not isinstance(value, (ast.Tuple, ast.List)):
            return False
        if value.elts and ast.unparse(value.elts[0]) == "sys.executable":
            return False
        for arg in value.elts:
            if isinstance(arg, ast.Constant):
                if arg.value == "--":
                    break
                if arg.value in ("-b", "--background"):
                    return True
            if isinstance(arg, ast.Starred) and background(arg.value, seen):
                return True
        return False

    for call in ast.walk(tree):
        if not isinstance(call, ast.Call):
            continue
        name, dot, method = ast.unparse(call.func).partition(".")
        if names.get(name, name) + dot + method not in {
                "subprocess.run", "subprocess.Popen", "subprocess.call",
                "subprocess.check_call", "subprocess.check_output"}:
            continue
        args = call.args or [k.value for k in call.keywords if k.arg == "args"]
        if args and background(args[0]):
            yield call.lineno


# It loads this launcher's Forge, or a script that uses another copy would get the startup module's.
# No `module.function(` here: the queue names a job after the last such call in its expression.
DECLARE = """import sys
sys.path[:0] = [{root!r}]
try:
    from forge_gpu_queue import job
    job({frames})
except ImportError:
    pass
del sys.path[0]
"""
NO_TOTAL = ("[forge] not started: this job renders and does not say how many frames, so the queue "
            "widget could not show its total or time left. Run it as\n  python scripts/background.py "
            "--frames <count> -b ...\nwhere <count> is every frame the job renders, over all passes, "
            "views and builds, or 0 for a job that only bakes. A script that works out its own count can call "
            "forge_gpu_queue.job(<count>) before its first render instead.")


def declares(args):
    """Whether a script named in these Blender arguments declares its own frame total. Forge's
    run.py does."""
    flags = args[:args.index("--")] if "--" in args else args
    for flag, value in zip(flags, flags[1:]):
        if flag in ("-P", "--python"):
            if Path(value).name == "run.py":
                return True
            try:
                value = Path(value).read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
        elif flag != "--python-expr":
            continue
        if re.search(r"\bforge_gpu_queue\.job\s*\(|\bfrom forge_gpu_queue import job\b", value):
            return True
    return False


def with_total(args, frames):
    """These Blender arguments with the frame total declared before any script runs."""
    expression = DECLARE.format(root=str(ROOT), frames=frames)
    end = args.index("--") if "--" in args else len(args)
    first = next((i for i, a in enumerate(args[:end]) if a in ("-P", "--python", "--python-expr")), end)
    if first + 1 < end and args[first] == "--python-expr":
        # The queue names a job after its first expression, so keep the caller's in it.
        return [*args[:first + 1], expression + args[first + 1], *args[first + 2:]]
    return [args[0], "--python-expr", expression, *args[1:]]


def main(args):
    if args[:1] == ["--check"] and len(args) > 1:
        failed = False
        for path in args[1:]:
            for line in raw_launches(Path(path).read_text(encoding="utf-8-sig")):
                print(f"{path}:{line}: route background Blender through workers.run or workers.launch",
                      file=sys.stderr)
                failed = True
        return int(failed)
    frames = None
    if args[:1] == ["--frames"] and len(args) > 1 and args[1].isdecimal():
        frames, args = int(args[1]), args[2:]
    if args[:1] not in (["-b"], ["--background"]):
        print("Usage: python scripts/background.py [--frames <count>] -b [Blender arguments] | "
              "--check controller.py ...", file=sys.stderr)
        return 2
    if frames:
        args = with_total(args, frames)
    elif frames is None and workers.lane(["blender", *args], None) == "gpu" and not declares(args):
        print(NO_TOTAL, file=sys.stderr)
        return 2
    try:
        return workers.run([gates.blender(), *args]).returncode
    except workers.AdmissionTimeout as exc:
        return exc.report()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
