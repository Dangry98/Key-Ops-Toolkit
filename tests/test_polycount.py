"""Headless checks for the Polycount List's counting and its cache.

Run with the add-on installed as an extension in the user_default repository:
    blender -b --factory-startup --python tests/test_polycount.py
Exits non-zero on failure.
"""

import sys
import traceback

import addon_utils
import bpy

MOD = "bl_ext.user_default.Key_Ops_Toolkit"
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def counted(PC, context):
    """{name: row} after one count, the way the list's draw does it."""
    PC.polycount.clear()
    PC.get_poly_count(context)
    return {row[0]: row for row in PC.polycount}


def tris_of(obj):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    m = ev.to_mesh()
    n = len(m.loop_triangles)
    ev.to_mesh_clear()
    return n


def run():
    addon_utils.enable(MOD, default_set=True)
    PC = sys.modules[MOD + ".operators.poly_count_list"]
    p = bpy.context.preferences.addons[MOD].preferences
    p.enable_polycount_list = True
    ctx = bpy.context
    wm = ctx.window_manager
    props = ctx.scene.keyops.polycount_props
    props.filter_by = 'ALL'
    props.show_only_enabled_collections = False
    props.polycount_use_selection_only = False
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)

    # the list is "shown" (the Toolkit panel's polycount view): the handler keeps it current
    wm.keyops.toolkit_panel_mode = {'POLYCOUNT_LIST'}
    PC._listen()

    bpy.ops.mesh.primitive_cube_add()
    a = ctx.active_object
    a.name = "A"
    bpy.ops.mesh.primitive_cube_add(location=(3, 0, 0))
    b = ctx.active_object
    b.name = "B"
    rows = counted(PC, ctx)
    check("counts both cubes", rows["A"][1] == 12 and rows["B"][1] == 12, str(rows))

    # two changes before the next count: both are seen (the handler adds them up)
    a.modifiers.new("Sub", 'SUBSURF').levels = 1
    ctx.view_layer.update()
    b.modifiers.new("Sub", 'SUBSURF').levels = 2
    ctx.view_layer.update()
    check("both changes are kept for the next count, not just the last update's",
          {a.session_uid, b.session_uid} <= PC._dirty, f"{len(PC._dirty)} marked")
    rows = counted(PC, ctx)
    check("two objects changed between counts: both recounted", rows["A"][1] == tris_of(a) and rows["B"][1] == tris_of(b),
          f"A {rows['A'][1]}/{tris_of(a)} B {rows['B'][1]}/{tris_of(b)}")
    check("a change the list counted is used, not counted again", not PC._dirty)

    # a deleted object and a new one in its place never get the old counts
    bpy.data.objects.remove(b)
    bpy.ops.mesh.primitive_plane_add(location=(6, 0, 0))
    c = ctx.active_object
    c.name = "B"
    rows = counted(PC, ctx)
    check("a new object named like a deleted one gets its own count", rows["B"][1] == 2, str(rows["B"]))
    check("the cache holds only objects still counted", set(PC.list_cache) == {a.session_uid, c.session_uid},
          f"{len(PC.list_cache)} entries")

    # collection instances: child collections count, and an edit inside one shows up
    coll = bpy.data.collections.new("Kit")
    child = bpy.data.collections.new("KitChild")
    coll.children.link(child)
    inner = bpy.data.objects.new("Inner", bpy.data.meshes.new("Inner"))
    bpy.ops.mesh.primitive_cube_add(location=(9, 0, 0))
    src = ctx.active_object
    inner.data = src.data.copy()
    bpy.data.objects.remove(src)
    deep = bpy.data.objects.new("Deep", inner.data.copy())
    coll.objects.link(inner)
    child.objects.link(deep)
    inst = bpy.data.objects.new("Instance", None)
    inst.instance_type = 'COLLECTION'
    inst.instance_collection = coll
    ctx.scene.collection.objects.link(inst)
    props.show_collection_instances = True
    ctx.view_layer.update()
    rows = counted(PC, ctx)
    check("a collection instance counts its child collections' objects too", rows["Instance"][1] == 24,
          str(rows.get("Instance")))
    inner.modifiers.new("Sub", 'SUBSURF').levels = 1
    ctx.view_layer.update()
    rows = counted(PC, ctx)
    check("an edit inside an instanced collection updates its count", rows["Instance"][1] == tris_of(inner) + 12,
          f"{rows['Instance'][1]} vs {tris_of(inner) + 12}")

    # every row has the same shape: sorting by time and drawing the time column work with instances shown
    check("every row has a time column", all(len(r) == 6 for r in PC.polycount), str({len(r) for r in PC.polycount}))
    PC.polycount_sorting = 'MS'
    try:
        PC.polycount.sort(key=PC.sortList)
        check("sorting by time with collection instances shown", True)
    except Exception as e:
        check("sorting by time with collection instances shown", False, repr(e))
    PC.polycount_sorting = 'TRIS'

    # the list closed: its handler goes and the cache is let go
    wm.keyops.toolkit_panel_mode = set()
    a.location.x += 1
    ctx.view_layer.update()
    bpy.app.timers.unregister(PC._stop_listening) if bpy.app.timers.is_registered(PC._stop_listening) else None
    PC._stop_listening()
    check("closing the list drops the cache", not PC.list_cache)

    addon_utils.disable(MOD, default_set=True)


try:
    run()
except Exception:
    traceback.print_exc()
    results.append(("exception", False, ""))

failed = [r for r in results if not r[1]]
print(f"{len(results) - len(failed)} passed, {len(failed)} failed")
sys.exit(1 if failed else 0)
