# Asset library growth and intake

Read this when deciding whether a local construction should become a reusable
part or whether to adopt a modelling technique. Use
`forge find "<component and intent>"` for discovery. Recipe `intents`
and the aliases in `forge/catalog.py` own search vocabulary.

## Source ownership

| Source | Owns |
|---|---|
| `skills/model/recipes/` | Conditional construction decisions and checked examples. |
| `forge/bl/bm.py` | Geometry operations independent of buildings. |
| `forge/bl/parts/` and `forge/bl/mat.py` | Reusable component and material code. |
| `<content>/<project>/_shared/` | Build code that several bundles of one project import, as `<project>_shared`. |
| `<content>/<project>/_shared/components/<id>/` | Detached authored Blender collections and their contracts. |
| The bundle `<content>/<project>/<build-id>/` | Asset-specific source and placement: the master `.blend`, `builds/` and `authoring/`. |

## Growth rule

Keep geometry that depends on a building's dimensions or construction local on
first use. A second real consumer triggers a promotion review. Extract a shared
implementation when its interface fits both consumers. Otherwise record why it
remains local. An approved visual rule can be recorded before its implementation
is reusable.

Author a detachable object directly in the library on first use when it reads
no host dimensions and changing the host changes only its placement. Search
before creating another copy. File a generator under its trade, such as `metal`
or `timber`. Package an authored collection through
[reuse-workflow.md](reuse-workflow.md#package-an-authored-component).

## Technique intake

Before adopting a technique, plugin or shortcut:

1. Preserve repeatable source. A generator must rebuild deterministically. An
   authored collection must append with resolved dependencies and remain editable.
   Verify and render either source in a disposable process. Follow
   [blend-workflow.md](blend-workflow.md) for source authority.
2. Choose the material treatment through [image-textures.md](image-textures.md).
   Geometry defines visible outlines, openings and major edge highlights.
   Materials carry variation below that scale.
3. Compare the candidate with the previous treatment at the intended game size
   and in the complete entity. Use the brief's vanilla references.
4. Verify the geometry, joints, dependencies and motion affected by the change.
5. Record the construction decision through
   [reuse-workflow.md](reuse-workflow.md#save-a-rule). Link its implementation or
   state that only a local example exists. Keep detailed measurements with the
   asset rather than duplicating them in the rule.
