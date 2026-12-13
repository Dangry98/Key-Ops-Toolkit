"""GUI test: the Custom Menus preview finds itself on screen quickly and correctly. Where it was found is
remembered and checked with a small read of the screen each redraw; scrolling the preferences, hovering and
resizing must still put it exactly where a full search does. Real window, simulated events. Run by
scripts/test.sh --gui."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "demo"))

import addon_utils  # noqa: E402
import bpy  # noqa: E402
import harness as H  # noqa: E402

MOD = "bl_ext.user_default.Key_Ops_Toolkit"
addon_utils.enable(MOD, default_set=True)
_w = sys.modules[MOD + ".ui.welcome"]
if bpy.app.timers.is_registered(_w._show_welcome):
    bpy.app.timers.unregister(_w._show_welcome)
MC = sys.modules[MOD + ".ui.menu_canvas"]
PM = sys.modules[MOD + ".pie_menus"]
p = bpy.context.preferences.addons[MOD].preferences
stats = {"quick": 0, "full": 0, "checked": 0, "wrong": []}

_orig_locate = MC._locate


def checked_locate(st, region):
    """Every quick answer is compared with a full search of the same frame."""
    had = st.found is not None
    got = _orig_locate(st, region)
    if had and got is not None:
        saved = st.found
        st.found = None
        MC._still_there = _orig_still
        full = _orig_locate(st, region)
        MC._still_there = counted_still_there
        st.found = saved if full is not None else None
        stats["checked"] += 1
        if full is None or full[0] != got[0] or any(abs(a - b) > 1e-3 for a, b in zip(full[2][:3], got[2][:3])):
            stats["wrong"].append((got[0], full and full[0]))
    return got


_orig_still = MC._still_there


def counted_still_there(st, region, fb, vp):
    got = _orig_still(st, region, fb, vp)
    stats["quick" if got is not None else "full"] += 1
    return got


MC._locate = checked_locate
MC._still_there = counted_still_there


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def canvas():
    return next(iter(MC._canvases.values()), None)


def setup(context):
    if not len(p.pies):
        PM.install_presets(p, "INDUSTRY")
    a = max(context.screen.areas, key=lambda a: a.width * a.height)
    a.type = 'PREFERENCES'
    context.preferences.active_section = 'ADDONS'
    with context.temp_override(area=a):
        bpy.ops.preferences.addon_expand(module=MOD)
    context.window_manager.addon_search = "Key Ops"
    p.ui_tab = 'PIES'
    p.active_pie = 0


def shown(context):
    st = canvas()
    check("the preview is found on screen", st is not None and st.rect is not None, st and st.rect)
    state["rect"] = st.rect if st else None


def after_hover(context):
    check("hovering redraws use the remembered place", stats["quick"] > 0, str(stats))
    check("...which always matches a full search", not stats["wrong"] and stats["checked"] > 0, str(stats))
    state["full"] = stats["full"]


def after_scroll(context):
    st = canvas()
    check("scrolling searches again", stats["full"] > state["full"], str(stats))
    check("scrolling moves the preview and it is found where it now is",
          st is not None and st.rect is not None and state["rect"] is not None and st.rect[1] != state["rect"][1],
          f"{state['rect']} -> {st and st.rect}")
    check("...never in the old place", not stats["wrong"], str(stats["wrong"][:3]))


def after_back(context):
    st = canvas()
    check("scrolled back: found again", st is not None and st.rect is not None and not stats["wrong"],
          f"{st and st.rect} {stats}")


state = {}
steps = [("wait", 1.0), ("key", 'ESC'), ("wait", 0.5), ("move", 0.5, 0.9, 0.1), ("click", 'LEFTMOUSE'), ("wait", 0.5),
         ("call", setup), ("wait", 1.0), ("area", 'PREFERENCES'), ("move", 0.5, 0.4, 0.1), ("wait", 0.5),
         ("call", shown)]
steps += [("move", 0.30 + 0.25 * (i % 2), 0.30 + 0.02 * i, 0.05) for i in range(12)]
steps += [("wait", 0.3), ("call", after_hover), ("move", 0.9, 0.5, 0.1)]
steps += [("key", 'WHEELDOWNMOUSE'), ("wait", 0.15)] * 4 + [("wait", 0.5), ("move", 0.85, 0.5, 0.1), ("wait", 0.3),
                                                         ("call", after_scroll)]
steps += [("key", 'WHEELUPMOUSE'), ("wait", 0.15)] * 4 + [("wait", 0.5), ("move", 0.5, 0.4, 0.1), ("wait", 0.3),
                                                       ("call", after_back)]
steps += [("call", lambda c: print("ALLDONE", flush=True))]
H.run(steps)
