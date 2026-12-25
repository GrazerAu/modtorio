"""Compose packed building layers with the same blend order as generated Lua."""

from __future__ import annotations

from math import ceil
from pathlib import Path
import json
import os
from typing import TYPE_CHECKING

from PIL import Image, ImageChops, ImageDraw

from .contract import ROBOT_FLIGHT_TILES, EntitySpec, geometry, yaw_for
from .sheet import ENGINE_SHADOW_STRENGTH, _over, _post, filename_for, post_mode, recipe_tinted
from .views import CARDINAL, effective_footprint, output_names, resolve

if TYPE_CHECKING:
    import numpy as np


GROUND = (86, 92, 74)
"""Muddy Nauvis green behind a context board, so nothing is judged on navy."""
GAME_TILE_PX = 32
"""Screen pixels per tile at game size."""
PLAYER_COLOUR = (0.869, 0.5, 0.130, 0.5)
"""The game's default player colour, `default_player_force_color` in
`core/prototypes/utility-constants.lua`."""


def runtime_tinted(mask: np.ndarray, below: np.ndarray, tint=PLAYER_COLOUR) -> np.ndarray:
    """An `apply_runtime_tint` layer `mask` drawn over an opaque `below`, both uint8 RGBA.

    The engine premultiplies a sprite on load, multiplies all four channels by the tint, which it
    reads as premultiplied too, and draws with the normal blend `Active_RGB + Background_RGB * (1 -
    Active_Alpha)` (2.1 prototype API, `BlendMode` and `Color`). So the colour term keeps the full
    tint RGB while the cover is the tint's alpha: `tint.rgb * m.rgb * m.a + below * (1 - m.a *
    tint.a)`. A player colour's alpha of 0.5 leaves half the ground showing and adds the mask's
    colour, brighter than `_over` of a straight-alpha layer, which would scale the colour by 0.5
    as well. `recipe_tinted` is the colour term's multiply."""
    import numpy as np
    tint = tuple(tint) + (1.0,) * (4 - len(tint))
    coloured = recipe_tinted(mask, tint[:3])[:, :, :3].astype(np.float32)
    cover = mask[:, :, 3:4].astype(np.float32) / 255.0
    rgb = coloured * cover + below[:, :, :3].astype(np.float32) * (1.0 - cover * tint[3])
    out = below.copy()
    out[:, :, :3] = np.rint(rgb).clip(0, 255).astype(np.uint8)
    return out


def order(spec: EntitySpec) -> tuple[str, ...]:
    """The build's layers in draw order: a lit tint is a surface, drawn under the glow's light
    (`EntitySpec.draw_order`)."""
    return spec.draw_order()


def to_screen(img: Image.Image, scale: float) -> Image.Image:
    """A sprite at the screen pixels the game draws it at: its size times its declared `scale`."""
    return img.resize((max(1, round(img.width * scale)),
                       max(1, round(img.height * scale))), Image.LANCZOS)


def to_screen_at(img: Image.Image, origin: tuple[float, float],
                 scale: float) -> tuple[Image.Image, tuple[float, float]]:
    """`img` at game size with its entity origin carried along: `(screen image, screen origin)`.

    When `1 / scale` is a whole number of source pixels, as at the contract's 64 px per tile, the
    image is first padded with transparent pixels so that its origin and size are whole multiples
    of it, and the origin lands on a whole screen pixel instead of being rounded half a pixel off
    the art it belongs to."""
    step = 1.0 / scale
    if abs(step - round(step)) < 1e-9 and round(step) > 1:
        n = round(step)
        ox, oy = origin
        left = (-round(ox)) % n if abs(ox - round(ox)) < 1e-6 else 0
        top = (-round(oy)) % n if abs(oy - round(oy)) < 1e-6 else 0
        width = img.width + left
        height = img.height + top
        padded = Image.new("RGBA", (width + (-width) % n, height + (-height) % n), (0, 0, 0, 0))
        padded.alpha_composite(img.convert("RGBA"), (left, top))
        img, origin = padded, (ox + left, oy + top)
    return to_screen(img, scale), (origin[0] * scale, origin[1] * scale)


def content_crop(img: Image.Image, origin: tuple[float, float]
                 ) -> tuple[Image.Image, tuple[float, float]]:
    """`img` cropped to its opaque pixels, with the entity origin moved to match."""
    box = img.getchannel("A").getbbox() if img.mode == "RGBA" else None
    if not box:
        return img, origin
    return img.crop(box), (origin[0] - box[0], origin[1] - box[1])


FOOTPRINT = (255, 90, 60, 220)
"""The tile footprint's outline on a context board."""


def board(panels, zoom=1, tile=GAME_TILE_PX):
    """A candidate beside its vanilla peers on the game's square tile grid, `tile` px a side:
    true game size by default, or 64 for the density the game draws its high-resolution sprites
    at one to one (`peers.png`).

    `panels` holds `(label, sprite at `tile` px a tile, (width, depth) footprint in tiles, (x, y)
    entity origin in the sprite's pixels)`. The game draws a sprite with its centre at the entity
    position plus its `shift`, so the origin is the frame centre minus the shift. Each panel's
    footprint sits on whole tiles of one shared grid with every south edge on one row, as
    neighbours placed side by side in the game would be. The footprint is outlined and its
    centre, the entity position, marked. `zoom` upscales the whole board nearest-neighbour, so
    the pixels judged stay the ones the game draws."""
    import numpy as np
    pad, label_h = 10, 16
    scratch = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    rows = []
    for label, sprite, footprint, origin in panels:
        w, d = footprint
        fw, fd = w * tile, d * tile
        # The footprint's north-west corner in the sprite's own pixels.
        rows.append((label, sprite, fw, fd, origin[0] - fw / 2, origin[1] - fd / 2))
    above = max(max(fy + fd, fd) for _, _, _, fd, _, fy in rows)
    south = tile * ceil((pad + above) / tile)
    below = max(max(sprite.height - (fy + fd), 0.0) for _, sprite, _, fd, _, fy in rows)
    label_y = south + ceil(below) + 4
    placed, cursor = [], float(pad)
    for label, sprite, fw, fd, fx, fy in rows:
        # The footprint's west edge on a tile line, every pixel of the panel right of the cursor.
        left = tile * ceil((cursor + max(fx, 0.0)) / tile)
        at = (round(left - fx), round(south - fd - fy))
        placed.append((label, sprite, at, (left, south - fd, left + fw, south)))
        cursor = max(at[0] + sprite.width, left + fw, left + scratch.textlength(label)) + pad
    width = ceil(cursor)
    height = label_y + label_h + pad
    grid = np.array(Image.new("RGBA", (width, height), GROUND + (255,)))
    grid[:, ::tile] = (grid[:, ::tile] * 0.88).astype(np.uint8)
    grid[::tile, :] = (grid[::tile, :] * 0.88).astype(np.uint8)
    image = Image.fromarray(grid)
    for _, sprite, at, _ in placed:
        image.alpha_composite(sprite, at)
    draw = ImageDraw.Draw(image, "RGBA")
    for label, _, _, (x0, y0, x1, y1) in placed:
        draw.rectangle((x0, y0, x1, y1), outline=FOOTPRINT, width=1)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        draw.line((cx - 3, cy, cx + 3, cy), fill=FOOTPRINT)
        draw.line((cx, cy - 3, cx, cy + 3), fill=FOOTPRINT)
        draw.text((x0, label_y), label, fill="white")
    return image.resize((width * zoom, height * zoom), Image.Resampling.NEAREST)


GRID_LINE = (69, 74, 59, 255)
"""A tile edge on the ground behind a placed sprite."""


def on_game_grid(subject: Image.Image, origin: tuple[float, float],
                 footprint: tuple[float, float], tile_px: float,
                 margin_tiles: float = 1.0) -> tuple[Image.Image, tuple[float, float]]:
    """`subject` on ground with the game's tile grid behind it: `(image, entity origin)`.

    The engine's tiles are square on screen, `tile_px` a side at the subject's own scale, and an
    entity's footprint is a block of whole tiles centred on its position. The grid's lines run
    along the footprint's edges, so an odd footprint centres on a tile and an even one on a tile
    corner. The canvas holds the subject and the whole footprint with `margin_tiles` round them."""
    w, d = footprint
    ox, oy = origin
    pad = tile_px * margin_tiles
    left = min(0.0, ox - w * tile_px / 2) - pad
    top = min(0.0, oy - d * tile_px / 2) - pad
    right = max(float(subject.width), ox + w * tile_px / 2) + pad
    bottom = max(float(subject.height), oy + d * tile_px / 2) + pad
    at = (round(-left), round(-top))
    image = Image.new("RGBA", (round(right - left), round(bottom - top)), GROUND + (255,))
    origin = (ox + at[0], oy + at[1])
    draw = ImageDraw.Draw(image)
    step = round(tile_px)
    for x in tile_lines(origin[0] - w * tile_px / 2, step, 0, image.width):
        draw.line((x, 0, x, image.height), fill=GRID_LINE, width=1)
    for y in tile_lines(origin[1] - d * tile_px / 2, step, 0, image.height):
        draw.line((0, y, image.width, y), fill=GRID_LINE, width=1)
    image.alpha_composite(subject, at)
    return image, origin


def outline_footprint(image: Image.Image, origin: tuple[float, float],
                      footprint: tuple[float, float], tile_px: float,
                      colour=(255, 196, 52, 235), width: int = 1) -> Image.Image:
    """`image` with the square tile footprint centred on `origin` outlined over it."""
    w, d = footprint
    x0, y0 = origin[0] - w * tile_px / 2, origin[1] - d * tile_px / 2
    draw = ImageDraw.Draw(image, "RGBA")
    draw.rectangle((round(x0), round(y0), round(x0 + w * tile_px), round(y0 + d * tile_px)),
                   outline=colour, width=width)
    return image


def _layout(spec: EntitySpec, out: Path, name: str,
            direction: str | None) -> dict:
    g = geometry(spec, name, direction)
    default = {"width": g.res_x, "height": g.res_y,
               "line_length": spec.line_length,
               "shift_tiles": list(g.shift_tiles)}
    raw = out / spec.id / direction if direction else out / spec.id
    if (raw / name / ".absent").is_file():
        default["absent"] = True
    for view in resolve(spec.views, spec.directions):
        if (view.factorio_key or view.name) == direction and name in view.absent_passes:
            default["absent"] = True
    try:
        data = json.loads((out / spec.id / "sheet-metadata.json").read_text())
    except (OSError, ValueError):
        return default
    if direction:
        data = data.get(direction, {})
    return {**default, **data.get(name, {})}


def _cell(spec: EntitySpec, out: Path, name: str, frame: int,
          direction: str | None, shadow_opacity: float = 1.0) -> Image.Image:
    import numpy as np
    layout = _layout(spec, out, name, direction)
    count = spec.frames_for(name)
    index = (frame * count // spec.frames if spec.runs_at_loop_time(count) else frame) % count
    row, col = divmod(index, int(layout["line_length"]))
    path = out / spec.id / filename_for(spec, name, direction)
    if not path.is_file():
        raw = out / spec.id
        if direction:
            raw /= direction
        with Image.open(raw / name / f"{index:04d}.png") as image:
            return Image.fromarray(_post(name, np.array(image.convert("RGBA")), shadow_opacity,
                                         post_mode(spec, name)), "RGBA")
    sheet = Image.open(path).convert("RGBA")
    w, h = int(layout["width"]), int(layout["height"])
    return sheet.crop((col*w, row*h, (col+1)*w, (row+1)*h))


def flight_offset(spec: EntitySpec, name: str) -> tuple[float, float]:
    """Render pixels the engine moves pass `name` off its shift: a flying entity's body layers
    `ROBOT_FLIGHT_TILES` up and its shadow as far east, a ground entity's nothing."""
    if not spec.flying:
        return 0.0, 0.0
    lift = ROBOT_FLIGHT_TILES * spec.projection.ppt
    return (lift, 0.0) if name == "shadow" else (0.0, -lift)


def _origin_box(spec: EntitySpec, out: Path, name: str,
                direction: str | None) -> tuple[float, float, float, float]:
    layout = _layout(spec, out, name, direction)
    fx, fy = flight_offset(spec, name)
    sx, sy = (value * spec.projection.ppt for value in layout["shift_tiles"])
    sx, sy = sx + fx, sy + fy
    w, h = int(layout["width"]), int(layout["height"])
    return sx-w/2, sy-h/2, sx+w/2, sy+h/2


def _frame_with_origin(
    spec: EntitySpec, out: Path, index: int = 0,
    direction: str | None = None, *, include_shadow: bool = True,
    include_working: bool = True,
    shadow_opacity: float = 1.0,
) -> tuple[Image.Image, tuple[float, float]]:
    """Return one composite plus its entity origin within the crop."""
    import numpy as np
    present = [
        name for name in order(spec)
        if name in spec.passes
        and (include_shadow or name != "shadow")
        and (include_working or name in ("shadow", "base"))
        and not _layout(spec, out, name, direction).get("absent", False)
    ]
    boxes = {name: _origin_box(spec, out, name, direction) for name in present}
    left = min(box[0] for box in boxes.values())
    top = min(box[1] for box in boxes.values())
    right = max(box[2] for box in boxes.values())
    bottom = max(box[3] for box in boxes.values())
    canvas = Image.new("RGBA", (round(right-left), round(bottom-top)), (0, 0, 0, 0))

    for name in present:
        layer = _cell(spec, out, name, index, direction, shadow_opacity)
        box = boxes[name]
        at = (round(box[0]-left), round(box[1]-top))
        tint = spec.tint(name)
        if tint is not None:
            layer = Image.fromarray(recipe_tinted(np.array(layer), tint.preview), "RGBA")
        if spec.additive(name):
            target = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
            target.alpha_composite(layer, at)
            cr, cg, cb, ca = canvas.split()
            lr, lg, lb, _ = target.split()
            canvas = Image.merge("RGBA", (
                ImageChops.add(cr, lr), ImageChops.add(cg, lg),
                ImageChops.add(cb, lb), ca,
            ))
        else:
            if name == "shadow":
                alpha = (np.array(layer.getchannel("A"), np.float32) * ENGINE_SHADOW_STRENGTH)
                layer.putalpha(Image.fromarray(alpha.round().astype(np.uint8), "L"))
            target = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
            target.alpha_composite(layer, at)
            canvas = Image.fromarray(
                _over(np.array(target), np.array(canvas)), "RGBA"
            )
    return canvas, (-left, -top)


def tile_lines(edge: float, step: int, start: int, stop: int) -> list[int]:
    """Grid-line positions in [start, stop) that include the footprint edge."""
    first = start + (round(edge) - start) % step
    return list(range(first, stop, step))


def frame(spec: EntitySpec, out: Path, index: int = 0,
          direction: str | None = None, *, include_shadow: bool = True,
          include_working: bool = True, shadow_opacity: float = 1.0) -> Image.Image:
    """One transparent composite in a shared entity-origin pixel space."""
    return _frame_with_origin(
        spec, out, index, direction, include_shadow=include_shadow,
        include_working=include_working,
        shadow_opacity=shadow_opacity,
    )[0]


def shipping_review(spec: EntitySpec, out: Path,
                    filename: str = "shipping-review.png") -> Path:
    """Compose packed idle and working sprites for all four shipping facings."""
    directions = output_names(spec.views, spec.directions)
    if tuple(directions) != CARDINAL:
        raise ValueError("shipping review requires north/east/south/west outputs")

    working_frame = max(spec.frames_for(name) for name in spec.passes) // 2
    rows = []
    for working in (False, True):
        rows.append([
            _frame_with_origin(
                spec, out, working_frame if working else 0, direction,
                include_shadow=True, include_working=working,
            )
            for direction in directions
        ])

    scale = 32.0 / spec.projection.ppt
    panels = [[(
        image.resize(
            (max(1, round(image.width * scale)),
             max(1, round(image.height * scale))), Image.Resampling.LANCZOS,
        ),
        (origin[0] * scale, origin[1] * scale),
    ) for image, origin in row] for row in rows]
    pad = 12
    left_extent = max(origin[0] for row in panels for _, origin in row)
    top_extent = max(origin[1] for row in panels for _, origin in row)
    right_extent = max(
        image.width - origin[0] for row in panels for image, origin in row
    )
    bottom_extent = max(
        image.height - origin[1] for row in panels for image, origin in row
    )
    origin_x = pad + round(left_extent)
    origin_y = pad + round(top_extent)
    panel_w = origin_x + round(right_extent) + pad
    panel_h = origin_y + round(bottom_extent) + pad
    label_h = 22
    title_h = 32
    canvas = Image.new(
        "RGB", (panel_w * 4, title_h + (panel_h + label_h) * 2),
        (39, 38, 42),
    )
    draw = ImageDraw.Draw(canvas)
    draw.text((10, 8),
              f"{spec.id} - packed shipping sprites at game scale",
              fill=(236, 232, 224))
    for row_index, row in enumerate(panels):
        for column, (direction, panel) in enumerate(zip(directions, row)):
            image, image_origin = panel
            x0 = column * panel_w
            y0 = title_h + row_index * (panel_h + label_h)
            # Every panel shares the exact entity origin.  This makes the tile
            # grid and highlighted footprint evidence of registration rather
            # than merely a backdrop behind independently centred crops.
            draw.rectangle((x0, y0, x0 + panel_w - 1, y0 + panel_h - 1),
                           fill=(104, 100, 92), outline=(71, 68, 65))
            grid_x = x0 + origin_x
            grid_y = y0 + origin_y
            tiles = effective_footprint(spec.tiles, yaw_for(direction))
            half_w = tiles[0] * 16
            half_h = tiles[1] * 16
            # Tile lines run along the footprint edges, so an odd footprint
            # centres on a tile and an even one on a tile corner.
            for x in tile_lines(grid_x - half_w, 32, x0, x0 + panel_w):
                draw.line((x, y0, x, y0 + panel_h), fill=(89, 86, 80))
            for y in tile_lines(grid_y - half_h, 32, y0, y0 + panel_h):
                draw.line((x0, y, x0 + panel_w, y), fill=(89, 86, 80))
            at = (round(grid_x - image_origin[0]),
                  round(grid_y - image_origin[1]))
            canvas.paste(image, at, image)
            draw.rectangle(
                (grid_x - half_w, grid_y - half_h,
                 grid_x + half_w, grid_y + half_h),
                outline=(212, 164, 72), width=1,
            )
            state = "working" if row_index else "idle"
            draw.text((x0 + 8, y0 + panel_h + 4),
                      f"{direction} - {state}", fill=(226, 222, 214))

    destination = out / spec.id / filename
    temporary = destination.with_name(f".{destination.name}.tmp.png")
    canvas.save(temporary, optimize=True)
    os.replace(temporary, destination)
    print(f"[review] packed cardinal idle/working -> {destination}")
    return destination
