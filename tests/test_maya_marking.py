"""Headless checks for the Maya marking menu presets.

1. Add Preset > Add All adds every Maya menu once, on Maya's keys, with the Marking style.
2. The five Shift + right-click menus share the key: each one's Show When picks the menu Maya shows for
   nothing selected, an object, vertices, edges or faces, and the key editor doesn't call them a clash.
3. Every item of every Maya menu and submenu can run where Maya shows it. Tools that follow the mouse are
   only checked for being available (poll), since nothing can end them in background mode.
4. A flick in each direction picks Maya's item there, and turning the mark after a submenu item opens it
   at the corner, as in Maya.

Run with: powershell -ExecutionPolicy Bypass -File scripts/test.ps1 -Tests tests/test_maya_marking.py
"""
import sys
import traceback

import addon_utils
import bmesh
import bpy

MOD = "bl_ext.user_default.Key_Ops_Toolkit"
results = []
# tools that follow the mouse until a click or Esc: only their poll is checked
MODAL = {"mesh.knife_tool", "mesh.loopcut_slide", "mesh.offset_edge_loops_slide", "mesh.rip_move",
         "mesh.point_normals", "transform.edge_crease", "transform.vert_crease", "transform.edge_slide",
         "transform.tosphere", "object.quadriflow_remesh"}
# Blender fills a tool's keymap in only with a real key configuration: in background mode Poly Build can't start
BACKGROUND_ONLY = {"name='builtin.poly_build'"}
# operators that rightly do nothing on a single cube (Maya's Separate reports the same)
NOTHING_TO_DO = {"mesh.separate"}


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))


def ov():
    win = bpy.context.window_manager.windows[0]
    area = max((a for a in win.screen.areas if a.type == 'VIEW_3D'), key=lambda a: a.width * a.height)
    region = next(r for r in area.regions if r.type == 'WINDOW')
    return dict(window=win, screen=win.screen, area=area, region=region)


def scene(state):
    """OBJECT_NONE: two cubes, nothing selected. OBJECT: both selected, the first active.
    VERT / EDGE / FACE: Edit Mode on the first cube in that select mode, its top face selected.
    ONE_EDGE: edge select mode, one edge selected."""
    with bpy.context.temp_override(**ov()):
        if bpy.context.object and bpy.context.object.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for o in list(bpy.data.objects):
            bpy.data.objects.remove(o)
        bpy.ops.mesh.primitive_cube_add(location=(3, 0, 0))  # a second mesh, for Combine and Booleans
        other = bpy.context.active_object
        bpy.ops.mesh.primitive_cube_add()
        cube = bpy.context.active_object
        other.select_set(state == 'OBJECT')
        cube.select_set(state != 'OBJECT_NONE')
        bpy.context.view_layer.objects.active = cube
        if state in ('VERT', 'EDGE', 'FACE', 'ONE_EDGE'):
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_mode(type='EDGE' if state == 'ONE_EDGE' else state)
            bpy.ops.mesh.select_all(action='DESELECT')
            bm = bmesh.from_edit_mesh(cube.data)
            if state == 'ONE_EDGE':
                bm.edges.ensure_lookup_table()
                bm.edges[0].select = True
            else:
                for f in bm.faces:
                    f.select = f.normal.z > 0.9
            bm.select_flush_mode()
            bmesh.update_edit_mesh(cube.data)
    return cube


STATE = {"marking_select_uv": 'EDGE', "marking_create": 'OBJECT_NONE', "marking_poly_tools": 'OBJECT', "marking_vertex_tools": 'VERT',
         "marking_edge_tools": 'EDGE', "marking_face_tools": 'FACE', "marking_convert": 'EDGE',
         "marking_sub_merge_verts": 'VERT', "marking_sub_vertex_normals": 'VERT', "marking_sub_merge_edges": 'EDGE',
         "marking_sub_spin": 'ONE_EDGE', "marking_sub_soften_edges": 'EDGE', "marking_sub_face_normals": 'FACE',
         "marking_sub_grow": 'EDGE', "marking_sub_shrink": 'EDGE', "marking_sub_loop": 'EDGE',
         "marking_sub_ring": 'EDGE'}


def run_op(idname, props, modal):
    """Run one operator the way the menu would, or only check it's available for a modal tool."""
    PM = sys.modules[MOD + ".pie_menus"]
    mod, name = idname.split(".", 1)
    if name not in dir(getattr(bpy.ops, mod)):
        raise RuntimeError(f"{idname} doesn't exist in this Blender")
    op = getattr(getattr(bpy.ops, mod), name)
    # move macros (extrude and move, duplicate and move) start a transform: Blender 4.2 crashes running one
    # with no window to draw in
    if modal or idname in MODAL or idname.endswith("_move") or idname.endswith("_move_normal"):
        if not op.poll():
            raise RuntimeError(f"{idname}: poll() failed")
        return {'FINISHED'}
    return op('EXEC_DEFAULT', **PM._parse_props_strict(props))


def run():
    addon_utils.enable(MOD, default_set=True)
    PM = sys.modules[MOD + ".pie_menus"]
    MM = sys.modules[MOD + ".marking_menu"]
    p = bpy.context.preferences.addons[MOD].preferences
    if not p.pies_installed:
        PM.install_presets(p, "BLENDER_PLUS")
    for pie in p.pies:  # only the Maya menus on their keys
        pie.enabled = False

    # ---- 1. Add All
    before = len(p.pies)
    bpy.ops.keyops.pie_add(preset=PM.MAYA_ALL)
    top = sorted(pr["id"] for pr in PM.PRESETS if pr["id"] in PM.MAYA_PRESETS and not pr.get("sub"))
    added = list(p.pies)[before:]
    check("Add All adds every Maya menu", sorted(x.preset for x in added if not x.owner) == top,
          [x.preset for x in added if not x.owner])
    bpy.ops.keyops.pie_add(preset=PM.MAYA_ALL)
    check("Add All twice adds nothing new", len(p.pies) == before + len(added))
    check("every Maya menu opens as a marking menu", all(PM.uses_marking(x) for x in added))
    # icons as Maya has them: its polygon tool menus show one per tool, its other menus none
    icon_of = {(x.preset, it.label): it.icon for x in added if not x.owner for it in x.items if not PM._is_empty(it)}
    check("Maya's tools keep their icons", all(icon_of.get(k) for k in (
        ("marking_poly_tools", "Extrude"), ("marking_poly_tools", "Multi-Cut"), ("marking_edge_tools", "Bevel Edge"),
        ("marking_create", "Cube"), ("marking_poly_tools", "Smooth"))))
    check("Maya's submenu items, Multi-Cut in the vertex menu and the option menus have no icons", not any(
        icon_of.get(k) for k in (("marking_poly_tools", "Soften/Harden Edges"), ("marking_vertex_tools", "Multi-Cut"),
                                 ("marking_move", "World"), ("marking_convert", "To Edges"),
                                 ("marking_select", "Vertex"), ("marking_views", "Top View"))))
    yours = next(x for x in added if x.preset == "marking_move" and not x.owner)
    yours.items[0].icon = "ORIENTATION_GLOBAL"
    check("an icon you give an item still shows", MM.item_icons(yours).get(0) == "ORIENTATION_GLOBAL")
    yours.items[0].icon = ""
    check("Maya's submenus belong to the menu that opens them", all(x.owner for x in added
                                                                    if PM.PRESET_BY_ID[x.preset].get("sub")))
    for x in added:
        x.enabled = True
    PM.sync_keymaps()
    mine = {x.preset: x for x in added if not x.owner}
    shift_rmb = [x for x in added if not x.owner and x.key == "RIGHTMOUSE" and x.shift and not x.ctrl]
    check("five menus share Shift + right-click", len(shift_rmb) == 5, [x.name for x in shift_rmb])
    check("the shared key isn't reported as a clash", all(not PM.key_conflicts(x)[0] for x in shift_rmb),
          [(x.name, PM.key_conflicts(x)[0]) for x in shift_rmb])
    check("W + click is shown as Maya's key", PM._preset_key_text(PM.PRESET_BY_ID["marking_move"]) == "W + Left Mouse",
          PM._preset_key_text(PM.PRESET_BY_ID["marking_move"]))

    # ---- 2. which Shift + right-click menu opens where
    def keymap_runs(pie):  # Blender only runs the keymaps of the mode you're in (Object Mode, Mesh...)
        return bool(set(PM.pie_keymap_names(pie)) & set(PM._keymap_chain(bpy.context)))

    for state, want in (('OBJECT_NONE', "marking_create"), ('OBJECT', "marking_poly_tools"),
                        ('VERT', "marking_vertex_tools"), ('EDGE', "marking_edge_tools"),
                        ('FACE', "marking_face_tools")):
        scene(state)
        with bpy.context.temp_override(**ov()):
            opens = [x.preset for x in shift_rmb if keymap_runs(x) and PM.works_here(bpy.context, x)
                     and PM.condition_ok(bpy.context, x)]
        check(f"Shift + right-click with {state} opens only {want}", opens == [want], opens)
    scene('EDGE')
    with bpy.context.temp_override(**ov()):
        bpy.context.scene.tool_settings.mesh_select_mode = (True, True, False)
        opens = [x.preset for x in shift_rmb if keymap_runs(x) and PM.works_here(bpy.context, x)
                 and PM.condition_ok(bpy.context, x)]
    check("with several select modes on, the vertex tools open", opens == ["marking_vertex_tools"], opens)

    # ---- 3. every item runs
    for pie in list(p.pies):
        if pie.preset not in PM.MAYA_PRESETS:
            continue
        state = STATE.get(pie.preset, 'OBJECT')
        for i, item in enumerate(pie.items):
            if PM._is_empty(item) or item.kind == PM.SUB:
                continue
            name = f"runs: {pie.name} > {item.label}"
            try:
                scene(state)
                with bpy.context.temp_override(**ov()):
                    if item.kind == PM.MACRO:
                        for st in item.steps:
                            if (st.idname == "object.mode_set" and "SCULPT" in st.props) or st.props in BACKGROUND_ONLY:
                                continue
                            result = run_op(st.idname, st.props, st.interactive)
                            if 'CANCELLED' in result and st.idname in NOTHING_TO_DO:
                                break
                            if 'CANCELLED' in result:
                                raise RuntimeError(f"step {st.idname} was cancelled")
                    elif item.kind == PM.O:
                        run_op(item.idname, item.props, False)
                    else:  # a setting: change it, then put it back
                        PM.run_item(bpy.context, pie, i, undo=False)
                        PM.run_item(bpy.context, pie, i, undo=False)
                check(name, True)
            except Exception as e:  # noqa: BLE001
                check(name, False, (str(e).strip().splitlines() or [type(e).__name__])[-1])

    # ---- One Option items set their option and show a tick; pick-several settings toggle
    mv = mine["marking_move"]
    scene('OBJECT')
    bpy.context.scene.transform_orientation_slots[0].type = 'LOCAL'
    with bpy.context.temp_override(**ov()):
        PM.run_item(bpy.context, mv, 0, undo=False)  # World
        check("a One Option item sets the orientation", bpy.context.scene.transform_orientation_slots[0].type == 'GLOBAL')
        check("the marking menu ticks the option that's set", MM.item_check(mv.items[0]) is True
              and MM.item_check(mv.items[4]) is False)
        check("operators show no checkbox", MM.item_check(next(it for it in mv.items if it.label == "Move Options")) is None)
    snap = next(x for x in p.pies if x.preset == "marking_sub_snap")
    ts = bpy.context.scene.tool_settings
    had = 'VERTEX' in ts.snap_elements
    with bpy.context.temp_override(**ov()):
        PM.run_item(bpy.context, snap, 7, undo=False)  # Vertex
    check("a pick-several option is toggled", ('VERTEX' in ts.snap_elements) != had)

    # ---- the list under a menu: one panel, rows with no gap, Maya's dividers where the menu has empty items
    tools = mine["marking_poly_tools"]
    scene('OBJECT')
    look = MM._look()
    with bpy.context.temp_override(**ov()):
        rows = MM.marking_list_boxes(tools, PM.pie_extras(bpy.context, list(tools.items)), 500, 400, look, 1.0, 1.0)
    bh = MM.marking_box_height(look, 1.0)
    flags = [r[9] for r in rows]
    check("list rows are drawn as one panel", all(f.get("list") for f in flags))
    gaps = [round(a[1] - (b[1] + bh) - (MM.LIST_SEP if fb.get("sep") else 0), 3)
            for a, b, fb in zip(rows, rows[1:], flags[1:])]
    check("list rows touch, a divider only where Maya has one", set(gaps) == {0} and sum(f["sep"] for f in flags) == 5,
          (gaps, [r[5] for r, f in zip(rows, flags) if f["sep"]]))
    p.active_pie = list(p.pies).index(tools)
    n = len(tools.items)
    bpy.ops.keyops.menu_item_insert(kind=PM.N, at_end=True)  # Add Extra > Separator
    tools = mine["marking_poly_tools"] = next(x for x in p.pies if x.uid == tools.uid)
    check("Add Extra > Separator adds an empty item: a divider", len(tools.items) == n + 1 and tools.items[-1].kind == PM.N)
    tools.items.remove(len(tools.items) - 1)

    # ---- 4. flicks: Maya's item in each direction, and dragging on through a submenu
    class Event:
        def __init__(self, x, y):
            self.mouse_x, self.mouse_y = x, y

    def pick(pie, dx, dy, st=None):
        o = ov()
        if st is None:
            st = MM.MenuState(pie, Event(500, 400), "RIGHTMOUSE", o["region"])
        lv = st.levels[-1]
        st.mx, st.my = lv.x + dx, lv.y + dy
        st.far = (st.mx, st.my)  # a straight stroke: the direction is read from where it got to
        with bpy.context.temp_override(**o):
            got_pie, index, dist = st._active(bpy.context)
        return st, got_pie, index, dist

    far = 140
    sel = mine["marking_select"]
    scene('OBJECT')
    for (dx, dy), label in (((-far, 0), "Vertex"), ((far, 0), "UV"), ((0, -far), "Face"), ((0, far), "Edge"),
                            ((far, far), "Object Mode"), ((far, -far), "Multi")):
        _st, got, index, _d = pick(sel, dx, dy)
        check(f"Selection Modes: flick {dx:+d},{dy:+d} picks {label}",
              index is not None and got.items[index].label == label, index is not None and got.items[index].label)
    _st, _got, index, _d = pick(sel, 2, 1)
    check("no pick at the centre", index is None)
    _st, _got, index, _d = pick(sel, -far, far)
    check("an empty direction picks nothing", index is None)

    cube = scene('FACE')
    conv = mine["marking_convert"]
    st, got, index, dist = pick(conv, far, far)
    target = MM.WM_OT_keyops_marking_menu._sub_pie(None, got, index)
    check("Convert: up-right is Grow Selection, a submenu", got.items[index].label == "Grow Selection" and target)

    class Driver:  # the marking menu operator's stroke following, without a window
        Op = MM.WM_OT_keyops_marking_menu

        def __init__(self, st):
            self.st = st

        def _sub_pie(self, pie, index):
            return self.Op._sub_pie(self, pie, index)

        def _open_sub(self, context, target, at=None):
            return self.Op._open_sub(self, context, target, at)

    st = MM.MenuState(conv, Event(500, 400), "RIGHTMOUSE", ov()["region"])
    drv = Driver(st)
    with bpy.context.temp_override(**ov()):
        for n in range(1, 11):  # a stroke up-right, past Grow Selection
            st.mx, st.my = 500 + 14 * n, 400 + 14 * n
            MM.WM_OT_keyops_marking_menu._stroke(drv, bpy.context)
        for n in range(1, 11):  # then the mark turns up: the submenu opens at the corner
            st.mx, st.my = 640, 540 + 14 * n
            MM.WM_OT_keyops_marking_menu._stroke(drv, bpy.context)
        got, index, _d = st._active(bpy.context)
    check("turning the mark after Grow Selection opens its menu at the corner", len(st.levels) == 2
          and st.levels[1].uid == target.uid, len(st.levels))
    check("on up from the corner: Grow Along Loop", index is not None and got.items[index].label == "Grow Along Loop",
          index is not None and got.items[index].label)
    index = next(i for i, it in enumerate(target.items) if it.label == "Grow")
    got = target
    n0 = sum(f.select for f in bmesh.from_edit_mesh(cube.data).faces)
    with bpy.context.temp_override(**ov()):
        PM.run_item(bpy.context, got, index, undo=False)
    n1 = sum(f.select for f in bmesh.from_edit_mesh(cube.data).faces)
    check("Grow grows the selection", n1 > n0, f"{n0} -> {n1}")

    cube = scene('EDGE')
    with bpy.context.temp_override(**ov()):
        bpy.ops.mesh.select_all(action='DESELECT')
        bm = bmesh.from_edit_mesh(cube.data)
        bm.edges.ensure_lookup_table()
        bm.edges[0].select = True
        bmesh.update_edit_mesh(cube.data)
    _st, got, index, _d = pick(mine["marking_edge_tools"], -far, -far)
    check("Edge Tools: down-left is Delete Edge", index is not None and got.items[index].label == "Delete Edge")
    with bpy.context.temp_override(**ov()):
        PM.run_item(bpy.context, got, index, undo=False)
    check("Delete Edge dissolves the edge", len(bmesh.from_edit_mesh(cube.data).edges) < 12)
    scene('OBJECT')
    addon_utils.disable(MOD, default_set=True)


try:
    run()
except Exception:
    traceback.print_exc()
    results.append(("no exceptions", False, "see traceback"))

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
sys.exit(1 if failed else 0)
