"""A stable fingerprint of what a build's source actually produces.

This exists for the clean-source acceptance gate (`BRIEF.md` § 7):

    "Before an asset is accepted, promoted, or shipped it must rebuild
    correctly from a clean headless session ... with no dependency on whatever
    happened interactively in MCP. 'It exists in builds/*.py' is weaker than
    'it reproduces from clean source,' and only the latter is acceptance."

The gate needs a comparable value, not a screenshot. `digest()` walks the
**evaluated** meshes -- so modifier stacks, drivers and geometry nodes are all
included -- and hashes their world-space geometry and the spec's own derived
sheet numbers into one hex string. Two independent clean builds must agree.

Three faults it is built to catch:

* **Live-session dependency.** Something that exists only because of what was
  typed into a GUI session does not appear in a fresh headless build at all, so
  the digest differs, or the build fails outright.
* **Nondeterministic construction.** An unseeded random or a leaked set
  iteration makes two clean builds of the same source disagree.
* **A silent contract change.** `describe(spec)` is folded in, so a frame or
  scale/shift move registers even when no vertex did.

It is NOT a render check: materials, lighting and the camera are out of scope.
Those are `forge-render`'s gates.

## What it deliberately ignores, and why

**Element order.** Vertices and faces are hashed as *sorted* fingerprints, never
in evaluation order. Boolean, bmesh and modifier evaluation may legitimately emit
the same shape with its elements in a different sequence between two runs, and an
order-sensitive digest would report that as "construction is not deterministic"
-- a false failure on an acceptance gate, which is the worst kind. The cost is
that a pure re-indexing with identical geometry is invisible here; nothing about
the shipped sprite depends on it.

**Sub-quantum position drift.** Positions are rounded to 1e-5 tiles before
hashing. Blender's evaluation is not bit-reproducible across processes at full
float precision, so an un-quantised digest fails on noise instead of on faults.
1e-5 tiles is 0.0003 shipped pixels (`forge.contract.TILE_PX` is 32) -- far below
anything that can matter and far above the drift.

## What it samples

**More than one frame, because a fault does not have to live on frame 1.** A
hand-nudged keyframe, an extra pose or a driver that only misbehaves mid-cycle is
invisible in a single-frame fingerprint -- the same reason `framing_probe.py`
walks the whole animation rather than trusting frame 0. `frames_for()` picks a
small spread across the build's own cycle; the digest covers all of them.
"""

from __future__ import annotations

import hashlib

import bpy

QUANTUM = 1e-5
"""Tiles. Positions are rounded to this before hashing -- see the module note."""

SAMPLES = 4
"""How many frames across the cycle the digest fingerprints."""


def _quant(value: float) -> int:
    return int(round(value / QUANTUM))


def frames_for(spec) -> list[int]:
    """A small spread of frames across the build's own animation cycle.

    Frame 1 always, then evenly spaced through `spec.frames`. A static build has
    `frames == 1` and gets one sample; there is nothing else to look at.
    """
    total = max(1, int(getattr(spec, "max_frames", 1) or 1))
    pass_name = max(getattr(spec, "passes", ("base",)) or ("base",),
                    key=spec.frames_for)
    if total <= 1:
        return [spec.source_frame(0, pass_name)]
    step = max(1, total // SAMPLES)
    picked = sorted({1 + i * step for i in range(SAMPLES)} | {total})
    return [spec.source_frame(f - 1, pass_name) for f in picked if f <= total]


def object_digest(ob, dg) -> tuple[str, int, int] | None:
    """`(sha256, verts, polys)` for one object's evaluated mesh, order-free."""
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    try:
        mw = ev.matrix_world
        # World space, not local: a part moved by its parent's transform has
        # changed what the sprite shows even though its own mesh has not.
        points = []
        for vert in me.vertices:
            x, y, z = mw @ vert.co
            points.append((_quant(x), _quant(y), _quant(z)))
        # A face is fingerprinted by the sorted quantised positions of its own
        # corners, so the same face hashes the same however it was indexed.
        faces = sorted(
            "|".join(f"{a},{b},{c}" for a, b, c in sorted(points[i] for i in poly.vertices))
            for poly in me.polygons
        )
        h = hashlib.sha256()
        for point in sorted(points):
            h.update(f"{point[0]},{point[1]},{point[2]};".encode())
        for face in faces:
            h.update(b"f" + face.encode())
        return h.hexdigest(), len(me.vertices), len(me.polygons)
    finally:
        ev.to_mesh_clear()


def object_digests(frame: int) -> list[tuple[str, str, int, int]]:
    """Per-object `(name, sha256, verts, polys)` over the evaluated meshes.

    Sorted by object name, so the order is the source's alphabet and never the
    creation order -- two builds that create the same objects in a different
    sequence must still agree.
    """
    bpy.context.scene.frame_set(frame)
    dg = bpy.context.evaluated_depsgraph_get()
    rows: list[tuple[str, str, int, int]] = []
    for ob in sorted(bpy.data.objects, key=lambda o: o.name):
        if ob.type != "MESH":
            continue
        result = object_digest(ob, dg)
        if result is not None:
            rows.append((ob.name, *result))
    return rows


def _combined(spec, frame_rows) -> str:
    """The whole-build digest from the contract and each frame's `object_digests` rows."""
    from forge.contract import describe

    h = hashlib.sha256()
    h.update(describe(spec).encode())
    for frame, rows in frame_rows:
        h.update(f"@{frame}\n".encode())
        for name, obj_hash, verts, polys in rows:
            h.update(f"{name}|{obj_hash}|{verts}|{polys}\n".encode())
    return h.hexdigest()


def digest(spec, frames: list[int] | None = None) -> str:
    """One hex digest for the whole build: geometry over frames, plus contract."""
    frames = frames if frames is not None else frames_for(spec)
    return _combined(spec, [(frame, object_digests(frame)) for frame in frames])


def report(spec, frames: list[int] | None = None) -> str:
    """Print the per-object table and the one digest the gate compares.

    The table is the diagnostic: when two clean builds disagree, the object whose
    row differs is the one to look at, and a whole-build hash alone cannot say
    which that is. The digest is folded from the same rows, so each frame is
    evaluated once.
    """
    frames = frames if frames is not None else frames_for(spec)
    print(f"[digest] frames {','.join(str(f) for f in frames)}")
    frame_rows = []
    for frame in frames:
        rows = object_digests(frame)
        frame_rows.append((frame, rows))
        if not rows:
            # Two builds of nothing agree perfectly, so without this the gate
            # would pass hardest on a build() that created no geometry at all.
            raise SystemExit("[digest] FAILED: the build produced no mesh "
                             f"objects at frame {frame}")
        print(f"[digest] frame {frame}, {len(rows)} mesh objects")
        for name, obj_hash, verts, polys in rows:
            print(f"[digest]   {obj_hash[:16]}  v={verts:<7} f={polys:<7} {name}")
    value = _combined(spec, frame_rows)
    print(f"[digest] DIGEST {value}")
    return value
