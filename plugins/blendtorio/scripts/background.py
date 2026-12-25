"""Run background Blender arguments or check new Python controllers before use."""
from __future__ import annotations

import ast
from pathlib import Path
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


def main(args):
    if args[:1] == ["--check"] and len(args) > 1:
        failed = False
        for path in args[1:]:
            for line in raw_launches(Path(path).read_text(encoding="utf-8-sig")):
                print(f"{path}:{line}: route background Blender through workers.run or workers.launch",
                      file=sys.stderr)
                failed = True
        return int(failed)
    if args[:1] not in (["-b"], ["--background"]):
        print("Usage: python scripts/background.py -b [Blender arguments] | --check controller.py ...",
              file=sys.stderr)
        return 2
    try:
        return workers.run([gates.blender(), *args]).returncode
    except workers.AdmissionTimeout as exc:
        return exc.report()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
