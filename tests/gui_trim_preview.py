"""GUI test: Edge Trim modifier from a shortcut in a real window (so Blender shows its redo panel), with the trim sheet
preview drawn in the 3D View from the material's base color texture. Run by scripts/test.sh --gui."""
import math
import sys
import traceback

import addon_utils
import bpy

MOD = "bl_ext.user_default.Key_Ops_Toolkit"
addon_utils.enable(MOD, default_set=True)
_w = sys.modules[MOD + ".ui.welcome"]
if bpy.app.timers.is_registered(_w._show_welcome):
    bpy.app.timers.unregister(_w._show_welcome)  # the first-run welcome would take the key press
pv = sys.modules[MOD + ".ui.trim_preview"]


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def view3d():
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                return win, area, next(r for r in area.regions if r.type == 'WINDOW')
    return None, None, None


def setup():
    try:
        for o in list(bpy.data.objects):
            bpy.data.objects.remove(o)
        img = bpy.data.images.new("Sheet", 16, 16)
        img.pixels = [c for i in range(256) for c in ((i // 32) / 8.0, 0.5, 0.2, 1.0)]
        mat = bpy.data.materials.new("Trim Sheet")
        mat.use_nodes = True
        tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
        tex.image = img
        mat.node_tree.links.new(tex.outputs["Color"], mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
        bpy.ops.mesh.primitive_cube_add(size=2)
        km = bpy.context.window_manager.keyconfigs.addon.keymaps.new("Window", space_type='EMPTY')
        kmi = km.keymap_items.new("keyops.edge_trim_live", 'F7', 'PRESS')
        kmi.properties.material = "Trim Sheet"
        kmi.properties.strips = 4
        kmi.properties.strip = 2
        kmi.properties.angle = math.radians(20)
        bpy.app.timers.register(close_splash, first_interval=1.0)
    except Exception:
        traceback.print_exc()
        finish()
    return None


def close_splash():
    win, area, region = view3d()
    # close Blender's splash screen (factory startup): Esc, then a click in empty space
    win.event_simulate(type='ESC', value='PRESS', x=10, y=10)
    win.event_simulate(type='ESC', value='RELEASE', x=10, y=10)
    x, y = region.x + int(region.width * 0.9), region.y + int(region.height * 0.1)
    win.event_simulate(type='MOUSEMOVE', value='NOTHING', x=x, y=y)
    win.event_simulate(type='LEFTMOUSE', value='PRESS', x=x, y=y)
    win.event_simulate(type='LEFTMOUSE', value='RELEASE', x=x, y=y)
    bpy.app.timers.register(press, first_interval=0.5)
    return None


def properties_space():
    win = bpy.context.window_manager.windows[0]
    area = next(a for a in win.screen.areas if a.type == 'PROPERTIES')
    return area, area.spaces.active


def press():
    win, area, region = view3d()
    cube = bpy.data.objects["Cube"]  # the click above deselected it
    cube.select_set(True)
    bpy.context.view_layer.objects.active = cube
    _parea, space = properties_space()
    space.context = 'OBJECT'  # (making the trim switches it to the Modifiers tab by itself)
    x, y = region.x + region.width // 2, region.y + region.height // 2
    win.event_simulate(type='MOUSEMOVE', value='NOTHING', x=x, y=y)
    win.event_simulate(type='F7', value='PRESS', x=x, y=y)
    win.event_simulate(type='F7', value='RELEASE', x=x, y=y)
    bpy.app.timers.register(after, first_interval=1.5)
    return None


def after():
    try:
        win, area, region = view3d()
        trim = bpy.context.active_object
        mod = pv.live_mod(trim)
        check("Shortcut makes a Edge Trim modifier", mod is not None, trim.name if trim else "none")
        hud = next((r for r in area.regions if r.type == 'HUD'), None)
        check("Its redo panel is shown", hud is not None and hud.width > 1 and hud.height > 1,
              f"{hud.width}x{hud.height}" if hud else "no HUD")
        check("Preview is on", bpy.context.window_manager.keyops.keyops_trim_preview and pv.is_on())
        check("Preview drew the trim's UVs on the base color texture", pv._cache["key"] is not None and
              bool(pv._cache["lines"]) and pv._cache["image"] is not None and pv._cache["image"].name == "Sheet",
              str(pv._cache["key"]))
        check("Only a box is drawn over the part of the sheet the UVs use (the sheet shows through)",
              not pv._cache["fill"] and len(pv._cache["lines"] or ()) == 8)
        check("... with every UV edge drawn very faintly under it", bool(pv._cache.get("wire")) and pv.WIRE[3] <= 0.2,
              str(len(pv._cache.get("wire") or ())))
        vs = [uv[1] for uv in pv._cache["lines"] or ()]
        check("The UVs sit on strip 2 of 4 (V 0.5-0.75)", vs and min(vs) > 0.5 - 1e-4 and max(vs) < 0.75 + 1e-4,
              f"{min(vs):.3f}-{max(vs):.3f}" if vs else "none")
        _parea, space = properties_space()
        check("Making the trim opened the Modifiers tab", space.context == 'MODIFIER', space.context)
        # another tab while the redo panel is still open (the trim being tuned): still shown
        space.context = 'OBJECT'
        bpy.app.timers.register(other_tab, first_interval=0.6)
        return None
    except Exception:
        traceback.print_exc()
    finish()
    return None


def other_tab():
    try:
        win, area, region = view3d()
        check("Another tab, the redo panel still open: the preview is still shown (the trim is being tuned)",
              region.as_pointer() in pv._state["frames"])
        _parea, space = properties_space()
        space.context = 'MODIFIER'
        bpy.app.timers.register(modifier_tab, first_interval=0.6)
    except Exception:
        traceback.print_exc()
        finish()
    return None


def modifier_tab():
    try:
        win, area, region = view3d()
        check("The Modifiers tab again (the trim's modifier active): shown again",
              region.as_pointer() in pv._state["frames"])
        bpy.app.timers.register(drag, first_interval=0.1)
    except Exception:
        traceback.print_exc()
        finish()
    return None


def _frame():
    win, area, region = view3d()
    (fx0, fy0, fx1, fy1), at, scale = pv._state["frames"][region.as_pointer()]
    return win, region, (fx0, fy0, fx1, fy1), at, scale


def _mouse_drag(win, region, x, y, dx, dy):
    x, y = region.x + int(x), region.y + int(y)
    win.event_simulate(type='MOUSEMOVE', value='NOTHING', x=x, y=y)
    win.event_simulate(type='LEFTMOUSE', value='PRESS', x=x, y=y)
    for k in range(1, 6):
        win.event_simulate(type='MOUSEMOVE', value='NOTHING', x=x + dx * k // 5, y=y + dy * k // 5)
    win.event_simulate(type='LEFTMOUSE', value='RELEASE', x=x + dx, y=y + dy)


def drag():
    try:
        win, region, (fx0, fy0, fx1, fy1), at, scale = _frame()
        drag.before = (at, pv._state["size"], [o.name for o in bpy.context.selected_objects])
        _mouse_drag(win, region, (fx0 + fx1) / 2, (fy0 + fy1) / 2 - 20, 150, 60)  # (the middle of the sheet)
        bpy.app.timers.register(dragged, first_interval=0.5)
    except Exception:
        traceback.print_exc()
        finish()
    return None


def dragged():
    try:
        win, region, (fx0, fy0, fx1, fy1), at, scale = _frame()
        (bx, by), size0, sel0 = drag.before
        check("Dragging the preview moves it", abs(at[0] - bx - 150) < 3 and abs(at[1] - by - 60) < 3,
              f"{at} from {(bx, by)}")
        check("... and doesn't select or deselect anything under it",
              [o.name for o in bpy.context.selected_objects] == sel0)
        drag.before = (at, pv._state["size"], sel0)
        g = pv.GRIP * scale / 2
        _mouse_drag(win, region, fx1 - g, fy1 - g, 80, 80)  # (the grip, top right)
        bpy.app.timers.register(resized, first_interval=0.5)
    except Exception:
        traceback.print_exc()
        finish()
    return None


def resized():
    try:
        win, region, frame, at, scale = _frame()
        (bx, by), size0, _sel = drag.before
        check("Dragging its top right corner makes it bigger, its bottom left corner staying",
              pv._state["size"] > size0 + 40 and abs(at[0] - bx) < 1 and abs(at[1] - by) < 1,
              f"size {size0:.0f} -> {pv._state['size']:.0f}, at {at}")
        bpy.context.window_manager.keyops.keyops_trim_preview = False
        check("Turning it off removes the drawing", not pv.is_on())
    except Exception:
        traceback.print_exc()
    finish()
    return None


def finish():
    print("ALLDONE", flush=True)
    bpy.app.timers.register(quit_blender, first_interval=0.3)


def quit_blender():
    bpy.ops.wm.quit_blender()
    return None


bpy.app.timers.register(setup, first_interval=2.0)
