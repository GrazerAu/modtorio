"""A human figure from MakeHuman's CC0 base mesh, morphed by its targets, fitted to a rig's joints
and weighted to the rig's bones.

A figure is a detachable object in the sense `parts/__init__.py` uses: it reads no datum of the
build it stands in, so it lives here from its first use.

The data stays outside Forge. Every loader takes `folder`, laid out as MakeHuman's own
`makehuman/data/`: `3dobjs/base.obj` (the hm08 base mesh with its UVs and helper meshes),
`targets/<group>/<name>.target`, `rigs/default.mhskel` and `rigs/default_weights.mhw`. MakeHuman
released those files CC0; its program is AGPL, and this module copies none of it, only reads the
file formats. A bundle that uses it keeps its copy of the files with a `SOURCE.md` naming the
MakeHuman commit.

The pipeline, each step a function a figure can replace:

1. `load(folder, targets)`: the mesh, morphed by target weights (`macro_weights` gives
   MakeHuman's age, weight and muscle mix; add any other target by name), with MakeHuman's
   skeleton and bone weights, all in the rig's frame.
2. `close_hands`: fingers curled into a loose fist, by MakeHuman's own finger bones. Optional.
3. `fit_humanoid(base, points, Joints(...))`: every vertex moved by the maps of the MakeHuman
   bones that weight it (linear blend skinning with MakeHuman's weights): the trunk, neck and
   head by one smooth warp, each limb segment onto the rig's joints, the feet and hands as
   wholes. A figure's own shaping, such as a gut, is a further warp of the result; `Fit.maps`
   says which bones the trunk warp moved.
4. `transfer_weights` and `split_by_height`: MakeHuman's bone weights summed onto the rig's
   bones by a prefix table, the trunk shared out by height.
5. `keep_group`: the body without MakeHuman's helper meshes; `eyes` places each eyeball.
6. `build`: the Blender mesh with its UVs, vertex groups and an Armature modifier.

Coordinates: MakeHuman's decimetres facing +z, y up, the figure's left at +x. `to_rig` turns
them into Forge's figure frame: facing +y, z up, the figure's left at -x, still decimetres; the
fit scales into the rig's units (tiles for a Forge build).

Pure numpy except `build`, which imports bpy inside itself, so the arithmetic is checked in
system Python (`tests/test_makehuman.py`).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

SIDES = (("L", -1.0), ("R", 1.0))
"""MakeHuman's side suffix and the sign of x on that side in the rig's frame."""

CURL = {2: (60.0, 80.0, 45.0), 3: (65.0, 85.0, 45.0), 4: (70.0, 85.0, 45.0),
        5: (75.0, 85.0, 45.0)}
"""A loose fist: each finger's three joints turned into the palm, degrees, knuckle first."""

THUMB = (55.0, 15.0, 20.0)
"""The thumb swung toward the little finger in the palm's plane, then its two outer joints bent."""

LIMBS = (("upperleg", {"thigh": 1.0}), ("lowerleg", {"shin": 1.0}), ("foot", {"foot": 1.0}),
         ("toe", {"foot": 1.0}), ("upperarm", {"upper_arm": 1.0}),
         ("lowerarm", {"forearm": 1.0}), ("wrist", {"hand": 1.0}),
         ("metacarpal", {"hand": 1.0}), ("finger", {"hand": 1.0}),
         ("shoulder01", {"upper_arm": 0.6, None: 0.4}))
"""MakeHuman bone prefix -> rig bone shares for `transfer_weights`, in Blender's metarig names.
A sided MakeHuman bone gives its rig bone its side suffix; `None` is the rest group (the trunk).
The clavicle's weight goes 0.6 to the upper arm, so the shoulder rounds as the arm lifts."""


# ---- MakeHuman's files --------------------------------------------------------------------------

def to_rig(P):
    """MakeHuman's frame (facing +z, y up, left at +x) to the figure frame (facing +y, z up,
    left at -x)."""
    P = np.asarray(P, np.float64)
    return np.stack([-P[..., 0], P[..., 2], P[..., 1]], axis=-1)


def load_obj(path):
    """Vertices, UVs, and per face its vertex indices, its UV indices and its OBJ group."""
    V, UV, faces, fuv, groups = [], [], [], [], []
    g = None
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.startswith("v "):
                V.append([float(x) for x in line.split()[1:4]])
            elif line.startswith("vt "):
                UV.append([float(x) for x in line.split()[1:3]])
            elif line.startswith("g "):
                g = line.split()[1]
            elif line.startswith("f "):
                tok = [t.split("/") for t in line.split()[1:]]
                faces.append([int(t[0]) - 1 for t in tok])
                fuv.append([int(t[1]) - 1 for t in tok])
                groups.append(g)
    return np.array(V, np.float64), np.array(UV, np.float64), faces, fuv, groups


def load_target(path):
    """A target's vertex indices and their offsets, in MakeHuman's frame."""
    idx, d = [], []
    with open(path, encoding="utf-8") as f:
        for line in f:
            if not line.strip() or line.startswith("#"):
                continue
            p = line.split()
            idx.append(int(p[0]))
            d.append([float(x) for x in p[1:4]])
    return np.array(idx, np.int64), np.array(d, np.float64).reshape(-1, 3)


def _three(v):
    """Shares of min, average and max for a 0 to 1 macro value, average at 0.5."""
    v = float(np.clip(v, 0.0, 1.0))
    if v < 0.5:
        return {"min": (0.5 - v) * 2.0, "average": v * 2.0}
    return {"average": (1.0 - v) * 2.0, "max": (v - 0.5) * 2.0}


def macro_weights(*, gender: str = "male", age: float = 25.0, weight: float = 0.5,
                  muscle: float = 0.5, races=None) -> dict[str, float]:
    """Target weights by MakeHuman's macro rules, for `targets/macrodetails/`.

    `age` in years from 25 (young) to 90 (old); younger ages need MakeHuman's child and baby
    targets, which this mix does not read, and are refused. `weight` and `muscle` run 0 to 1 with
    0.5 average. `races` maps african, asian and caucasian to shares (default equal). The
    average-muscle, average-weight target is empty in MakeHuman and is left out."""
    if age < 25.0:
        raise ValueError(f"age {age}: the macro mix reads the young (25) and old (90) targets only")
    old = float(np.clip((age - 25.0) / 65.0, 0.0, 1.0))
    races = races or {"african": 1.0, "asian": 1.0, "caucasian": 1.0}
    total = sum(races.values())
    out = {}
    for a, wa in (("young", 1.0 - old), ("old", old)):
        for race, share in races.items():
            out[f"macrodetails/{race}-{gender}-{a}"] = wa * share / total
        for m_, fm in _three(muscle).items():
            for w_, fw in _three(weight).items():
                if (m_, w_) != ("average", "average"):
                    out[f"macrodetails/universal-{gender}-{a}-{m_}muscle-{w_}weight"] = wa * fm * fw
    return {k: v for k, v in out.items() if v > 1e-6}


def morph(V, folder, targets) -> np.ndarray:
    """`V` (MakeHuman's frame) moved by each target in `targets` {name: weight}, a name being
    the target's path under `targets/` without `.target`."""
    V = np.array(V, np.float64)
    for name, wt in targets.items():
        idx, d = load_target(Path(folder) / "targets" / f"{name}.target")
        V[idx] += wt * d
    return V


def skeleton(folder, V):
    """MakeHuman's default skeleton on the morphed mesh `V` (MakeHuman's frame): each joint the
    mean of its vertices; returns {bone: (head, tail)} in the figure frame."""
    sk = json.loads((Path(folder) / "rigs" / "default.mhskel").read_text(encoding="utf-8"))
    J = {k: to_rig(V[np.asarray(v)].mean(axis=0)) for k, v in sk["joints"].items()}
    return {b: (J[d["head"]], J[d["tail"]]) for b, d in sk["bones"].items()}


def bone_weights(folder) -> dict[str, list]:
    """MakeHuman's default weights: {bone: [(vertex, weight), ...]}."""
    path = Path(folder) / "rigs" / "default_weights.mhw"
    return json.loads(path.read_text(encoding="utf-8"))["weights"]


@dataclass
class Base:
    """The morphed base mesh in the figure frame, with MakeHuman's skeleton and weights."""

    points: np.ndarray
    uvs: np.ndarray
    faces: list
    uv_faces: list
    groups: list
    bones: dict
    weights: dict


def load(folder, targets=None) -> Base:
    """The base mesh morphed by `targets` {name: weight}, its skeleton and its weights."""
    V, UV, faces, fuv, groups = load_obj(Path(folder) / "3dobjs" / "base.obj")
    V = morph(V, folder, targets or {})
    return Base(to_rig(V), UV, faces, fuv, groups, skeleton(folder, V), bone_weights(folder))


# ---- small geometry -----------------------------------------------------------------------------

def unit(v):
    return v / np.linalg.norm(v)


def rot(axis, deg):
    """The rotation matrix of `deg` degrees about `axis`."""
    a = unit(np.asarray(axis, float))
    t = np.radians(deg)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + np.sin(t) * K + (1 - np.cos(t)) * K @ K


def align(u0, u1):
    """The smallest rotation taking direction u0 onto u1."""
    u0, u1 = unit(u0), unit(u1)
    v = np.cross(u0, u1)
    c = float(u0 @ u1)
    if np.linalg.norm(v) < 1e-9:
        return np.eye(3)
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + K + K @ K / (1 + c)


def frame(a, b):
    """An orthonormal frame, as columns, from a main direction a and a second direction b."""
    x = unit(a)
    y = unit(b - (b @ x) * x)
    return np.stack([x, y, np.cross(x, y)], axis=1)


def affine(M, h0, h1):
    """The map taking `h0` to `h1` and turning and scaling about it by `M`."""
    return lambda P: h1 + (P - h0) @ M.T


def skin(V, W, T):
    """Linear blend: each vertex moved by its bones' maps, weighted. `T`: bone -> fn(points).
    A vertex no mapped bone weights stays where it is."""
    out = np.zeros_like(V)
    tot = np.zeros(len(V))
    for b, pairs in W.items():
        if b not in T or not pairs:
            continue
        idx = np.array([p[0] for p in pairs], np.int64)
        w = np.array([p[1] for p in pairs], float)
        out[idx] += w[:, None] * T[b](V[idx])
        tot[idx] += w
    miss = tot < 1e-6
    out[~miss] /= tot[~miss, None]
    out[miss] = V[miss]
    return out


def bone_map(h0, t0, h1, t1, c: float = 1.0, twist: float = 0.0):
    """The map taking bone h0-t0 onto h1-t1: the head onto `h1`, the direction onto t1 - h1 and
    the length onto its length, the cross-section scaled by `c`, turned `twist` degrees about the
    new direction. Returns the map and its rotation."""
    u0 = unit(t0 - h0)
    a = np.linalg.norm(t1 - h1) / np.linalg.norm(t0 - h0)
    R = rot(t1 - h1, twist) @ align(u0, t1 - h1)
    M = R @ (c * np.eye(3) + (a - c) * np.outer(u0, u0))
    return affine(M, h0, h1), R


def twist_between(Ra, Rb, u):
    """The angle about u (after Ra) that Rb turns beyond Ra, degrees."""
    u = unit(u)
    p = unit(np.cross(u, [0.3, 0.5, 0.8]))
    q1, q2 = Ra @ p, Rb @ p
    n = unit(Ra @ u)
    q1 -= (q1 @ n) * n
    q2 -= (q2 @ n) * n
    return float(np.degrees(np.arctan2(np.cross(q1, q2) @ n, q1 @ q2)))


def split_points(joints_mh, a, b):
    """Points on the rig segment a-b for a chain of MakeHuman joints `joints_mh` running from the
    segment's start joint to its end: each placed at its share of the chain's length, so a limb's
    mid-bone joints (MakeHuman splits each limb bone in two) keep their proportion."""
    lengths = [np.linalg.norm(q - p) for p, q in zip(joints_mh, joints_mh[1:])]
    at = np.concatenate([[0.0], np.cumsum(lengths)]) / sum(lengths)
    a, b = np.asarray(a, float), np.asarray(b, float)
    return [a + t * (b - a) for t in at]


# ---- the fists ----------------------------------------------------------------------------------

def hand_axes(B, s):
    """The hand's directions in MakeHuman's rest pose: wrist to knuckles, index to little finger,
    and the palm's normal, found from the side the resting middle finger bends toward."""
    wrist = B[f"wrist.{s}"][0]
    m2, m5 = B[f"finger2-1.{s}"][0], B[f"finger5-1.{s}"][0]
    along = unit((m2 + m5) / 2 - wrist)
    across = unit(m5 - m2)
    c = unit(np.cross(along, across))
    bend = (B[f"finger3-1.{s}"][0] + B[f"finger3-3.{s}"][1]) / 2 - B[f"finger3-2.{s}"][0]
    return along, across, (c if bend @ c > 0 else -c)


def turned_chain(B, names, rots):
    """Maps for a chain of bones, each turned by its rotation about its own head, the turns
    accumulating down the chain."""
    T = {}
    M, base = np.eye(3), np.zeros(3)
    for b, R in zip(names, rots):
        h = B[b][0]
        base = base + M @ (h - R @ h)
        M = M @ R
        T[b] = (lambda P, M=M.copy(), base=base.copy(): base + P @ M.T)
    return T


def close_hands(V, B, W, curl=CURL, thumb=THUMB):
    """`V` with both hands' fingers curled into the palm by `curl` {finger 2-5: three angles}
    and the thumb by `thumb` (swing, then its two outer bends), in MakeHuman's rest pose."""
    T = {}
    for s, _ in SIDES:
        along, across, palm = hand_axes(B, s)
        axis = np.cross(along, palm)                      # turns `along` toward `palm`
        for f in range(2, 6):
            T.update(turned_chain(B, [f"finger{f}-{j}.{s}" for j in (1, 2, 3)],
                                  [rot(axis, a) for a in curl[f]]))
        names = [f"finger1-{j}.{s}" for j in (1, 2, 3)]
        swing = rot(np.cross(along, across), thumb[0])
        bend = np.cross(swing @ unit(B[names[1]][1] - B[names[1]][0]), -palm)
        T.update(turned_chain(B, names, [swing, rot(bend, thumb[1]), rot(bend, thumb[2])]))
    return skin(V, W, {b: T.get(b, lambda P: P) for b in W})


# ---- the fit ------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Joints:
    """The rig's joints for the figure's right side (+x; the left mirrors), in the rig's units,
    and how the fit scales the body round them.

    Joints: `hip`, `knee`, `ankle`, `toe` (the toes' end on the ground), `shoulder`, `elbow`,
    `wrist`, `hand_end` (the hand bone's tail) and `neck` (its base, on the midline); `head_z`
    is where MakeHuman's head joint lands. `girth` is rig units per decimetre across the body;
    `leg_girth`, `head_scale` and `hand_scale` scale the legs, the head and the hands beside it;
    `sole` is the sole's height under the ankle's plane."""

    hip: tuple
    knee: tuple
    ankle: tuple
    toe: tuple
    shoulder: tuple
    elbow: tuple
    wrist: tuple
    hand_end: tuple
    neck: tuple
    head_z: float
    girth: float
    leg_girth: float = 1.0
    head_scale: float = 1.0
    hand_scale: float = 1.0
    sole: float = 0.0

    def at(self, name, sx):
        p = np.array(getattr(self, name), float)
        p[0] = abs(p[0]) * sx
        return p


@dataclass
class Fit:
    """The fitted points, each MakeHuman bone's map and the trunk's warp (`maps[b] is torso` for
    each bone the warp moved)."""

    points: np.ndarray
    maps: dict
    torso: object = field(repr=False)

    def trunk_share(self, W) -> np.ndarray:
        """Each vertex's share of weight on bones the trunk warp moved: 1 on the trunk, 0 on a
        limb. A figure's own trunk shaping scales by it, so the arms beside it stay put."""
        n = len(self.points)
        share, tot = np.zeros(n), np.zeros(n)
        for b, pairs in W.items():
            idx = np.array([p[0] for p in pairs], np.int64)
            w = np.array([p[1] for p in pairs], float)
            tot[idx] += w
            if self.maps.get(b) is self.torso:
                share[idx] += w
        return np.where(tot > 1e-6, share / np.maximum(tot, 1e-6), 1.0)


def torso_warp(B, j: Joints):
    """One smooth warp of the trunk, neck and head: heights piecewise from the hip joints to the
    shoulders, the neck's base and the skull's; widths and depths by `girth` about the spine
    line, growing to `head_scale` times it up the neck so the head keeps its own proportions."""
    S = j.girth
    zs = [B["upperleg01.L"][0][2], B["upperarm01.L"][0][2], B["neck01"][0][2], B["head"][0][2],
          B["head"][1][2]]
    ys = [B["upperleg01.L"][0][1], B["upperarm01.L"][0][1], B["neck01"][0][1], B["head"][0][1],
          B["head"][1][1]]
    hs = j.head_scale * S
    zt = [j.hip[2], j.shoulder[2], j.neck[2], j.head_z, j.head_z + hs * (zs[4] - zs[3])]

    def fz(z):
        out = np.interp(z, zs, zt)
        out = np.where(z < zs[0], zt[0] + S * (z - zs[0]), out)
        return np.where(z > zs[-1], zt[-1] + hs * (z - zs[-1]), out)

    def fn(P):
        yc = np.interp(P[:, 2], zs, ys)
        t = np.clip((P[:, 2] - zs[2]) / (zs[3] - zs[2]), 0.0, 1.0)
        s = S + (hs - S) * t * t * (3.0 - 2.0 * t)
        return np.stack([s * P[:, 0], s * (P[:, 1] - yc), fz(P[:, 2])], axis=1)
    return fn


def fit_humanoid(base: Base, V, j: Joints) -> Fit:
    """Every vertex of `V` (the base's points, after `close_hands` if wanted) onto the rig's
    skeleton `j`, through MakeHuman's default bones."""
    B, W = base.bones, base.weights
    TM = torso_warp(B, j)
    T = {b: TM for b in W}
    S = j.girth
    sole = V[:, 2].min()
    for s, sx in SIDES:
        # legs: hip, the mid-thigh joint, knee, the mid-shin joint, ankle
        H, K, A = j.at("hip", sx), j.at("knee", sx), j.at("ankle", sx)
        mh = [B[f"upperleg01.{s}"][0], B[f"upperleg02.{s}"][0], B[f"lowerleg01.{s}"][0],
              B[f"lowerleg02.{s}"][0], B[f"foot.{s}"][0]]
        tg = split_points(mh[:3], H, K) + split_points(mh[2:], K, A)[1:]
        for i, b in enumerate(("upperleg01", "upperleg02", "lowerleg01", "lowerleg02")):
            T[f"{b}.{s}"], _ = bone_map(mh[i], mh[i + 1], tg[i], tg[i + 1], c=S * j.leg_girth)
        # foot and toes as one: the ankle onto the rig's, the toes forward, the sole on the ground
        toe = B[f"toe3-3.{s}"][1]
        F0 = frame(np.array([toe[0] - mh[4][0], toe[1] - mh[4][1], 0.0]), np.array([0, 0, 1.0]))
        F1 = frame(np.array([0, 1.0, 0]), np.array([0, 0, 1.0]))
        sh = (j.toe[1] - j.ankle[1]) / np.linalg.norm((toe - mh[4])[:2])
        sv = (A[2] - j.sole) / (mh[4][2] - sole)
        foot = affine((F1 @ F0.T) @ (F0 @ np.diag([sh, sv, S * 1.05]) @ F0.T), mh[4], A)
        for b in W:
            if b.endswith(f".{s}") and b.startswith(("foot", "toe")):
                T[b] = foot
        # arms: the clavicle from its root to the shoulder joint, then upper arm and forearm
        Sh, E, Wr, HE = j.at("shoulder", sx), j.at("elbow", sx), j.at("wrist", sx), j.at("hand_end", sx)
        cl = B[f"shoulder01.{s}"][0]
        T[f"shoulder01.{s}"], _ = bone_map(cl, B[f"shoulder01.{s}"][1], TM(cl[None])[0], Sh, c=S)
        am = [B[f"upperarm01.{s}"][0], B[f"upperarm02.{s}"][0], B[f"lowerarm01.{s}"][0],
              B[f"lowerarm02.{s}"][0], B[f"wrist.{s}"][0]]
        ta = split_points(am[:3], Sh, E) + split_points(am[2:], E, Wr)[1:]
        Rs = {}
        for i, b in enumerate(("upperarm01", "upperarm02", "lowerarm01", "lowerarm02")):
            T[f"{b}.{s}"], Rs[b] = bone_map(am[i], am[i + 1], ta[i], ta[i + 1], c=S)
        # the hand as a whole: knuckles down the hand bone, the palm toward the body's midline
        along, _, palm = hand_axes(B, s)
        Rh = frame(unit(HE - Wr), np.array([-sx, 0.0, 0.0])) @ frame(along, palm).T
        hand = affine(j.hand_scale * S * Rh, am[4], Wr)
        for b in W:
            if b.endswith(f".{s}") and b.startswith(("wrist", "metacarpal", "finger")):
                T[b] = hand
        # the hand's roll spread up the forearm, so the wrist does not wring
        tw = twist_between(Rs["lowerarm02"], Rh, am[4] - am[2])
        T[f"lowerarm01.{s}"], _ = bone_map(am[2], am[3], ta[2], ta[3], c=S, twist=tw * 0.35)
        T[f"lowerarm02.{s}"], _ = bone_map(am[3], am[4], ta[3], ta[4], c=S, twist=tw * 0.8)
    return Fit(skin(V, W, T), T, TM)


def eyes(base: Base, fit: Fit, groups=("helper-l-eye", "helper-r-eye")) -> dict:
    """Where MakeHuman's eyeballs land on the fitted figure: {side: {"centre", "forward",
    "radius"}}, the radius the mean distance of the eye helper mesh's points from the centre."""
    out = {}
    for (s, _), g in zip(SIDES, groups):
        h, t = base.bones[f"eye.{s}"]
        warp = fit.maps.get(f"eye.{s}", fit.torso)
        c = warp(h[None])[0]
        ev = np.unique(np.concatenate([f for f, gg in zip(base.faces, base.groups) if gg == g]))
        out[s] = {"centre": c, "forward": unit(warp(t[None])[0] - c),
                  "radius": float(np.linalg.norm(fit.points[ev] - c, axis=1).mean())}
    return out


# ---- the rig's weights --------------------------------------------------------------------------

def transfer_weights(W, n: int, table=LIMBS, rest: str = "trunk") -> dict[str, np.ndarray]:
    """{rig bone: weight per vertex} from MakeHuman's weights `W` over `n` vertices. A sided
    MakeHuman bone matching a prefix in `table` gives its weight to that row's rig bones, with
    its side suffix, in their shares; a `None` share and every other bone go to `rest`."""
    acc = {rest: np.zeros(n)}
    for b, pairs in W.items():
        side = b[-2:] if b[-2:] in (".L", ".R") else None
        shares = next((sh for prefix, sh in table if side and b.startswith(prefix)), {None: 1.0})
        if not pairs:
            continue
        idx = np.array([p[0] for p in pairs], np.int64)
        w = np.array([p[1] for p in pairs], float)
        for group, share in shares.items():
            name = rest if group is None else group + side
            a = acc.setdefault(name, np.zeros(n))
            np.add.at(a, idx, share * w)
    return acc


def smoothstep(e0, e1, q):
    t = np.clip((q - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def split_by_height(weight, z, bands) -> dict[str, np.ndarray]:
    """`weight` shared out over rig bones by the height `z` of each vertex. `bands` is
    [(bone, below, above)], bottom up: a bone takes the weight from its `below` ramp (z from, z
    to; `None` for the lowest) to its `above` ramp (`None` for the highest). A band's `above`
    is the next band's `below`, so the shares sum to the weight at every height."""
    out = {}
    for bone, below, above in bands:
        share = np.ones(len(z)) if below is None else smoothstep(*below, z)
        if above is not None:
            share = share * (1.0 - smoothstep(*above, z))
        out[bone] = weight * share
    return out


def keep_group(base: Base, points, group: str = "body"):
    """The faces of OBJ group `group` alone, renumbered over the vertices they use: returns
    (used vertex indices, points, faces, uv_faces). MakeHuman's helper meshes (eyes, teeth,
    tongue, clothes proxies) are other groups."""
    keep = [i for i, g in enumerate(base.groups) if g == group]
    if not keep:
        raise ValueError(f"the OBJ has no faces in group {group!r}")
    used = np.unique(np.concatenate([base.faces[i] for i in keep]))
    remap = -np.ones(len(points), np.int64)
    remap[used] = np.arange(len(used))
    return (used, np.asarray(points)[used], [[int(remap[i]) for i in base.faces[k]] for k in keep],
            [base.uv_faces[k] for k in keep])


# ---- Blender ------------------------------------------------------------------------------------

def outward(points, faces, uv_faces=None):
    """Faces (and their UV faces) wound so the closed surface's normals point out: reversed
    together when the signed volume is negative."""
    P = np.asarray(points, float)
    vol = sum(np.cross(P[f[1]] - P[f[0]], P[f[2]] - P[f[0]]) @ P[f[0]] for f in faces)
    if vol >= 0.0:
        return faces, uv_faces
    return [f[::-1] for f in faces], (None if uv_faces is None else [g[::-1] for g in uv_faces])


def build(name: str, points, faces, uv_faces, uvs, weights, *, rig=None, collection=None,
          normalize: bool = True):
    """A smooth-shaded mesh object `name` with a `UVMap` layer from MakeHuman's per-corner UVs,
    a vertex group per entry of `weights` {group: weight per point} (normalized per vertex when
    `normalize`), and, with `rig`, parented to it with an Armature modifier. Faces are wound
    outward first. Links the object to `collection`, else the scene's."""
    import bpy

    faces, uv_faces = outward(points, faces, uv_faces)
    old = bpy.data.objects.get(name)
    if old is not None:
        data = old.data
        bpy.data.objects.remove(old)
        if data is not None and data.users == 0:
            bpy.data.meshes.remove(data)
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(map(float, p)) for p in points], [], [list(map(int, f)) for f in faces])
    uv = me.uv_layers.new(name="UVMap")
    uv.data.foreach_set("uv", np.asarray(uvs, np.float32)[np.concatenate(uv_faces)].ravel())
    me.shade_smooth()
    ob = bpy.data.objects.new(name, me)
    (collection or bpy.context.scene.collection).objects.link(ob)
    W = {g: np.asarray(w, float) for g, w in weights.items()}
    if normalize and W:
        tot = np.maximum(sum(W.values()), 1e-9)
        W = {g: w / tot for g, w in W.items()}
    for g, w in W.items():
        vg = ob.vertex_groups.new(name=g)
        for i in np.nonzero(w > 1e-4)[0]:
            vg.add([int(i)], float(w[i]), "REPLACE")
    if rig is not None:
        ob.parent = rig
        ob.modifiers.new("Armature", "ARMATURE").object = rig
    return ob
