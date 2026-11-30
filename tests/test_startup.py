"""Headless checks that keep add-on startup fast without changing what it does.

Run with the add-on installed as an extension in the user_default repository:
    blender -b --factory-startup --python tests/test_startup.py
Exits non-zero on failure.
"""

import os
import sys
import traceback

import addon_utils
import bpy

MOD = "bl_ext.user_default.Key_Ops_Toolkit"
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def run():
    numpy_before = "numpy" in sys.modules
    addon_utils.enable(MOD, default_set=True)
    check("enables", MOD in bpy.context.preferences.addons)
    pkg = sys.modules[MOD]
    PM = pkg.pie_menus
    SS = pkg.settings_store
    p = bpy.context.preferences.addons[MOD].preferences

    # numpy is only imported when a tool needs it
    if numpy_before:
        print("SKIP numpy was already imported before the add-on")
    else:
        check("starting does not import numpy", "numpy" not in sys.modules)

    # icons are registered at startup but read later, by a timer
    PU = sys.modules[MOD + ".utils.pref_utils"]
    check("startup icon timer is waiting", bpy.app.timers.is_registered(PU._finish_starting))
    check("icon pixels not read yet", PU._starting)  # previews have no icon ids in background mode, so no id check here

    # the icon palette's tabs are worked out on first use, and still sort icons correctly
    check("icon categories not built at startup", PM._icon_cats is None)
    cats = PM.icon_categories()
    check("icon categories: Modifiers tab", cats.get("MOD_ARRAY") == "MODIFIERS")
    check("icon categories: Objects tab", cats.get("MESH_CUBE") == "OBJECTS")

    # reading pie_menus.json does not write it straight back, and gives the same pies and shortcuts
    SS.save_section("pie_menus")
    path = SS.section_path("pie_menus")
    check("pie_menus.json saved", os.path.isfile(path))
    before = (os.path.getmtime(path), os.path.getsize(path))
    n_pies, n_keys = len(p.pies), PM.live_count()
    os.utime(path, (1_000_000_000, 1_000_000_000))  # a fixed old time: any write moves it
    PM.load_from_disk()
    check("loading pies does not rewrite the file", os.path.getmtime(path) == 1_000_000_000)
    check("loading pies keeps the pie count", len(p.pies) == n_pies, f"{len(p.pies)} vs {n_pies}")
    check("loading pies keeps the shortcuts", PM.live_count() == n_keys, f"{PM.live_count()} vs {n_keys}")
    check("file size unchanged", os.path.getsize(path) == before[1])

    # a real change is still saved
    pie = p.pies[0]
    pie.enabled = not pie.enabled
    check("changing a pie saves the file", os.path.getmtime(path) != 1_000_000_000)
    pie.enabled = not pie.enabled

    # Select Similar reads attributes with numpy dtypes given by name
    SSim = sys.modules[MOD + ".operators.select_similar"]
    mesh = bpy.data.meshes.new("keyops_startup_test")
    mesh.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    for name, kind in (("f", "FLOAT"), ("i", "INT"), ("b", "BOOLEAN"), ("v", "FLOAT_VECTOR"), ("c", "FLOAT_COLOR")):
        mesh.attributes.new(name, kind, "POINT")
    mesh.attributes["f"].data[1].value = 2.5
    mesh.attributes["b"].data[2].value = True
    vals = SSim._attribute_values(mesh)
    check("select similar reads every attribute type", {"f", "i", "b", "v", "c"} <= set(vals), str(sorted(vals)))
    check("select similar float values", "f" in vals and list(vals["f"]) == [0.0, 2.5, 0.0])
    check("select similar bool values", "b" in vals and list(vals["b"]) == [0.0, 0.0, 1.0])
    check("select similar vector width", "v" in vals and len(vals["v"]) == 9)
    bpy.data.meshes.remove(mesh)

    # the lazy numpy stand-in behaves like numpy
    LN = sys.modules[MOD + ".utils.lazy_numpy"]
    import numpy
    check("lazy numpy gives numpy's functions", LN.np.zeros is numpy.zeros and LN.np.float32 is numpy.float32)

    addon_utils.disable(MOD, default_set=True)
    check("disables", MOD not in bpy.context.preferences.addons)
    check("startup icon timer removed on disable", not bpy.app.timers.is_registered(PU._finish_starting))


try:
    run()
except Exception:
    traceback.print_exc()
    results.append(("exception", False, ""))

failed = [r for r in results if not r[1]]
print(f"{len(results) - len(failed)} passed, {len(failed)} failed")
sys.exit(1 if failed else 0)
