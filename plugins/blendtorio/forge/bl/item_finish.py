"""Use the Gen 3 compositor on an item's colour stills, including orbit views."""
from contextlib import contextmanager, ExitStack

from . import gen3, grade, rig


def _illumination(shader, sun, height, add):
    """Weight high, sun-facing surfaces in the current pose's studio."""
    from mathutils import Vector

    def connect(node, index, value):
        if isinstance(value, (float, int)):
            node.inputs[index].default_value = value
        else:
            shader.links.new(value, node.inputs[index])

    def math(op, a, b):
        node = add("ShaderNodeMath")
        node.operation = op
        connect(node, 0, a)
        connect(node, 1, b)
        return node.outputs[0]

    geo = add("ShaderNodeNewGeometry")
    axis = add("ShaderNodeVectorMath")
    axis.operation = "DOT_PRODUCT"
    axis.inputs[1].default_value = sun.matrix_world.to_quaternion() @ Vector((0, 0, 1))
    connect(axis, 0, geo.outputs["Normal"])
    sep = add("ShaderNodeSeparateXYZ")
    connect(sep, 0, geo.outputs["Position"])
    side = math("MULTIPLY", axis.outputs["Value"], .70)
    z = math("MULTIPLY", sep.outputs[2], .30 / height)
    ramp = add("ShaderNodeValToRGB")
    for stop, position in zip(ramp.color_ramp.elements, (.32, .75)):
        stop.position = position
    ramp.color_ramp.interpolation = "EASE"
    connect(ramp, 0, math("ADD", side, z))
    return ramp.outputs[0]


def _write(shader, row, sun, stack):
    stack.callback(setattr, shader.nodes, "active", shader.nodes.active)

    def add(kind):
        node = shader.nodes.new(kind)
        stack.callback(shader.nodes.remove, node)
        return node

    weight = _illumination(shader, sun, row.height_m, add) if row.lit else None
    for name, indices in zip(gen3.CHANNELS, ((0, 1, 5), (2, 3, 4), ())):
        node = add("ShaderNodeOutputAOV")
        node.aov_name = name
        if not indices:
            node.inputs["Value"].default_value = 1.
        elif weight is None:
            node.inputs["Color"].default_value = tuple(1 + row.dark[i] for i in indices) + (1.,)
        else:
            blend = add("ShaderNodeMixRGB")
            shader.links.new(weight, blend.inputs[0])
            for index, values in enumerate((row.dark, row.lit), 1):
                blend.inputs[index].default_value = tuple(1 + values[i] for i in indices) + (1.,)
            shader.links.new(blend.outputs[0], node.inputs["Color"])


def eligible(material):
    """Only write to editable materials outside protected and existing AOVs."""
    shader = material.node_tree
    if not shader or not shader.is_editable or material.get("forge_grade_role") == "hold":
        return False
    return not any(n.bl_idname == "ShaderNodeOutputAOV"
                   and n.aov_name in (*gen3.CHANNELS, grade.UNGRADED) for n in shader.nodes)


def _materials(scene, finish):
    used = {s.material.name: s.material for ob in scene.objects
            for s in ob.material_slots if s.material}
    for row in finish:
        for name in row.materials:
            mat = used.get(name)
            if mat is None:
                raise ValueError(f"item finish names missing material {name!r}")
            if not eligible(mat):
                raise ValueError(f"{name}: protected, conflicting or non-editable item shader")
            yield mat.node_tree, row


@contextmanager
def applied(scene, finish):
    """The outer linear grade owns the temporary tree. Restore every material and pass."""
    if not finish:
        yield
        return
    import bpy

    source = scene.compositing_node_group
    if not scene.render.use_compositing or not grade._group_node(scene):
        raise ValueError("the item finish requires the Forge linear compositor")
    output = next(n for n in source.nodes if n.type == "GROUP_OUTPUT" and n.is_active_output)
    layers, = [n for n in source.nodes if n.type == "R_LAYERS"]
    layer = scene.view_layers.get(layers.layer) or bpy.context.view_layer
    targets = list(_materials(scene, finish))
    if any(layer.aovs.get(name) for name in gen3.CHANNELS):
        raise ValueError(f"item finish requires unused passes {gen3.CHANNELS}")
    with ExitStack() as stack:
        stack.callback(layer.update)
        stack.callback(layer.update_render_passes)
        stack.callback(setattr, layer, "use_pass_glossy_direct", layer.use_pass_glossy_direct)
        stack.callback(setattr, layer, "active_aov_index", layer.active_aov_index)
        tree = source.copy()
        stack.callback(bpy.data.node_groups.remove, tree)
        stack.callback(setattr, scene, "compositing_node_group", source)
        scene.compositing_node_group = tree
        layer.use_pass_glossy_direct = True
        for name in gen3.CHANNELS:
            entry = layer.aovs.add()
            stack.callback(layer.aovs.remove, entry)
            entry.name = name
            entry.type = "VALUE" if name == "ForgeMask" else "COLOR"
        for shader, row in targets:
            _write(shader, row, scene.objects[rig.SUN], stack)
        layer.update_render_passes()
        layer.update()
        sockets = tree.nodes[layers.name].outputs
        target = tree.nodes[output.name].inputs["Image"]
        image = gen3._finish(grade._Graph(tree), sockets, target.links[0].from_socket)
        tree.links.new(image, target)
        yield
