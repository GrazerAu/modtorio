"""What every `run.py --stage` actually does, verified against the implementation.

`BRIEF.md` § 9 lists this as a correction to make during migration:

    | Stage behaviour scattered through prose | One authoritative stage table
    generated/verified against implementation; **preserve that `--stage
    geometry` does not build the scene if that is the implementation.** |

and § 11 makes the condition explicit: *"Render-stage semantics must be verified
against the current implementation before any generated stage table is
authoritative."*

So this table is not authoritative because it is written down. It is
authoritative because `tests/test_stages.py` parses `run.py`'s own dispatch and
fails if any row disagrees with it — whether a stage builds the scene, whether it
can fail, and whether every stage the CLI accepts appears here at all.

## The distinction that costs revisions

**`--stage geometry` does not build the scene.** It prints `describe(spec)` from
the spec alone, so the only asserts it reaches are the ones at *module scope* in
a build's `layout.py`. Every assert written beside geometry inside `build()` is
silent there. The cheap stage that actually builds is `--stage clearance`
(~2 s, no rig, no GPU), and that is the placement gate.

Reading `geometry` as "the geometry was checked" is the mistake this table
exists to stop.
"""

from __future__ import annotations

from dataclasses import dataclass

BUILDING = "building"
BELT = "belt"
STRUCTURE = "structure"
ROTATED = "rotated"
ITEM = "item"


@dataclass(frozen=True)
class Stage:
    name: str
    builds_scene: bool
    """Does it call `clean_scene()` and the build module's builder?"""

    can_fail: bool
    """Does a bad result stop the run?"""

    renders: bool
    asset_class: str
    what: str
    note: str = ""
    fails_via: str = ""
    """WHERE the failure comes from, because it is often not `run.py`.

    `clearance` raises in run.py's own branch; `digest`, `belt-geometry` and
    `structure-geometry` raise inside the code they call, so reading run.py's
    dispatch alone scores them as unable to fail. That is exactly what the
    verification test found when this table first claimed otherwise. Naming the
    mechanism is what keeps `can_fail` checkable rather than merely asserted.
    """


STAGES: tuple[Stage, ...] = (
    Stage("source", builds_scene=True, can_fail=True, renders=False,
          asset_class=BUILDING,
          what="Validates the declared source -- paths, pins and digests -- then loads "
               "each view and refuses one with a missing external dependency.",
          note="It renders nothing, so a missing source file or dependency fails before "
               "any GPU time is spent."),
    Stage("review-render", builds_scene=True, can_fail=True, renders=True,
          asset_class=BUILDING,
          fails_via="run.py raises SystemExit on a candidate outside the source root, a "
                    "changed digest or an external dependency; a failed required check "
                    "writes every view's results with render_skipped and exits nonzero",
          what="Loads a saved candidate .blend by digest, runs every measured review check "
               "on every view, writes review-checks.json, then, when all pass, captures "
               "evidence and renders only the review frames.",
          note="forge/review_flow.py runs it for a review; the candidate never replaces "
               "the master here."),
    Stage("geometry", builds_scene=False, can_fail=False, renders=False,
          asset_class=BUILDING,
          what="Prints the derived sheet numbers -- frame, sheet, scale, shift "
               "-- from the spec.",
          note="Does NOT build the scene. Only module-scope asserts in the "
               "build's layout.py are reached; every assert inside build() is "
               "silent. Read it for the numbers, run clearance for the check."),
    Stage("lua", builds_scene=False, can_fail=False, renders=False,
          asset_class=BUILDING,
          what="Prints the entity's wiring Lua from the spec.",
          note="Also does not build the scene."),
    Stage("clearance", builds_scene=True, can_fail=True, renders=False,
          fails_via="run.py raises SystemExit on a non-zero return from forge.bl.clearance.check",
          asset_class=BUILDING,
          what="Every pair of evaluated meshes, AABB-prefiltered then BVH face "
               "overlap, swept over the full relative-engagement cycle.",
          note="The cheap stage that actually BUILDS, ~2 s with no rig and no "
               "GPU. It is the placement gate. Enforces only on a build that "
               "declares CLEARANCE_ALLOW."),
    Stage("occlusion", builds_scene=True, can_fail=False, renders=False,
          asset_class=BUILDING,
          what="Casts the whole sprite and names the object behind every pixel.",
          note="Diagnostic, never a pass/fail -- run.py says so in as many "
               "words."),
    Stage("efficiency", builds_scene=True, can_fail=False, renders=False,
          asset_class=BUILDING,
          what="Evaluated triangle, mesh-object and material counts against "
               "budgets, plus duplicated meshes and equivalent node trees.",
          note="Exits 0 on a budget miss, so a caller that stops on a non-zero exit "
               "never stops here."),
    Stage("digest", builds_scene=True, can_fail=True, renders=False,
          fails_via="forge.bl.digest.report raises SystemExit on an empty scene; the gate compares two runs",
          asset_class=BUILDING,
          what="Fingerprints the evaluated geometry over a spread of frames "
               "plus the derived contract.",
          note="The clean-source acceptance gate's measurement. Fails on an "
               "empty scene, because two builds of nothing agree perfectly."),
    Stage("preview", builds_scene=True, can_fail=False, renders=True,
          asset_class=BUILDING,
          what="One cheap Cycles frame through the shipping rig.",
          note="Iterate here, or in the GUI. Not a shipping output."),
    Stage("turntable", builds_scene=True, can_fail=False, renders=True,
          asset_class=BUILDING,
          what="Four cheap views, the RIG swung 0/90/180/270 about Z.",
          note="Diagnostic, never a shipping asset. The composed contact sheet "
               "is written by scripts/turntable.py in system Python, because "
               "Blender's Python has no Pillow."),
    Stage("render", builds_scene=True, can_fail=True, renders=True,
          asset_class=BUILDING,
          what="The shipping sheets for every pass and direction, plus "
               "<store>/out/<id>/wiring.lua.",
          note="The default stage. It refuses a spec the sheet cannot hold "
               "BEFORE spending the render, which is why an unbuildable sheet "
               "costs seconds rather than minutes.",
          fails_via="forge.bl.render.render raises SystemExit on a non-empty "
                    "forge.contract.check_sheet"),
    Stage("belt-geometry", builds_scene=True, can_fail=True, renders=False,
          fails_via="the BUILD's own build_belt() -- a belt build raises SystemExit on a non-empty forge.belt.check. Nothing in forge wraps it, so a belt build that checks nothing gets a stage that only counts vertices",
          asset_class=BELT,
          what="Builds every direction row and runs its placement asserts, with "
               "no GPU spent.",
          note="The handoff check -- does this row present the frozen "
               "cross-section at every tile boundary it meets. Seconds here "
               "against minutes of render; run it before every belt render. "
               "NOTE the asymmetry with structure-geometry: nothing in forge "
               "wraps this one, so a belt build that writes no asserts of its "
               "own gets a stage that only counts vertices."),
    Stage("belt", builds_scene=True, can_fail=True, renders=True,
          fails_via="forge.bl.belt_render.render_set raises SystemExit on a "
                    "non-empty forge.belt.check",
          asset_class=BELT,
          what="The belt_animation_set path: DIRECTION_COUNT rows x frames "
               "columns, from forge.belt rather than forge.contract.",
          note="The build supplies BELT (a BeltSpec) and "
               "build_belt(bspec, direction)."),
    Stage("structure-geometry", builds_scene=True, can_fail=True, renders=False,
          fails_via="forge.bl.structure_render.geometry_set raises SystemExit on a rejected spec or a cell that overruns its fixed frame",
          asset_class=STRUCTURE,
          what="Builds every cell and runs its asserts, with no GPU spent.",
          note="A structure's frame is FIXED, so 'the model does not fit' is a "
               "spec error a render would only show as a cropped silhouette. "
               "Catch it here, in seconds."),
    Stage("structure", builds_scene=True, can_fail=True, renders=True,
          fails_via="forge.bl.structure_render.render_set raises SystemExit on "
                    "a non-empty forge.structure.check",
          asset_class=STRUCTURE,
          what="One image per (variant, facing) cell, from forge.structure "
               "rather than forge.contract.",
          note="The build supplies STRUCTURE (a StructureSpec) and "
               "build_structure(sspec, direction, ...)."),
    Stage("rotated-geometry", builds_scene=True, can_fail=True, renders=False,
          fails_via="forge.bl.rotated_render.geometry_set raises SystemExit on "
                    "a rejected spec, art that overruns the declared hull box "
                    "or an animated loop that does not close",
          asset_class=ROTATED,
          what="Prints the derived envelope, frame, shift, sheet layout and "
               "sprite memory for every pass, then builds the model once and "
               "checks it against the declared hull box at every time sample, "
               "with no GPU spent. An animated spec also reports its loop "
               "closure and ground travel.",
          note="ONE frame serves all N directions, so a model bigger than the "
               "hull box clips on some yaws and not others -- which a contact "
               "sheet of 16 of 256 will not show. Seconds here against an "
               "N-frame render."),
    Stage("rotated", builds_scene=True, can_fail=True, renders=True,
          fails_via="forge.bl.rotated_render.render_set raises SystemExit on a "
                    "non-empty forge.rotated.check or an animated loop that "
                    "does not close",
          asset_class=ROTATED,
          what="One image per yaw, and per time frame for an animated spec, "
               "for every pass, from forge.rotated rather than "
               "forge.contract, plus out/<id>/rotated.lua and, for a still "
               "sweep, the per-sheet sidecars.",
          note="The build supplies ROTATED (a RotatedSpec) and "
               "build_rotated(rspec). The MODEL turns, the rig does not."),
    Stage("item-geometry", builds_scene=True, can_fail=True, renders=False,
          fails_via="run.py's _item_spec raises SystemExit on a rejected source; "
                    "forge.bl.item_render.geometry_set raises SystemExit on a rejected spec, a "
                    "missing pose collection, a stray light or a pose that shows no geometry",
          asset_class=ITEM,
          what="Builds every pose of ITEM in a clean scene and checks that it shows geometry "
               "and adds no light, with no GPU spent.",
          note="An item build that declares only ITEM runs `source` and `digest` through the "
               "item path too; its other stages refuse."),
    Stage("item", builds_scene=True, can_fail=True, renders=True,
          fails_via="as item-geometry, and the base pass raises on a stray light; "
                    "scripts/pack_item.py then fails on a strip or fit check",
          asset_class=ITEM,
          what="One still per pose through the item camera profile and the review orbit, "
               "into out/<id>/item/raw/; `forge render --stage item` packs the 120x64 mip "
               "strips, item.lua, board.png, orbit.png and item-receipt.json.",
          note="The build supplies ITEM (an ItemSpec) and, for a procedural source, "
               "build_item(ispec). The camera, light and framing are the engine's."),
)

BY_NAME = {stage.name: stage for stage in STAGES}

assert len(BY_NAME) == len(STAGES), "duplicate stage name"


def for_class(asset_class: str) -> list[Stage]:
    """The stages that belong to one render class, in table order."""
    return [s for s in STAGES if s.asset_class == asset_class]


def builds_scene(name: str) -> bool:
    """Does this stage build the scene? The question `geometry` gets wrong."""
    return BY_NAME[name].builds_scene
