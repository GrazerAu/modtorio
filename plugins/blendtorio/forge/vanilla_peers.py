"""Vanilla peers as whole entities: what `context.png` and the richness rows compare a candidate with.

A vanilla building is drawn from several sprite files (base, animation, working visualisations,
lights and a shadow), so one file is often a fragment of it. A peer is therefore captured from
the game itself, once per game version and entity, by `scripts/ingame/vanilla_capture.py`: idle
at noon, powered or fuelled, at 32 px a tile. Four screenshots, the bare patch and the entity each
on white and on dark tiles, give the entity with its shadow as one RGBA image (`matte`), which the
board composites over its own ground like the candidate's frame. The image, its entity origin and
footprint, the game version, the mods loaded and the capture date are cached under the
workspace's `cache_dir` (`cache_root`); a cached peer never starts the game.

A `review.json` `vanilla_peers` row names the entity directly (`entity`, with an optional
`direction`), or names one `sprite` file. The game's own prototype dump (`--dump-data`, cached
as `index.json` beside the captures) maps that file to the entity that draws it (`resolve`).
When no entity can be found, or the game cannot be run, the row's single sprite is drawn as
before and marked a partial sprite on the board and in the packet (`partial`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile
from typing import TYPE_CHECKING

from PIL import Image

from . import paths
from .hashing import file_sha256 as digest

if TYPE_CHECKING:
    import numpy as np

SCHEMA = 1
TILE_PX = 32
"""Screen pixels a tile at zoom 1: game size, which the board draws."""
DENSE_PX = 64
"""Pixels a tile at zoom 2, where the game draws its high-resolution sprites one to one: the
density the richness rows measure the candidate at (`forge.richness.PX_PER_TILE`)."""
INDEX = "index.json"
RECORD = "capture.json"
IMAGE = "entity.png"
DENSE_IMAGE = "entity-64.png"
DIRECTIONS = ("north", "east", "south", "west")
MOD_SETS = (("base",), ("space-age", "quality"))
"""The mod sets a peer is captured with: base alone for an entity base defines, else Space Age
with quality, which it enables by default, and the mods it requires. The index records which set
first defines each entity."""
SKIPPED_KEYS = ("icon", "frozen", "remnant", "reflection", "circuit_connector", "pipe_cover",
                "pipe_picture", "corpse")
"""Prototype keys whose sprites are not the entity standing idle: icons, Aquilo frost patches,
remnants, water reflections and parts many entities share."""
BODY_ALPHA = 200
"""Alpha that separates the entity from its shadow, which 2.1.24 lays at half opacity (128, the
richness rows' own inside threshold): richness measures the body only, as it measures the
candidate's base frame without its shadow."""
CONTRAST_MIN = 0.25
"""The least squared distance, in 0..1 RGB, between the two bare patches at any pixel; below it
the matte cannot tell the entity from the ground there."""
PARTIAL = "partial sprite"


class Unavailable(RuntimeError):
    """The peer cannot be drawn as a whole entity; the message says why."""


@dataclass
class Peer:
    """One peer ready for the board: a screen-size RGBA `image` at 32 px a tile, its entity
    `origin` in that image's pixels, its `footprint` in tiles and the packet's `record`, and
    `dense`, the same peer at `DENSE_PX` with its own `dense_origin`, which `peers.png` draws."""
    label: str
    image: Image.Image
    origin: tuple[float, float]
    footprint: tuple[int, int]
    record: dict = field(default_factory=dict)
    dense: Image.Image | None = None
    dense_origin: tuple[float, float] | None = None

    @property
    def partial(self) -> bool:
        return bool(self.record.get("partial"))

    @property
    def board_label(self) -> str:
        return f"{self.label} ({PARTIAL})" if self.partial else self.label


# ----------------------------------------------------------------------------------- where

def cache_root() -> Path:
    """`<cache_dir>/blender-forge/vanilla-peers` from the workspace's `workspace.local.json`,
    else `vanilla-peers` under the Forge store's `cache`."""
    value, _ = paths._local("cache_dir")
    if value:
        return Path(value) / "blender-forge" / "vanilla-peers"
    try:
        return paths.store() / "cache" / "vanilla-peers"
    except paths.StoreUnset as exc:
        raise Unavailable(str(exc)) from None


def game_version(data: Path) -> str | None:
    """The game's version, from its `data/base/info.json`; None when that cannot be read."""
    try:
        return json.loads((Path(data) / "base" / "info.json").read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError):
        return None


def game_exe(data: Path) -> Path | None:
    """The executable of the game whose `data` folder this is."""
    exe = Path(data).parent / "bin" / "x64" / "factorio.exe"
    return exe if exe.is_file() else None


def entry_name(entity: str, direction: str = "north") -> str:
    """A capture's cache folder: the entity's name, with `.<direction>` unless it faces north."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", entity) or entity.startswith("."):
        raise ValueError(f"not an entity name: {entity!r}")
    return entity if direction == "north" else f"{entity}.{direction}"


def _capture_tool():
    """`scripts/ingame/vanilla_capture.py`, loaded by path: only a cache miss needs the game. An
    engine without it, as the published plugin is, raises `Unavailable`."""
    path = paths.REPO / "scripts" / "ingame" / "vanilla_capture.py"
    if not path.is_file():
        raise Unavailable(f"no capture tool at {path}")
    spec = importlib.util.spec_from_file_location("forge_vanilla_capture", path)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except (Exception, SystemExit) as exc:
        raise Unavailable(f"the capture tool did not load: {exc}") from None
    return module


def _atomic_dir(target: Path, fill) -> None:
    """Fill a fresh folder beside `target` and rename it into place; a concurrent writer that got
    there first wins, and its folder is kept."""
    target.parent.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix=f".{target.name}.", dir=target.parent))
    try:
        fill(scratch)
        try:
            os.rename(scratch, target)
        except OSError:
            if not target.exists():
                raise
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


# ---------------------------------------------------------------------------- the index

def relative(filename: str) -> str | None:
    """`__base__/graphics/x.png` as the data-relative `base/graphics/x.png`."""
    m = re.fullmatch(r"__([^_/][^/]*?)__/(.+)", filename)
    return f"{m[1]}/{m[2]}" if m else None


def _files(node, keys=()):
    """Every `.png` string in a prototype with the key path that leads to it."""
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _files(v, keys + (str(k),))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _files(v, keys + (str(i),))
    elif isinstance(node, str) and node.endswith(".png"):
        yield keys, node


def build_index(dumps: list[tuple[list[str], dict]], version: str) -> dict:
    """The sprite-to-entity index from `--dump-data` dumps, each `(mods enabled, data.raw)`, base
    first. An entity is a prototype with a collision or selection box; it records its type and the
    mods of the first dump defining it. Each sprite records the entities that draw it, outside
    `SKIPPED_KEYS`, with the directions named on the key paths that reach it."""
    entities: dict[str, dict] = {}
    sprites: dict[str, dict[str, set]] = {}
    for mods, raw in dumps:
        for kind, prototypes in raw.items():
            if not isinstance(prototypes, dict):
                continue
            for name, proto in prototypes.items():
                if not isinstance(proto, dict) or not ({"collision_box", "selection_box"} & set(proto)):
                    continue
                entities.setdefault(name, {"type": kind, "mods": list(mods)})
                for keys, filename in _files(proto):
                    if any(skip in key.lower() for key in keys for skip in SKIPPED_KEYS):
                        continue
                    rel = relative(filename)
                    if rel:
                        sprites.setdefault(rel, {}).setdefault(name, set()).update(
                            k for k in keys if k in DIRECTIONS)
    return {"schema": SCHEMA, "game_version": version, "entities": entities,
            "sprites": {rel: {n: sorted(d) for n, d in owners.items()} for rel, owners in sorted(sprites.items())}}


def load_index(data: Path, build: bool = True) -> dict:
    """The cached index for the game at `data`, built from two `--dump-data` runs, base alone
    and Space Age, when it is missing and `build` allows. Raises `Unavailable`."""
    version = game_version(data)
    if not version:
        raise Unavailable(f"the game's version is unknown: no {Path(data) / 'base' / 'info.json'}")
    path = cache_root() / version / INDEX
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    exe = game_exe(data)
    if not build or exe is None:
        raise Unavailable(f"no cached sprite index for {version} and no game to build it" if exe is None
                          else f"no cached sprite index for {version}")
    tool = _capture_tool()
    dumps = []
    with tempfile.TemporaryDirectory(prefix="forge-vanilla-dump-") as scratch:
        for mods in MOD_SETS:
            out = Path(scratch) / "-".join(mods)
            out.mkdir()
            try:
                dumped, enabled = tool.dump([m for m in mods if m != "base"], out, exe)
            except (Exception, SystemExit) as exc:
                raise Unavailable(f"the prototype dump failed: {exc}") from None
            dumps.append((enabled, json.loads(dumped.read_text(encoding="utf-8"))))
    index = build_index(dumps, version)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f".{os.getpid()}.tmp")
    temporary.write_text(json.dumps(index, sort_keys=True), encoding="utf-8")
    temporary.replace(path)
    return index


# ---------------------------------------------------------------------------- resolving

def _slug(text: str) -> str:
    return "-" + re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") + "-"


def resolve(row: dict, index: dict) -> dict:
    """`{"entity", "direction", "mapped_by", "owners"}` for a `vanilla_peers` row.

    A row's `entity` is used as named. A `sprite` maps to the one entity the index says draws it;
    among several, to the one the row's `label` names (the longest name when several do), else
    the one named like the sprite's folder. A sprite no entity draws, such as a file a later game
    version removed, maps to the nearest folder above it that is named like an entity. The
    direction is the row's `direction`, else the one the sprite is drawn for, else north. Raises
    `Unavailable` when no single entity is found."""
    entities = index["entities"]
    direction = row.get("direction")
    if direction is not None and direction not in DIRECTIONS:
        raise ValueError(f"vanilla peer direction must be one of {list(DIRECTIONS)}")
    if row.get("entity"):
        name = row["entity"]
        if name not in entities:
            raise Unavailable(f"the game defines no entity {name!r}")
        return {"entity": name, "direction": direction or "north", "mapped_by": "row", "owners": [name]}
    sprite = PurePosixPath(str(row.get("sprite", "")).replace("\\", "/"))
    owners = index["sprites"].get(sprite.as_posix(), {})
    names = sorted(owners)
    parts = sprite.parts[:-1]
    # The folders below `graphics/entity`, nearest first.
    folders = list(reversed(parts[parts.index("entity") + 1:])) if "entity" in parts else []
    chosen, how = None, "sprite"
    if len(names) == 1:
        chosen = names[0]
    elif names:
        label = _slug(row.get("label", ""))
        named = sorted((n for n in names if f"-{n}-" in label), key=len, reverse=True)
        if len(named) == 1 or (named and len(named[0]) > len(named[1])):
            chosen = named[0]
        if chosen is None and folders and folders[0] in names:
            chosen = folders[0]
        if chosen is None:
            raise Unavailable(f"{sprite} is drawn by {len(names)} entities ({', '.join(names[:6])}); "
                              "name one as the row's entity")
    else:
        chosen = next((f for f in folders if f in entities), None)
        how = "folder"
        if chosen is None:
            raise Unavailable(f"no entity draws {sprite}")
    drawn = owners.get(chosen, [])
    return {"entity": chosen, "direction": direction or (drawn[0] if len(drawn) == 1 else "north"),
            "mapped_by": how, "owners": names}


# ------------------------------------------------------------------------------- matting

def _rgb(path) -> np.ndarray:
    import numpy as np
    with Image.open(path) as image:
        return np.asarray(image.convert("RGB"), dtype=np.float64) / 255.0


def matte(bare_light, bare_dark, on_light, on_dark) -> tuple[np.ndarray, dict]:
    """The entity with its shadow as straight RGBA, from the same frame shot bare and with the
    entity, each on light and on dark ground. Over ground `G` the game draws `F + (1 - a) G`, with
    `F` the entity's premultiplied colour, so the two grounds give `1 - a` per pixel by least
    squares over the channels, and `F` from either shot. The stats are the matte's worst
    residual and the ground's least contrast, in 0..255 levels and squared 0..1 RGB."""
    import numpy as np
    a, b, la, lb = (np.asarray(x, dtype=np.float64) for x in (bare_light, bare_dark, on_light, on_dark))
    ground = a - b
    shot = la - lb
    contrast = (ground ** 2).sum(-1)
    safe = np.where(contrast > 1e-9, contrast, 1.0)
    clear = np.clip((shot * ground).sum(-1) / safe, 0.0, 1.0)
    clear = np.where(contrast > 1e-9, clear, 0.0)
    alpha = 1.0 - clear
    alpha[alpha < 0.5 / 255] = 0.0
    premultiplied = np.clip((lb - clear[..., None] * b + la - clear[..., None] * a) / 2, 0.0, 1.0)
    colour = np.where(alpha[..., None] > 0, premultiplied / np.maximum(alpha[..., None], 1e-9), 0.0)
    residual = np.abs(shot - clear[..., None] * ground)
    rgba = np.dstack([np.clip(colour, 0, 1), alpha])
    stats = {"residual_max": round(float(residual.max()) * 255, 2),
             "residual_mean": round(float(residual[alpha > 0].mean()) * 255 if (alpha > 0).any() else 0.0, 3),
             "ground_contrast_min": round(float(contrast.min()), 4)}
    return (rgba * 255 + 0.5).astype(np.uint8), stats


def _clipped(alpha: np.ndarray) -> list[str]:
    sides = {"north": alpha[0], "south": alpha[-1], "west": alpha[:, 0], "east": alpha[:, -1]}
    return [side for side, edge in sides.items() if (edge > 0).any()]


def _matted(row: dict, px: int) -> tuple[Image.Image, list[float], dict, list[str]]:
    """One density of a capture row: the image cropped to the entity and its shadow, the entity
    origin in it, the matte's stats and the frame edges it touches."""
    shots = row["shots"][str(px)]
    rgba, stats = matte(*(_rgb(shots[n]) for n in ("bg-light", "bg-dark", "on-light", "on-dark")))
    if stats["ground_contrast_min"] < CONTRAST_MIN:
        raise Unavailable(f"the grounds differ too little to matte {row['entity']} "
                          f"({stats['ground_contrast_min']} < {CONTRAST_MIN})")
    box = Image.fromarray(rgba[..., 3]).getbbox()
    if box is None:
        raise Unavailable(f"the capture of {row['entity']} shows nothing")
    left, top = row["frame"][:2]
    origin = [(row["position"][0] - left) * px - box[0], (row["position"][1] - top) * px - box[1]]
    return Image.fromarray(rgba, "RGBA").crop(box), [float(v) for v in origin], stats, _clipped(rgba[..., 3])


def store(row: dict, version: str, when: str | None = None) -> dict:
    """Matte one `vanilla_capture.capture` row and cache it: `entity.png` at game size and
    `entity-64.png` at `DENSE_PX`, each cropped to the entity and its shadow, the shots, and
    `capture.json`. Returns the record."""
    image, origin, stats, clipped = _matted(row, TILE_PX)
    dense, dense_origin, dense_stats, _ = _matted(row, DENSE_PX)
    record = {"schema": SCHEMA, "entity": row["entity"], "direction": row["direction"],
              "game_version": version, "mods": row["mods"],
              "captured": when or datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "footprint": [int(v) for v in row["tiles"]], "origin": origin, "tile_px": TILE_PX,
              "electric": bool(row.get("electric")), "fuel": row.get("fuel"), "clipped": clipped,
              "matte": stats, "dense": {"tile_px": DENSE_PX, "origin": dense_origin, "matte": dense_stats}}

    def fill(folder: Path) -> None:
        image.save(folder / IMAGE)
        dense.save(folder / DENSE_IMAGE)
        for px, shots in row["shots"].items():
            (folder / "shots" / px).mkdir(parents=True)
            for name, path in shots.items():
                shutil.copyfile(path, folder / "shots" / px / f"{name}.png")
        record["sha256"] = digest(folder / IMAGE)
        record["dense"]["sha256"] = digest(folder / DENSE_IMAGE)
        (folder / RECORD).write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    target = cache_root() / version / entry_name(row["entity"], row["direction"])
    if target.exists() and cached(version, row["entity"], row["direction"]) is None:
        shutil.rmtree(target)  # an incomplete or older-schema entry
    _atomic_dir(target, fill)
    return record


def cached(version: str, entity: str, direction: str = "north") -> tuple[dict, Path] | None:
    """A complete cached capture of this schema: its record and game-size image path, else None."""
    folder = cache_root() / version / entry_name(entity, direction)
    if not all((folder / name).is_file() for name in (RECORD, IMAGE, DENSE_IMAGE)):
        return None
    record = json.loads((folder / RECORD).read_text(encoding="utf-8"))
    return (record, folder / IMAGE) if record.get("schema") == SCHEMA else None


def capture(wanted: list[dict], data: Path, index: dict) -> dict[tuple[str, str], dict | str]:
    """Capture each `{"entity", "direction"}` not cached yet, one game per mod set. Returns, by
    `(entity, direction)`, the record or why the capture failed."""
    version = game_version(data)
    exe = game_exe(data)
    results: dict[tuple[str, str], dict | str] = {}
    groups: dict[tuple, list[dict]] = {}
    for job in wanted:
        key = (job["entity"], job["direction"])
        if key in results or any(key == (j["entity"], j["direction"]) for g in groups.values() for j in g):
            continue
        if cached(version, *key):
            results[key] = cached(version, *key)[0]
            continue
        mods = tuple(index["entities"][job["entity"]]["mods"])
        groups.setdefault(mods, []).append(job)
    try:
        if groups and exe is None:
            raise Unavailable(f"no game beside {data}")
        tool = _capture_tool() if groups else None
    except Unavailable as exc:
        return {**results, **{(j["entity"], j["direction"]): str(exc) for jobs in groups.values() for j in jobs}}
    for mods, jobs in groups.items():
        scratch = Path(tempfile.mkdtemp(prefix="forge-vanilla-capture-"))
        try:
            rows = tool.capture(jobs, [m for m in mods if m != "base"], scratch, exe)
            for row in rows:
                results[(row["entity"], row["direction"])] = store(row, version)
        except (Exception, SystemExit) as exc:  # a refused or failed launch leaves the peers partial
            for name in ("game", "frames"):
                shutil.rmtree(scratch / name, ignore_errors=True)
            reason = f"the capture failed: {exc} (logs in {scratch})"
            for job in jobs:
                results.setdefault((job["entity"], job["direction"]), reason)
            continue
        shutil.rmtree(scratch, ignore_errors=True)
    return results


# ----------------------------------------------------------------------------- the peers

def partial(row: dict, data: Path, reason: str) -> Peer:
    """The row's single sprite at game size, standing at its entity position, the frame centre
    minus the `shift` the row or the game's data states (`forge.vanilla_sprites`), marked partial.
    Raises when the row names no sprite or the sprite is missing."""
    from .composite import to_screen_at
    from .vanilla_sprites import sprite_shift
    label = row.get("label", row.get("sprite", "?"))
    if not row.get("sprite"):
        raise FileNotFoundError(f"vanilla peer {label}: {reason}, and the row names no sprite to fall back on")
    rel = Path(row["sprite"])
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError("vanilla sprite path must be relative to Factorio data")
    sprite = Path(data) / rel
    if not sprite.is_file():
        raise FileNotFoundError(f"selected vanilla art missing: {sprite} ({reason})")
    w, h = row["frame"]
    crop = tuple(row.get("crop", [0, 0, w, h]))
    if "shift" in row:
        shift, source = tuple(float(v) for v in row["shift"]), "review.json"
    else:
        shift, source = sprite_shift(Path(data), rel)
    scale = float(row["scale"])
    frame_w, frame_h = crop[2] - crop[0], crop[3] - crop[1]
    origin = (frame_w / 2 - shift[0] * TILE_PX / scale, frame_h / 2 - shift[1] * TILE_PX / scale)
    with Image.open(sprite) as sheet:
        art = sheet.convert("RGBA").crop(crop)
    image, at = to_screen_at(art, origin, scale)
    dense, dense_at = to_screen_at(art, origin, scale * DENSE_PX / TILE_PX)
    tiles = row.get("tiles")  # the board needs it; a richness row does not
    record = {"label": label, "partial": True, "partial_reason": reason, "sprite": rel.as_posix(),
              "sha256": digest(sprite), "crop": list(crop), "scale": row["scale"], "tiles": tiles,
              "shift": list(shift), "shift_source": source}
    return Peer(label, image, at, tuple(int(v) for v in tiles) if tiles else None, record,
                dense, dense_at)


def _whole(row: dict, resolved: dict, record: dict, image_path: Path) -> Peer:
    label = row.get("label", resolved["entity"])
    with Image.open(image_path) as image:
        image = image.convert("RGBA")
    with Image.open(image_path.parent / DENSE_IMAGE) as dense:
        dense = dense.convert("RGBA")
    out = {"label": label, "partial": False, "entity": resolved["entity"], "direction": resolved["direction"],
           "mapped_by": resolved["mapped_by"], "game_version": record["game_version"], "mods": record["mods"],
           "captured": record["captured"], "sha256": record["sha256"], "tiles": record["footprint"],
           "clipped": record["clipped"]}
    if row.get("sprite"):
        out["sprite"] = Path(row["sprite"]).as_posix()
    if len(resolved["owners"]) > 1:
        out["owners"] = resolved["owners"]
    return Peer(label, image, tuple(record["origin"]), tuple(record["footprint"]), out, dense,
                tuple(record["dense"]["origin"]))


def peers(rows: list[dict], data: Path, allow_capture: bool = True) -> list[Peer]:
    """Each row as a `Peer`: the whole entity from the cache, captured first when missing and
    `allow_capture`, else the row's sprite marked partial with the reason. Raises only for a row
    that has neither, as missing selected art always has."""
    reasons: dict[int, str] = {}
    resolved: dict[int, dict] = {}
    version = game_version(data)
    try:
        index = load_index(data, build=allow_capture)
    except Unavailable as exc:
        index, reasons = None, {i: str(exc) for i in range(len(rows))}
    if index is not None:
        for i, row in enumerate(rows):
            try:
                resolved[i] = resolve(row, index)
            except Unavailable as exc:
                reasons[i] = str(exc)
    found: dict[tuple[str, str], dict | str] = {}
    missing = []
    for i, r in resolved.items():
        hit = cached(version, r["entity"], r["direction"])
        if hit:
            found[(r["entity"], r["direction"])] = hit[0]
        else:
            missing.append(r)
    if missing:
        if allow_capture:
            found.update(capture(missing, data, index))
        else:
            found.update({(r["entity"], r["direction"]): "not captured yet" for r in missing})
    out = []
    for i, row in enumerate(rows):
        if i in resolved:
            r = resolved[i]
            result = found.get((r["entity"], r["direction"]))
            hit = cached(version, r["entity"], r["direction"]) if isinstance(result, dict) else None
            if hit:
                out.append(_whole(row, r, *hit))
                continue
            reasons[i] = f"{r['entity']}: {result}"
        out.append(partial(row, data, reasons[i]))
    return out


def body(image: Image.Image) -> Image.Image:
    """The entity without its shadow: pixels under `BODY_ALPHA` cleared, the rest opaque."""
    import numpy as np
    rgba = np.array(image.convert("RGBA"))
    keep = rgba[..., 3] >= BODY_ALPHA
    rgba[..., 3] = np.where(keep, 255, 0)
    rgba[~keep, :3] = 0
    return Image.fromarray(rgba, "RGBA")


def identity(rows: list[dict], data: Path | None) -> dict:
    """What a review target hashes for its peers, without reading the cache, so it does not
    change when a capture lands: the game's version, and each row with the bytes of the sprite it
    names when that file exists. A new game version, an edited row or a changed sprite changes
    it; the capture code is hashed with the pipeline files."""
    out = []
    for row in rows:
        entry = {"row": row}
        if row.get("sprite"):
            rel = Path(row["sprite"])
            if rel.is_absolute() or ".." in rel.parts:
                raise ValueError("vanilla sprite path must be relative to Factorio data")
            sprite = Path(data) / rel if data else None
            entry["sprite_sha256"] = digest(sprite) if sprite and sprite.is_file() else None
        out.append(entry)
    return {"game_version": game_version(data) if data else None, "peers": out}


# ---------------------------------------------------------------------------- warming up

def content_rows() -> list[dict]:
    """Every `vanilla_peers` row the content root's `review.json` files declare."""
    root = paths.content_root()
    rows = []
    for path in sorted(root.rglob("review.json")) if root else ():
        try:
            rows += json.loads(path.read_text(encoding="utf-8")).get("vanilla_peers", [])
        except (OSError, ValueError, AttributeError):
            continue
    return rows


def warm(rows: list[dict], data: Path) -> dict:
    """Capture every row's entity that is not cached yet, and report each row's outcome."""
    index = load_index(data)
    report = {"game_version": game_version(data), "cached": [], "captured": [], "unresolved": [], "failed": []}
    wanted, seen = [], set()
    for row in rows:
        try:
            r = resolve(row, index)
        except Unavailable as exc:
            entry = f"{row.get('label') or row.get('entity')}: {exc}"
            if entry not in report["unresolved"]:
                report["unresolved"].append(entry)
            continue
        key = (r["entity"], r["direction"])
        if key not in seen:
            seen.add(key)
            wanted.append(r)
    before = {k for k in seen if cached(report["game_version"], *k)}
    for key, result in capture(wanted, data, index).items():
        name = entry_name(*key)
        if isinstance(result, str):
            report["failed"].append(f"{name}: {result}")
        else:
            report["cached" if key in before else "captured"].append(name)
    return report
