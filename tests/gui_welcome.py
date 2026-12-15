"""GUI test: the first-install welcome screen, a Blender dialog, in a real window.

It opens, is marked as seen at once, Get Started applies the chosen keyboard preset and opens the
preferences, Esc closes it without changing anything. Saves a screenshot (welcome.png) to KEYOPS_SHOT_DIR
when that is set. Run by scripts/test.sh --gui.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "demo"))

import addon_utils  # noqa: E402
import bpy  # noqa: E402
import harness as H  # noqa: E402

MOD = "bl_ext.user_default.Key_Ops_Toolkit"
addon_utils.enable(MOD, default_set=True)
W = sys.modules[MOD + ".ui.welcome"]
F = sys.modules[MOD + ".features"]
if bpy.app.timers.is_registered(W._show_welcome):  # opened by hand below instead
    bpy.app.timers.unregister(W._show_welcome)
SHOTS = os.environ.get("KEYOPS_SHOT_DIR", "")


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def prefs():
    return bpy.context.preferences.addons[MOD].preferences


def fresh(_c):
    if os.path.isfile(W._seen_path()):
        os.remove(W._seen_path())
    prefs().welcome_version = 0
    check("a new install gets the welcome screen", W.first_screen(prefs()) == 'WELCOME')
    check("no What's New operators are left", "show_whats_new" not in dir(bpy.ops.keyops)
          and "dismiss_whats_new" not in dir(bpy.ops.keyops))
    check("no overlay drawing: the welcome screen is a dialog with a draw method",
          hasattr(W.KEYOPS_OT_welcome, "draw") and not hasattr(W.KEYOPS_OT_welcome, "modal"))


def open_welcome(choice=None):
    def go(c):
        results["windows"] = len(bpy.context.window_manager.windows)
        props = {"choice": choice} if choice else {}
        with bpy.context.temp_override(**H.ctx()):
            r = bpy.ops.keyops.welcome('INVOKE_DEFAULT', **props)
        check(f"the welcome screen opens{' (' + choice + ')' if choice else ''}", r == {'RUNNING_MODAL'}, str(r))
        check("it counts as seen as soon as it opens", W.first_screen(prefs()) is None)
    return go


def after_get_started(style):
    def go(c):
        p = prefs()
        check(f"Get Started applies the {style} preset", p.shortcut_style == style, p.shortcut_style)
        check("Get Started opens the preferences", len(bpy.context.window_manager.windows) > results["windows"],
              str(len(bpy.context.window_manager.windows)))
        if style == "INDUSTRY":
            check("the Industry preset turns shortcuts on", F.live_shortcut_count() > 0, str(F.live_shortcut_count()))
        for w in list(bpy.context.window_manager.windows)[1:]:  # close the preferences window again
            with bpy.context.temp_override(window=w):
                bpy.ops.wm.window_close()
    return go


def after_cancel(c):
    check("Esc closes it without changing the preset", prefs().shortcut_style == "INDUSTRY", prefs().shortcut_style)


def maybe_upgrade(c):
    W.write_seen(welcome_version=None, undecided=True)  # installed from the command line: new or 0.2, unknown
    prefs().welcome_version = 0
    results["log"] = len(c.window_manager.windows)


def after_maybe_upgrade(c):
    check("command-line install: the welcome screen says why it starts on Pro (drawn without errors), "
          "and Esc changes nothing", W.KEYOPS_OT_welcome._maybe_upgrade and prefs().shortcut_style == "INDUSTRY")
    check("...and is done with once seen", "undecided" not in W.read_seen() and W.first_screen(prefs()) is None)


def get_started(style):
    """The welcome screen is a popup with its own Get Started button (no Cancel): close it and run
    what that button runs."""
    def go(c):
        bpy.ops.keyops.welcome_get_started(choice=style)
    return go


results = {}
steps = [("wait", 0.5), ("key", 'ESC'), ("move", 0.5, 0.5, 0.1), ("click", 'LEFTMOUSE'), ("wait", 0.5),  # splash
         ("call", fresh),
         ("call", open_welcome()), ("wait", 1.0)]
if SHOTS:
    steps.append(("shot", os.path.join(SHOTS, "welcome.png")))
steps += [("key", 'ESC'), ("call", get_started("ESSENTIALS")), ("wait", 1.0), ("call", after_get_started("ESSENTIALS")), ("wait", 0.5),
          ("call", open_welcome("INDUSTRY")), ("wait", 0.8)]
if SHOTS:
    steps.append(("shot", os.path.join(SHOTS, "welcome_industry.png")))
steps += [("key", 'ESC'), ("call", get_started("INDUSTRY")), ("wait", 1.0), ("call", after_get_started("INDUSTRY")), ("wait", 0.5),
          ("call", open_welcome("PRO")), ("wait", 0.8), ("key", 'ESC'), ("wait", 0.5),
          ("call", after_cancel),
          ("call", maybe_upgrade), ("call", open_welcome()), ("wait", 0.8), ("key", 'ESC'), ("wait", 0.5),
          ("call", after_maybe_upgrade),
          ("call", lambda c: F.apply_style("ESSENTIALS")),
          ("call", lambda c: print("ALLDONE", flush=True))]
H.run(steps)
