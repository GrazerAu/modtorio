"""Pin a finish to the moving part it is on, for a finish group no builder can remake.

`wear.localize` rebuilds a group in local coordinates from the builder that made it. A group an
asset composed itself or changed by hand has no builder, so `pin_parts` rewires copies of its
materials instead. Nothing is baked.

Each part keeps where it stood at rest as object properties (`store_rest`), and the copy works
out every point's rest height and facing from those, so at rest it reads what the original read.
Occlusion and rays see the part alone (`only_local`), an axis they look along turns with the
part, and a Bevel takes `forge.finish.BEVEL_ATTACHED_SAMPLES` samples. What is lost is what a
neighbour put on the part: gap shadow and runs from another object's lip.

The parts of a turning assembly change places over the loop, so one that kept its own rest
height and facing would show a different finish from the part it replaces. Such an assembly takes
one height and one facing (`TURNING_FACING`) for all its parts, and no lip runs.
"""

from __future__ import annotations

import bpy
from mathutils import Vector

from ... import finish as ff
from ..unbake import baked_parts
from . import wear

ROWS = ("forge_pin_x", "forge_pin_y", "forge_pin_z")
"""Object properties: the rows of the part's rest world matrix."""
NORMAL_ROWS = ("forge_pin_nx", "forge_pin_ny", "forge_pin_nz")
"""Object properties: the rows of its inverse transpose, which carries normals to the world and,
read by column, a world vector to the part."""
ORIGIN = "forge_pin_t"
"""Object property: where the part's origin stood at rest."""
TURNING_FACING = 0.35
"""How far up every point of a turning assembly faces: between a side, which takes streaks and
splash, and a top, which takes dust, so its edges still catch the pale highlight."""
_MODE = "forge_pin"
"""Custom property of a pinned material: `turning` for an assembly's, else `part`."""
_NAME = "pin "
"""The name prefix of every node `_Tree` adds."""
_CARRIERS = ("GROUP", "GROUP_INPUT", "GROUP_OUTPUT", "REROUTE", "BSDF_PRINCIPLED", "BUMP",
             "NORMAL_MAP", "BEVEL", "MATERIAL_RAYCAST", "AMBIENT_OCCLUSION", "OUTPUT_AOV",
             "OUTPUT_MATERIAL")
"""Nodes that take a world position or direction as it stands."""


def store_rest(objects, turning: bool = False) -> None:
    """Write where each object stands now as `ROWS`, `NORMAL_ROWS` and `ORIGIN`; with `turning`,
    one place for the whole assembly and no axes. Call at the rest frame."""
    objects = list(objects)
    if turning:
        corners = [ob.matrix_world @ Vector(c) for ob in objects for c in ob.bound_box]
        centre = [(min(c[i] for c in corners) + max(c[i] for c in corners)) / 2 for i in range(3)]
    rows = []
    for ob in objects:
        m = ob.matrix_world.to_3x3()
        if not turning and abs(m.determinant()) < 1e-12:
            raise ValueError(f"{ob.name}: scaled to nothing at frame "
                             f"{bpy.context.scene.frame_current}; pin it at a frame it shows at")
        rows.append((ob, m, None if turning else m.inverted().transposed()))
    for ob, m, normal in rows:
        for i in range(3):
            ob[ROWS[i]] = (0.0, 0.0, 0.0) if turning else tuple(m[i])
            ob[NORMAL_ROWS[i]] = (0.0, 0.0, 0.0) if turning else tuple(normal[i])
        ob[ORIGIN] = tuple(centre) if turning else tuple(ob.matrix_world.translation)


class _Tree:
    """Rewires one node tree, a copy, inside the group nodes `ctx`."""

    def __init__(self, tree, turning, ctx, attached):
        self.t, self.turning, self.ctx, self.attached = tree, turning, ctx, attached
        self.made = {}
        self.count = 0

    # Small pieces.

    def node(self, kind, **props):
        n = self.t.nodes.new(kind)
        n.name = f"{_NAME}{self.count}"
        n.location = (-4200 + 180 * (self.count % 12), 1800 + 160 * (self.count // 12))
        self.count += 1
        for key, value in props.items():
            setattr(n, key, value)
        return n

    def feed(self, sock, value):
        if isinstance(value, bpy.types.NodeSocket):
            self.t.links.new(value, sock)
        else:
            sock.default_value = value

    def vmath(self, op, a, b, scale=None):
        n = self.node("ShaderNodeVectorMath", operation=op)
        self.feed(n.inputs[0], a)
        if b is not None:
            self.feed(n.inputs[1], b)
        if scale is not None:
            self.feed(n.inputs["Scale"], scale)
        return n.outputs["Value" if op == "DOT_PRODUCT" else "Vector"]

    def xyz(self, values):
        n = self.node("ShaderNodeCombineXYZ")
        for i, value in enumerate(values):
            self.feed(n.inputs[i], value)
        return n.outputs[0]

    def transform(self, sock, kind, back=False):
        a, b = ("OBJECT", "WORLD") if back else ("WORLD", "OBJECT")
        n = self.node("ShaderNodeVectorTransform", vector_type=kind, convert_from=a, convert_to=b)
        self.feed(n.inputs[0], sock)
        return n.outputs[0]

    def once(self, key, build):
        if key not in self.made:
            self.made[key] = build()
        return self.made[key]

    def attr(self, name):
        return self.once(name, lambda: self.node(
            "ShaderNodeAttribute", attribute_type="OBJECT", attribute_name=name)).outputs["Vector"]

    def rows(self, names, vec):
        return self.xyz([self.vmath("DOT_PRODUCT", self.attr(name), vec) for name in names])

    # What stands in for a world read.

    def here(self):
        """The point's place in the part, its rest place where the part bends."""
        return self.once("here", lambda: wear.Wire(self.t, local=True).position())

    def rest_point(self, sock=None):
        """Where the world position `sock`, by default the shading point, lies at rest."""
        def build():
            if self.turning:
                return self.attr(ORIGIN)
            local = self.here() if sock is None else self.transform(sock, "POINT")
            return self.vmath("ADD", self.rows(ROWS, local), self.attr(ORIGIN))
        return self.once(("point", sock and sock.as_pointer()), build)

    def rest_direction(self, sock):
        """The world direction `sock` has at rest."""
        def build():
            if self.turning:
                return self.xyz((0.0, 0.0, TURNING_FACING))
            return self.vmath("NORMALIZE", self.rows(NORMAL_ROWS, self.transform(sock, "NORMAL")),
                              None)
        return self.once("facing" if self.turning else ("direction", sock.as_pointer()), build)

    def now(self, sock):
        """A vector fixed in the world at rest, as it stands now that the part has moved."""
        def build():
            parts = self.node("ShaderNodeSeparateXYZ")
            self.feed(parts.inputs[0], sock)
            total = None
            for name, size in zip(NORMAL_ROWS, parts.outputs):
                term = self.vmath("SCALE", self.attr(name), None, size)
                total = term if total is None else self.vmath("ADD", total, term)
            return self.transform(total, "VECTOR", back=True)
        return self.once(("now", sock.as_pointer()), build)

    # The rewiring.

    def kind(self, sock, memo=None):
        return ff.frame_kind(sock, self.ctx, self.attached, None, memo)

    def seeds(self):
        """Set the nodes that look round the point to look at the part alone, and put other
        objects' coordinates in the rest frame. Run once, before `pass_`."""
        for n in list(self.t.nodes):
            if n.name.startswith(_NAME):
                continue
            if n.type == "BEVEL":
                n.samples = max(n.samples, ff.BEVEL_ATTACHED_SAMPLES)
            elif n.type in ("AMBIENT_OCCLUSION", "MATERIAL_RAYCAST"):
                n.only_local = True
                if n.type == "MATERIAL_RAYCAST":
                    if self.turning:
                        self.miss(n)
                    else:
                        self.start(n)
            elif n.type == "OBJECT_INFO" and n.outputs["Location"].is_linked:
                self.move(n.outputs["Location"], self.attr(ORIGIN))
            elif n.type == "TEX_COORD" and n.outputs["Object"].is_linked:
                if n.object is None:
                    if not all(self.rest_choice(x) for x in n.outputs["Object"].links):
                        self.move(n.outputs["Object"], self.here())
                elif n.object.name not in self.attached:
                    inv = n.object.matrix_world.inverted()
                    axes = [self.vmath("DOT_PRODUCT", self.rest_point(), tuple(inv[i][:3]))
                            for i in range(3)]
                    self.move(n.outputs["Object"], self.vmath(
                        "ADD", self.xyz(axes), tuple(inv.translation)))

    @staticmethod
    def rest_choice(link):
        return ff._rest_choice(link.to_node)

    def move(self, out, to):
        for link in list(out.links):
            if link.to_socket != to:
                self.t.links.new(to, link.to_socket)

    def start(self, ray):
        """Feed an unfed ray the shading point and normal it defaults to, so the walk sees them."""
        for name, out in (("Position", "Position"), ("Direction", "Normal")):
            if not ray.inputs[name].is_linked:
                geometry = self.once("geometry", lambda: self.node("ShaderNodeNewGeometry"))
                self.t.links.new(geometry.outputs[out], ray.inputs[name])

    def miss(self, ray):
        """Feed what `ray` fed a miss instead: its Length as the distance, and no hit."""
        length = ray.inputs["Length"]
        for out in ray.outputs:
            for link in list(out.links):
                sock = link.to_socket
                self.t.links.remove(link)
                far = out.name == "Hit Distance"
                if far and length.is_linked:
                    self.feed(sock, length.links[0].from_socket)
                    continue
                value, was = length.default_value if far else 0.0, sock.default_value
                sock.default_value = (type(was)(value) if not hasattr(was, "__len__") else
                                      (value,) * 3 + (1.0,) * (len(was) - 3))

    def carry(self, sock):
        """Make what feeds `sock`, a ray's start or the axis a node looks along, move with the
        part: a vector fixed in the world is carried to where the part stands (`now`). Returns
        the changes."""
        if self.kind(sock) in (ff.POINT, ff.DIRECTION):
            return 0
        link = sock.links[0] if sock.is_linked else None
        if self.kind(sock) == ff.LOCAL:
            if link is None:
                fixed = tuple(sock.default_value)
                self.feed(sock, self.now(self.once(("fixed", fixed), lambda: self.xyz(fixed))))
            else:
                self.feed(sock, self.now(link.from_socket))
            return 1
        if link is None or link.from_node.type not in ("VECT_MATH", "REROUTE"):
            return 0
        node = link.from_node
        if node.type == "VECT_MATH" and node.operation not in ("ADD", "SUBTRACT", "SCALE",
                                                                "NORMALIZE"):
            return 0
        width = 2 if getattr(node, "operation", "") in ("ADD", "SUBTRACT") else 1
        return sum(self.carry(s) for s in node.inputs[:width])

    def looks(self):
        """Turn the axes and rays that `seeds` left looking along the world (`carry`)."""
        done = 0
        for n in [n for n in self.t.nodes if not n.name.startswith(_NAME)]:
            if n.type == "AMBIENT_OCCLUSION" and n.inputs["Normal"].is_linked:
                if self.turning and self.kind(n.inputs["Normal"]) == ff.LOCAL:
                    self.t.links.remove(n.inputs["Normal"].links[0])
                    done += 1
                elif not self.turning:
                    done += self.carry(n.inputs["Normal"])
            elif n.type == "MATERIAL_RAYCAST" and not self.turning:
                done += sum(self.carry(n.inputs[name]) for name in ("Position", "Direction"))
        return done

    @staticmethod
    @ff._indexed
    def scan(nodes, ctx, attached):
        """Each input where a world position or direction is taken apart, with its kind and the
        output that feeds it. A node another input of which still follows the world waits."""
        memo, found = {}, []
        for n in nodes:
            used = [o for o in n.outputs if o.is_linked]
            if not used or n.type in _CARRIERS or n.name.startswith(_NAME):
                continue
            kinds = [(s, ff.frame_kind(s, ctx, attached, None, memo)) for s in n.inputs
                     if s.is_linked]
            world = [(s, k) for s, k in kinds if k in (ff.POINT, ff.DIRECTION)]
            if world and all(k is not None for _, k in kinds) and any(
                    ff._output_kind(n, o, ctx, attached, None, memo) is None for o in used):
                found.extend((s, k, ff.feeder(s)) for s, k in world)
        return found

    def pass_(self):
        """One round of rewiring; returns the changes."""
        done = self.looks()
        for sock, kind, (node, out) in self.scan(list(self.t.nodes), self.ctx, self.attached):
            if kind == ff.DIRECTION:
                new = self.rest_direction(out)
            elif node.type == "NEW_GEOMETRY":
                new = self.rest_point()
            else:
                new = self.rest_point(out)
            self.feed(sock, new)
            done += 1
        return done

    def settle(self):
        while self.pass_():
            pass


def _rewire(tree, turning, ctx, attached, twins) -> None:
    """Rewire `tree` and point each group it holds at a rewired twin, those whose inputs hold
    still first. One twin serves every use whose inputs do the same as the part moves."""
    work = _Tree(tree, turning, ctx, attached)
    work.seeds()
    work.settle()
    left = [n for n in tree.nodes if n.type == "GROUP" and n.node_tree is not None
            and n.node_tree.get("forge_coordinates") != "local"]
    while left:
        memo = {}
        kinds = {n.name: tuple(ff.frame_kind(s, ctx, attached, None, memo) for s in n.inputs)
                 for n in left}
        node = next((n for n in left if None not in kinds[n.name]), left[0])
        left.remove(node)
        source = node.node_tree
        key = (source.name, turning, kinds[node.name])
        if key not in twins:
            twin = source.copy()
            twin.name = f"{source.name} {'Turning' if turning else 'Pinned'}"
            twin["forge_coordinates"] = "local"
            twins[key] = twin
            node.node_tree = twin
            _rewire(twin, turning, (*ctx, node), attached, twins)
        node.node_tree = twins[key]
        work.settle()


def _left(material, attached) -> list[str]:
    """The nodes through which `material` still follows the world."""
    out = material.node_tree.get_output_node("CYCLES")
    readers, own = [], []
    ff.world_reads([s for s in (out.inputs["Surface"], out.inputs["Displacement"])],
                   readers=readers, own=own, attached=attached)
    readers += [n for n in own if not ff.attached_sampler(n)]
    return sorted({f"{n.id_data.name}: {n.name} ({n.type})" for n in readers})


def _travelling(tree, seen=None) -> set:
    """The objects whose coordinates `tree` reads that move or are held by something that does."""
    seen = set() if seen is None else seen
    if tree.as_pointer() in seen:
        return set()
    seen.add(tree.as_pointer())
    found = {n.object.name for n in tree.nodes if n.type == "TEX_COORD" and n.object is not None
             and wear._travels(n.object)}
    for n in tree.nodes:
        if n.type == "GROUP" and n.node_tree is not None:
            found |= _travelling(n.node_tree, seen)
    return found


def pin_parts(objects, turning=()) -> dict:
    """Give the moving parts `objects` copies of their materials that hold still on them.

    `turning` lists the assemblies whose parts change places over the loop, each a list of parts;
    `objects` need not repeat them. Every other user of a material keeps the original, and a
    material that already reads the part (`wear.localize`) is left as it is. A part that bends
    gets its rest positions (`wear.hold_rest`). Call at the rest frame, after the last pass that
    changes the finish.

    Coordinates of an object that stands still are read in the part's rest frame. Those of one
    that moves are left, and hold still only when it moves with the part, which the finish check
    decides (`forge.bl.finish.certify`).

    Returns {original material name: [pinned materials]}. Raises ValueError, with nothing changed
    in the scene, when a material still reads the world after the rewiring, when a part carries an
    old texture bake (`forge.bl.unbake.unbake` takes it off), or when a part is already pinned the
    other way, alone or in an assembly."""
    assemblies = [list(a) for a in turning]
    spun = {ob for a in assemblies for ob in a}
    groups = [([ob for ob in dict.fromkeys(objects) if ob not in spun], False),
              *((a, True) for a in assemblies)]
    mode = {ob: "turning" if turns else "part" for parts, turns in groups for ob in parts}
    baked = sorted({ob.name for ob in mode} & baked_parts())
    if baked:
        raise ValueError("take the old texture bake off with forge.bl.unbake.unbake first: "
                         + ", ".join(baked[:12]))
    other = sorted({ob.name for ob, way in mode.items() for s in ob.material_slots
                    if s.material and s.material.get(_MODE, way) != way})
    if other:
        raise ValueError("already pinned the other way, alone or in an assembly; give these their "
                         "original materials back first: " + ", ".join(other[:12]))
    trees, mats = set(bpy.data.node_groups), set(bpy.data.materials)
    twins, made, loose = {}, {}, []
    try:
        for parts, turns in groups:
            for ob in parts:
                for slot in ob.material_slots:
                    m = slot.material
                    if m is None or m.node_tree is None or (m, turns) in made \
                            or m.node_tree.get_output_node("CYCLES") is None:
                        continue
                    attached = frozenset(_travelling(m.node_tree))
                    if not _left(m, attached):
                        continue
                    new = m.copy()
                    new.name = f"{m.name} {'Turning' if turns else 'Pinned'}"
                    new[_MODE] = "turning" if turns else "part"
                    made[m, turns] = new
                    _rewire(new.node_tree, turns, (), attached, twins)
                    loose += [f"{m.name}: {row}" for row in _left(new, attached)]
        if loose:
            raise ValueError("these still read the world after pinning; feed them from the part, "
                             "such as its UVs or Object coordinates: " + "; ".join(loose[:12])
                             + (f"; and {len(loose) - 12} more" if len(loose) > 12 else ""))
        for parts, turns in groups:
            if parts:
                store_rest(parts, turns)
    except Exception:
        for new in set(bpy.data.materials) - mats:
            bpy.data.materials.remove(new)
        for new in set(bpy.data.node_groups) - trees:
            bpy.data.node_groups.remove(new)
        raise
    users = {}
    for ob in bpy.data.objects:
        if ob.data is not None:
            users.setdefault(ob.data, set()).add(mode.get(ob))
    for ob, way in mode.items():
        for slot in ob.material_slots:
            new = made.get((slot.material, way == "turning"))
            if new is None:
                continue
            if slot.link == "DATA" and len(users[ob.data]) > 1:
                slot.link = "OBJECT"        # its mesh also serves an object that keeps the original
            slot.material = new
    wear.hold_rest(ob for ob in mode if wear._bends(ob))
    out = {}
    for (m, _), new in made.items():
        out.setdefault(m.name, []).append(new)
    return out
