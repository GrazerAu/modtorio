"""Named building parts, composed from the primitives in `forge.bl.bm`.

The split matters:

  bm.py       low-level bmesh primitives -- box, brick, revolve, loft, ring.
              Knows nothing about buildings.
  parts/      things a builder would name -- a course of masonry, a raking
              brace, a grate, a shingled roof. Knows nothing about any one
              building.
  a build     one entity. Coordinates only.

This is the layer that decides quality. The reference clockwork scene that set
the bar for this project got there by having a rich generator library *before*
modelling anything; thin libraries produce bevelled boxes no matter how good the
lighting is.

Grow it by promotion: when a build needs a shape, write it inline first, and the
second time any build wants it, move it here. Do not speculate -- an unused
generator is a maintenance cost with no payoff.

**One carve-out, and it is the common case for props.** A *detachable object* --
a coil, a basket, a jar, a peg: a thing rather than part of a thing, whose shape
reads no datum of the build it sits on -- is written here the FIRST time. That is
not speculation; detachability is a property you check while writing the thing,
not a guess about who will want it. Skipping it shipped four independent rope
coils, one of them a single smooth loop that reads as a hoop. The measurement is
in `docs/history/asset-library-parts-masonry.md`.

Catalogue and conventions: `skills/forge/references/model-workflow.md`.

**Nothing is imported eagerly here**, and that is deliberate. `masonry`'s
coursing arithmetic is pure Python so `tests/test_masonry.py` can check it in
system Python, where there is no bpy -- and an eager `from . import metal`
would drag bpy in through the side door and break that the moment anyone
imported the package. `from forge.bl.parts import masonry` still works; the
import system finds the submodule without help.
"""

__all__ = ["coat", "cooperage", "cordage", "ground", "leadwork", "masonry", "metal", "pipework",
           "structural", "tags", "timber"]
