"""Library materials in Blender (BRIEF C3, STANDARD-materials.md).

`get(id)` points a material at its family group `FORGE_<Family>` and sets the group's inputs from
`forge/materials/<id>.toml` through `forge.materials.sockets`, so a build names a material id and
never relearns its values. Each family module builds its group: `metal` and `timber` from the worn
graphs, the rest new. `wear` holds the primitives they share, which `forge.bl.mat` re-exports for
the legacy worn groups.

Every group outputs `Shader` and one float per mask its schema names; `get` writes each mask to a
`wear_<mask>` shader AOV. Fields from `SRC_<KIND>_<name>` empties reach every family group's
`<Kind> Field` inputs through `wear.wear_sources`; run it after placing sources.

Imports stay inside the functions so `forge.bl.mat`, which imports `wear`, `metal` and `timber`
by name, loads no family module or library file.
"""

from __future__ import annotations

FAMILIES = ("metal", "timber", "masonry", "brick", "ceramic", "plaster", "fibre", "glass",
            "emissive")


def _module(family: str):
    from . import brick, ceramic, emissive, fibre, glass, masonry, metal, plaster, timber
    modules = {"metal": metal, "timber": timber, "masonry": masonry, "brick": brick,
               "ceramic": ceramic, "plaster": plaster, "fibre": fibre, "glass": glass,
               "emissive": emissive}
    if family not in modules:
        raise ValueError(f"no material family {family!r}; families: {', '.join(FAMILIES)}")
    return modules[family]


def group(family: str, rebuild: bool = False):
    """The family's shader group, built when missing, stale against its schema, or when `rebuild` is set."""
    import bpy

    from forge import materials as library

    module = _module(family)
    existing = bpy.data.node_groups.get(module.GROUP)
    if existing is not None and not rebuild and existing.get("forge_family") == family:
        from . import family as fam

        schema = library.schema(family)
        have_in = {s.name for s in existing.interface.items_tree
                   if s.item_type == "SOCKET" and s.in_out == "INPUT"}
        have_out = {s.name for s in existing.interface.items_tree
                    if s.item_type == "SOCKET" and s.in_out == "OUTPUT"}
        need_in = {row[0] for row in fam.inputs(family)}
        for _, (_, spec) in library.fields(schema).items():
            for choice_sockets in spec.get("choices", {}).values():
                need_in.update(choice_sockets)
        need_out = {m.title() for m in schema["masks"]}
        if need_in.issubset(have_in) and need_out.issubset(have_out):
            return existing
    return module.build()


def get(material_id: str, name: str | None = None, **overrides):
    """Material `name` (default `material_id`) on the library material's family group.

    `overrides` are look or wear keys of the family schema set inline by one build
    (STANDARD-materials section 2); a material with overrides takes its own `name`, so two looks
    never share one material. Rebuilds a material of the same name in place. Connects wear
    sources when `FORGE_WearSources` exists.
    """
    import bpy

    from forge import materials as library

    from . import wear

    if overrides and name is None:
        raise ValueError(f"{material_id}: a material with overrides needs its own name")
    record = library.get(material_id)
    family = record["family"]
    values = library.sockets(record, overrides)
    masks = library.schema(family)["masks"]
    mat = wear.group_material(name or material_id, group(family), values["group"], masks,
                              bpy.data.node_groups.get(wear.WEAR_SOURCES_GROUP))
    finish = getattr(_module(family), "finish_material", None)
    if finish is not None:
        finish(mat, values["nodes"])
    mat["forge_material"] = material_id
    return mat
