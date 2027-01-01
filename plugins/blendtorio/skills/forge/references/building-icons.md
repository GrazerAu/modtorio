# Building icon camera and visibility preview

Use `scripts/building_icons.py` through the [background launcher](../../../scripts/background.py).
It loads the first build view at rest, isolates parts in memory and renders with
the item camera. Use it to inspect a source or test framing. Its output alone
does not qualify as an icon design. It cannot separate joined geometry, move
or enlarge a tool, or choose which material slots should carry paint.

Supply a scratch JSON file. Replace the example build, tier and object names
with the project's own. Omit both `tier` and `surfaces` to compare the existing finish.

```json
{
  "studies": [{
    "build": "example-press",
    "tier": "example-tier",
    "surfaces": {"panel": ["Upper case*"], "accent": ["Press head*"]},
    "keep": ["Gantry post*", "Press head*"],
    "omit": ["Bolt*", "Steam puff*"],
    "min_px": 2,
    "views": [
      {"name": "framing", "yaw": 12, "tilt": 55}
    ]
  }]
}
```

From the engine root, use absolute paths for the input, a fresh output directory
and the script passed to Blender. Declare every view in the batch.

```powershell
python scripts/background.py --frames 1 -b --factory-startup --python-exit-code 1 -P "$PWD/scripts/building_icons.py" -- "$inputFile" "$outputDir"
```

Patterns match case-sensitive Blender object names. A surface replaces all slots
on matching objects for the preview. Check objects with several materials first.
`min_px` estimates a part's longest side relative to the largest part at 32 px.
It is a starting point. Inspect the result for lost supports and floating parts.
`keep` overrides both size and omission. The script saves each view and its
`study.json` under the build name. It never installs icons or saves the scene.
Only a complete study has a `study.json`. If a heat pipe reports stale surface
attributes, its shading depends on the camera. Omit the pipe if it is minor or
prepare an icon model with the correct material for that view. Rerun failed
studies in a fresh directory.
