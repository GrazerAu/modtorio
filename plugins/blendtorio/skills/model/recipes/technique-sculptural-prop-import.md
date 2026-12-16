---
name: technique/sculptural-prop-import
kind: technique
status: candidate
intents: import a statue, sculptural prop, image to 3D, image-to-3D, generated mesh, ornate figure, organic focal piece, idol, carved animal, hero statue, supplied sculpt, external model import, scanned prop, sculpted mesh, organic body part, rock form, decimate import
impl: none
last_verified: 2026-12-16 (against scripts/mcp.py import_mesh_source, forge/review_gate.py supplied_geometry and forge/construction.py topology_metrics)
summary: Bring an Image-to-3D, scanned or sculpted mesh into a build with forge scene import-mesh, cleaned closed, decimated to budget, licensed and dressed in library materials.
---

# Sculptural prop import

WHAT
: A mesh made outside the parametric build, by Image-to-3D, a scan or sculpting in Blender,
  imported with `forge scene import-mesh`, cleaned, decimated and dressed in library materials,
  then saved in the bundle so every later revision is checked against it.

APPLIES WHEN
: The form is organic or sculptural and parts cannot reach it without rounds of manual
  sculpting: a statue, an ornate figure, an idol in a niche, a carved animal, a rock or outcrop,
  a sculpted body part such as a hull, a hide or a heap. It may be a focal piece or one component
  of a larger build.

DO NOT APPLY
: Flat-faced, repeated or working parts: walls, roofs, machine housings, frames, pipes, gears or
  anything with a working motion. Build those from the parts library and its recipes.
: Small or repeated props the library already holds. A rope coil or a jar is a part.
: A mesh whose source and licence the owner has not agreed.

## PREFERRED METHOD

1. Generate or obtain the mesh. Record in the bundle's `brief.md` the source, the tool or author,
   the licence and the date, and keep the licence text when it requires attribution. A piece with
   no licence that allows shipping is not used.
2. Import it into the live session:
   `forge scene import-mesh <file.glb|.gltf|.obj|.fbx> --tiles W [--decimate N] [--fill-holes]`.
   It keeps only mesh objects, bakes their transforms, scales the import so its wider footprint
   side spans `W` tiles, centres it at the origin on Z=0, strips the materials and images it
   brought, files it in `Import_<stem>` and reports non-manifold, boundary and wire edges. The
   session checkpoints first. Name each object for what it is.
3. Make it a closed solid. Merge by distance, fill holes (`--fill-holes` caps every open boundary,
   intentional openings included), remove loose parts and interior shells, then recalculate
   normals outward. Run the normals and mesh-repair recipe's checks until the
   mesh has no boundary or non-manifold edges and a positive signed volume, the same measures
   `construction_topology` reports.
4. Hold it to a budget. Decimate (`--decimate` takes a ratio below 1 or a target triangle count,
   or use a Decimate modifier afterwards) until the evaluated mesh is under about 50,000 faces,
   and lower when the piece covers under one tile at game size. Detail finer than about 0.03 tile is one
   pixel at 32 px per tile and is wasted.
5. Separate what is fused. Straps, loads, ropes, tools or jewellery welded into the sculpt are
   not the subject. Cut each one out and remodel it as its own object, or name it in `brief.md`
   as kept, as the model workflow's bare and dressed comparison requires.
6. Save that cleaned mesh, unedited from here on, as a `.blend` in the bundle. Declare it in
   `review.json` as `supplied_geometry` with its bundle path. Any later move, rescale or edit of
   the object then fails review unless the `changed` or `replaced` map lists it with a reason.
7. Dress it in the project library's materials
   (`forge library append <project>-materials --material <class>.<variant>`),
   never the imported textures or a fresh local material. A mesh that replaces an existing part
   keeps that part's transform, modifiers and materials through `forge scene swap`. The library tags keep `material_library` clean,
   and real material breakup keeps it out of `plain_parts`.
8. Tag it with the parts tag helper for imported geometry, with its material and form, so the
   construction check sees it as covered rather than unsupported.

AGAINST THE NEAREST ALTERNATIVE
: A build from library parts stays editable and passes every rule by construction. It wins for
  anything with flat faces, repeats or motion. The import wins for organic or sculptural form that
  parts cannot reach without rounds of sculpting.

GAME SIZE
: The silhouette carries the piece. Judge it at 32 px per tile against its neighbours before
  spending budget on surface detail.

AVOID BY DEFAULT
: Shipping the raw generated mesh, with its open shells, flipped normals and baked lighting.
: Imported image textures in place of library materials.
: Editing the declared source `.blend` after declaring it.

EXCEPTIONS
: The owner supplies the sculpt. It goes in as supplied geometry exactly as given, and only the
  owner's changes are listed.

VERIFY
: The supplied geometry table in `forge review --preview` lists the piece as kept, or names each
  change with its reason.
: The object's topology has 0 boundary, 0 non-manifold and 0 inconsistent edges and a positive
  signed volume, and its evaluated face count is inside the budget in step 4.
: `brief.md` names the source and licence. `plain_parts` and `material_library` report no finding
  for it.
: Close-up and at game size: nothing fused remains that the brief does not name as kept.

PROMOTE
: When a reviewed asset ships a piece imported this way, propose `canonical` with it as the
  exemplar.
