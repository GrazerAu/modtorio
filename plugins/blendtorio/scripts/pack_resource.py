"""Pack a resource build's 64 rendered cells into its ore sheet, Lua and receipt, or its proof board.

    python scripts/pack_resource.py <build> [--out DIR]
    python scripts/pack_resource.py <build> --proof [--out DIR]

`forge render <build> --stage resource` renders the cells (`forge/bl/resource_render.py`) and
runs this. It reads `<out>/<id>/resource/cells/s<st>v<vr>.png` and writes `<out>/<id>/resource/`:

- `<id>-master-2048.png`: the 2048 px master, 256 px cells;
- `<id>.png`: the shipped 1024 px sheet, 128 px cells, rows richness stages (row 0 richest) and
  columns variations (`forge.resource`);
- `sheet-on-ground.png` and `sheet-on-neutral.png`: the sheet over the spec's ground and grey;
- `patch-s0.png`: a simulated stage-0 patch on the ground (`forge.ore_metrics.simulate`);
- `visibility.json`: the dense rows' visibility maps, which share of each 8 px block of a cell
  the sprites drawn after it leave showing in a packed patch, for a build that places an accent
  where a packed patch shows it;
- `resource.lua`: the prototype's `stages` (`AnimationVariations` sheet, size 128, frame_count 8,
  variation_count 8, scale 0.5, no hr_version);
- `resource-receipt.json`: the spec, the render record, the settle shifts, the ore-patch metrics,
  the findings and a sha256 per file.

`--proof` (after `--stage resource-geometry`) reads `<out>/<id>/resource/proof/` and writes
`proof.png`: each Clusters piece at 384 px beside its zoom-2 inset (64 px a tile) on the ground.

Exit status: 0 when every check passes; 1 when the receipt is written and the sheet has a finding
(its size, an empty cell or a cell border above alpha 0); 2 with a message on stderr when nothing
could be packed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import traceback

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from forge import __version__, entities, paths  # noqa: E402
from forge import ore_metrics, resource  # noqa: E402

NEUTRAL = (128, 128, 128)
BOARD_PAD = 16


class PackAbort(Exception):
    """Nothing was packed; the message says why."""


def _spec(build: str) -> resource.ResourceSpec:
    module = entities.load(build)
    spec = getattr(module, "RESOURCE", None)
    if not isinstance(spec, resource.ResourceSpec):
        raise PackAbort(f"{build} declares no RESOURCE = ResourceSpec(...)")
    problems = resource.problems(spec)
    if problems:
        raise PackAbort(f"{build}: " + "; ".join(problems))
    return spec


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def load_cells(folder: Path) -> dict:
    import numpy as np
    from PIL import Image

    missing = [resource.cell_file(*k) for k in resource.cells()
               if not (folder / resource.cell_file(*k)).is_file()]
    if missing:
        raise PackAbort(f"{folder} lacks {len(missing)} cells, such as {missing[:4]}; "
                        "render them with `forge render <build> --stage resource`")
    out = {}
    for st, vr in resource.cells():
        image = Image.open(folder / resource.cell_file(st, vr)).convert("RGBA")
        if image.size != (resource.MASTER_CELL_PX, resource.MASTER_CELL_PX):
            raise PackAbort(f"{resource.cell_file(st, vr)} is {image.size[0]}x{image.size[1]}, "
                            f"not {resource.MASTER_CELL_PX} px square")
        out[(st, vr)] = np.asarray(image).astype(np.float32)
    return out


def pack_sheet(spec: resource.ResourceSpec, out_root: Path) -> int:
    folder = resource.output_dir(out_root, spec)
    cells_dir = folder / resource.CELLS_DIR
    rendered = load_cells(cells_dir)
    record_path = cells_dir / "render.json"
    render = json.loads(record_path.read_text(encoding="utf-8")) if record_path.is_file() else None
    packed = resource.pack(rendered, spec, log=print)
    files = {
        f"{spec.id}-master-2048.png": packed["master"],
        f"{spec.id}.png": packed["sheet"],
        "sheet-on-ground.png": resource.on_ground(packed["sheet"], spec.ground_rgb),
        "sheet-on-neutral.png": resource.on_ground(packed["sheet"], NEUTRAL),
        "patch-s0.png": ore_metrics.simulate(packed["sheet"], 0, seed=0,
                                             ground=spec.ground_rgb).convert("RGB"),
    }
    for name, image in files.items():
        image.save(folder / name)
    (folder / "visibility.json").write_text(json.dumps({
        "note": "Share of each 8 px block of a dense row's 256 px cell left showing by the "
                "sprites drawn after it in a packed patch; rows top to bottom.",
        "rows": {str(st): resource.visibility_grid(v) for st, v in packed["visibility"].items()}},
        separators=(",", ":")) + "\n", encoding="utf-8")
    (folder / "resource.lua").write_text(resource.lua(spec), encoding="utf-8")
    measured = resource.metrics(packed["sheet"], spec)
    findings = resource.check(packed["sheet"])
    written = [*files, "visibility.json", "resource.lua"]
    receipt = {
        "build": spec.id, "engine": __version__, "class": "resource",
        "layout": {"rows": "richness stages, row 0 richest (Factorio variation_count)",
                   "columns": "variations (Factorio frame_count)",
                   "stages": resource.STAGES, "variations": resource.VARIATIONS,
                   "master_cell_px": resource.MASTER_CELL_PX, "cell_px": resource.CELL_PX,
                   "scale": resource.SCALE},
        "spec": resource.spec_record(spec), "render": render,
        "settled": packed["settled"], "metrics": measured, "findings": findings,
        "lua": resource.lua(spec),
        "files": {name: _sha(folder / name) for name in written},
    }
    (folder / "resource-receipt.json").write_text(json.dumps(receipt, indent=1) + "\n",
                                                  encoding="utf-8")
    print("row  opaque  spread  semi")
    for r, m in enumerate(measured["rows"]):
        print(f"{r}    {m['opaque']:.3f}   {m['spread']:5.1%}  {m['semi']:5.1%}")
    lum = measured["stage0_luminance"]
    print(f"stage 0 mean luminance {lum['mean']:.0f}, p5/p95 {lum['p5']:.0f}/{lum['p95']:.0f}")
    if "accent" in measured:
        print(f"accent stage-0 share {measured['accent']['stage0_share']:.1%}")
    print(f"max border alpha {measured['border_alpha']}")
    for line in measured["ripple"]:
        print("  " + line)
    print(f"[pack_resource] {spec.id}: wrote {folder}")
    for finding in findings:
        print(f"[pack_resource] FINDING {finding}", file=sys.stderr)
    return resource.PACK_FINDINGS if findings else 0


def pack_proof(spec: resource.ResourceSpec, out_root: Path) -> int:
    from PIL import Image

    folder = resource.output_dir(out_root, spec) / resource.PROOF_DIR
    record_path = folder / "proof.json"
    if not record_path.is_file():
        raise PackAbort(f"{record_path} is missing; run `forge render <build> --stage "
                        "resource-geometry`")
    record = json.loads(record_path.read_text(encoding="utf-8"))
    pieces = record.get("pieces") or []
    if not pieces:
        raise PackAbort(f"{record_path} lists no proof pieces")
    side = resource.PROOF_PX
    inset = max(p["inset_px"] for p in pieces)
    cell_w = side + BOARD_PAD + inset
    board = Image.new("RGB", (BOARD_PAD + len(pieces) * (cell_w + BOARD_PAD),
                              side + 2 * BOARD_PAD), (*spec.ground_rgb,))
    for k, piece in enumerate(pieces):
        image = Image.open(folder / piece["file"]).convert("RGBA")
        x = BOARD_PAD + k * (cell_w + BOARD_PAD)
        board.paste(image, (x, BOARD_PAD), image)
        small = image.resize((piece["inset_px"], piece["inset_px"]), Image.LANCZOS)
        board.paste(small, (x + side + BOARD_PAD, BOARD_PAD + (side - piece["inset_px"]) // 2),
                    small)
    board.save(folder / "proof.png")
    print(f"[pack_resource] {spec.id}: proof board {folder / 'proof.png'} ({len(pieces)} pieces)")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pack_resource")
    ap.add_argument("build")
    ap.add_argument("--out", default=None, help="the render output root; default the configured")
    ap.add_argument("--proof", action="store_true", help="pack the resource-geometry proof board")
    a = ap.parse_args(argv)
    try:
        spec = _spec(a.build)
        out_root = Path(a.out) if a.out else paths.out_dir()
        return pack_proof(spec, out_root) if a.proof else pack_sheet(spec, out_root)
    except PackAbort as exc:
        print(f"[pack_resource] {exc}", file=sys.stderr)
        return resource.PACK_ABORT
    except Exception:
        traceback.print_exc()
        return resource.PACK_ABORT


if __name__ == "__main__":
    raise SystemExit(main())
