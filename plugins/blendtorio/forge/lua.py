"""Emit the Factorio Lua wiring for a rendered entity.

Pure Python. The numbers come from forge.contract.geometry (and, for a rotated
vehicle, forge.rotated.frame_for), so the Lua that lands in the mod is derived
from the same math the camera was built from -- there is no second place for the
scale or shift to drift.
"""

from __future__ import annotations

from . import rotated as rotmod
from .contract import TILE_PX, EntitySpec, directional, entity_graphics, geometry, view_pictures
from .lights import is_tint
from .views import output_names


def _field(key: str, value: str, indent: str) -> str:
    # Column-align on `=` the way the mod's hand-written prototypes do.
    return f"{indent}{key:<15} = {value},"


def _speed(spec: EntitySpec, frames: int) -> str:
    """The `animation_speed` of a pass of `frames` frames. A pass sampled across the whole source
    loop runs slower by `frames / spec.frames` to keep the loop's time
    (`EntitySpec.runs_at_loop_time`)."""
    if not spec.runs_at_loop_time(frames):
        return str(spec.animation_speed)
    return f"{spec.speed_for(frames):.6g}"


def _layer(
    spec: EntitySpec,
    pass_name: str,
    filename: str,
    *,
    indent: str,
    draw_as: str | None = None,
    blend_mode: str | None = None,
    priority: str = "high",
    siblings: int = 1,
    packed: dict | None = None,
    direction: str | None = None,
) -> str:
    n = spec.frames_for(pass_name)
    if spec.group_colour_sprites and pass_name != "shadow":
        priority = "extra-high"
    # This pass's OWN frame (contract v3). A Factorio layer states its own
    # width, height and shift, which is exactly what lets the shadow ship in the
    # wide frame the sun needs while the body keeps its tight one -- and is what
    # vanilla does. Reading one build-wide geometry here would re-introduce the
    # clipped shadow at the last step, after the render had got it right.
    g = geometry(spec, pass_name, direction)
    key = pass_name
    layer = (packed or {}).get(key, {})
    if layer.get("split"):
        return _split_layers(spec, layer["split"], indent=indent, frames=n,
                             span=max(siblings, n), scale=g.scale, draw_as=draw_as,
                             blend_mode=blend_mode, priority=priority)
    width = int(layer.get("width", g.res_x))
    height = int(layer.get("height", g.res_y))
    shift = layer.get("shift_tiles", g.shift_tiles)
    line_length = int(layer.get("line_length", spec.line_length))
    inner = indent + "  "
    lines = [
        _field("filename",
               f'"{entity_graphics(spec, spec.entity_id)}/{filename}"', inner),
        _field("priority", f'"{priority}"', inner),
        _field("width", str(width), inner),
        _field("height", str(height), inner),
        _field("frame_count", str(n), inner),
    ]
    if n > 1:
        lines.append(_field("line_length", str(line_length), inner))
        lines.append(_field("animation_speed", _speed(spec, n), inner))
    elif siblings > 1:
        # Every layer of one animation has to run for the same number of
        # frames. A one-frame shadow beside a 36-frame body is the normal case
        # -- a spinning roll's shadow does not change enough to pay 36x for --
        # and `repeat_count` is how Factorio is told to hold it. Without it the
        # engine has a 1-frame layer in a 36-frame animation, which is a load
        # error, not a cosmetic one. Vanilla and the mod's own hand-written
        # crusher prototype both do this.
        lines.append(_field("repeat_count", str(siblings), inner))
        # The engine runs every layer at the first layer's speed (2.1.23
        # `Animation.layers`) and the held base comes first, so without its own
        # speed the default 1 runs the mechanism.
        lines.append(_field("animation_speed", str(spec.animation_speed), inner))
    lines.append(_field("scale", str(g.scale), inner))
    lines.append(
        _field(
            "shift",
            f"util.by_pixel({shift[0] * TILE_PX:.2f},"
            f" {shift[1] * TILE_PX:.2f})",
            inner,
        )
    )
    if blend_mode:
        lines.append(_field("blend_mode", f'"{blend_mode}"', inner))
    if draw_as:
        lines.append(_field(draw_as, "true", inner))
    body = "\n".join(lines)
    return f"{indent}{{\n{body}\n{indent}}},"


def _split_layers(spec: EntitySpec, split: dict, *, indent: str, frames: int,
                  span: int, scale: float, draw_as: str | None,
                  blend_mode: str | None, priority: str) -> str:
    """A split pass (forge.split): its held static frame, if it draws anything, then its tiles.

    Every layer states `animation_speed`: the engine runs a layered animation
    at its first layer's speed (2.1.23 `Animation.layers`), and the static
    layer comes first. A tile's `frame_sequence` replays its unique frames;
    the engine loads a frame referenced more than once only once.
    """
    inner = indent + "  "

    def table(file, width, height, timing, shift):
        lines = [
            _field("filename", f'"{entity_graphics(spec, spec.entity_id)}/{file}"', inner),
            _field("priority", f'"{priority}"', inner),
            _field("width", str(width), inner),
            _field("height", str(height), inner),
            *timing,
            _field("animation_speed", _speed(spec, frames), inner),
            _field("scale", str(scale), inner),
            _field("shift", f"util.by_pixel({shift[0] * TILE_PX:.2f}, {shift[1] * TILE_PX:.2f})", inner),
        ]
        if blend_mode:
            lines.append(_field("blend_mode", f'"{blend_mode}"', inner))
        if draw_as:
            lines.append(_field(draw_as, "true", inner))
        return f"{indent}{{\n" + "\n".join(lines) + f"\n{indent}}},"

    static = split["static"]
    out = []
    if static:
        out.append(table(static["file"], static["width"], static["height"],
                         [_field("frame_count", "1", inner), _field("repeat_count", str(span), inner)],
                         static["shift_tiles"]))
    for tile in split["tiles"]:
        timing = [_field("frame_count", str(tile["frame_count"]), inner)]
        if tile["frame_count"] > 1:
            timing.append(_field("line_length", str(tile["line_length"]), inner))
        if tile["frame_sequence"]:
            timing.append(_field("frame_sequence",
                                 "{ " + ", ".join(map(str, tile["frame_sequence"])) + " }", inner))
        if span > frames:
            timing.append(_field("repeat_count", str(span // frames), inner))
        out.append(table(tile["file"], tile["width"], tile["height"], timing, tile["shift_tiles"]))
    return "\n".join(out)


# The overlay passes: the ones the engine can draw either as a layer of the
# always-drawn animation or as a working_visualisations entry. One table rather
# than special cases, because glow and smoke differ only in which spec field
# names their file and in how they blend -- not in how the role is declared or
# read. A tint pass has no role field: only a working visualisation can take
# a recipe tint, so it is always working. Its file is its `TintPass`'s.
_ROLE_FIELD = {
    "mechanism": "mechanism_role",
    "glow": "glow_role",
    "smoke": "smoke_role",
}
_NAME_FIELD = {
    "mechanism": "mechanism_filename",
    "glow": "glow_filename",
    "smoke": "smoke_filename",
}


def _filename(spec: EntitySpec, pass_name: str) -> str:
    if is_tint(pass_name):
        return spec.tint(pass_name).file
    return getattr(spec, _NAME_FIELD[pass_name])


def _role(spec: EntitySpec, pass_name: str) -> str | None:
    """An overlay pass's declared role, or None if the build never renders it."""
    if pass_name not in spec.passes:
        return None
    if is_tint(pass_name):
        return "working"
    return getattr(spec, _ROLE_FIELD[pass_name])


def _is_layer(spec: EntitySpec, pass_name: str) -> bool:
    return _role(spec, pass_name) == "layer"


def _is_working(spec: EntitySpec, pass_name: str) -> bool:
    return _role(spec, pass_name) == "working"


def _working_passes(spec: EntitySpec) -> tuple[str, ...]:
    """Working overlays in draw order (`EntitySpec.draw_order`): mechanism, the lit
    tints, glow, the glow tints, then smoke. A lit tint is a surface, so it goes
    before the glow, under the light it adds."""
    return tuple(p for p in spec.draw_order()
                 if p not in ("base", "shadow") and _is_working(spec, p))


def _one_facing(packed: dict | None, directions) -> dict | None:
    """The packed metadata a one-facing build's layers read.

    The packer keys a declared facing's metadata by its name even when it is the
    only one, so a reader of the outer table finds no pass entry and falls back to
    the uncropped render frame against the cropped sheet."""
    if len(directions) == 1:
        return (packed or {}).get(directions[0], packed)
    return packed


def _present(packed: dict | None, pass_name: str) -> bool:
    return not bool((packed or {}).get(pass_name, {}).get("absent", False))


def _overlay_layer(spec: EntitySpec, pass_name: str,
                   direction: str | None, *, indent: str,
                   siblings: int = 1, packed: dict | None = None) -> str:
    """One overlay layer, carrying the blend its Factorio layer requires.

    The glow and a glow tint are additive and flagged `draw_as_glow`. Smoke,
    mechanism and a lit tint are NOT: each is an ordinary normal-blend layer
    sitting above the base, and `draw_as_glow` / `draw_as_shadow` are top-level
    booleans of which the engine accepts at most one -- so flagging smoke would
    be wrong twice over. A mechanism with `mechanism_glow` is the one normal-blend
    layer that carries `draw_as_glow`.
    """
    glow = spec.additive(pass_name)
    # `mechanism_glow` keeps the mechanism normal-blend and adds only the flag:
    # the engine draws it as a sprite first, then again as light.
    lit = glow or (pass_name == "mechanism" and spec.mechanism_glow)
    return _layer(
        spec, pass_name,
        directional(_filename(spec, pass_name), direction),
        indent=indent,
        draw_as="draw_as_glow" if lit else None,
        blend_mode="additive" if glow else None,
        priority="extra-high" if glow else "high",
        siblings=siblings,
        packed=packed,
        direction=direction,
    )


def _layers(spec: EntitySpec, direction: str | None,
            indent: str, packed: dict | None = None) -> list[str]:
    """The `layers = {...}` body: one entry per always-drawn pass."""
    # The longest layer sets how many frames the whole animation runs for, and
    # every shorter layer needs a repeat_count to match it.
    in_block = [p for p in ("base", "mechanism", "glow", "smoke", "shadow")
                if p in spec.passes
                and _present(packed, p)
                and (p in ("base", "shadow") or _is_layer(spec, p))]
    span = max([spec.frames_for(p) for p in in_block] or [1])
    inner = indent + "  "

    out = [f"{indent}layers = {{"]
    if "base" in spec.passes and _present(packed, "base"):
        out.append(_layer(spec, "base", directional("animation.png", direction),
                          indent=inner, siblings=span, packed=packed,
                          direction=direction))
    for pass_name in ("mechanism", "glow", "smoke"):
        if _is_layer(spec, pass_name) and _present(packed, pass_name):
            out.append(_overlay_layer(spec, pass_name, direction,
                                      indent=inner, siblings=span, packed=packed))
    if "shadow" in spec.passes and _present(packed, "shadow"):
        out.append(
            _layer(spec, "shadow", directional("shadow.png", direction),
                   indent=inner, draw_as="draw_as_shadow", siblings=span,
                   packed=packed, direction=direction)
        )
    out.append(f"{indent}}},")
    return out


def animation_block(spec: EntitySpec, var: str | None = None,
                    packed: dict | None = None) -> str:
    """A `layers = {...}` animation table for the always-drawn passes.

    A spec declaring MORE THAN ONE direction emits the four-key form instead --
    `{ north = {layers=...}, east = ... }` -- which is how the engine is told
    that a rotatable entity has real art for every facing. A bare `layers` table
    on an entity that HAS per-facing art is loaded as the SAME sprite for all
    four, which is the bug that path exists to fix: the fluid box turns and the
    picture does not.

    Zero or one direction both emit the bare form, because both are genuinely
    one picture. `Animation4Way` legally accepts a plain `Animation` and reuses
    it for every direction, so a single-view rotatable entity is expressed by
    emitting ONE animation -- not by repeating one facing's sheet under four
    keys, which would claim art that was never rendered. The difference between
    the two is only the filename: one declared facing still renders and packs
    as `animation-north.png`, so the Lua names that file.

    A facing that repeats another's picture (`view_pictures`) names that facing's files. All
    four keys stay, because an undefined direction falls back to north.
    """
    name = var or spec.id.replace("-", "_") + "_animation"
    directions = output_names(spec.views, spec.directions)

    if len(directions) < 2:
        only = directions[0] if directions else None
        return "\n".join([f"local {name} = {{"]
                         + _layers(spec, only, "  ", _one_facing(packed, directions))
                         + ["}"])

    out = [f"local {name} = {{"]
    pictures = view_pictures(spec)
    for direction in directions:
        out.append(f"  {direction} = {{")
        picture = pictures[direction]
        out += _layers(spec, picture, "    ", (packed or {}).get(picture, packed))
        out.append("  },")
    out.append("}")
    return "\n".join(out)


def working_visualisations_block(spec: EntitySpec, var: str | None = None,
                                 packed: dict | None = None) -> str:
    """A `working_visualisations` table: the overlays drawn only while running.

    This is the shape a firebox wants: the body never moves, so the base sprite
    is a single frame, and the fire animates on its own and goes out when the
    machine is idle.

    A build that also declares a working `smoke` pass gets a SECOND entry in the
    same table, after the glow's -- the cone kiln's vent puff, which starts and
    stops with the machine exactly as the fire does. The two are independent
    entries rather than two layers of one, so neither inherits the other's
    blend, light or frame count.

    Each tint pass is its own entry too, carrying `apply_recipe_tint`: the
    engine multiplies its greyscale sheet by the running recipe's
    `crafting_machine_tint` channel its `TintPass` names. A lit tint's entry
    comes before the glow's, a glow tint's after it.

    Spelled with the British "s" throughout, because `working_visualisations` is
    the prototype field's actual name.
    """
    working = _working_passes(spec)
    if not working:
        return ""
    name = var or spec.id.replace("-", "_") + "_working"
    directions = output_names(spec.views, spec.directions)

    # One declared facing is still ONE animation -- Animation4Way reuses it --
    # so only a build with real per-facing art emits `<direction>_animation`.
    if len(directions) > 1:
        keyed = [(f"{d}_animation", picture) for d, picture in view_pictures(spec).items()]
    else:
        keyed = [("animation", directions[0] if directions else None)]

    out = [f"local {name} = {{"]
    for pass_name in working:
        present = [
            (key, direction) for key, direction in keyed
            if _present((packed or {}).get(direction, packed), pass_name)
        ]
        if not present:
            continue
        out.append("  {")
        out.append(_field("fadeout", "true", "    "))
        if is_tint(pass_name):
            out.append(_field("apply_recipe_tint", f'"{spec.tint(pass_name).channel}"', "    "))
        # The runtime light belongs to the fire that justifies it. Smoke emits
        # no light, and the engine permits at most one of glow/shadow/light on
        # a sprite anyway.
        light = spec.glow_light if pass_name == "glow" else None
        if light is not None:
            r, gg, b = light.color
            dx, dy = light.shift
            shift = f"shift = {{ {dx}, {dy} }}, " if (dx, dy) != (0.0, 0.0) else ""
            out.append(
                _field(
                    "light",
                    f"{{ intensity = {light.intensity}, size = {light.size}, {shift}"
                    f"color = {{ r = {r}, g = {gg}, b = {b} }} }}",
                    "    ",
                )
            )
        for key, direction in present:
            branch = (packed or {}).get(direction, packed)
            out.append(f"    {key} =")
            if (branch or {}).get(pass_name, {}).get("split"):
                # A split pass is several layers of one animation.
                out += ["    {", "      layers =", "      {",
                        _overlay_layer(spec, pass_name, direction, indent="        ",
                                       packed=branch),
                        "      },", "    },"]
                continue
            out.append(_overlay_layer(spec, pass_name, direction,
                                      indent="    ", packed=branch))
        out.append("  },")
    out.append("}")
    return "\n".join(out)


def wiring(spec: EntitySpec, note: str = "", packed: dict | None = None) -> str:
    """The full graphics block under the spec's declared output policy."""
    w, d = spec.tiles
    directions = output_names(spec.views, spec.directions)
    header = [
        "-- Rendered by the Factorio sprite forge. Do not hand-tune these",
        "-- numbers: re-render instead, or the Lua and the camera disagree.",
        f"--   {w}x{d} tiles, model height {spec.model_height}, "
        f"tilt {spec.projection.tilt_deg} deg, {spec.projection.ppt} px/tile",
    ]
    for pass_name in spec.passes:
        gp = geometry(spec, pass_name)
        layer = (_one_facing(packed, directions) or {}).get(pass_name, {})
        header.append(
            f"--   {pass_name}: {spec.frames_for(pass_name)} frame(s), "
            f"frame {layer.get('width', gp.res_x)}x{layer.get('height', gp.res_y)} px"
        )
    if directions:
        header.append(f"--   facings: {', '.join(directions)} -- the model "
                      f"turns, the camera does not")
    if note:
        header.append(f"--   {note}")

    parts = [animation_block(spec, packed=packed)]
    if spec.lua_header_comments:
        parts.insert(0, "\n".join(header))
    working = working_visualisations_block(spec, packed=packed)
    if working:
        parts.append(working)
    return "\n\n".join(parts)
# ---------------------------------------------------------------------------
# The rotated class: two prototype shapes out of one render
# ---------------------------------------------------------------------------
#
# A reed boat's brief needed both, because one hull ships as two
# prototypes:
#
#   car          -> `animation`, a RotatedAnimation. Takes `stripes`, where
#                   each stripe states its OWN file dimensions -- which is what
#                   makes a partly-filled last page expressible.
#   cargo-wagon  -> `pictures.rotated`, a RotatedSprite. Takes `filenames` plus
#                   one `line_length`/`lines_per_file` for the whole list, which
#                   is the shape the Cargo Ships fleet ships.
#
# Both read the same derived frame, so the two prototypes cannot drift apart.
# Neither emits `apply_projection`: the engine default is true and true is what
# we want, since the sweep is N evenly spaced WORLD yaws.


def _rotated_layer_head(rspec: rotmod.RotatedSpec, f: rotmod.RotatedFrame,
                        indent: str, *, animated: bool) -> list[str]:
    """The fields a rotated layer carries. `animated` is NOT cosmetic.

    The two prototype shapes do not accept the same field set, and the engine
    rejects a prototype carrying one it does not know:

    * `priority`, `width`, `height`, `shift`, `scale` come from
      `SpriteParameters`, which both `RotatedSprite` and `RotatedAnimation`
      inherit, so both get them.
    * `direction_count` and `counterclockwise` are on both types in their own
      right.
    * **`max_advance` is an `AnimationParameters` field.** `RotatedAnimation`
      has it; `RotatedSprite` does not, so emitting it into `pictures.rotated`
      is a load-time validation failure, not a field the engine ignores. Hence
      the flag.
    """
    lines = [
        _field("priority", f'"{rspec.priority}"', indent),
        _field("width", str(f.res_x), indent),
        _field("height", str(f.res_y), indent),
        _field("direction_count", str(rspec.directions), indent),
        _field("shift",
               f"util.by_pixel({f.shift_tiles[0] * TILE_PX:.2f},"
               f" {f.shift_tiles[1] * TILE_PX:.2f})", indent),
        _field("scale", str(f.scale), indent),
    ]
    if animated:
        lines.append(_field("max_advance", str(rspec.max_advance), indent))
    if rspec.counterclockwise:
        # The sweep and the prototype have to agree on which way round the
        # frames run. Rendering counterclockwise and staying silent leaves the
        # engine reading every non-cardinal heading off the wrong frame -- and
        # the four cardinals still look right, which is what makes it survive a
        # contact sheet.
        lines.append(_field("counterclockwise", "true", indent))
    if f.pass_name == "shadow":
        lines.append(_field("draw_as_shadow", "true", indent))
    return lines


def _stripes(rspec: rotmod.RotatedSpec, f: rotmod.RotatedFrame,
             indent: str) -> list[str]:
    """A `stripes` list, one entry per file.

    `height_in_frames` is the rows in THAT file, not the layout's
    `lines_per_file` -- the last page carries only what is left over, and
    telling the engine otherwise points it at rows the PNG does not have.
    """
    lay = f.layout
    names = rspec.filenames(f.pass_name)
    inner = indent + "  "
    out = [f"{indent}stripes ="]
    out.append(f"{indent}{{")
    for i, name in enumerate(names):
        last = i == lay.file_count - 1
        rows = (lay.last_page_h // f.res_y) if last else lay.lines_per_file
        out += [
            f"{inner}{{",
            _field("filename",
                   f'"{entity_graphics(rspec, rspec.id)}/{name}"',
                   inner + "  "),
            _field("width_in_frames", str(lay.line_length), inner + "  "),
            _field("height_in_frames", str(rows), inner + "  "),
            f"{inner}}},",
        ]
    out.append(f"{indent}}},")
    return out


def _filenames(rspec: rotmod.RotatedSpec, f: rotmod.RotatedFrame,
               indent: str) -> list[str]:
    lay = f.layout
    inner = indent + "  "
    out = [f"{indent}filenames =", f"{indent}{{"]
    out += [f'{inner}"{entity_graphics(rspec, rspec.id)}/{name}",'
            for name in rspec.filenames(f.pass_name)]
    out.append(f"{indent}}},")
    out.append(_field("line_length", str(lay.line_length), indent))
    out.append(_field("lines_per_file", str(lay.lines_per_file), indent))
    return out


def _rotated_layers(rspec: rotmod.RotatedSpec, indent: str,
                    files: str) -> list[str]:
    """`files` picks the shape AND the field set -- the two go together.

    `stripes` is the RotatedAnimation form and `filenames` the RotatedSprite
    form, so the same flag that chooses how the pages are named is the one that
    decides whether `max_advance` is legal here.
    """
    animated = files == "stripes"
    inner = indent + "  "
    body = inner + "  "
    out = [f"{indent}layers = {{"]
    for name in rspec.passes:
        f = rotmod.frame_for(rspec, name)
        out.append(f"{inner}{{")
        out += _rotated_layer_head(rspec, f, body, animated=animated)
        out += (_stripes(rspec, f, body) if animated
                else _filenames(rspec, f, body))
        out.append(f"{inner}}},")
    out.append(f"{indent}}},")
    return out


def rotated_animation_block(rspec: rotmod.RotatedSpec,
                            var: str | None = None) -> str:
    """The `RotatedAnimation` a `car`-type prototype takes as `animation`."""
    name = var or rspec.id.replace("-", "_") + "_animation"
    return "\n".join([f"local {name} = {{"]
                     + _rotated_layers(rspec, "  ", "stripes")
                     + ["}"])


def rotated_pictures_block(rspec: rotmod.RotatedSpec,
                           var: str | None = None) -> str:
    """The `pictures` table a `cargo-wagon`-type prototype takes.

    `pictures.rotated` is a RotatedSprite, so the layers sit one level deeper
    than the car's -- `pictures = { rotated = { layers = {...} } }`.
    """
    name = var or rspec.id.replace("-", "_") + "_pictures"
    return "\n".join([f"local {name} = {{", "  rotated ="]
                     + ["  {"]
                     + _rotated_layers(rspec, "    ", "filenames")
                     + ["  },", "}"])


def rotated_sidecar(rspec: rotmod.RotatedSpec, pass_name: str) -> str:
    """The per-sheet metadata table, in the shape the fleet's sidecars carry.

    `cargo-ships-graphics` ships one of these per sheet (generated by
    `spritter`) and its prototypes read every number out of it rather than
    typing any. Emitting the same table is how a consumer wires our sheets
    without a single hand-typed size -- the fleet's own version of this repo's
    rule that `scale` and `shift` are derived.

    `shift` is written as source pixels over `ppt`, the way the fleet writes it
    over 64, so the number a reader sees is the offset they could measure on the
    PNG and the division to tiles is on the page.
    """
    f = rotmod.frame_for(rspec, pass_name)
    ppt = rspec.projection.ppt
    lay = f.layout
    return "\n".join([
        "-- Emitted by the Factorio sprite forge from the derived frame.",
        "-- Do not hand-tune: re-render instead, or the Lua and the camera",
        "-- disagree. Same shape as the Cargo Ships graphics sidecars.",
        "return {",
        f'  ["file_count"]     = {lay.file_count},',
        f'  ["height"]         = {f.res_y},',
        f'  ["line_length"]    = {lay.line_length},',
        f'  ["lines_per_file"] = {lay.lines_per_file},',
        f'  ["scale"]          = {f.scale},',
        f'  ["shift"]          = {{{f.shift_tiles[0] * ppt:.2f} / {ppt}, '
        f'{f.shift_tiles[1] * ppt:.2f} / {ppt}}},',
        f'  ["sprite_count"]   = {lay.sprite_count},',
        f'  ["width"]          = {f.res_x},',
        "}",
    ])


def rotated_wiring(rspec: rotmod.RotatedSpec, note: str = "",
                   motion: rotmod.Motion | None = None) -> str:
    """Both prototype shapes, with the derivation in a comment.

    One render, two emissions: the `car` form and the `cargo-wagon` form read
    the same frames, so the free-sailing hull and the rail-going one cannot
    disagree about where the boat sits. An animated spec emits its own two
    shapes instead (`animated_rotated_wiring`).
    """
    if rspec.is_animated():
        return animated_rotated_wiring(rspec, motion, note)
    w, d = rspec.hull_tiles
    header = [
        "-- Rendered by the Factorio sprite forge. Do not hand-tune these",
        "-- numbers: re-render instead, or the Lua and the camera disagree.",
        f"--   rotated: {rspec.directions} world yaws, "
        f"{'counter' if rspec.counterclockwise else ''}clockwise from north",
        f"--   hull {w}x{d} tiles, floor {rspec.model_floor}, height "
        f"{rspec.model_height}, tilt {rspec.projection.tilt_deg} deg, "
        f"{rspec.projection.ppt} px/tile",
        "--   ONE frame and ONE shift serve every direction: the frame is the",
        "--   envelope of the silhouette over all of them and the shift is that",
        "--   envelope's centre. A yaw that clips is an envelope bug.",
        "--   apply_projection is left at its default (true).",
    ]
    for name in rspec.passes:
        f = rotmod.frame_for(rspec, name)
        header.append(
            f"--   {name}: {f.res_x}x{f.res_y} px, {f.layout.file_count} "
            f"file(s), line_length {f.layout.line_length}, lines_per_file "
            f"{f.layout.lines_per_file}")
    if note:
        header.append(f"--   {note}")
    return "\n\n".join(["\n".join(header),
                        rotated_animation_block(rspec),
                        rotated_pictures_block(rspec)])


# ---------------------------------------------------------------------------
# An animated rotated spec: directions x time frames, two RotatedAnimation uses
# ---------------------------------------------------------------------------
#
# A walking animal ships as `unit.run_animation` and a driven one as
# `car.animation`; both are `RotatedAnimation`. `RotatedSprite` has no frames,
# so the `pictures.rotated` shape is not emitted. Both shapes read one stripe
# list (`rotated.stripe_layout`). They differ only in how the engine advances
# frames, and both advance them by distance travelled:
#
#   unit  frames_advanced = (distance_moved / distance_per_frame)
#                           * animation_speed               (UnitPrototype)
#   car   "Animation speed 1 means 1 frame per tile."       (CarPrototype)
#
# So the unit keeps animation_speed at its default 1 and takes the measured
# ground per frame as `distance_per_frame`, and the car takes its inverse as
# `animation_speed`. Either way the feet stay planted at any speed.


def _animated_stripes(rspec: rotmod.RotatedSpec, f: rotmod.RotatedFrame,
                      indent: str) -> list[str]:
    """One stripe per file, in the engine's frames-first order."""
    lay = f.layout
    names = rspec.filenames(f.pass_name)
    inner = indent + "  "
    out = [f"{indent}stripes =", f"{indent}{{"]
    for stripe in lay.stripes:
        out += [
            f"{inner}{{",
            _field("filename",
                   f'"{entity_graphics(rspec, rspec.id)}/'
                   f'{names[stripe.file_index]}"', inner + "  "),
            _field("width_in_frames", str(stripe.width_in_frames), inner + "  "),
            _field("height_in_frames", str(stripe.height_in_frames), inner + "  "),
            f"{inner}}},",
        ]
    out.append(f"{indent}}},")
    return out


def _animated_layers(rspec: rotmod.RotatedSpec, indent: str, *,
                     animation_speed: float | None) -> list[str]:
    """`animation_speed` None is the unit form: no speed and no `max_advance`,
    which the car form takes from the fleet value it already ships."""
    inner = indent + "  "
    body = inner + "  "
    out = [f"{indent}layers = {{"]
    for name in rspec.passes:
        f = rotmod.frame_for(rspec, name)
        out.append(f"{inner}{{")
        out += [
            _field("priority", f'"{rspec.priority}"', body),
            _field("width", str(f.res_x), body),
            _field("height", str(f.res_y), body),
            _field("frame_count", str(rspec.time_frames), body),
            _field("direction_count", str(rspec.directions), body),
            _field("shift",
                   f"util.by_pixel({f.shift_tiles[0] * TILE_PX:.2f},"
                   f" {f.shift_tiles[1] * TILE_PX:.2f})", body),
            _field("scale", str(f.scale), body),
        ]
        if animation_speed is not None:
            out.append(_field("animation_speed", f"{animation_speed:.6g}", body))
            out.append(_field("max_advance", str(rspec.max_advance), body))
        if rspec.counterclockwise:
            out.append(_field("counterclockwise", "true", body))
        if name == "shadow":
            out.append(_field("draw_as_shadow", "true", body))
        out += _animated_stripes(rspec, f, body)
        out.append(f"{inner}}},")
    out.append(f"{indent}}},")
    return out


def rotated_run_animation_block(rspec: rotmod.RotatedSpec, travel: float,
                                var: str | None = None) -> str:
    """`unit.run_animation` plus the `distance_per_frame` it is drawn for."""
    stem = rspec.id.replace("-", "_")
    name = var or stem + "_run_animation"
    return "\n".join([f"local {stem}_distance_per_frame = {travel:.6g}",
                      f"local {name} = {{"]
                     + _animated_layers(rspec, "  ", animation_speed=None)
                     + ["}"])


def rotated_car_animation_block(rspec: rotmod.RotatedSpec, travel: float,
                                var: str | None = None) -> str:
    """`car.animation`, advancing one frame per `travel` tiles."""
    name = var or rspec.id.replace("-", "_") + "_animation"
    return "\n".join([f"local {name} = {{"]
                     + _animated_layers(rspec, "  ", animation_speed=1.0 / travel)
                     + ["}"])


def animated_rotated_wiring(rspec: rotmod.RotatedSpec,
                            motion: rotmod.Motion | None = None,
                            note: str = "") -> str:
    """The unit and car shapes of an animated spec, with the derivation."""
    travel = rotmod.travel_per_frame(rspec, motion)
    if travel is None or travel <= 0:
        raise ValueError(
            f"{rspec.id}: animated wiring needs the ground one loop covers -- "
            f"declare cycle_travel_tiles, or render so the planted feet are "
            f"measured ({rotmod.MOTION})")
    w, d = rspec.hull_tiles
    stem = rspec.id.replace("-", "_")
    declared = rspec.cycle_travel_tiles is not None
    header = [
        "-- Rendered by the Factorio sprite forge. Do not hand-tune these",
        "-- numbers: re-render instead, or the Lua and the camera disagree.",
        f"--   rotated: {rspec.directions} world yaws, "
        f"{'counter' if rspec.counterclockwise else ''}clockwise from north, "
        f"{rspec.time_frames} frames each",
        f"--   hull {w}x{d} tiles, floor {rspec.model_floor}, height "
        f"{rspec.model_height}, tilt {rspec.projection.tilt_deg} deg, "
        f"{rspec.projection.ppt} px/tile",
        "--   ONE frame and ONE shift serve every direction and frame: the",
        "--   envelope of the hull box, which holds every pose.",
        f"--   ground per loop {travel * rspec.time_frames:.4f} tiles "
        f"({'declared' if declared else 'measured off the planted feet'}), "
        f"{travel:.4f} per frame",
    ]
    if declared and motion is not None and motion.cycle_travel is not None:
        header.append(f"--   measured ground per loop "
                      f"{motion.cycle_travel:.4f} tiles")
    header += [
        f"--   unit: run_animation = {stem}_run_animation and",
        f"--     distance_per_frame = {stem}_distance_per_frame;",
        f"--     one loop lasts {rspec.time_frames} * distance_per_frame / "
        f"movement_speed ticks.",
        f"--   car: animation = {stem}_animation; its animation_speed is",
        "--     frames per tile, 1 / distance_per_frame.",
        "--   apply_projection is left at its default (true). No RotatedSprite",
        "--   form: it carries no frames.",
    ]
    for name in rspec.passes:
        f = rotmod.frame_for(rspec, name)
        header.append(
            f"--   {name}: {f.res_x}x{f.res_y} px, {f.layout.file_count} "
            f"file(s) of stripes, rows directions, columns frames")
    if note:
        header.append(f"--   {note}")
    return "\n\n".join(["\n".join(header),
                        rotated_run_animation_block(rspec, travel),
                        rotated_car_animation_block(rspec, travel)])
