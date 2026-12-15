"""Headless check for undo / redo in the custom menu editor.

Run with the add-on installed as an extension in the user_default repository:
    blender -b --factory-startup --python tests/test_menu_undo.py
Exits non-zero on failure.
"""

import importlib
import sys

import addon_utils
import bpy

MOD = "bl_ext.user_default.Key_Ops_Toolkit"
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


addon_utils.enable(MOD, default_set=True)
PM = importlib.import_module(f"{MOD}.pie_menus")
prefs = bpy.context.preferences.addons[MOD].preferences
if not prefs.pies:
    bpy.ops.keyops.pie_add(menu_type="MENU")

# background mode saves on every field change; in a window saves wait for the last change. Do it like a window.
SS = importlib.import_module(f"{MOD}.settings_store")
SS.save_soon = lambda name: SS._pending.add(name) if name in SS._sections else None


def edit_done():
    SS._flush()


PM.history_clear()
PM.history_record(prefs)
check("starting point recorded", PM._history["current"] is not None)

n = len(prefs.pies)
first = prefs.pies[0]
old_name = first.name
first.name = "Undo Test Name"
edit_done()
check("rename recorded as one step", len(PM._history["undo"]) == 1, str(len(PM._history["undo"])))

bpy.ops.keyops.pie_add(menu_type="MENU")
check("added menu", len(prefs.pies) == n + 1)
edit_done()
check("add recorded", len(PM._history["undo"]) == 2, str(len(PM._history["undo"])))

check("poll off outside the Menus tab", not PM._in_menu_editor(bpy.context))

check("undo add", PM.history_step(prefs, back=True) and len(prefs.pies) == n)
check("undo rename", PM.history_step(prefs, back=True) and prefs.pies[0].name == old_name, prefs.pies[0].name)
check("nothing more to undo", not PM.history_step(prefs, back=True))
check("redo rename", PM.history_step(prefs, back=False) and prefs.pies[0].name == "Undo Test Name")
check("redo add", PM.history_step(prefs, back=False) and len(prefs.pies) == n + 1)
check("nothing more to redo", not PM.history_step(prefs, back=False))

PM.history_step(prefs, back=True)
prefs.pies[0].name = "Branch"
edit_done()
check("new edit clears redo", not PM._history["redo"])

km = bpy.context.window_manager.keyconfigs.addon.keymaps.get("View2D Buttons List")
keys = [(k.type, bool(k.ctrl), bool(k.shift), k.properties.redo) for k in (km.keymap_items if km else []) if k.idname == "keyops.menu_undo"]
check("Ctrl+Z and Ctrl+Shift+Z mapped", sorted(keys) == [('Z', True, False, False), ('Z', True, True, True)], str(keys))

fails = [r for r in results if not r[1]]
print(f"menu undo: pass={len(results) - len(fails)} fail={len(fails)}")
sys.exit(1 if fails else 0)
