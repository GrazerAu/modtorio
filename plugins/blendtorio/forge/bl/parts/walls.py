"""Wall ALBEDO authoring: a family colour taken to the value a surface ships at.

**Promoted on second use.** A mud-brick house and a retired procedural temple build's
`materials` modules each carried a private `_authored(rgb,
sink, warm)` with identical arithmetic, and both derived the same orientation
split out of a project palette — deck / face_sun / wall / shade / reveal.
Two builds sharing an implementation is the growth rule's trigger
(`skills/forge/references/model-briefs.md` § Reuse decision), so it lives here once.

**The measured numbers are NOT here.** They live in each consumer's
`<content>/<project>/style.json`, under its tier as a `wall` block, with the note and `source` fields
that say what they were measured off; `forge.style.compile_packet(build,
tier=...)` emits that block. This module is the arithmetic and the resolution
rule, nothing else — a sink value hardcoded in a parts module is a second owner
of a number style.json already owns.

**Why the split by ORIENTATION at all.**
`skills/forge/references/model-buildings.md` § Tone and brightness: a convex
matte mass has no contrast this rig can give it — the key reaches a +Z face at sin 35
degrees and a -Y face at nothing, and the fill closes most of the rest. So the
range lives in the material and the split is by which way a surface faces:

* `deck` — the genuinely +Z crest surfaces. The sprite's p95, authored flat.
* `face_sun` — the sunlit facade (and, where one extrusion carries both, its
  deck).
* `wall` — the blind body.
* `shade` — recesses the fill already lifts, so they are authored DOWN.
* `reveal` — the plug behind an opening; near black and absolute, never derived.

**Pure Python, no bpy at module scope**, the way `masonry`'s arithmetic half is:
`tests/test_walls.py` checks the authored values in system Python. Any
bpy-dependent material construction belongs inside a function body, never here.
"""

from __future__ import annotations

# Every orientation a `wall` block may name, in the order they are authored
# down from the crest. `reveal` is deliberately not one of them: it is an
# absolute colour beside the orientations, not a derivation of the family.
ORIENTATIONS = ("deck", "face_sun", "wall", "shade")


def authored(rgb, sink: float = 0.84, warm: float = 1.0) -> tuple:
    """A family colour taken to the value and saturation it is AUTHORED at.

    **The rendered albedo is not the family colour.** The families in
    `style.json`'s palette state what the mod's materials ARE; what a surface is
    authored at depends on the angle it presents to the key and on what the fill
    does to it. A mud-brick house's first render measured median 102.5
    against a 60-85 band and saturation 0.296 against 0.38-0.62 on the palette
    handed over unchanged — too pale and too grey at once, which is exactly the
    pair `skills/forge/references/model-buildings.md` § Tone and brightness predicts.

    `sink` takes luminance out; `warm` puts the saturation back at the new
    luminance, because the darks carry the saturation number and a dark authored
    neutral drags the whole sprite's down. Channels are pushed away from their
    own mean by `warm` first, then the whole thing is scaled by `sink`, and the
    result is clamped at zero.
    """
    r, g, b = rgb
    m = (r + g + b) / 3.0
    return tuple(max(0.0, sink * (m + warm * (c - m))) for c in (r, g, b))


def wall_albedos(wall_block: dict, palette: dict, overrides: dict | None = None) -> dict:
    """Resolve a tier's `wall` block into `orientation -> linear RGB`.

    `wall_block` is what `forge.style.compile_packet(..., tier=...)` puts under
    `"wall"`: an `orientations` mapping where each entry is either
    `{"family": ..., "sink": ..., "warm": ...}` — resolved through `authored`
    against the consumer's palette — or `{"color": [r, g, b]}`, taken verbatim
    because some surfaces are their own colour rather than a derivation (a
    limewash coat is not a shade of the mud under it). `reveal` comes through
    unchanged as a plain tuple.

    `palette` is `forge.style.palette(consumer)`: `name -> {"linear_rgb": [...]}`,
    or a bare `name -> rgb` mapping, both accepted.

    `overrides` is a SHALLOW per-build patch, merged into the matching
    orientation entry before it is resolved — `{"shade": {"sink": 0.38}}` is
    a per-build departure from the mud tier's measured 0.36 (a retired
    procedural build took it).
    A build that needs one states it at the call site so the difference from the
    tier is visible where it is taken, rather than by editing the tier.
    """
    out: dict[str, tuple] = {}
    patches = overrides or {}
    for name, entry in (wall_block.get("orientations") or {}).items():
        if name.startswith("$"):
            continue
        entry = {**entry, **patches.get(name, {})}
        if "color" in entry:
            out[name] = tuple(entry["color"])
            continue
        family = palette[entry["family"]]
        rgb = family["linear_rgb"] if isinstance(family, dict) else family
        out[name] = authored(rgb, sink=entry["sink"], warm=entry["warm"])
    if "reveal" in wall_block:
        out["reveal"] = tuple(wall_block["reveal"])
    return out
