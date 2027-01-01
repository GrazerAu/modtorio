"""The single owner of Forge's numeric style data, and the packet compiler.

`BRIEF.md` § 4.2:

    "Move numerical palette/tier/tone targets into one machine-readable owner.
    Tools and generated human documentation read the same values. Do not
    hardcode tone values in `tone.py` while restating them in `STYLE.md`."

Each project's `<content>/<project>/style.json` owns that project's profile --
palette, tiers and tonal bands -- and the engine's `library/style/style.json`
owns the shared render fundamentals and the builds that are not mod art. This
module assembles and reads them. Before they existed, `scripts/tone.py` carried its own copy of the band and `STYLE.md`
carried the prose copy, and the duplication had already produced a documented
disagreement -- `tone.py`'s own docstring records that the prose was once wrong
about p95.

Two things the split fixes beyond the duplication:

* **`tone.py` measured every asset against one project's *building*
  band.** Another project's belt-class band exists, is
  measured off vanilla `transport-belt`, and sets a p95 **ceiling** of 130 where
  the building band wants a floor of 185 -- and no tool could see it. Measured
  on a shipped belt row, the wrong band inverted two of four
  verdicts: it passed a saturation of 0.592 against a range that should have
  capped it at 0.35, and failed a p95 of 118.5 that the belt band wants low.
* **A consumer profile can now go stale loudly.** A compiled packet records the
  profile's version and hash; when the profile moves underneath it, `check`
  reports `STYLE_PACKET_STALE` instead of the packet being used silently.

Stdlib only, like `forge.gates`, so either interpreter can read it.

## The packet is conditional context

`BRIEF.md` § 4.1: *"The style packet is conditional context, or it becomes the
new STYLE.md -- smaller but still injected everywhere."* Compile and load one
when the work creates a component, changes visible form, chooses materials,
changes wear or detail, or judges visual hierarchy. A purely technical repair --
normals, a broken Boolean, parenting, an animation driver, a refactor with
unchanged output -- needs identity only, and `identity()` returns exactly that.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

from . import paths

ROOT = Path(__file__).resolve().parents[1]
DATA = paths.style_data()

STALE = "STYLE_PACKET_STALE"

_CACHE: dict[str, Any] | None = None


def load(path: Path | None = None) -> dict:
    """The engine's style data with every project's profile under `consumers`.

    Cached; pass the engine file's path to bypass the cache in a test."""
    global _CACHE
    if path is not None:
        return assemble(path, paths.style_consumers())
    if _CACHE is None:
        _CACHE = assemble(DATA, paths.style_consumers())
    return _CACHE


def assemble(engine: Path, profiles: dict[str, Path]) -> dict:
    """The engine file's data with each `profiles` file under `consumers`, by project name."""
    data = json.loads(engine.read_text(encoding="utf-8"))
    if "consumers" in data:
        raise ValueError(f"{engine} holds consumers; each project's profile is "
                         f"<content>/<project>/style.json")
    data["consumers"] = {name: json.loads(profile.read_text(encoding="utf-8"))
                         for name, profile in sorted(profiles.items())}
    return data


def consumer_file(name: str) -> Path:
    """The file that owns consumer `name`'s profile."""
    found = paths.style_consumers()
    if name not in found:
        raise KeyError(f"no style profile for consumer {name!r}; known: {sorted(found)}")
    return found[name]


def fundamentals(data: dict | None = None) -> dict:
    return (data or load())["fundamentals"]


def consumers(data: dict | None = None) -> dict:
    return (data or load())["consumers"]


def consumer(name: str, data: dict | None = None) -> dict:
    known = consumers(data)
    if name not in known:
        raise KeyError(f"unknown consumer {name!r}; known: {sorted(known)}. A consumer's "
                       f"profile is <content>/<project>/style.json in the configured "
                       f"content root.")
    return known[name]


def library_required(name: str, data: dict | None = None) -> bool:
    """Whether consumer `name`'s builds must draw every material from its material library,
    `materials.library_required` in its style.json. Absent is false."""
    value = consumer(name, data).get("materials", {}).get("library_required", False)
    if not isinstance(value, bool):
        raise ValueError(f"{name} style.json materials.library_required must be true or false, "
                         f"not {value!r}")
    return value


def library_requirement(build: str, data: dict | None = None) -> tuple[bool, str | None]:
    """Whether `build`'s style requires its material library, and that style. A build no style
    claims, mod art or not, requires nothing."""
    try:
        name = consumer_of_build(build, data)
    except KeyError:  # NotAnAsset is one
        return False, None
    return library_required(name, data), name


class NotAnAsset(KeyError):
    """The build is deliberately not mod art, so it has no house style.

    Distinct from "I cannot tell which consumer this is", because the two want
    opposite responses: one is a gap in the owner to fill, the other is a build
    that must never be tone-checked. `calib_tank` is a ruler and
    `test_structure` is three boxes; giving either a profile so that a gate
    stops complaining would be measuring something never meant to pass.
    """


def non_asset_builds(data: dict | None = None) -> dict:
    return entries((data or load()).get("non_asset_builds", {}))


def _build_key(build: str) -> str:
    """A build id as the profiles list it: the module id (`calib_tank`) and the bundle id
    (`calib-tank`) name the same build."""
    return build.replace("-", "_")


def consumer_of_build(build: str, data: dict | None = None) -> str:
    """Which consumer a build belongs to.

    By prefix -- a profile whose `build_prefix` is `my_` claims `my_kiln` -- then
    by the profile's explicit `extra_builds` list, for the ones that predate the
    convention. Anything unrecognised raises rather than defaulting: guessing the
    consumer is how one project's belt gets judged against another project's
    building targets, which is the failure this module exists to stop.
    """
    key = _build_key(build)
    not_art = {_build_key(b): why for b, why in non_asset_builds(data).items()}
    if key in not_art:
        raise NotAnAsset(f"{build} is not mod art and has no house style: "
                         f"{not_art[key]}")
    for name, profile in consumers(data).items():
        if key.startswith(_build_key(profile["build_prefix"])):
            return name
        if key in {_build_key(b) for b in entries(profile.get("extra_builds", {}))}:
            return name
    prefixes = {p["build_prefix"]: n for n, p in consumers(data).items()}
    raise KeyError(
        f"cannot tell which consumer {build!r} belongs to. Known prefixes: "
        f"{prefixes}. Add it to that consumer's `extra_builds`, or to "
        f"`non_asset_builds` if it is not mod art -- do not let a tool pick a "
        f"default profile.")


def band(consumer_name: str, asset_class: str = "building",
         data: dict | None = None) -> dict:
    """The tonal band for one consumer's asset class.

    Raises for a class the consumer has not defined. That is deliberate: a
    project whose structures have no measured band yet and measuring it against the
    building band because one was reachable is worse than being told to go and
    sample vanilla.
    """
    profile = consumer(consumer_name, data)
    bands = profile.get("bands", {})
    if asset_class not in bands:
        raise KeyError(
            f"{profile['display_name']} has no measured band for asset class "
            f"{asset_class!r} (has: {sorted(bands)}). Sample it off vanilla and "
            f"add it to <content>/{consumer_name}/style.json -- do not borrow "
            f"another class's band.")
    return bands[asset_class]


CONTACT_SHADOW_KEYS = ("strength", "cut")


def item_contact_shadow(consumer_name: str, data: dict | None = None) -> dict | None:
    """Consumer `consumer_name`'s `bands.item.contact_shadow`, `{"strength", "cut"}`, which
    switches on the item class's contact shadow (`forge.item`). None when the consumer, its
    item band or the entry is absent, so another project's icons draw none. Raises ValueError
    for an entry that is not `strength` from 0 to 1 and `cut` an alpha from 0 to 255."""
    try:
        profile = consumer(consumer_name, data)
    except KeyError:
        return None
    value = profile.get("bands", {}).get("item", {}).get("contact_shadow")
    if value is None:
        return None
    where = f"{consumer_name} style.json bands.item.contact_shadow"
    if not isinstance(value, dict) or set(entries(value)) != set(CONTACT_SHADOW_KEYS):
        raise ValueError(f"{where} must be {{\"strength\": <0 to 1>, \"cut\": <alpha below 255>}}"
                         f", not {value!r}")
    for key, ok, wanted in (("strength", lambda v: 0.0 <= v <= 1.0, "from 0 to 1"),
                            ("cut", lambda v: 0.0 <= v < 255.0, "from 0 to below 255")):
        number = value[key]
        if isinstance(number, bool) or not isinstance(number, (int, float)) or not ok(number):
            raise ValueError(f"{where} {key} must be a number {wanted}, not {number!r}")
    return {"strength": float(value["strength"]), "cut": float(value["cut"])}


ITEM_GRADE_KEYS = ("exposure", "ao_strength", "occlusion", "sharpen", "blur_px", "studio")
ITEM_GRADE_LEGACY = ("parameters", "lights", "saturation", "levels")
"""Keys of the pre-D9: B item grade (`FORGE_Grade` inputs and the post-8-bit Overlay lights,
saturation and levels). The studio and Khronos view replaced them; a style.json that still holds
them loads, and the look records them as `ignored` until the project drops them."""


def item_grade(consumer_name: str, data: dict | None = None) -> dict | None:
    """Consumer `consumer_name`'s `bands.item.grade`: its tuning of the item class's D9: B look
    (`forge.scene.item_look`), which every item renders through whether or not it is set:

    - `exposure`, optional, the Khronos PBR Neutral exposure in EV (`ITEM_EXPOSURE`, 0.22),
      from -2 to 2;
    - `ao_strength`, optional, the AO curve's weight from 0 to 1 (0.45);
    - `occlusion`, optional, the AO pass's distance as a share of the subject's longest side,
      positive (0.12);
    - `sharpen`, optional, the interior unsharp mask's weight from 0 to 1 (0.90);
    - `blur_px`, optional, its Gaussian in still pixels, positive (4.5);
    - `studio`, optional, overrides of the studio's `ITEM_STUDIO_TUNABLE` values, each a
      number from 0.

    The legacy keys (`ITEM_GRADE_LEGACY`) are accepted and listed in `ignored`. None when the
    consumer, its item band or the entry is absent. Raises ValueError for a malformed entry."""
    from .scene import ITEM_STUDIO_TUNABLE

    try:
        profile = consumer(consumer_name, data)
    except KeyError:
        return None
    value = profile.get("bands", {}).get("item", {}).get("grade")
    if value is None:
        return None
    where = f"{consumer_name} style.json bands.item.grade"

    def number(v, name, ok=lambda v: True, wanted="finite"):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not ok(v):
            raise ValueError(f"{where} {name} must be a {wanted} number, not {v!r}")
        return float(v)

    if not isinstance(value, dict) \
            or not set(entries(value)) <= set(ITEM_GRADE_KEYS) | set(ITEM_GRADE_LEGACY):
        raise ValueError(f"{where} may hold {', '.join(ITEM_GRADE_KEYS)}, not {value!r}")
    checks = {"exposure": (lambda v: -2.0 <= v <= 2.0, "-2 to 2"),
              "ao_strength": (lambda v: 0.0 <= v <= 1.0, "0 to 1"),
              "occlusion": (lambda v: v > 0.0, "positive"),
              "sharpen": (lambda v: 0.0 <= v <= 1.0, "0 to 1"),
              "blur_px": (lambda v: v > 0.0, "positive")}
    out: dict = {key: number(value[key], key, *checks[key]) for key in checks if key in value}
    studio = value.get("studio")
    if studio is not None:
        if not isinstance(studio, dict) or set(entries(studio)) - set(ITEM_STUDIO_TUNABLE):
            raise ValueError(f"{where} studio may set {', '.join(ITEM_STUDIO_TUNABLE)}, "
                             f"not {studio!r}")
        out["studio"] = {k: number(v, f"studio {k}", lambda v: v >= 0.0, "non-negative")
                         for k, v in entries(studio).items()}
    ignored = sorted(key for key in ITEM_GRADE_LEGACY if key in value)
    if ignored:
        out["ignored"] = ignored
    return out


BUILDING_GRADE_KEYS = ("enabled", "preset", "distance", "parameters")
BUILDING_GRADE_PRESETS = ("body_ao", "khronos_ao")
KHRONOS_AO = "khronos_ao"
BLENDER_DEFAULT_OCCLUSION = 10.0
"""Blender's unchosen world occlusion distance in metres, which a grade never reads."""


def building_grade(consumer_name: str, data: dict | None = None) -> dict | None:
    """Consumer `consumer_name`'s `bands.building.grade`, which switches on a building class grade
    for the base pass of every build that does not pin its own compositor
    (`EntitySpec.source_compositor_passes` None):

    - `preset`: `body_ao`, the body grade (`forge.bl.look.BODY_AO_PRESET`), or `khronos_ao`, the
      D9: B standard: the base pass through Khronos PBR Neutral and the shared linear compositor
      (`forge.bl.grade.linear`, `forge.scene.BUILDING_KHRONOS`), the sun, fill and world as
      they are, and the shadow, glow and tint passes through `forge.scene.LINEAR_VIEW`;
    - `distance`, the AO pass's world occlusion distance in metres, positive and never
      Blender's default 10 m. A building's distance is fixed in metres, unlike an item's share of
      its subject, so contact darkening has one scale across footprints. Optional for
      `khronos_ao`, whose default is `BUILDING_KHRONOS_DISTANCE` (0.35);
    - `parameters`, optional: for `body_ao` `FORGE_Grade` inputs over the preset
      (`GRADE_PARAMETERS`), for `khronos_ao` any of `BUILDING_KHRONOS_TUNABLE`;
    - `enabled`, optional, true by default; false keeps the entry and leaves renders ungraded.

    None when the consumer, its building band, the entry or `enabled` is absent or off, so another
    project's buildings stay ungraded. Raises ValueError for a malformed entry."""
    from .scene import BUILDING_KHRONOS_DISTANCE, BUILDING_KHRONOS_TUNABLE, GRADE_PARAMETERS

    try:
        profile = consumer(consumer_name, data)
    except KeyError:
        return None
    value = profile.get("bands", {}).get("building", {}).get("grade")
    if value is None:
        return None
    where = f"{consumer_name} style.json bands.building.grade"
    khronos = isinstance(value, dict) and value.get("preset") == KHRONOS_AO
    needed = {"preset"} if khronos else {"preset", "distance"}
    if not isinstance(value, dict) or not set(entries(value)) <= set(BUILDING_GRADE_KEYS) \
            or not needed <= set(value):
        raise ValueError(f"{where} must hold `preset` and `distance` and optionally `parameters` "
                         f"and `enabled`, not {value!r}")
    enabled = value.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ValueError(f"{where} enabled must be true or false, not {enabled!r}")
    if value["preset"] not in BUILDING_GRADE_PRESETS:
        raise ValueError(f"{where} preset must be one of {', '.join(BUILDING_GRADE_PRESETS)}, "
                         f"not {value['preset']!r}")

    def number(v, name):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError(f"{where} {name} must be a finite number, not {v!r}")
        return float(v)

    distance = value.get("distance", BUILDING_KHRONOS_DISTANCE)
    if isinstance(distance, bool) or not isinstance(distance, (int, float)) \
            or not math.isfinite(distance) or distance <= 0 \
            or distance == BLENDER_DEFAULT_OCCLUSION:
        raise ValueError(f"{where} distance must be a positive number of metres other than "
                         f"Blender's default {BLENDER_DEFAULT_OCCLUSION:g}, not {distance!r}")
    names = BUILDING_KHRONOS_TUNABLE if khronos else tuple(dict(GRADE_PARAMETERS))
    parameters = value.get("parameters", {})
    if not isinstance(parameters, dict) or set(entries(parameters)) - set(names):
        what = "khronos_ao compositor inputs" if khronos else "FORGE_Grade inputs"
        raise ValueError(f"{where} parameters must name {what} ({', '.join(names)}), "
                         f"not {parameters!r}")
    if not enabled:
        return None
    return {"preset": value["preset"], "distance": float(distance),
            "parameters": {k: number(v, k) for k, v in entries(parameters).items()}}


def building_grade_for_spec(spec, build: str | None = None) -> dict | None:
    """Registered buildings use the chamber profile. Other specs retain their source
    compositor or the project grade when one is set.

    Single source of truth shared by `forge.bl.render`, `forge.workflow.render_fingerprint` and
    `forge.review_gate.target_identity` so rendering and hashes cannot disagree."""
    if getattr(spec, "chamber_lighting", False):
        from .scene import CHAMBER_GRADE
        return CHAMBER_GRADE
    if getattr(spec, "source_compositor_passes", None) is not None:
        return None
    build_id = build or getattr(spec, "id", None)
    if not build_id:
        return None
    from . import entities

    try:
        found = entities.find(build_id)
    except entities.UnknownBuild:
        return None
    project = getattr(found, "project", None)
    return None if project is None else building_grade(project)


# A band is the envelope of its vanilla rows rounded outward to these steps, so it is never
# re-fitted to the asset being worked on (scripts/vanilla_band.py measures the rows).
STEP = {"median": 5.0, "p5": 5.0, "p95": 5.0, "saturation": 0.05}
# Rows that are a ceiling only, rounded up to this step.
CEILING = {"hot_saturated": 0.01}

TEMPLATE = paths.library_dir() / "style" / "project-template.json"


def envelope(measured: list[dict]) -> dict:
    band = {}
    for key, step in STEP.items():
        values = [row[key] for row in measured]
        lo, hi = math.floor(min(values) / step) * step, math.ceil(max(values) / step) * step
        band[key] = [round(max(lo, 0.0), 2), round(hi, 2)]
    for key, step in CEILING.items():
        # The step count is rounded to nine decimals first, so float noise on an exact step
        # cannot add a step.
        steps = math.ceil(round(max(row[key] for row in measured) / step, 9))
        band[key] = [None, round(steps * step, 2)]
    return band


def scaffold_profile(project: str, build: str, template: Path = TEMPLATE) -> dict:
    """The style profile `forge new` writes for a project that has none: the project's own
    prefix, the new build claimed by name, and building and item bands at vanilla's tone."""
    from .style_scaffold import scaffold_profile as scaffold

    return scaffold(project, build, template)


def vanilla_reference(consumer_name: str, asset_class: str = "building",
                      data: dict | None = None) -> list[dict]:
    """The vanilla sprites a band was sampled from. Empty if none recorded."""
    profile = consumer(consumer_name, data)
    return profile.get("vanilla_reference", {}).get(asset_class, [])


def entries(mapping: dict) -> dict:
    """A data mapping without its `$comment` keys.

    The owner carries its rationale inline -- a number whose derivation lives in
    another file is a number that will drift from it -- so every walk over
    palette, tiers or bands has to skip the annotations. Doing it in one place
    rather than at each call site is why this is a function.
    """
    return {k: v for k, v in mapping.items() if not k.startswith("$")}


def tiers(consumer_name: str, data: dict | None = None) -> dict:
    return entries(consumer(consumer_name, data)["tiers"])


def palette(consumer_name: str, data: dict | None = None) -> dict:
    return entries(consumer(consumer_name, data)["palette"])


def building_finish(consumer_name: str, tier: str, data: dict | None = None) -> dict:
    """Resolve only this tier's surfaces. Paint does not accumulate like materials."""
    surfaces = entries(tiers(consumer_name, data)[tier].get("building_finish", {}))
    colours = palette(consumer_name, data)
    result = {}
    for role, key in surfaces.items():
        if key not in colours:
            raise ValueError(f"{consumer_name}/{tier}: unknown {role} colour {key!r}")
        rgb = colours[key]["linear_rgb"]
        if len(rgb) != 3 or not all(isinstance(c, (int, float)) and 0 <= c <= 1 for c in rgb):
            raise ValueError(f"{consumer_name}/{tier}: invalid linear RGB for {key!r}")
        result[role] = {"name": key, "linear_rgb": list(rgb)}
    return result


def asset_classes(consumer_name: str, data: dict | None = None) -> list[str]:
    return sorted(entries(consumer(consumer_name, data).get("bands", {})))


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def style_values(consumer_name: str, data: dict | None = None) -> dict:
    """Just the load-bearing style values of one profile — what a packet depends on.

    Deliberately narrower than the whole profile. An earlier version hashed the
    profile subtree entire, and adding a bookkeeping field (a list of builds that
    predate the naming convention) marked a packet `STYLE_PACKET_STALE` without a
    single style value having moved. That is the failure mode that kills a
    staleness check: a warning that fires on nothing trains whoever sees it to
    re-stamp the hash, and then it never catches the real change either.

    So this extracts the values and drops the prose. Included, because a packet's
    verdict depends on them:

    * every palette entry's `linear_rgb`;
    * every tier's `order`, `adds`, `forbidden`, building finish and `wall` recipe
      without the recipe's `note` and `source`;
    * every band's bounds, its `hot_saturated` ceiling where it has one, its
      height ratio, and each of its `parts` with its pass and bounds
      (`_band_values`);
    * `character`, `banned_as_primary`, and the primary-ingredient share, all of
      which are copied into a compiled packet.

    * the shared `fundamentals` values, because `view_transform` is copied into
      every packet and the rest govern how the band is measured.
    * each `construction_overrides` rule and value, because the construction check
      applies them; the key is absent when a profile has none, so existing packets
      keep their hash.

    Excluded, because changing them changes no verdict: `$comment`, `note`,
    `source`, `display_name`, `build_prefix`, `extra_builds`, `version`, a
    palette entry's `use`, a tier's `character`, and the `vanilla_reference`
    rows (those record what a band was sampled *from*; the band itself is
    hashed).
    """
    profile = consumer(consumer_name, data)
    shared = fundamentals(data)
    return {
        # Shared fundamentals are hashed too, because `compile_packet` copies
        # `view_transform` straight into every packet: without this, flipping
        # the whole repo to AgX would leave every packet reporting "Standard"
        # and still calling itself fresh.
        "fundamentals": {k: shared[k] for k in
                         ("view_transform", "sun_angular_diameter_deg",
                          "shadow_sun_angular_diameter_deg",
                          "render_px_per_tile", "shipped_px_per_tile")
                         if k in shared},
        **({"construction_overrides": sorted(
            ({"rule": o["rule"], "value": o["value"]}
             for o in profile["construction_overrides"]), key=lambda o: o["rule"])}
           if profile.get("construction_overrides") else {}),
        "character": profile.get("character"),
        "banned_as_primary": sorted(profile.get("banned_as_primary", [])),
        "primary_ingredient_surface_share":
            profile.get("primary_ingredient_surface_share"),
        "palette": {k: v["linear_rgb"]
                    for k, v in entries(profile.get("palette", {})).items()},
        "tiers": {k: {"order": v["order"],
                      "adds": v["adds"],
                      "forbidden": v.get("forbidden", []),
                      **({"building_finish": entries(v["building_finish"])}
                         if v.get("building_finish") else {}),
                      **({"wall": _wall_values(v["wall"])} if "wall" in v else {})}
                  for k, v in entries(profile.get("tiers", {})).items()},
        "bands": {cls: _band_values(band)
                  for cls, band in entries(profile.get("bands", {})).items()},
    }


BAND_VALUES = ("median", "p5", "p95", "saturation", "hot_saturated", "brightness", "contrast",
               "richness", "edge", "height_over_footprint", "overhang_tile_rows", "overhang_span")
"""A band's rows that `scripts/tone.py` prints a verdict for, and so a packet depends on."""


def _band_values(band: dict) -> dict:
    """A band's `BAND_VALUES`, and each of its `parts` with its pass and rows, without prose. A
    profile with no band carrying the newer rows or parts keeps its hash."""
    values = {key: band[key] for key in BAND_VALUES if key in band}
    if "parts" in band:
        values["parts"] = {name: {key: part[key] for key in ("pass", *BAND_VALUES) if key in part}
                           for name, part in entries(band["parts"]).items()}
    return values


WALL_PROSE = ("note", "source")
"""A tier `wall` block's citation and rationale: they change no albedo, edge or reveal."""


def _wall_values(wall: dict) -> dict:
    """A tier's `wall` recipe without its prose, so a citation can follow a moved brief."""
    return {k: v for k, v in entries(wall).items() if k not in WALL_PROSE}


def profile_hash(consumer_name: str, data: dict | None = None) -> str:
    """A stable digest of a profile's style values, ignoring key order.

    Covers the palette and the tier arc as well as the band: a packet that
    tracked only the band would go on looking fresh after a material was
    recoloured underneath it. See `style_values` for exactly what is in and out.
    """
    return hashlib.sha256(
        _canonical(style_values(consumer_name, data)).encode()).hexdigest()[:16]


def identity(build: str, data: dict | None = None) -> dict:
    """All a technical repair is allowed to need. No packet, no palette."""
    return {"consumer": consumer_of_build(build, data), "asset": build}


def compile_packet(build: str, *, tier: str | None = None,
                   asset_class: str = "building", brief: str | None = None,
                   reads: list[str] | None = None,
                   data: dict | None = None) -> dict:
    """Resolve fundamentals + consumer profile + tier + brief into one packet.

    `BRIEF.md` § 4.1. The packet carries the profile version and hash and the
    render-contract version, so it can be told it has gone stale.
    """
    from forge.contract import CONTRACT_VERSION

    name = consumer_of_build(build, data)
    profile = consumer(name, data)
    tier_table = tiers(name, data)
    if tier is not None and tier not in tier_table:
        raise KeyError(f"{profile['display_name']} has no tier {tier!r}; "
                       f"known: {sorted(tier_table)}")
    tier_entry = tier_table[tier] if tier else None
    materials: list[str] = []
    if tier_entry:
        # A tier is cumulative: everything the earlier tiers allow is still
        # allowed. `forbidden` narrows it, and it accumulates the same way --
        # a ban declared at bootstrap still applies at bootstrap even though
        # the arc moves on. An earlier version consulted only the REQUESTED
        # tier's `forbidden`, so a ban declared partway up silently stopped
        # applying one tier later.
        #
        # A later tier introducing a material overrides an earlier ban on it:
        # that is what "clockwork adds brass" means against bootstrap's "no
        # brass", and it is why bootstrap's ban is a real boundary rather than
        # a contradiction.
        banned_at: dict[str, int] = {}
        added_at: dict[str, int] = {}
        for other in sorted(tier_table.values(), key=lambda t: t["order"]):
            if other["order"] > tier_entry["order"]:
                continue
            for material in other["adds"]:
                added_at.setdefault(material, other["order"])
                materials.append(material)
            for material in other.get("forbidden", []):
                banned_at[material] = other["order"]
        materials = [
            m for m in dict.fromkeys(materials)
            if m not in banned_at or added_at.get(m, -1) >= banned_at[m]
        ]

    packet = {
        "schema": 1,
        "asset": build,
        "consumer": name,
        "consumer_display": profile["display_name"],
        "tier": tier,
        "asset_class": asset_class,
        "profile_version": profile["version"],
        "profile_hash": profile_hash(name, data),
        "render_contract_version": CONTRACT_VERSION,
        "character": profile["character"],
        "reads": reads or [],
        "materials": materials,
        "forbidden_materials": sorted(_banned_through(tier_table, tier_entry)),
        "unpainted_materials": sorted(
            m for m in materials if m not in palette(name, data)),
        "banned_as_primary": profile.get("banned_as_primary", []),
        "band": band(name, asset_class, data),
        "view_transform": fundamentals(data)["view_transform"],
        "brief": brief or "brief.md",
    }
    # The tier's per-surface wall recipe, verbatim, when the tier defines one.
    # Absent rather than null for a tier that has not been measured yet -- a
    # tool that checks `"wall" in packet` should not have to also check it is
    # not None.
    if tier_entry is not None and "wall" in tier_entry:
        packet["wall"] = tier_entry["wall"]
    if asset_class == "building" and tier_entry and tier_entry.get("building_finish"):
        packet["building_finish"] = building_finish(name, tier, data)
    return packet


def _banned_through(tier_table: dict, tier_entry: dict | None) -> set[str]:
    """Every material banned at or below this tier and not re-introduced since."""
    if tier_entry is None:
        return set()
    banned: dict[str, int] = {}
    added: dict[str, int] = {}
    for other in sorted(tier_table.values(), key=lambda t: t["order"]):
        if other["order"] > tier_entry["order"]:
            continue
        for material in other.get("forbidden", []):
            banned[material] = other["order"]
        for material in other["adds"]:
            added.setdefault(material, other["order"])
    return {m for m, order in banned.items() if added.get(m, -1) < order}


def unpainted_materials(consumer_name: str, data: dict | None = None) -> list[str]:
    """Tier materials that are FORM names with no palette entry yet.

    `gears`, `springs`, `riveted plate`, `pipework`, `gauges`, `granite`: the
    prose never assigned them a colour, because no build has reached those
    tiers. A caller that cannot find one in the palette is not looking at a bug,
    and a packet says which of its materials these are so nobody goes hunting.
    """
    known = palette(consumer_name, data)
    named = {m for tier in tiers(consumer_name, data).values()
             for m in tier["adds"]}
    return sorted(named - set(known))


def _bundle(build: str) -> Path | None:
    """The bundle of the registered build `build`, by id or module-style name."""
    from . import entities

    try:
        return entities.find(build).bundle
    except entities.UnknownBuild:
        return None


def packet_path(build: str) -> Path | None:
    """The bundle's `packet.json`; None for a build outside any bundle or not registered.

    `build` is module-style (`my_kiln`), the form consumer prefixes match, so the
    bundle comes from the build registry rather than a folder named `build`."""
    bundle = _bundle(build)
    return bundle / "packet.json" if bundle else None


def packet_builds() -> list[str]:
    """Every compiled packet once, by the module-style build name that reaches it.

    Each is a registered bundle's `packet.json`, found through the build index. Variant
    builds share their bundle's packet, which goes by its `asset`."""
    from . import entities

    found: dict[Path, str] = {}
    for build in sorted(entities.index().values(), key=lambda b: b.id):
        path = build.bundle / "packet.json" if build.bundle else None
        if path is None or path in found or not path.exists():
            continue
        asset = json.loads(path.read_text(encoding="utf-8")).get("asset")
        found[path] = (asset if asset and packet_path(asset) == path
                       else build.id.replace("-", "_"))
    return sorted(found.values())


def write_packet(packet: dict) -> Path:
    path = packet_path(packet["asset"])
    if path is None:
        raise paths.NoBundle(f"{packet['asset']} is in no bundle; a style packet is the "
                             "bundle's packet.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(packet, indent=2) + "\n", encoding="utf-8")
    return path


def read_packet(build: str) -> dict:
    path = packet_path(build)
    if path is None or not path.exists():
        raise FileNotFoundError(
            f"no style packet for {build!r}. Compile one with "
            f"`python scripts/style.py packet {build} --tier <tier>` -- but "
            f"only if the work touches visible form.")
    return json.loads(path.read_text(encoding="utf-8"))


def check_packet(build: str, data: dict | None = None) -> tuple[bool, str]:
    """`(fresh, message)`. A stale packet names what moved.

    `BRIEF.md` § 4.1: "When the authoritative profile changes, tooling reports
    STYLE_PACKET_STALE instead of silently using an old packet -- a compiled
    packet can go stale exactly as STYLE.md did."
    """
    from forge.contract import CONTRACT_VERSION

    packet = read_packet(build)
    name = packet["consumer"]
    profile = consumer(name, data)
    reasons = []
    if packet.get("profile_version") != profile["version"]:
        reasons.append(f"profile version {packet.get('profile_version')} -> "
                       f"{profile['version']}")
    current = profile_hash(name, data)
    if packet.get("profile_hash") != current:
        reasons.append(f"profile hash {packet.get('profile_hash')} -> {current}")
    if packet.get("render_contract_version") != CONTRACT_VERSION:
        reasons.append(f"render contract {packet.get('render_contract_version')} "
                       f"-> {CONTRACT_VERSION}")
    if reasons:
        return False, f"{STALE} {build}: " + "; ".join(reasons)
    return True, f"fresh {build}: profile {name} v{profile['version']} " \
                 f"({current}), render contract v{CONTRACT_VERSION}"
