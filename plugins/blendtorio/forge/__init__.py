"""Blender -> Factorio sprite pipeline.

Import layout matters here, because this package is imported by two different
Python interpreters:

  forge.contract, forge.lua   pure Python. Safe everywhere.
  forge.sheet                 needs Pillow. System Python only -- Blender does
                              not bundle PIL.
  forge.bl.*                  needs bpy. Blender only.

So this module imports nothing eagerly. Ask for what you need.
"""

__version__ = "0.5.12"
