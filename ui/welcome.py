"""First-run welcome, cheat sheet and small helper operators for the 1.0 UI."""

import json
import os

import bpy
from ..properties import KeyOpsWindowProperties
from bpy.props import BoolProperty, EnumProperty, StringProperty

from .. import features as F
from ..utils.pref_utils import get_addon_name, get_keyops_prefs
from . import branding

NPANEL_TAB = "Key Ops"

# Keymaps that matter per mode, for the cheat sheet
_MODE_KEYMAPS = {
    'OBJECT': {"Object Mode", "Object Non-modal", "3D View", "3D View Generic", "Window", "Screen", "Property Editor", "Outliner"},
    'EDIT_MESH': {"Mesh", "3D View", "3D View Generic", "Window", "Screen", "Property Editor", "Outliner"},
}

# The keyboard presets on the welcome screen: id, name, what it does (shown without icons)
PRESETS = (
    ("ESSENTIALS", "Essentials", "Core modeling tools and N-panel toolkits. No new shortcuts: Blender's keys stay as they are"),
    ("INDUSTRY", "Industry", "Alt navigation, D pivot, Delete and fast loop cut. For artists from other 3D apps"),
    ("PRO", "Advanced", "Everything on, every shortcut set: cutter, UV, merge and game export. The full Key Ops workflow"),
)
HIGHLIGHTS = (
    ("Modeling tools", "Merge, fast loop cut, cutter,", "bevel, mirror and more", 'MESH_CUBE'),
    ("Custom menus", "Pies, popups, panels, macros.", "Every one is editable", 'MENU_PANEL'),
    ("N-panel toolkit", "Object, mesh and pipeline", "tools in one place", 'TOOL_SETTINGS'),
)

_SEEN_FILE = "seen.json"


def _seen_path():
    from ..settings_store import user_dir
    return os.path.join(user_dir(), _SEEN_FILE)


def _load_seen(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    if "welcome_version" in data:  # read as a number everywhere: a file edited by hand must not stop the add-on loading
        try:
            data["welcome_version"] = int(data["welcome_version"])
        except (TypeError, ValueError):
            del data["welcome_version"]
    return data


def _is_keyops_folder(name):
    """Key Ops' user folder under any package name: the extension id ("Key_Ops_Toolkit"), a development
    checkout ("Key-Ops-Toolkit") and other editions built from it."""
    return "".join(c for c in name.lower() if c.isalnum()).startswith("keyopstoolkit")


def _is_version_folder(name):
    major, dot, minor = name.partition(".")
    return bool(dot) and major.isdigit() and minor.isdigit()


_previous_record = None


def _find_previous_seen():
    """The welcome record of an earlier Key Ops install, if one is left anywhere.

    Uninstalling an extension deletes its user folder, so a reinstall finds no seen.json of its own, and
    each extension repository (and each Blender version) has its own folder. Look in the other
    repositories of this Blender version and of the other Blender versions next to it. Read only: nothing
    is written outside the add-on's own folder. Looked up once per session."""
    global _previous_record
    if _previous_record is not None:
        return dict(_previous_record)
    found = {}
    try:
        own = os.path.normcase(os.path.abspath(_seen_path()))
        extensions = bpy.utils.user_resource('EXTENSIONS')
        user_dirs = [os.path.join(extensions, ".user")]
        version_root = os.path.dirname(extensions)
        if _is_version_folder(os.path.basename(version_root)):
            parent = os.path.dirname(version_root)
            user_dirs += [os.path.join(parent, v, "extensions", ".user") for v in os.listdir(parent)
                          if _is_version_folder(v) and v != os.path.basename(version_root)]
        for user_dir in user_dirs:
            if not os.path.isdir(user_dir):
                continue
            for repo in os.listdir(user_dir):
                repo_dir = os.path.join(user_dir, repo)
                if not os.path.isdir(repo_dir):
                    continue
                for name in os.listdir(repo_dir):
                    path = os.path.join(repo_dir, name, _SEEN_FILE)
                    if (not _is_keyops_folder(name) or not os.path.isfile(path)
                            or os.path.normcase(os.path.abspath(path)) == own):
                        continue
                    data = _load_seen(path)
                    try:
                        version = int(data.get("welcome_version", 0) or 0)
                    except (TypeError, ValueError):
                        continue
                    if version > int(found.get("welcome_version", 0) or 0):
                        found = {k: data[k] for k in ("welcome_version", "style") if k in data}
    except Exception:
        found = {}  # never let the lookup stop the add-on from starting
    _previous_record = found
    return dict(found)


def read_seen():
    """Whether the welcome screen was shown. Kept in the add-on's own user folder, so it holds even when
    Blender's preferences aren't saved. With no record of its own (a new install, or a reinstall after an
    uninstall deleted the folder), an earlier install's record is used, so the welcome screen shows once ever."""
    path = _seen_path()
    if not os.path.isfile(path):  # no own record; checked up front so a debugger doesn't stop on the error
        return _find_previous_seen()
    return _load_seen(path)


def write_seen(**fields):
    """Update the first-run record (seen.json). A field set to None is removed."""
    data = read_seen()
    data.update(fields)
    data = {k: v for k, v in data.items() if v is not None}
    path = _seen_path()
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, path)
    except OSError:
        pass


def mark_seen(p):
    """The welcome screen was shown: never again."""
    p.welcome_version = max(p.welcome_version, F.WELCOME_VERSION)
    write_seen(welcome_version=p.welcome_version, undecided=None)


def _find_view3d(context):
    for window in context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                region = next((r for r in area.regions if r.type == 'WINDOW'), None)
                return window, area, region
    return None, None, None


def _invoke(operator, **props):
    window, area, region = _find_view3d(bpy.context)
    if window is None:
        return None
    try:
        with bpy.context.temp_override(window=window, area=area, region=region):
            operator('INVOKE_DEFAULT', **props)
    except (AttributeError, RuntimeError):
        pass  # the add-on was switched off before the screen came up
    return None


def _invoke_welcome():
    _invoke(bpy.ops.keyops.welcome)
    return None


def _splash_is_open():
    """Blender shows its splash screen when it starts without a file. Python can't ask
    whether it is still open, so at startup we wait for the first click or key, which
    closes it.

    Enabled by hand in Preferences, the click there already closed the splash. That is told
    apart by the Preferences editor being open, not by the preferences being changed: a
    script that enables the add-on during startup (development tools do this) changes them
    too, while the splash is still up."""
    if not bpy.context.preferences.view.show_splash or bpy.data.filepath:
        return False
    in_preferences = any(area.type == 'PREFERENCES'
                         for window in bpy.context.window_manager.windows for area in window.screen.areas)
    return not in_preferences


def _show_welcome():
    if _splash_is_open():
        _invoke(bpy.ops.keyops.welcome_wait_for_splash)
    else:
        _invoke_welcome()
    return None


def first_screen(p):
    """'WELCOME' for a new install (once ever), otherwise None. An update shows nothing."""
    seen = read_seen()
    welcome_version = max(p.welcome_version, int(seen.get("welcome_version", 0) or 0))
    return 'WELCOME' if welcome_version < F.WELCOME_VERSION else None


def schedule_welcome():
    """Only the first-install setup screen opens by itself; updates show nothing."""
    if bpy.app.background:
        return
    if first_screen(get_keyops_prefs()) == 'WELCOME':
        bpy.app.timers.register(_show_welcome, first_interval=1.0)


class KEYOPS_OT_welcome(bpy.types.Operator):
    """Open the welcome screen again to pick which features and shortcuts Key Ops turns on"""
    bl_idname = "keyops.welcome"
    bl_label = "Welcome to Key Ops"
    bl_options = {'INTERNAL'}

    choice: EnumProperty(name="Preset", default="ESSENTIALS",
                         items=[(sid, name, desc) for sid, name, desc in PRESETS]) # type: ignore
    _maybe_upgrade = False

    def invoke(self, context, event):
        p = get_keyops_prefs()
        # Installed from the command line, Key Ops couldn't tell a new install from an update of 0.2, and kept
        # 0.2's shortcuts to be safe. Then the welcome screen starts on them and says so.
        self.__class__._maybe_upgrade = bool(read_seen().get("undecided"))
        if self._maybe_upgrade and not self.properties.is_property_set("choice"):
            self.choice = "PRO"
        elif p.welcome_version and not self.properties.is_property_set("choice"):
            # Opened again from Preferences: start on the current keyboard preset, so Get Started
            # without a new pick keeps the shortcuts as they are
            if p.shortcut_style in {sid for sid, _n, _d in PRESETS}:
                self.choice = p.shortcut_style
        mark_seen(p)  # shown once: as soon as it opens, even if Blender is closed before Get Started
        # A popup, not a dialog: a dialog always has a Cancel button. Get Started is drawn by hand below.
        return context.window_manager.invoke_popup(self, width=560)

    def draw(self, context):
        layout = self.layout
        top = layout.row()
        top.label(text="Welcome to Key Ops")
        ver = top.row()
        ver.active = False
        ver.alignment = 'RIGHT'
        ver.label(text=f"v{branding.version_text()}")
        logo = layout.row()
        logo.alignment = 'CENTER'
        branding.draw_logo(logo, scale=5.0)
        sub = layout.row()
        sub.alignment = 'CENTER'
        sub.label(text="Modeling tools, menus and shortcuts for Blender")
        layout.separator()

        cols = layout.grid_flow(row_major=True, columns=3, even_columns=True, align=False)
        for title, line1, line2, icon in HIGHLIGHTS:
            col = cols.column(align=True)
            col.label(text=title, icon=icon)
            for line in (line1, line2):
                dim = col.row()
                dim.active = False
                dim.label(text=line)
        layout.separator()

        box = layout.box()
        box.label(text="Pick a starting preset: which features and shortcuts Key Ops turns on")
        row = box.row(align=True)
        row.scale_y = 1.4
        row.prop(self, "choice", expand=True)
        desc = box.row()
        desc.active = False
        desc.label(text=next(d for sid, _n, d in PRESETS if sid == self.choice))
        if self._maybe_upgrade:
            hint = box.row()
            hint.active = False
            hint.label(text="Used Key Ops 0.2 before? Advanced keeps the shortcuts and pies it had.", icon='INFO')

        note = layout.row()
        note.active = False
        note.alignment = 'CENTER'
        note.label(text="Every shortcut and menu can be turned on or off later in Preferences.")
        # centered, the middle 40% of the width
        left = layout.split(factor=0.3)
        left.separator()
        middle = left.split(factor=0.57)
        go = middle.row()
        middle.separator()
        go.scale_y = 1.45
        go.operator_context = 'EXEC_DEFAULT'
        go.operator("keyops.welcome_get_started", text="Get Started", depress=True).choice = self.choice

    def execute(self, context):
        return bpy.ops.keyops.welcome_get_started(choice=self.choice)


class KEYOPS_OT_welcome_get_started(bpy.types.Operator):
    """Turn on the features and shortcuts of the picked preset"""
    bl_idname = "keyops.welcome_get_started"
    bl_label = "Get Started"
    bl_options = {'INTERNAL'}

    choice: EnumProperty(name="Preset", default="ESSENTIALS",
                         items=[(sid, name, desc) for sid, name, desc in PRESETS]) # type: ignore

    def execute(self, context):
        p = get_keyops_prefs()
        p.shortcut_style = self.choice
        F.apply_style(self.choice)
        write_seen(style=self.choice)  # restored if Blender's preferences aren't saved

        def open_prefs():
            try:
                bpy.ops.preferences.addon_show(module=get_addon_name())
            except RuntimeError:
                pass
            return None
        bpy.app.timers.register(open_prefs, first_interval=0.1)
        return {'FINISHED'}


class KEYOPS_OT_welcome_wait_for_splash(bpy.types.Operator):
    """Waits for Blender's splash screen to close, then opens the Key Ops welcome screen.
    Every event is passed on, so the splash screen works as usual."""
    bl_idname = "keyops.welcome_wait_for_splash"
    bl_label = "Wait for Splash Screen"
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        closes_splash = event.value == 'PRESS' and (
            event.type in {'LEFTMOUSE', 'RIGHTMOUSE', 'MIDDLEMOUSE', 'ESC', 'RET', 'NUMPAD_ENTER'})
        if closes_splash:
            bpy.app.timers.register(_invoke_welcome, first_interval=0.3)
            return {'FINISHED', 'PASS_THROUGH'}
        return {'PASS_THROUGH'}


class KEYOPS_OT_toggle_feature_card(bpy.types.Operator):
    bl_idname = "keyops.toggle_feature_card"
    bl_label = "Show Details"
    bl_description = "Show this feature's shortcuts and settings.\nShift-click to keep the other open cards open"
    bl_options = {'INTERNAL'}
    feature_id: StringProperty() # type: ignore
    extend: BoolProperty(options={'SKIP_SAVE'}) # type: ignore

    def invoke(self, context, event):
        self.extend = event.shift
        return self.execute(context)

    def execute(self, context):
        # Open cards are kept as comma-separated feature ids. Like the Extensions list in Blender's
        # preferences: a click opens only this card (or closes it when it is the only one open),
        # Shift-click opens or closes this card and leaves the others as they are.
        wm = context.window_manager
        open_ids = open_feature_cards(wm)
        fid = self.feature_id
        if self.extend:
            open_ids = [i for i in open_ids if i != fid] if fid in open_ids else open_ids + [fid]
        else:
            open_ids = [] if open_ids == [fid] else [fid]
        wm.keyops.keyops_open_feature = ",".join(open_ids)
        return {'FINISHED'}


def open_feature_cards(wm):
    """The feature ids whose cards are open in the preferences."""
    return [i for i in getattr(wm.keyops, "keyops_open_feature", "").split(",") if i]


def _key_group(context, items):
    """The user keymap items a Shortcuts row stands for ("keymap|id;keymap|id")."""
    kc = context.window_manager.keyconfigs.user
    out = []
    for part in items.split(";"):
        name, _sep, kid = part.rpartition("|")
        km = kc.keymaps.get(name)
        kmi = km.keymap_items.from_id(int(kid)) if km and kid.isdigit() else None
        if kmi is not None:
            out.append((km, kmi))
    return out


from ..utils.utilities import redraw_all_areas as _redraw_all


class KEYOPS_OT_shortcut_group_toggle(bpy.types.Operator):
    bl_idname = "keyops.shortcut_group_toggle"
    bl_label = "Use Shortcut"
    bl_description = "Turn this shortcut on or off"
    bl_options = {'INTERNAL'}
    items: StringProperty() # type: ignore

    def execute(self, context):
        group = _key_group(context, self.items)
        on = not any(kmi.active for _km, kmi in group)
        for _km, kmi in group:
            kmi.active = on
        return {'FINISHED'}


class KEYOPS_OT_shortcut_group_restore(bpy.types.Operator):
    bl_idname = "keyops.shortcut_group_restore"
    bl_label = "Restore"
    bl_description = "Put this shortcut back to the key Key Ops gave it"
    bl_options = {'INTERNAL'}
    items: StringProperty() # type: ignore

    def execute(self, context):
        for km, kmi in _key_group(context, self.items):
            if kmi.is_user_modified:
                km.restore_item_to_default(kmi)
        return {'FINISHED'}


_SKIP_KEYS = {"LEFT_CTRL", "RIGHT_CTRL", "LEFT_SHIFT", "RIGHT_SHIFT", "LEFT_ALT", "RIGHT_ALT", "OSKEY",
              "MOUSEMOVE", "INBETWEEN_MOUSEMOVE", "TRACKPADPAN", "TRACKPADZOOM", "WINDOW_DEACTIVATE"}


class KEYOPS_OT_shortcut_group_set_key(bpy.types.Operator):
    bl_idname = "keyops.shortcut_group_set_key"
    bl_label = "Set Key"
    bl_description = ("Click, then press the new key (with Ctrl/Shift/Alt). Mouse buttons work too. "
                      "Esc cancels")
    bl_options = {'INTERNAL'}
    items: StringProperty() # type: ignore

    def invoke(self, context, event):
        from ..addon_preferences import key_capture
        key_capture["items"] = self.items
        context.window_manager.modal_handler_add(self)
        _redraw_all(context)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        from ..addon_preferences import key_capture
        if event.value != 'PRESS' or event.type in _SKIP_KEYS or event.type.startswith(("TIMER", "NDOF", "EVT_")):
            return {'RUNNING_MODAL'}
        if event.type != 'ESC':
            for _km, kmi in _key_group(context, self.items):  # every keymap item of the row gets the key
                kmi.type = event.type
                kmi.ctrl, kmi.shift, kmi.alt, kmi.oskey = event.ctrl, event.shift, event.alt, event.oskey
            context.window_manager.keyconfigs.update()  # so Blender sees the items as changed (restorable)
        key_capture["items"] = ""
        _redraw_all(context)
        return {'FINISHED'}


class KEYOPS_OT_shortcut_cheatsheet(bpy.types.Operator):
    bl_idname = "keyops.shortcut_cheatsheet"
    bl_label = "Key Ops Shortcuts"
    bl_description = "List the Key Ops shortcuts active in the current mode"

    def invoke(self, context, event):
        return context.window_manager.invoke_popup(self, width=420)

    def draw(self, context):
        p = get_keyops_prefs()
        layout = self.layout
        mode = context.mode if context.mode in _MODE_KEYMAPS else 'OBJECT'
        title = "Object Mode" if mode == 'OBJECT' else "Edit Mode"
        layout.label(text=f"Key Ops shortcuts  ·  {title}", icon='KEYINGSET')
        if p.pause_shortcuts:
            layout.label(text="All Key Ops shortcuts are paused.", icon='PAUSE')
        col = layout.column(align=True)
        n = 0
        for f in F.FEATURES:
            if not getattr(p, f"enable_{f.id}", False) or not F.keys_active(f.id, p):
                continue
            seen = set()
            for km, kmi in F.tracked_items(f.id):
                if km.name not in _MODE_KEYMAPS[mode] or kmi.value == 'RELEASE':
                    continue
                key = kmi.to_string()
                if (key, km.name) in seen:
                    continue
                seen.add((key, km.name))
                sp = col.split(factor=0.3)
                sp.label(text=key)
                sp2 = sp.split(factor=0.62)
                from ..addon_preferences import shortcut_name
                sp2.label(text=shortcut_name(kmi))
                sub = sp2.row()
                sub.active = False
                sub.label(text=f.name)
                n += 1
        from .. import pie_menus
        for pie in p.pies:
            if pie.enabled and pie.key not in ("", "NONE") and not p.pause_shortcuts and set(pie_menus.editor_names(pie)) & set(_MODE_KEYMAPS[mode]):
                sp = col.split(factor=0.3)
                sp.label(text=pie_menus.key_text(pie))
                sp2 = sp.split(factor=0.62)
                sp2.label(text=f"{pie.name} pie")
                sub = sp2.row()
                sub.active = False
                sub.label(text="Custom Menus")
                n += 1
        if not n:
            sub = layout.column()
            sub.active = False
            sub.label(text="No Key Ops shortcuts are active in this mode.")
            sub.label(text="Turn shortcuts on per feature in Preferences.")
        layout.operator("preferences.addon_show", text="Change in Preferences", icon='PREFERENCES').module = get_addon_name()

    def execute(self, context):
        return {'FINISHED'}


classes = (
    KEYOPS_OT_welcome,
    KEYOPS_OT_welcome_get_started,
    KEYOPS_OT_welcome_wait_for_splash,
    KEYOPS_OT_toggle_feature_card,
    KEYOPS_OT_shortcut_group_toggle,
    KEYOPS_OT_shortcut_group_restore,
    KEYOPS_OT_shortcut_group_set_key,
    KEYOPS_OT_shortcut_cheatsheet,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    KeyOpsWindowProperties.keyops_open_feature = StringProperty()


def unregister():
    for fn in (_show_welcome, _invoke_welcome):  # switched off before the screen came up
        if bpy.app.timers.is_registered(fn):
            bpy.app.timers.unregister(fn)
    branding.unregister()
    del KeyOpsWindowProperties.keyops_open_feature
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
