"""Blender-side modules. These import bpy and only run inside Blender.

  rig     builds the camera / sun / ground rig from a spec's geometry
  render  drives the base / shadow / glow passes and the frame loop
  bm      bmesh mesh generators (gears, revolves, lofts, rivets)
  mat     procedural materials, node math off Object coordinates

Everything here namespaces its scene objects under FORGE_ and touches nothing
else, so it is safe to call against a .blend you are actively sculpting in.
"""
