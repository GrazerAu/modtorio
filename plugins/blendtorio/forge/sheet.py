"""Pack rendered frames into Factorio spritesheets.

Runs in system Python -- needs Pillow, which Blender does not bundle.

Each pass gets the post-processing its Factorio layer expects:

  base    passed through. Cycles already gave true RGBA; there is nothing to
          chroma key, threshold, flood fill or feather.
  shadow  RGB forced to black, alpha taken from the shadow catcher's alpha.
  glow    alpha taken from luminance so unlit geometry drops out entirely,
          leaving only emission for the additive layer.

The grid is laid out from the spec, never from the images, and every frame is
checked against the spec's resolution before packing. A frame that came back the
wrong size is a bug worth stopping on, not something to paper over.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from PIL import Image

from . import belt as beltmod
from . import rotated as rotmod
from . import structure as structmod
from . import sun as sunmod
from .contract import SPLIT_SUFFIX, EntitySpec, directional, geometry, sheet_dims
from .lights import RECEIVED, is_tint
from .post import post as _post, post_mode
from .views import output_names, resolve as resolve_views

if TYPE_CHECKING:
    import numpy as np

PASS_FILENAME = {
    "base": "animation.png",
    "shadow": "shadow.png",
    "glow": "glow.png",
}
SPEC_NAMED = {
    "mechanism": "mechanism_filename",
    "glow": "glow_filename",
    "tint": "tint_filename",
    "smoke": "smoke_filename",
}


def filename_for(spec: EntitySpec, pass_name: str,
                 direction: str | None = None) -> str:
    """The file this pass writes.

    The glow and smoke passes are named by the spec, because what they depict
    varies -- a firebox wants `fire.png`, a radium port wants `glow.png`; each
    tint pass by its `TintPass` (`EntitySpec.tint`). Must
    agree with forge.lua, which emits the same name into the prototype; a
    mismatch ships a prototype pointing at a file that was never written.
    forge.lua keeps the same two roles in its own `_NAME_FIELD`; both tables
    must gain a pass together or the sheet and the prototype disagree.

    A directional build suffixes every sheet with its facing. `direction` left
    None on such a spec resolves to the FIRST facing it declares -- north, the
    canonical view -- so the review scripts that ask for "the sheet" keep
    getting the one they were written to look at.
    """
    tint = spec.tint(pass_name)
    field = SPEC_NAMED.get(pass_name)
    name = (tint.file if tint is not None else
            getattr(spec, field) if field else PASS_FILENAME[pass_name])
    directions = output_names(spec.views, spec.directions)
    if not directions:
        return name
    return directional(name, direction or directions[0])


def _load(path: str) -> np.ndarray:
    import numpy as np
    return np.array(Image.open(path).convert("RGBA"))


# How dark Factorio draws an opaque `draw_as_shadow` pixel. A shipped shadow layer stays opaque and
# the engine applies this; a sheet with no shadow layer (belt, structure) bakes its shadow in at this
# strength, as vanilla's underground-belt structure does (alpha 128 to 148), and composites preview
# shadow layers at it. The umbras of a storage tank, a chemical plant and an opaque Forge shadow
# darken refined concrete by 0.54 to 0.59 in game (control workspace
# docs/evidence/mixer-liquor-sim-2026-10-18).
ENGINE_SHADOW_STRENGTH = 0.57


def recipe_tinted(arr: np.ndarray, color) -> np.ndarray:
    """A packed tint layer as the engine draws it for a recipe of `color`."""
    import numpy as np
    out = arr.copy()
    out[:, :, :3] = np.rint(arr[:, :, :3] * np.asarray(color, dtype=np.float32)
                            ).clip(0, 255).astype(arr.dtype)
    return out


def sun_problems(spec: EntitySpec, outdir: str) -> list[str]:
    """Rendered passes whose recorded sun is not `forge/sun.py`'s. Empty means current.

    `run.py` writes `render-setup.json` beside the frames, and each view's pass
    record carries the `sun` its lamp lit it with (`forge.bl.rig.observed_sun`).
    A record written before the stamp is read through its lamp record
    (`forge.sun.recorded_sun`). A pass that shows no sun is reported too. A pass
    marked `.absent` rendered nothing and is skipped.
    """
    root = os.path.join(outdir, spec.id)
    try:
        with open(os.path.join(root, "render-setup.json"), encoding="utf-8") as handle:
            views = json.load(handle).get("views")
    except (OSError, ValueError, AttributeError):
        views = None
    views = views if isinstance(views, dict) else {}
    directional_layout = bool(output_names(spec.views, spec.directions))
    problems = []
    for view in resolve_views(spec.views, spec.directions):
        key = view.factorio_key or view.name
        src = os.path.join(root, key) if directional_layout else root
        record = views.get(key) if isinstance(views.get(key), dict) else {}
        for name in spec.passes:
            if os.path.isfile(os.path.join(src, name, ".absent")):
                continue
            found = sunmod.stamp_problems(sunmod.recorded_sun(record.get(name)), name,
                                          spec.shadow_sun_elevation_deg, sun=sunmod.of(spec))
            problems.extend(f"{key}/{name}: {problem}" for problem in found)
    return problems


def belt_sun_problems(bspec: beltmod.BeltSpec, outdir: str,
                      shadow_elevation_deg: float | None = None) -> list[str]:
    """Belt passes whose `sun.json` stamp is not `forge/sun.py`'s sun. Empty means current.

    `forge.bl.belt_render` stamps each direction's pass directory after its last
    frame (`forge.sun.write_stamp`). Every direction's base pass is checked, and
    its shadow pass where `forge.belt.takes_shadow` bakes one, against
    `shadow_elevation_deg`, the asset's `shadow_sun_elevation_deg`.
    """
    rows = [("belt", d) for d in beltmod.BELT_DIRECTIONS]
    if beltmod.structure_spec(bspec) is not None:
        rows += [("belt-structure", d) for d in beltmod.STRUCTURE_STARTS]
    problems = []
    for folder, direction in rows:
        root = os.path.join(outdir, bspec.id, folder)
        label = direction if folder == "belt" else f"{folder}/{direction}"
        names = ("base", "shadow") if beltmod.takes_shadow(direction) else ("base",)
        for name in names:
            found = sunmod.stamp_problems(
                sunmod.read_stamp(os.path.join(root, direction, name)), name,
                shadow_elevation_deg, sun=sunmod.of(bspec))
            problems.extend(f"{label}/{name}: {problem}" for problem in found)
    return problems


def structure_sun_problems(sspec: structmod.StructureSpec, outdir: str,
                           shadow_elevation_deg: float | None = None) -> list[str]:
    """Structure passes whose `sun.json` stamp is not `forge/sun.py`'s sun. Empty means current.

    `forge.bl.structure_render` stamps each cell's pass directory after its last
    frame. Every pass a cell takes is checked (`forge.structure.passes_for`), the
    shadow pass against `shadow_elevation_deg`.
    """
    root = os.path.join(outdir, sspec.id, "structure")
    problems = []
    for cell in sspec.cells():
        for name in structmod.passes_for(cell):
            found = sunmod.stamp_problems(
                sunmod.read_stamp(os.path.join(root, cell.variant, cell.direction, name)),
                name, shadow_elevation_deg, sun=sunmod.of(sspec))
            problems.extend(f"{cell.name}/{name}: {problem}" for problem in found)
    return problems


def _refuse_stale_sun(asset_id: str, stale: list[str]) -> None:
    """Stop a pack whose frames show a sun other than `forge/sun.py`'s."""
    if stale:
        raise SystemExit(
            f"[sheet] {asset_id}: frames were not rendered under the forge/sun.py "
            f"sun. Re-render the build:\n  " + "\n  ".join(stale))


def pack(
    spec: EntitySpec,
    outdir: str,
    *,
    shadow_opacity: float = 1.0,
    dest: str | None = None,
) -> dict[str, str]:
    """Build one sheet per rendered pass. Returns {key: written path}.

    The key is the pass name for an ordinary build and `"<direction>/<pass>"`
    for a directional one, whose frames sit one folder deeper and whose sheets
    carry a `-<direction>` suffix -- the same layout `forge.bl.render` writes.

    Refuses, before writing anything, frames whose recorded sun differs from
    `forge/sun.py` or was never recorded (`sun_problems`). A sun change makes
    every sheet rendered under the old sun stale.
    """
    _refuse_stale_sun(spec.id, sun_problems(spec, outdir))
    dest_root = os.path.abspath(dest or os.path.join(outdir, spec.id))
    os.makedirs(os.path.dirname(dest_root), exist_ok=True)
    stage_parent = tempfile.mkdtemp(
        prefix=f".{spec.id}-pack-", dir=os.path.dirname(dest_root))
    stage_root = os.path.join(stage_parent, spec.id)
    os.makedirs(stage_root)

    try:
        written: dict[str, str] = {}
        metadata: dict = {}
        directions = output_names(spec.views, spec.directions)
        if not directions:
            one, metadata = _pack_passes(
                spec, os.path.join(outdir, spec.id), stage_root, None,
                shadow_opacity)
            written.update(one)
        else:
            for direction in directions:
                one, packed = _pack_passes(
                    spec, os.path.join(outdir, spec.id, direction),
                    stage_root, direction, shadow_opacity)
                written.update({f"{direction}/{k}": v for k, v in one.items()})
                metadata[direction] = packed

        if not directions:
            _icon_source(spec, os.path.join(outdir, spec.id), stage_root)

        metadata_path = os.path.join(stage_root, "sheet-metadata.json")
        with open(metadata_path, "w", encoding="utf-8") as handle:
            json.dump(metadata, handle, indent=2, sort_keys=True)
            handle.write("\n")
        from .lua import wiring
        lua_path = os.path.join(stage_root, "wiring.lua")
        with open(lua_path, "w", encoding="utf-8") as handle:
            handle.write(wiring(spec, packed=metadata) + "\n")

        managed = {
            filename_for(spec, name, direction)
            for direction in (directions or (None,)) for name in spec.passes
        } | {"sheet-metadata.json", "wiring.lua", ICON_SOURCE}
        # Split files ship by name from the metadata; a previous pack's tiles
        # beyond this pack's count retire with it.
        managed.update(split_files(metadata))
        if os.path.isdir(dest_root):
            stems = {os.path.splitext(filename_for(spec, name, direction))[0]
                     for direction in (directions or (None,)) for name in spec.passes}
            managed.update(f for f in os.listdir(dest_root)
                           if any(f.startswith(stem + "-") and SPLIT_SUFFIX.fullmatch(f[len(stem) + 1:])
                                  for stem in stems))
        # What moving groups held still, for the reader. It is never shipped.
        managed.update(f"{os.path.splitext(filename_for(spec, name, direction))[0]}-held.png"
                       for direction in (directions or (None,)) for name in ("base", "mechanism")
                       if name in spec.passes)
        if directions:
            # A build that changes from the legacy single-view contract to a
            # directional one must retire the old unsuffixed sheets in the
            # same transaction.  Otherwise a successful cardinal pack can
            # leave stale assets beside its new metadata and wiring.
            legacy_spec = replace(spec, views=None, directions=())
            managed.update(filename_for(legacy_spec, name) for name in spec.passes)
        make_shipping_review = (
            tuple(directions) == ("north", "east", "south", "west")
            and os.path.basename(dest_root) == spec.id
        )
        if make_shipping_review:
            managed.add("shipping-review.png")
            from .composite import shipping_review
            shipping_review(spec, Path(stage_parent))
        _promote_pack(stage_root, dest_root, managed)
        return {
            key: os.path.join(dest_root, os.path.basename(path))
            for key, path in written.items()
        }
    finally:
        shutil.rmtree(stage_parent, ignore_errors=True)


def _promote_pack(stage_root: str, dest_root: str,
                  managed_names: set[str]) -> None:
    """Promote a complete pack together, rolling back any interrupted move.

    Sheets, metadata and Lua are first built in ``stage_root``.  Only once all
    of them exist do we invalidate the old receipt and move the managed output
    set.  A Python exception (including Ctrl-C) restores every prior file, so a
    failed pack cannot leave old metadata describing new sheets or vice versa.
    """
    os.makedirs(dest_root, exist_ok=True)
    backup_root = os.path.join(stage_root, ".rollback")
    os.makedirs(backup_root, exist_ok=True)
    receipt_name = "build-receipt.json"
    old_names = set(managed_names) | {receipt_name}
    staged_names = {
        name for name in managed_names
        if os.path.isfile(os.path.join(stage_root, name))
    }
    backed_up: list[str] = []
    promoted: list[str] = []
    try:
        # The receipt moves first: from this point until a successful workflow
        # closeout, no consumer can mistake the changing outputs for a valid
        # completed build.
        for name in sorted(old_names, key=lambda item: item != receipt_name):
            current = os.path.join(dest_root, name)
            if os.path.isfile(current):
                os.replace(current, os.path.join(backup_root, name))
                backed_up.append(name)
        for name in sorted(staged_names):
            os.replace(os.path.join(stage_root, name), os.path.join(dest_root, name))
            promoted.append(name)
    except BaseException:
        for name in reversed(promoted):
            current = os.path.join(dest_root, name)
            if os.path.isfile(current):
                os.unlink(current)
        for name in reversed(backed_up):
            os.replace(os.path.join(backup_root, name), os.path.join(dest_root, name))
        raise


def _union_crop(arrays: list[np.ndarray], pad: int = 4) -> tuple[int, int, int, int]:
    """The padded box holding every frame's content, an even number of pixels
    on each axis. The frame is even, so an even box keeps the cropped layer's
    shift a whole number of pixels, as `forge.contract.pixel_axis` keeps the
    frame's."""
    import numpy as np
    alpha = np.maximum.reduce([arr[:, :, 3] for arr in arrays])
    ys, xs = np.where(alpha > 0)
    h, w = alpha.shape
    if not len(xs):
        return (w // 2 - 1, h // 2 - 1, w // 2 + 1, h // 2 + 1)
    x0, x1 = _even_span(int(xs.min()) - pad, int(xs.max()) + 1 + pad, w)
    y0, y1 = _even_span(int(ys.min()) - pad, int(ys.max()) + 1 + pad, h)
    return (x0, y0, x1, y1)


def _even_span(lo: int, hi: int, size: int) -> tuple[int, int]:
    lo, hi = max(0, lo), min(size, hi)
    if (hi - lo) % 2:
        if hi < size:
            hi += 1
        else:
            lo -= 1
    return lo, hi


ICON_SOURCE = "icon-source.png"

RESTING = "resting"
"""The folder beside a frame root's pass folders that `resting_frame` writes the building at rest
to."""


def _resting(root, index: int, mechanism: bool) -> np.ndarray | None:
    """Frame `index` of the building at rest under the frame root `root`
    (`<raw>/<id>[/<direction>]`): base with the mechanism over it, as the game draws the two
    layers, or base alone when `mechanism` is false or that frame has no mechanism file. None
    when the base frame is missing.

    Both passes share the uncropped base frame, so the composite needs no
    shift arithmetic.
    """
    name = f"{index:04d}.png"
    base = os.path.join(root, "base", name)
    if not os.path.exists(base):
        return None
    arr = _load(base)
    top = os.path.join(root, "mechanism", name)
    if mechanism and os.path.exists(top):
        over = _load(top)
        if over.shape != arr.shape:
            raise ValueError(f"{top} is {over.shape[1]}x{over.shape[0]} px; its base frame is "
                             f"{arr.shape[1]}x{arr.shape[0]}")
        arr = _over(over, arr)
    return arr


def resting_frame(root: Path, index: int, mechanism: bool) -> Path:
    """The frame the tone gate, the richness image rows and the outline row measure at `index`
    under the frame root `root`: the building at rest (`_resting`), written to
    `<root>/resting/`, when `mechanism` says the spec has a mechanism pass and both frames are
    there. Otherwise the base frame's path, rendered or not, so a missing frame is reported as
    the base frame."""
    root = Path(root)
    base = root / "base" / f"{index:04d}.png"
    if not (mechanism and base.is_file() and (root / "mechanism" / base.name).is_file()):
        return base
    out = root / RESTING / base.name
    out.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(_resting(root, index, True), "RGBA").save(out)
    return out


def _icon_source(spec: EntitySpec, src_root: str, dest_root: str) -> str | None:
    """Frame 0 of the building at rest (`_resting`). Shadow, glow and smoke stay out; the
    consumer's icon pipeline crops and scales this one file.
    """
    arr = _resting(src_root, 0, "mechanism" in spec.passes)
    if arr is None:
        return None
    out_path = os.path.join(dest_root, ICON_SOURCE)
    Image.fromarray(arr, "RGBA").save(out_path, optimize=True)
    print(f"[sheet] icon source -> {out_path}")
    return out_path


def _pack_passes(
    spec: EntitySpec,
    src_root: str,
    dest_root: str,
    direction: str | None,
    shadow_opacity: float,
) -> tuple[dict[str, str], dict[str, dict]]:
    import numpy as np
    written: dict[str, str] = {}
    metadata: dict[str, dict] = {}
    for name in spec.passes:
        # Per pass: contract v3 gives the shadow its own frame, so the cell size
        # a sheet is packed at is not the building's.
        g = geometry(spec, name, direction)
        count = spec.frames_for(name)
        pdir = os.path.join(src_root, name)
        absent = os.path.join(pdir, ".absent")
        if os.path.isfile(absent):
            metadata[name] = {"absent": True}
            print(f"[sheet] {(direction + ' ') if direction else ''}{name:6s} absent")
            continue
        frames = [os.path.join(pdir, f"{i:04d}.png") for i in range(count)]
        missing = [p for p in frames if not os.path.exists(p)]
        if missing:
            raise SystemExit(
                f"[sheet] {spec.id}/{name}: {len(missing)} frame(s) missing, "
                f"first is {missing[0]}"
            )

        arrays = []
        for path in frames:
            arr = _load(path)
            if (arr.shape[1], arr.shape[0]) != (g.res_x, g.res_y):
                raise SystemExit(
                    f"[sheet] {path} is {arr.shape[1]}x{arr.shape[0]}, "
                    f"spec says {g.res_x}x{g.res_y} -- re-render, do not resize"
                )
            arrays.append(_post(name, arr, shadow_opacity, post_mode(spec, name)))

        if name == "mechanism" and spec.carried_shadow is not None:
            arrays = _carry_shadow(spec, src_root, arrays)

        if not any(np.any(arr[:, :, 3]) for arr in arrays):
            metadata[name] = {"absent": True, "fully_transparent": True}
            print(f"[sheet] {(direction + ' ') if direction else ''}{name:6s} "
                  "absent (all post-processed frames are transparent)")
            continue

        if name not in spec.crop_passes:
            clipped = [path for path, arr in zip(frames, arrays)
                       if _touches_edge(arr, threshold=2)]
            if clipped:
                raise SystemExit(
                    f"[sheet] {spec.id}/{name}: content reaches the frame border "
                    f"in {clipped[0]} -- enlarge the derived envelope and re-render"
                )

        # The shadow keeps its border check and is cropped: its frame carries
        # `SHADOW_FRAME_PAD` for overhangs, which the sheet does not ship.
        crop = ((0, 0, g.res_x, g.res_y)
                if name not in spec.crop_passes and name != "shadow"
                else _union_crop(arrays))
        x0, y0, x1, y1 = crop
        cell_w, cell_h = x1 - x0, y1 - y0
        columns = min(count, spec.line_length)
        rows = max(1, -(-count // spec.line_length))
        sheet_w, sheet_h = cell_w * columns, cell_h * rows
        sheet = Image.new("RGBA", (sheet_w, sheet_h), (0, 0, 0, 0))
        for i, arr in enumerate(arrays):
            row, col = divmod(i, spec.line_length)
            sheet.paste(Image.fromarray(arr[y0:y1, x0:x1], "RGBA"),
                        (col * cell_w, row * cell_h))

        metadata[name] = {
            "width": cell_w,
            "height": cell_h,
            "line_length": spec.line_length,
            "crop": list(crop),
            "shift_tiles": [
                g.shift_tiles[0] + ((x0 + x1) / 2 - g.res_x / 2) / spec.projection.ppt,
                g.shift_tiles[1] + ((y0 + y1) / 2 - g.res_y / 2) / spec.projection.ppt,
            ],
        }

        out_path = os.path.join(dest_root, filename_for(spec, name, direction))
        sheet.save(out_path, optimize=True)
        written[name] = out_path
        print(
            f"[sheet] {(direction + ' ') if direction else ''}{name:6s} "
            f"{count} frame(s) -> {sheet_w}x{sheet_h} px  {out_path}"
        )
        if name in spec.split_passes:
            metadata[name]["split"] = _split_pass(
                spec, name, [arr[y0:y1, x0:x1] for arr in arrays], out_path,
                metadata[name]["shift_tiles"], written,
                spec.moving_groups if name in ("base", "mechanism") else None, direction)

    return written, metadata


def _carry_shadow(spec: EntitySpec, src_root: str,
                  mechanism: list[np.ndarray]) -> list[np.ndarray]:
    """The mechanism's frames over the black that shades the held body as they do."""
    import numpy as np
    from . import carried_shadow as carried

    held = _load(os.path.join(src_root, "base", "0000.png"))
    frames = []
    for i in range(len(mechanism)):
        path = os.path.join(src_root, RECEIVED, f"{i:04d}.png")
        if not os.path.exists(path):
            raise SystemExit(f"[sheet] {spec.id}: {path} is missing -- re-render the build")
        arr = _load(path)
        if arr.shape != held.shape:
            raise SystemExit(f"[sheet] {path} is {arr.shape[1]}x{arr.shape[0]}, the body is "
                             f"{held.shape[1]}x{held.shape[0]} -- re-render, do not resize")
        frames.append(carried.darkening(arr, held))
    k = spec.carried_shadow
    shadow = carried.clean(np.stack(frames), k.seed, k.grow, k.voxels, k.hold)
    return [carried.merge(m, s) for m, s in zip(mechanism, shadow)]


def _split_pass(spec: EntitySpec, name: str, arrays: list[np.ndarray],
                sheet_path: str, shift: list[float], written: dict,
                moving=None, direction: str | None = None) -> dict:
    """Write the static frame and the tiles beside the full sheet, one tile per group of
    `moving` (`contract.MovingGroups`) when it is given."""
    import numpy as np
    from .split import split

    cell_h, cell_w = arrays[0].shape[:2]
    ppt = spec.projection.ppt

    def pixels(box):
        """A box in tiles from the entity centre as this sheet's frame pixels."""
        return tuple(round((value - shift[i % 2]) * ppt + (cell_w, cell_h)[i % 2] / 2)
                     for i, value in enumerate(box))

    rows = [(g.name, pixels(g.box), g.cycle) for g in moving.boxes(direction)] if moving else []
    try:
        result = split(arrays, additive=spec.additive(name), groups=rows,
                       rest=moving.rest if rows else "cut")
    except ValueError as exc:
        raise SystemExit(f"[sheet] {spec.id} {direction or ''} {name}: {exc}") from exc
    stem = os.path.splitext(sheet_path)[0]

    def place(x0, y0, x1, y1):
        return [shift[0] + ((x0 + x1) / 2 - cell_w / 2) / ppt,
                shift[1] + ((y0 + y1) / 2 - cell_h / 2) / ppt]

    W, H = result["size"]
    out = {"static": None, "tiles": [], "stats": result["stats"]}
    if result["static"] is not None:
        static_path = f"{stem}-static.png"
        Image.fromarray(result["static"], "RGBA").save(static_path, optimize=True)
        written[f"{name}-static"] = static_path
        out["static"] = {"file": os.path.basename(static_path), "width": W, "height": H,
                         "shift_tiles": place(0, 0, W, H)}
    for i, tile in enumerate(result["tiles"], 1):
        x0, y0, x1, y1 = tile["rect"]
        w, h, n = x1 - x0, y1 - y0, len(tile["frames"])
        columns = min(n, spec.line_length)
        sheet = Image.new("RGBA", (w * columns, h * -(-n // spec.line_length)), (0, 0, 0, 0))
        for k, crop in enumerate(tile["frames"]):
            row, col = divmod(k, spec.line_length)
            sheet.paste(Image.fromarray(crop, "RGBA"), (col * w, row * h))
        path = f"{stem}-{i:02d}.png"
        sheet.save(path, optimize=True)
        written[f"{name}-{i:02d}"] = path
        sequence = tile["sequence"]
        out["tiles"].append({
            "file": os.path.basename(path), "rect": list(tile["rect"]),
            "width": w, "height": h, "frame_count": n, "line_length": spec.line_length,
            "frame_sequence": None if sequence == list(range(1, len(sequence) + 1)) else sequence,
            "shift_tiles": place(x0, y0, x1, y1)})
        if "name" in tile:
            out["tiles"][-1]["group"] = tile["name"]
            fits = ", ".join(f"{cycle}: {e['pixels']} px up to {e['peak']}"
                             for cycle, e in tile["errors"].items())
            print(f"[sheet]   {tile['name']}: {w}x{h}, {n} picture(s), cycle {tile['cycle']}; "
                  f"wrong at a shorter cycle: {fits or 'none divides the loop'}")
    for group in result["empty"]:
        print(f"[sheet]   WARNING {direction or ''} {name}: nothing moves in group {group!r}'s box")
    stats = result["stats"]
    if rows and stats["held_moving"]["pixels"]:
        held_path = f"{stem}-held.png"
        view = np.dstack([arrays[0][..., :3] // 2, np.full((cell_h, cell_w), 255, np.uint8)])
        view[result["held"][:cell_h, :cell_w]] = (255, 60, 60, 255)
        Image.fromarray(view, "RGBA").save(held_path, optimize=True)
        print(f"[sheet]   held at frame 0: {stats['held_moving']['pixels']} moving pixel(s) no box "
              f"touches, changing by up to {stats['held_moving']['peak']} levels, red in "
              f"{os.path.basename(held_path)}")
    print(f"[sheet] {name:6s} split: {len(out['tiles'])} tile(s), "
          f"{stats['pixel_frames'] / stats['unsplit_pixel_frames']:.1%} of the full sheet's "
          f"pixel-frames, held error <= {stats['held_max']}")
    return out


def split_files(metadata: dict) -> list[str]:
    """Every file a packed build's split passes ship, from sheet-metadata.json."""
    from .contract import DIRECTIONS

    directional = [metadata[d] for d in DIRECTIONS if d in metadata]
    branches = directional or [metadata]
    names = []
    for branch in branches:
        for layer in branch.values():
            split = layer.get("split") if isinstance(layer, dict) else None
            if split:
                names += [split["static"]["file"]] if split["static"] else []
                names += [t["file"] for t in split["tiles"]]
    return names


def _over(top: np.ndarray, bottom: np.ndarray) -> np.ndarray:
    """Straight-alpha `top` over `bottom`. Both uint8 RGBA, same shape."""
    import numpy as np
    ta = top[:, :, 3:4].astype(np.float32) / 255.0
    ba = bottom[:, :, 3:4].astype(np.float32) / 255.0
    out_a = ta + ba * (1.0 - ta)
    safe = np.where(out_a > 0.0, out_a, 1.0)
    rgb = (top[:, :, :3] * ta + bottom[:, :, :3] * ba * (1.0 - ta)) / safe
    # Round, never truncate. uint8 truncation turns an untouched opaque pixel
    # into itself-minus-one wherever the float division lands a hair low, so a
    # sheet that should be bit-identical to its frames quietly is not.
    stacked = np.dstack([rgb, out_a * 255.0])
    return np.rint(stacked).clip(0, 255).astype(np.uint8)


# The budget is a vanilla measurement, not an engine limit, and this gate exists
# to catch a build that swept a multi-tile run into one cell -- an error of a
# whole tile or more. It must not fire on edge softness: the arris bevel and the
# antialiased silhouette put a pixel or two past the nominal outline, and
# a mud canal's section is 1.044 tiles wide by design against a 1.15 budget
# (1.140 before rev. 3, when there was almost nothing in hand).
#
# 0.03 tiles is 2 px at 64 px/tile. The failure this was written for measured
# 2.00 tiles against 1.15 and is still caught by a mile.
_BUDGET_SLACK_TILES = 0.03


def _clip_shadow_to_tile(shadow: np.ndarray, bspec) -> np.ndarray:
    """Erase baked shadow that falls outside the entity's own ground tile.

    A belt sheet bakes the shadow into the cell, because `belt_animation_set`
    has no shadow layer. That makes each tile's shadow part of *its* sprite --
    so where the shadow reaches past the tile, it is drawn over whatever
    neighbour occupies the next tile. On a mud canal the rim stands 0.09 tiles
    with the sun at 35 degrees, throwing 0.128 tiles (8 px at 64 px/tile) of
    shadow east, and every tile in a run painted a black wedge across its
    neighbour's rim.

    Clipping is not a workaround for that, it is the correct rule: **an entity
    may only darken its own tile.** The ground under the next tile is not bare
    -- there is a canal on it -- so no shadow belongs there. What survives is
    the shadow on the entity's own tile, which is what shows at the end of a run
    and around an isolated piece.

    The tile is `ppt` wide by `ppt` tall, centred -- **square**, because a belt
    row is rendered with its ground plane squared (`forge.belt.ground_stretch`)
    and because the engine's own tile grid is square on screen. Clipping the
    height to `ppt * cos(tilt)` instead, as this did before the squaring, eats
    29% of the entity's own shadow along the north-south axis.
    """
    import numpy as np
    h, w = shadow.shape[:2]
    ppt = bspec.ppt
    half_u = ppt / 2.0
    half_v = ppt / 2.0

    ys, xs = np.mgrid[0:h, 0:w]
    inside = ((np.abs(xs - w / 2.0 + 0.5) <= half_u)
              & (np.abs(ys - h / 2.0 + 0.5) <= half_v))
    out = shadow.copy()
    out[:, :, 3] = np.where(inside, shadow[:, :, 3], 0)
    return out


def _start_band_keep(h: int, w: int, bspec, direction: str,
                     *, across: bool = False) -> np.ndarray | None:
    """The pixels a `starting_*` row the build places itself keeps
    (`forge.belt.start_band`), or None for every other row.

    `s` runs along the flow from the edge the row shares with the run, positive
    onto the run's first tile. The row keeps `outer <= s <= seam`; a seam of
    None follows that edge's own cut, `seam_lift` column by column, as
    `clip_belt_to_band` cuts it. `across` also keeps the row inside the tile's
    width across the flow, which the baked shadow needs and the art does not:
    a wall's ends may stand proud of the bank.
    """
    import numpy as np
    band = beltmod.start_band(bspec, direction)
    if band is None:
        return None
    outer, seam = band
    edge = beltmod.seam_edges(direction)[0]
    half = bspec.ppt / 2.0
    ys, xs = np.mgrid[0:h, 0:w]
    u = xs - w / 2.0 + 0.5
    v = ys - h / 2.0 + 0.5
    s = {"south": v - half, "north": -half - v,
         "east": u - half, "west": -half - u}[edge]
    keep = s >= outer * bspec.ppt
    if seam is None:
        lift = np.zeros(w)
        if edge in ("north", "south"):
            lift = np.array([beltmod.seam_lift(bspec, x / bspec.ppt)
                             for x in u[0]]) * bspec.ppt
        limit = -lift if edge == "south" else lift
        keep &= s <= limit[None, :]
    else:
        keep &= s <= seam * bspec.ppt
    if across:
        keep &= np.abs(u if edge in ("north", "south") else v) <= half
    return keep


def clip_belt_to_band(base: np.ndarray, bspec, direction: str) -> np.ndarray:
    """Erase belt art past the cell's own tile band, per SEAM edge only.

    This is the clip half of **extend-then-clip** (`forge.belt.seam_edges`),
    and it is the single implementation of the cut. `clip_belt_frame` applies
    it, with an ending row's run band, for `pack_belt` and `belt_layout.py`;
    `belt_run.py` and `structure_situ.py` call it on the straights they load,
    so every composite judges the content that ships.

    The build sweeps the geometry ~0.25 tiles past every seam edge so the
    45-degree camera sees continued bed and wall through the cut instead of the
    open cross-section; this function then cuts the rendered pixels back to the
    band the tile owns, one half-plane per seam edge. Measured before the fix:
    the north row's content spanned y [-0.563, +0.594] tiles -- a ~12 px
    full-alpha overhang past the near cut (near-black interior, L 11-16) and a
    9-10 px semi-transparent over-bright band past the far cut (alpha 163-195
    against opaque, L 84-86 against 79), compositing to a visible line at every
    north-south tile boundary in game.

    Non-seam sides are untouched: an end block's outer face and every row's
    near rim overhang from height are legitimate content. The band edge sits at
    `ppt/2` from centre on BOTH axes -- the frame is centred on the tile origin
    and the ground is squared (`forge.belt.ground_stretch`), the same geometry
    `_clip_shadow_to_tile` uses. A north or south seam then moves, column by
    column, to where the surface there meets the tile edge
    (`forge.belt.seam_lift`). An `ending_*` row keeps
    `forge.belt.seam_overlap` pixels past its seam's screen line instead, so at
    a side-load it covers the main line's bank where that bank overhangs into
    the feeder's tile. A `starting_*` row the build places itself keeps its
    declared band instead (`forge.belt.start_band`).
    """
    import numpy as np
    band = _start_band_keep(base.shape[0], base.shape[1], bspec, direction)
    if band is not None:
        out = base.copy()
        out[:, :, 3] = np.where(band, base[:, :, 3], 0)
        return out
    edges = beltmod.seam_edges(direction)
    if not edges:
        return base
    h, w = base.shape[:2]
    half = bspec.ppt / 2.0 + beltmod.seam_overlap(bspec, direction)
    ys, xs = np.mgrid[0:h, 0:w]
    u = xs - w / 2.0 + 0.5
    v = ys - h / 2.0 + 0.5
    lift = np.zeros(w)
    if not direction.startswith("ending_"):
        lift = np.array([beltmod.seam_lift(bspec, x / bspec.ppt) for x in u[0]]) * bspec.ppt
    keep = np.ones((h, w), dtype=bool)
    for edge in edges:
        if edge == "north":
            keep &= v >= -half - lift
        elif edge == "south":
            keep &= v <= half - lift
        elif edge == "east":
            keep &= u <= half
        elif edge == "west":
            keep &= u >= -half
    out = base.copy()
    out[:, :, 3] = np.where(keep, base[:, :, 3], 0)
    return out


def run_end_band(straight: np.ndarray, bspec, run: str) -> np.ndarray:
    """The band a `run`-flowing straight stops short of its downstream seam,
    moved into the cell of the `ending_<run>` patch one tile further on.

    `clip_belt_to_band` cuts a north or south seam where the surface meets the
    tile edge, so the last tile of a run stops `seam_lift` short of the screen
    line where the ground meets that edge: on a north edge where the surface is
    sunk, on a south edge where it is raised. Mid-run the next tile draws that
    band. At the end of a run nothing did, and a strip of ground showed between
    the canal water and its white water at every north-flowing end (canal belt
    0.2.9, in-game capture 2026-12-02). The band holds the straight's own seam
    extension, which is what the last tile drew there before the cut moved.
    Empty for an east or west run, whose seam takes no lift.
    """
    import numpy as np
    h, w = straight.shape[:2]
    out = np.zeros_like(straight)
    if run not in ("north", "south"):
        return out
    half = bspec.ppt / 2.0
    u = np.arange(w) - w / 2.0 + 0.5
    v = (np.arange(h) - h / 2.0 + 0.5)[:, None]
    lift = np.array([beltmod.seam_lift(bspec, x / bspec.ppt) for x in u]) * bspec.ppt
    if run == "north":
        band = (v >= -half) & (v < -half - lift)
    else:
        band = (v <= half) & (v > half - lift)
    masked = straight.copy()
    masked[:, :, 3] = np.where(band, straight[:, :, 3], 0)
    step = int(round(bspec.ppt))
    if run == "north":      # the patch is one tile up the screen from the last tile
        out[step:] = masked[:h - step]
    else:
        out[:h - step] = masked[step:]
    return out


def clip_belt_frame(base: np.ndarray, bspec, direction: str,
                    run_straight: np.ndarray | None = None) -> np.ndarray:
    """A raw belt frame as it ships: clipped to its band (`clip_belt_to_band`),
    and an `ending_*` patch drawn over the band its run's last tile stops short
    of (`run_end_band`). `run_straight` is the same frame of the run's straight
    row, raw, and an ending row on a north or south run needs it."""
    out = clip_belt_to_band(base, bspec, direction)
    if not direction.startswith("ending_"):
        return out
    run = direction[len("ending_"):]
    if run_straight is None:
        if run in ("north", "south"):
            raise ValueError(f"{direction}: needs the raw {run} frame to carry its "
                             "run's band")
        return out
    return _over(out, run_end_band(run_straight, bspec, run))


def _past_edge(arr: np.ndarray, edge: str, ppt: int, threshold: int = 8) -> int:
    """How many pixels of drawn content lie past the tile's `edge`. 0 if none."""
    import numpy as np
    alpha = arr[:, :, 3] > threshold
    h, w = alpha.shape
    lo, hi = (w - ppt) // 2, (w + ppt) // 2      # the tile band, in pixels
    if edge in ("north", "south"):
        drawn = np.where(alpha.any(axis=1))[0]
        if not len(drawn):
            return 0
        return int(max(0, lo - drawn.min()) if edge == "north"
                   else max(0, drawn.max() + 1 - hi))
    drawn = np.where(alpha.any(axis=0))[0]
    if not len(drawn):
        return 0
    return int(max(0, lo - drawn.min()) if edge == "west"
               else max(0, drawn.max() + 1 - hi))


def _check_seam_overlap(bspec, reach: dict[str, dict[str, int]]) -> list[str]:
    """Every `ending_*` overlap covers what the straights along its seam draw.

    `seam_overlap` is derived from the section; this measures the rendered
    straights against it. A straight that draws further past an edge than the
    overlap leaves the difference as a bank line across every side-load there.
    """
    problems = []
    for direction in beltmod.BELT_DIRECTIONS:
        over = beltmod.seam_overlap(bspec, direction)
        if not over:
            continue
        edge = beltmod.seam_edges(direction)[0]
        along = ("east", "west") if edge in ("north", "south") else ("north", "south")
        for straight in along:
            drawn = reach.get(straight, {}).get(edge, 0)
            if drawn > over:
                problems.append(
                    f"{straight} draws {drawn} px past its {edge} edge, but "
                    f"{direction} overlaps that seam by only {over} px")
    return problems


def _content_box(arr: np.ndarray, threshold: int = 8) -> tuple[int, int]:
    """Width and height of the drawn content, in pixels. (0, 0) if empty."""
    import numpy as np
    alpha = arr[:, :, 3]
    cols = np.where(alpha.max(axis=0) > threshold)[0]
    rows = np.where(alpha.max(axis=1) > threshold)[0]
    if not len(cols) or not len(rows):
        return (0, 0)
    return (int(cols.max() - cols.min() + 1), int(rows.max() - rows.min() + 1))


def _pack_belt_rows(bspec, src_root: str, rows: tuple[str, ...], oversize: list[str],
                    reach: dict[str, dict[str, int]] | None) -> Image.Image:
    """`rows` packed from their passes under `src_root`, one row each, in order.

    Each frame is clipped to its band and its shadow composited in. A row's
    content past the belt budget is appended to `oversize`; a straight's reach
    past each tile edge goes to `reach` when given.
    """
    import numpy as np
    g = beltmod.geometry(bspec)
    sheet = Image.new("RGBA", (g.sheet_w, len(rows) * g.frame_px), (0, 0, 0, 0))
    for row, direction in enumerate(rows):
        ddir = os.path.join(src_root, direction)
        # An ending row bakes no shadow (`forge.belt.takes_shadow`): any file
        # left in its shadow folder is ignored, not composited.
        shadow = np.zeros((g.frame_px, g.frame_px, 4), np.uint8)
        if beltmod.takes_shadow(direction):
            shadow_path = os.path.join(ddir, "shadow", "0000.png")
            if not os.path.exists(shadow_path):
                raise SystemExit(f"[sheet] {bspec.id}: missing {shadow_path}")
            shadow = _post("shadow", _load(shadow_path), ENGINE_SHADOW_STRENGTH)
            # A start row the build places itself darkens only its own band,
            # which may lie on the run's first tile (`forge.belt.start_band`).
            band = _start_band_keep(shadow.shape[0], shadow.shape[1], bspec,
                                    direction, across=True)
            if band is None:
                shadow = _clip_shadow_to_tile(shadow, bspec)
            else:
                shadow[:, :, 3] = np.where(band, shadow[:, :, 3], 0)

        for col in range(bspec.frames):
            path = os.path.join(ddir, "base", f"{col:04d}.png")
            if not os.path.exists(path):
                raise SystemExit(f"[sheet] {bspec.id}: missing {path}")
            base = _load(path)
            if (base.shape[1], base.shape[0]) != (g.frame_px, g.frame_px):
                raise SystemExit(
                    f"[sheet] {path} is {base.shape[1]}x{base.shape[0]}, the "
                    f"belt contract says {g.frame_px}x{g.frame_px} -- "
                    f"re-render, do not resize"
                )
            # The clip half of extend-then-clip: the build sweeps past every
            # seam edge and this cuts the frame back to the tile's own band, so
            # the content gate below judges what actually ships. An ending row
            # also carries the band its run's last tile stops short of.
            run_straight = None
            if direction.startswith("ending_"):
                run_straight = _load(os.path.join(
                    src_root, direction[len("ending_"):], "base", f"{col:04d}.png"))
            base = clip_belt_frame(base, bspec, direction, run_straight)
            if reach is not None and direction in ("east", "west", "north", "south"):
                seen = reach.setdefault(direction, {})
                for edge in ("north", "south", "east", "west"):
                    seen[edge] = max(seen.get(edge, 0),
                                     _past_edge(base, edge, bspec.ppt))
            if col == 0:
                w, h = _content_box(base)
                slack = round(_BUDGET_SLACK_TILES * bspec.ppt)
                if w > g.content_w_px + slack or h > g.content_h_px + slack:
                    oversize.append(
                        f"{direction}: {w}x{h} px against a "
                        f"{g.content_w_px}x{g.content_h_px} budget")
            cell = Image.fromarray(_over(base, shadow), "RGBA")
            sheet.paste(cell, (col * g.frame_px, row * g.frame_px))
    return sheet


def pack_belt(
    bspec: beltmod.BeltSpec,
    outdir: str,
    *,
    dest: str | None = None,
    shadow_elevation_deg: float | None = None,
) -> str:
    """Pack a `belt_animation_set` sheet: 20 direction rows by N frame columns.

    Row order is `belt.BELT_DIRECTIONS`, which is Factorio's own default index
    order (the `*_index` fields are commented out in
    `__base__/prototypes/entity/transport-belts.lua` precisely because they are
    the defaults). Get the order wrong and every belt in the factory renders as
    some other direction, so the row is taken from the direction name and never
    from the order files happen to arrive in.

    **The shadow is composited in, not shipped as a layer.** `belt_animation_set`
    has no shadow layer; vanilla's sheet has the shadow drawn into it. And it is
    one shadow frame per direction, because only the water moves -- see
    `forge.bl.belt_render` -- and none on an `ending_*` row
    (`forge.belt.takes_shadow`).

    A spec that moves start rows (`BeltSpec.start_bands`) also gets
    `<id>-structure-starts.png`: four start rows in vanilla's band, rendered
    under `belt-structure/`, for the underground and splitter that the wiring's
    structure set points at (`forge.belt.structure_spec`).

    Refuses, before writing anything, a pass whose stamp is missing or shows a
    sun other than `forge/sun.py`'s (`belt_sun_problems`).
    `shadow_elevation_deg` is the asset's `shadow_sun_elevation_deg`.
    """
    _refuse_stale_sun(bspec.id, belt_sun_problems(bspec, outdir, shadow_elevation_deg))
    g = beltmod.geometry(bspec)
    src_root = os.path.join(outdir, bspec.id, "belt")
    dest_root = dest or os.path.join(outdir, bspec.id)
    os.makedirs(dest_root, exist_ok=True)

    oversize: list[str] = []
    reach: dict[str, dict[str, int]] = {}
    sheet = _pack_belt_rows(bspec, src_root, beltmod.BELT_DIRECTIONS, oversize, reach)
    # An underground's and a splitter's start rows, from the spec without moved
    # starts, in a companion sheet (`forge.belt.structure_spec`).
    structure = beltmod.structure_spec(bspec)
    starts = None
    if structure is not None:
        starts = _pack_belt_rows(structure, os.path.join(outdir, bspec.id, "belt-structure"),
                                 beltmod.STRUCTURE_STARTS, oversize, None)

    if oversize:
        raise SystemExit(
            "[sheet] drawn content overruns the belt budget -- every one of "
            "these tiles will overdraw its neighbours, and a semi-transparent "
            "one will composite twice where they overlap:\n  "
            + "\n  ".join(oversize)
            + "\n  Shorten the run the build sweeps; do not widen the budget."
        )

    short = _check_seam_overlap(bspec, reach)
    if short:
        raise SystemExit(
            "[sheet] an ending row's seam overlap is narrower than the bank it "
            "has to cover -- the main line's bank will show as a line across "
            "every side-load:\n  " + "\n  ".join(short)
            + "\n  The section's stations understate the bank; fix them, do "
            "not widen the overlap by hand.")

    out_path = os.path.join(dest_root, f"{bspec.id}.png")
    sheet.save(out_path, optimize=True)
    if starts is not None:
        starts_path = os.path.join(dest_root, f"{bspec.id}-structure-starts.png")
        starts.save(starts_path, optimize=True)
        print(f"[sheet] structure starts {g.columns} frames x "
              f"{len(beltmod.STRUCTURE_STARTS)} directions -> {starts_path}")
    print(f"[sheet] belt {g.columns} frames x {g.rows} directions -> "
          f"{g.sheet_w}x{g.sheet_h} px  {out_path}")
    return out_path


def _clip_to_frame(arr: np.ndarray, frame_px: tuple[int, int]) -> np.ndarray:
    """Erase anything outside the cell's own fixed frame.

    A structure sheet bakes its shadow into the cell -- `structure` has no
    shadow layer -- so every pixel the cell carries is drawn by the engine at
    that cell's position, and a pixel past the declared frame is a pixel the
    prototype never told the engine about. The frame is centred on the entity
    origin (`forge.structure`), so the kept region is the centred `frame_px`
    rectangle. At the shipping resolution this is the whole image and the clip
    is a no-op; it is here so that a cell rendered at any other size cannot
    smuggle content in, and so the rule is written down once.
    """
    import numpy as np
    h, w = arr.shape[:2]
    fw, fh = frame_px
    if (w, h) == (fw, fh):
        return arr
    ys, xs = np.mgrid[0:h, 0:w]
    inside = ((np.abs(xs - w / 2.0 + 0.5) <= fw / 2.0)
              & (np.abs(ys - h / 2.0 + 0.5) <= fh / 2.0))
    out = arr.copy()
    out[:, :, 3] = np.where(inside, arr[:, :, 3], 0)
    return out


def _touches_edge(arr: np.ndarray, threshold: int = 8) -> bool:
    """Does drawn content reach the border of its frame?

    For a belt, content past the budget overdraws the neighbouring tile and the
    packer measures it against a budget. A structure cannot overrun its frame at
    all -- the frame IS the render resolution -- so the failure takes the other
    form: the silhouette, or the baked shadow, gets CUT by the frame edge, and
    the sprite ships with a straight line across it. Touching the border is the
    signature of that, and it means the fixed frame is too small.
    """
    a = arr[:, :, 3]
    return bool(a[0].max() > threshold or a[-1].max() > threshold
                or a[:, 0].max() > threshold or a[:, -1].max() > threshold)


def _structure_cell(sspec, src_root: str, cell, frame: int) -> np.ndarray:
    """One packed cell: the base frame with its baked shadow composited under.

    `structure` has no shadow layer, so the shadow is drawn into the cell the
    way vanilla draws it into `underground-belt-structure.png`. One shadow frame
    serves every base frame -- what casts it does not move.
    """
    import numpy as np
    ddir = os.path.join(src_root, cell.variant, cell.direction)
    want = sspec.cell_px(cell)

    def load(rel: str) -> np.ndarray:
        path = os.path.join(ddir, rel)
        if not os.path.exists(path):
            raise SystemExit(f"[sheet] {sspec.id}: missing {path}")
        arr = _load(path)
        if (arr.shape[1], arr.shape[0]) != want:
            raise SystemExit(
                f"[sheet] {path} is {arr.shape[1]}x{arr.shape[0]}, the "
                f"structure contract says {want[0]}x{want[1]} -- re-render, "
                f"do not resize")
        return arr

    base = _clip_to_frame(load(os.path.join("base", f"{frame:04d}.png")), want)
    if "shadow" not in structmod.passes_for(cell):
        # A `structure_patch` draws ABOVE the items, so a baked shadow in it
        # would be painted over the cargo it exists to hide.
        return base
    shadow = _clip_to_frame(
        _post("shadow", load(os.path.join("shadow", "0000.png")), ENGINE_SHADOW_STRENGTH),
        want)
    return _over(base, shadow)


def pack_structure(
    sspec: structmod.StructureSpec,
    outdir: str,
    *,
    dest: str | None = None,
    shadow_elevation_deg: float | None = None,
) -> dict[str, str]:
    """Pack a `structure` sheet. Returns {filename: written path}.

    Two shapes, one loop (`forge.structure` § The two sheet shapes):

      sprite4way     ONE sheet, four direction columns in Factorio's N, E, S, W
                     order by one variant row per field. The row order is the
                     contract -- the engine reads the `y` offset the wiring
                     declares, so a row packed out of order ships an entity
                     whose entry piece is drawn as its exit piece. Row and
                     column both come from the cell's name, never from the order
                     files happen to arrive in.
      animation4way  one PNG per facing, frames along x, plus the east/west
                     `structure_patch` files.

    Refuses a cell whose content reaches the frame border: the frame is fixed,
    so that is a cropped silhouette, not a tight crop. Widen `frame_tiles`.

    Refuses, before writing anything, a pass whose stamp is missing or shows a
    sun other than `forge/sun.py`'s (`structure_sun_problems`).
    `shadow_elevation_deg` is the asset's `shadow_sun_elevation_deg`.
    """
    problems = structmod.check(sspec)
    if problems:
        raise SystemExit("[sheet] structure spec rejected:\n  "
                         + "\n  ".join(problems))
    _refuse_stale_sun(sspec.id,
                      structure_sun_problems(sspec, outdir, shadow_elevation_deg))

    g = structmod.geometry(sspec)
    src_root = os.path.join(outdir, sspec.id, "structure")
    dest_root = dest or os.path.join(outdir, sspec.id)
    os.makedirs(dest_root, exist_ok=True)

    cropped: list[str] = []
    written: dict[str, str] = {}

    if sspec.kind == "sprite4way":
        sheet = Image.new("RGBA", (g.sheet_w, g.sheet_h), (0, 0, 0, 0))
        for cell in sspec.cells():
            arr = _structure_cell(sspec, src_root, cell, 0)
            if _touches_edge(arr):
                cropped.append(f"{cell.name}: content reaches the frame border")
            sheet.paste(Image.fromarray(arr, "RGBA"), sspec.cell_origin(cell))
        _refuse_cropped(cropped)
        name = sspec.filename_for(sspec.cells()[0])
        out_path = os.path.join(dest_root, name)
        sheet.save(out_path, optimize=True)
        written[name] = out_path
        print(f"[sheet] structure {g.columns} facings x {g.rows} variants -> "
              f"{g.sheet_w}x{g.sheet_h} px  {out_path}")
        return written

    for cell in sspec.cells():
        cw, ch = sspec.cell_px(cell)
        img = Image.new("RGBA", (cw * sspec.frames, ch), (0, 0, 0, 0))
        for frame in range(sspec.frames):
            arr = _structure_cell(sspec, src_root, cell, frame)
            if frame == 0 and _touches_edge(arr):
                cropped.append(f"{cell.name}: content reaches the frame border")
            img.paste(Image.fromarray(arr, "RGBA"), (frame * cw, 0))
        name = sspec.filename_for(cell)
        out_path = os.path.join(dest_root, name)
        img.save(out_path, optimize=True)
        written[name] = out_path
        print(f"[sheet] structure {cell.name:<34} {sspec.frames} frame(s) -> "
              f"{cw * sspec.frames}x{ch} px  {out_path}")
    _refuse_cropped(cropped)
    return written


def pack_rotated(
    rspec: rotmod.RotatedSpec,
    outdir: str,
    *,
    shadow_opacity: float = 1.0,
    dest: str | None = None,
) -> dict[str, list[str]]:
    """Pack a rotated sweep into one or more pages per pass. {pass: [paths]}.

    The layout -- `line_length`, `lines_per_file`, how many files and how tall
    the last one is -- is `forge.rotated.layout`'s, which reproduces the Cargo
    Ships fleet's own sheets exactly. Nothing here counts files or measures an
    image to decide where a sprite goes: sprite `i` lands in file
    `i // (line_length * lines_per_file)` at the row and column
    `forge.rotated.sprite_index` names, and that is the same arithmetic the
    emitted Lua tells the engine to use.

    **The shadow is a LAYER here, not a bake.** A rotated layer takes
    `draw_as_shadow`, so unlike a belt or a structure the shadow keeps its own
    sheet at its own size and its own shift, and is never composited under the
    base.
    """
    problems = rotmod.check(rspec)
    if problems:
        raise SystemExit("[sheet] rotated spec rejected:\n  "
                         + "\n  ".join(problems))

    dest_root = dest or os.path.join(outdir, rspec.id)
    os.makedirs(dest_root, exist_ok=True)

    written: dict[str, list[str]] = {}
    for name in rspec.passes:
        frame = rotmod.frame_for(rspec, name)
        lay = frame.layout
        src = os.path.join(outdir, rspec.id, "rotated", name)
        names = rspec.filenames(name)
        stamp_path = os.path.join(src, rotmod.STAMP)
        stamp = None
        if os.path.exists(stamp_path):
            with open(stamp_path, encoding="utf-8") as fh:
                stamp = json.load(fh)
        if stamp != rotmod.frame_stamp(frame, rspec):
            raise SystemExit(
                f"[sheet] {rspec.id}/{name}: {src} was not rendered with the "
                f"current rotated frame and sun ({stamp_path} is missing or "
                f"differs) -- re-render the pass")

        pages = []
        for i in range(lay.file_count):
            if rspec.is_animated():
                size = lay.page(i)
            else:
                last = i == lay.file_count - 1
                size = ((lay.last_page_w, lay.last_page_h) if last
                        else (lay.page_w, lay.page_h))
            pages.append(Image.new("RGBA", size, (0, 0, 0, 0)))

        only = rspec.cells_for(name)
        for i in range(rspec.directions):
            for t in range(rspec.time_frames):
                if only is not None and (i, t) not in only:
                    continue   # declared unrendered: left empty
                path = os.path.join(src, rspec.cell_filename(i, t))
                if not os.path.exists(path):
                    raise SystemExit(f"[sheet] {rspec.id}/{name}: missing {path}")
                arr = _load(path)
                if (arr.shape[1], arr.shape[0]) != (frame.res_x, frame.res_y):
                    raise SystemExit(
                        f"[sheet] {path} is {arr.shape[1]}x{arr.shape[0]}, the "
                        f"rotated contract says {frame.res_x}x{frame.res_y} -- "
                        f"re-render, do not resize")
                page, row, col = rotmod.cell_index(rspec, name, i, t)
                pages[page].paste(
                    Image.fromarray(_post(name, arr, shadow_opacity), "RGBA"),
                    (col * frame.res_x, row * frame.res_y))

        paths = []
        for page, filename in zip(pages, names):
            out_path = os.path.join(dest_root, filename)
            page.save(out_path, optimize=True)
            paths.append(out_path)
            print(f"[sheet] rotated {name:6s} {page.width}x{page.height} px  "
                  f"{out_path}")
        written[name] = paths
        if rspec.is_animated():
            print(f"[sheet] rotated {name:6s} {rspec.directions} yaw(s) x "
                  f"{rspec.time_frames} frame(s) -> {lay.file_count} stripe "
                  f"file(s)"
                  + ("" if only is None else f", {len(only)} cell(s) filled"))
        else:
            print(f"[sheet] rotated {name:6s} {rspec.directions} yaw(s) -> "
                  f"{lay.file_count} file(s), line_length {lay.line_length}, "
                  f"lines_per_file {lay.lines_per_file}")
    return written


def structure_cell_image(sspec, outdir: str, cell) -> Image.Image:
    """One PACKED cell of a structure, as an image. The review scripts' loader.

    The two sheet shapes hide a trap for anything reading them back: a
    Sprite4Way is one sheet and a cell has to be cropped out of it at
    `cell_origin`, while an Animation4Way is already one file per cell. Reading
    `filename_for` and stamping the result works for the splitter and silently
    stamps the whole 2048-px sheet for the culvert. One loader, both shapes,
    and the crop comes from the contract rather than from counting.
    """
    path = os.path.join(outdir, sspec.id, sspec.filename_for(cell))
    img = Image.open(path).convert("RGBA")
    if sspec.kind != "sprite4way":
        return img
    x, y = sspec.cell_origin(cell)
    w, h = sspec.cell_px(cell)
    return img.crop((x, y, x + w, y + h))


def _refuse_cropped(cropped: list[str]) -> None:
    if not cropped:
        return
    raise SystemExit(
        "[sheet] a structure frame is FIXED, and these cells fill it edge to "
        "edge -- the silhouette or the baked shadow is being cut by the frame, "
        "which ships as a straight line across the sprite:\n  "
        + "\n  ".join(cropped)
        + "\n  Widen frame_tiles and re-render; never crop or resize a cell."
    )


def working_composite(spec: EntitySpec, outdir: str, out_path: str, *,
                      frame: int = 0, working_frame: int | None = None,
                      bg=(42, 52, 68)) -> str:
    """Idle-versus-working preview, composited the way Factorio actually does it.

    Do NOT eyeball this with ImageMagick's `-compose plus`: it operates on the
    alpha channel as well and flattens against the backdrop, which brightens the
    whole sprite and makes a correctly localised glow look like it is washing
    out the entire building. That cost a debugging round trip -- the sheet was
    fine the whole time.

    Factorio's additive draw_as_glow adds the glow's RGB to what is already
    drawn. That is straight RGB addition, nothing to do with alpha.

    **A build with no glow pass has an idle state too, and this used to crash on
    it.** The function opened `spec.glow_filename` unconditionally, so the mandatory
    idle-versus-working comparison could not be run at all on
    any `passes=("base","shadow")` building -- which is most of them. The
    crusher is the case that matters: nothing on it burns, so its two states are
    the *same sheet wired twice* at two `animation_speed` values, which is
    exactly how the mod has it (`animation` at 0.88, `idle_animation` at 0.10,
    both pointing at `animation.png`).

    So when there is no glow, idle and working are two FRAMES of the base sheet
    rather than two layer stacks: `frame` is the machine at rest -- frame 0,
    which on this build is nominal by construction, the tramp relief at its
    preload stop -- and `working_frame` is the machine mid-bite, which since
    rev. 24 is the ONLY difference between the two: the drive turns at a
    constant rate, so the relief's stroke is the whole of what a working frame
    shows. That is a truthful picture of what
    the player sees, because the difference between this entity's two states
    genuinely is how fast it goes through these frames and nothing else.
    """
    import numpy as np
    g = geometry(spec)

    def cell(sheet, index):
        row, col = divmod(index, spec.line_length)
        return sheet[row * g.res_y:(row + 1) * g.res_y,
                     col * g.res_x:(col + 1) * g.res_x]

    # Both passes get cropped to a frame. Cropping only the glow worked while
    # every build had a single-frame base, and broke the moment one animated
    # its body: a 24-frame base sheet will not broadcast against a glow cell.
    # The two passes can have different frame counts, hence the modulo.
    base_sheet = np.array(Image.open(
        os.path.join(outdir, spec.id, filename_for(spec, "base"))
    ).convert("RGBA")).astype(np.int32)
    n_base = max(1, spec.frames_for("base"))
    base = cell(base_sheet, frame % n_base)

    def flatten(rgba):
        a = rgba[:, :, 3:4] / 255.0
        return (rgba[:, :, :3] * a + np.array(bg) * (1 - a)).astype(np.uint8)

    idle = flatten(base)
    def overlay_cell(pass_name):
        sheet = np.array(Image.open(
            os.path.join(outdir, spec.id, filename_for(spec, pass_name))
        ).convert("RGBA")).astype(np.int32)
        return cell(sheet, frame % max(1, spec.frames_for(pass_name)))

    if any(p == "glow" or p == "smoke" or is_tint(p) for p in spec.passes):
        lit = base.copy()
        for pass_name in spec.draw_order():
            tint = spec.tint(pass_name)
            if tint is not None and not spec.additive(pass_name):
                # A lit tint is a surface: normal blend over the body, under the
                # light any glow adds.
                layer = recipe_tinted(overlay_cell(pass_name), tint.preview)
                a = layer[:, :, 3:4] / 255.0
                lit = np.dstack([(layer[:, :, :3] * a + lit[:, :, :3] * (1 - a)).astype(np.int32),
                                 np.clip(lit[:, :, 3:4] + layer[:, :, 3:4] * (1 - lit[:, :, 3:4] / 255.0),
                                         0, 255).astype(np.int32)])
            elif spec.additive(pass_name):
                glow = overlay_cell(pass_name)
                if tint is not None:
                    glow = recipe_tinted(glow, tint.preview)
                lit = np.dstack([np.clip(lit[:, :, :3] + glow[:, :, :3], 0, 255),
                                 lit[:, :, 3]])
        if "smoke" in spec.passes:
            # Normal blend over the lit body, not additive -- smoke occludes
            # what is behind it. Reviewing a working frame without its puff
            # means judging an image the game never shows.
            smoke = overlay_cell("smoke")
            a = smoke[:, :, 3:4] / 255.0
            lit = np.dstack([
                (smoke[:, :, :3] * a + lit[:, :, :3] * (1 - a)).astype(np.int32),
                np.clip(lit[:, :, 3:4] + smoke[:, :, 3:4] * a, 0, 255).astype(np.int32),
            ])
        working = flatten(lit)
    else:
        wf = (n_base // 2 if working_frame is None else working_frame) % n_base
        working = flatten(cell(base_sheet, wf))

    # Game size beside the render. Reviewing only the render is how invisible detail
    # gets polished while the value structure that actually reads goes unchecked.
    # The game draws a render at `scale`, TILE_PX / ppt of its pixels.
    panels = []
    for img in (idle, working):
        big = Image.fromarray(img)
        small = big.resize(
            (max(1, round(big.width * g.scale)), max(1, round(big.height * g.scale))),
            Image.LANCZOS,
        ).resize((big.width, big.height), Image.NEAREST)
        panels += [big, small]

    w = sum(p.width for p in panels) + 16 * (len(panels) + 1)
    h = max(p.height for p in panels) + 32
    board = Image.new("RGB", (w, h), bg)
    x = 16
    for p in panels:
        board.paste(p, (x, 16))
        x += p.width + 16
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    board.save(out_path)
    print(f"[sheet] idle | working, each at render and game size -> {out_path}")
    return out_path


def contact_sheet(paths: list[str], out_path: str, *, labels: list[str] | None = None,
                  bg=(36, 44, 58, 255)) -> str:
    """Lay renders side by side for eyeballing. Used by the tilt A/B."""
    images = [Image.open(p).convert("RGBA") for p in paths]
    pad = 16
    w = sum(im.width for im in images) + pad * (len(images) + 1)
    h = max(im.height for im in images) + pad * 2
    board = Image.new("RGBA", (w, h), bg)
    x = pad
    for im in images:
        board.alpha_composite(im, (x, pad + (h - pad * 2 - im.height) // 2))
        x += im.width + pad
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    board.save(out_path)
    print(f"[sheet] contact sheet ({len(images)} panels) -> {out_path}")
    return out_path
