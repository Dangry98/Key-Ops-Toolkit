"""Single source of truth for every Key Ops feature.

Each Feature declares what it is (name, category, description, docs) and the
shortcuts it adds, with what each one replaces in Blender's default keymap.
Preferences, the welcome screen and the cheat sheet read from FEATURES.

Every feature's classes and shortcuts are registered once, in __init__.py. The
switches in the preferences don't register anything: they turn the feature's
own shortcuts on or off (``kmi.active``), panels and menus check the switch
when they draw, and the few features that change something in Blender itself
(a toolbar tool, a handler) do that in their module's set_enabled().
"""

from contextlib import contextmanager
from dataclasses import dataclass

import bpy

from .operators import (
    auto_delete, double_click_select_island, fast_merge, legacy_shortcuts, material_index, maya_navigation,
    maya_pivot, modi_key, outliner_options, poly_count_list, quick_export, smart_extrude, snap_to_floor,
    toolkit_panel, uv_tools, viewport_menu,
)
from .tools import cutter_tool, decal_tool, fast_loop_cut, merge_tool

DOCS_URL = "https://dangry98.github.io/Key-Ops-Toolkit/"
PREFS_VERSION = 3
WELCOME_VERSION = 1

CATEGORIES = (
    ("MODELING", "Modeling", "Mesh editing, UVs and attributes", "EDITMODE_HLT"),
    ("TOOLS", "Active Tools", "Tools that sit in the toolbar and work as the active tool", "TOOL_SETTINGS"),
    ("TOOLKIT", "Toolkit Panel", "The N-panel Toolkit: object, Edit Mode and modifier tools", "PREFERENCES"),
    ("INDUSTRY", "Industry Standard", "Navigation, pivot, selection and delete the way other 3D apps do them",
     "ORIENTATION_GIMBAL"),
    ("GAME_ART", "Game Art", "Export, baking, LODs and poly counts", "EXPORT"),
    ("INTERFACE", "Interface", "Menus, materials, Outliner, modifier keys and legacy shortcuts", "WINDOW"),
)

# Features that live in the toolbar: the preferences show their toolbar icon next to the name
TOOLBAR_TOOLS = {"merge_tool", "fast_loop_cut", "cutter_tool", "push_pull", "decal_tool"}

# Features that draw in the 3D View N-panel Toolkit tab (as a tab button, a section or a panel of their own),
# with the icon of the Toolkit tab button that opens them: shown next to "Find it" in the preferences
TOOLKIT_PANEL_ICONS = {
    "toolkit_panel": "mesh_cube", "edit_toolkit": "editmode", "modifier_toolkit": "modifier",
    "auto_lod": "mesh_icosphere2", "cad_decimate": "mod_decim", "polycount_list": "polycount",
    "quick_bake_name": "mesh_cube",     # a section in the Object tab
    "decal_tool": "tool_decal_tool",    # its own panel
}

STYLES = (
    ("ESSENTIALS", "Essentials", "Core modeling tools and N-panel toolkits. No new shortcuts", "NONE", 0),
    ("INDUSTRY", "Industry", "Industry-standard navigation, pivot and delete, for artists from other 3D apps", "NONE", 2),
    # 1 was "Blender+" in 0.3.0: preferences saved with it read back as Advanced
    ("PRO", "Advanced", "Everything on, every shortcut set: cutter, UV, merge and game export", "NONE", 1),
)

# The features each welcome-screen preset turns on, and the ones whose shortcuts it turns on.
# Every preset includes the one before it. Features in no preset stay off.
ESSENTIALS_FEATURES = frozenset({
    "atri_op", "merge_tool", "toolkit_panel", "edit_toolkit", "modifier_toolkit", "material_index"})
INDUSTRY_ADDS = frozenset({
    "fast_loop_cut", "auto_delete", "maya_navigation", "maya_pivot", "double_click_select_island",
    "polycount_list", "outliner_options"})
PRO_ADDS = frozenset({
    "fast_merge", "uv_tools", "cutter_tool", "quick_export", "quick_bake_name", "auto_lod", "cad_decimate",
    "modi_key", "viewport_menu", "legacy_shortcuts"})
PRESET_FEATURES = {
    "ESSENTIALS": ESSENTIALS_FEATURES,
    "INDUSTRY": ESSENTIALS_FEATURES | INDUSTRY_ADDS,
    "PRO": ESSENTIALS_FEATURES | INDUSTRY_ADDS | PRO_ADDS,
}
PRESET_KEYS = {
    "ESSENTIALS": frozenset(),
    "INDUSTRY": INDUSTRY_ADDS,
    "PRO": PRESET_FEATURES["PRO"],
}


@dataclass(frozen=True)
class Key:
    key: str            # as shown to people, e.g. "Shift Alt A"
    editor: str         # "Mesh", "3D View", ...
    action: str
    replaces: str = ""  # Blender default it takes over; "" means the key is free


@dataclass(frozen=True)
class Feature:
    id: str             # matches prefs.enable_<id> and prefs.keys_<id>
    name: str
    category: str
    description: str
    docs: str
    keys: tuple = ()
    default_on: bool = True     # switch on by default (the welcome-screen presets use PRESET_FEATURES)
    keys_only: bool = False     # does nothing useful without its shortcuts
    optional: bool = False      # opt-in extra, never switched on by a preset
    experimental: bool = False
    deprecated: bool = False    # still works, but off by default and to be removed later
    requires: str = ""          # another feature id that must be enabled
    min_version: tuple = (4, 2, 0)
    max_version: tuple = ()     # first Blender version the feature is hidden in; () means no limit

    @property
    def where(self):
        return WHERE.get(self.id, "")

    @property
    def where(self):
        return WHERE.get(self.id, "")

    @property
    def replaced(self):
        return [k for k in self.keys if k.replaces]

    def available(self):
        if self.max_version and bpy.app.version >= self.max_version:
            return False
        return bpy.app.version >= self.min_version


def _k(*a):
    return Key(*a)


FEATURES = (
    # ---------------- Modeling
    Feature("merge_tool", "Merge Tool", "TOOLS",
            "Maya-style target weld for vertices and edges, in the toolbar.",
            "modeling-tools.html#merge-tool"),
    Feature("fast_loop_cut", "Fast Loop Cut", "TOOLS",
            "Previews the loop under the cursor and cuts on click, with no slide step.",
            "modeling-tools.html#fast-loop-cut",
            keys=(_k("Alt R", "Mesh", "Fast Loop Cut tool"),)),
    Feature("cutter_tool", "Cutter", "TOOLS",
            "Draw a box, circle or ngon to boolean-cut objects. Toolbar tool.",
            "modeling-tools.html#cutter"),
    Feature("push_pull", "Push / Pull", "TOOLS",
            "Drag faces out or in: square walls stretch, otherwise it extrudes and merges or cuts. Toolbar tool; "
            "Smart Extrude in the Extrude menu comes with it.",
            "modeling-tools.html#push-pull", default_on=False, experimental=True),
    Feature("decal_tool", "Decal Tool", "TOOLS",
            "Click on a surface to place a decal, drag it along the surface and move its UVs in the viewport. Toolbar tool.",
            "modeling-tools.html#decal", default_on=False, experimental=True),
    Feature("fast_merge", "Merge & Connect", "MODELING",
            "Merge to nearest or active vertex, and connect, with one key.",
            "extras.html#fast-merge",
            keys=(_k("1", "Mesh", "Fast merge", "Vertex select mode"),
                  _k("Shift 1", "Mesh", "Fast connect", "Extend vertex select"),
                  _k("Alt 1", "Mesh", "Merge menu")), keys_only=True),
    Feature("auto_delete", "Fast Delete", "INDUSTRY",
            "Delete in Edit Mode removes what you selected, with no menu.",
            "industry-standard.html#auto-delete",
            keys=(_k("Delete", "Mesh", "Context-aware delete", "Delete menu"),
                  _k("X", "Object Mode", "Delete, confirm optional", "Delete with confirm")), keys_only=True),
    Feature("atri_op", "Attribute Tools", "MODELING",
            "Select and assign face, edge and vertex attributes in Edit Mode.",
            "extras.html#attribute-operations"),
    Feature("looptools_menu", "LoopTools Menu", "MODELING",
            "Brings back the LoopTools submenu in the Edit Mode context menu. Blender 5.3 has the tools built in, but no longer shows the menu.",
            "https://docs.blender.org/manual/en/latest/addons/mesh/looptools.html", min_version=(5, 3, 0)),

    # ---------------- Toolkit
    Feature("toolkit_panel", "Object Toolkit", "TOOLKIT",
            "N-panel tools in Object Mode: combine, separate, apply, mirror and booleans.",
            "toolkit.html#toolkit-panel",
            keys=(_k("Alt C", "Object Mode", "Smart combine", "Convert menu"),
                  _k("Alt X", "Object Mode", "Fast mirror"),
                  _k("D", "Object Mode", "Mirror options", "Annotate"),
                  _k("Ctrl Numpad - + * /", "Object Mode", "Boolean difference / union / intersect / slice"),
                  _k("Alt 3", "Object Mode", "Snap to floor"),
                  _k("Alt M", "Object Mode", "Material menu"))),
    Feature("edit_toolkit", "Edit Mode Toolkit", "TOOLKIT",
            "N-panel tools in Edit Mode: clean up, mirror, extrude, edge flow, cylinders and more.",
            "toolkit.html#edit-toolkit",
            keys=(_k("Alt C", "Mesh", "Clean up"),
                  _k("Alt X", "Mesh", "Fast mirror"),
                  _k("D", "Mesh", "Mirror options", "Annotate"))),
    Feature("modifier_toolkit", "Modifier Toolkit", "TOOLKIT",
            "N-panel modifier tools: fast bevel, array and solidify, lattices and UV modifiers.",
            "toolkit.html#modifier-toolkit"),
    Feature("material_index", "Material Tools", "INTERFACE",
            "Material list with preview icons and quick assign.",
            "toolkit.html#material-utils",
            keys=(_k("Alt M", "Mesh", "Material menu", "Split menu"),)),
    Feature("modi_key", "Modifier Keys", "INTERFACE",
            "Reorder, toggle, apply and delete modifiers with keys while hovering the Properties editor.",
            "extras.html#modifier-key",
            keys=(_k("Q / E", "Properties", "Move modifier up / down"),
                  _k("W / S", "Properties", "Select modifier up / down"),
                  _k("1 2 3 4", "Properties", "Toggle render / viewport / edit / cage"),
                  _k("A / X / D", "Properties", "Apply / delete / duplicate modifier")), keys_only=True),

    # ---------------- Industry standard
    Feature("maya_navigation", "Alt Navigation", "INDUSTRY",
            "Alt + left, middle and right mouse to orbit, pan and zoom.",
            "industry-standard.html#alt-navigation",
            keys=(_k("Alt LMB drag", "3D View", "Orbit", "Loop select (Edit Mode)"),
                  _k("Alt MMB drag", "3D View / 2D editors", "Pan"),
                  _k("Alt RMB drag", "3D View / 2D editors", "Zoom")), keys_only=True),
    Feature("maya_pivot", "Maya Pivot", "INDUSTRY",
            "Hold or tap D to edit the pivot in Object and Edit Mode.",
            "industry-standard.html#maya-pivot",
            keys=(_k("D", "Object / Mesh", "Edit pivot", "Annotate"),), keys_only=True),
    Feature("double_click_select_island", "Double-Click Select", "INDUSTRY",
            "Double-click to select a linked island in mesh, UV and curves.",
            "industry-standard.html#select-island",
            keys=(_k("Double-click", "Mesh / UV / Curve", "Select island"),), keys_only=True),

    # ---------------- UV (Modeling)
    Feature("uv_tools", "UV Tools", "MODELING",
            "Smart UV Sync, UV Cut, unwrap in place, pack helpers and a UV editor panel.",
            "uv.html#uv-tools",
            keys=(_k("RMB", "UV Editor", "Smart UV sync", "Context menu"),
                  _k("X / Shift X", "UV Editor", "UV cut"),
                  _k("Alt 2", "Mesh", "Remove seam"))),

    # ---------------- Game art
    Feature("quick_export", "Quick Export", "GAME_ART",
            "Exports the selection; low/high collections go to a bake folder.",
            "toolkit.html#quick-export",
            keys=(_k("Ctrl E", "3D View", "Quick export", "Edge menu (Edit Mode)"),), keys_only=True),
    Feature("quick_bake_name", "Bake Names", "GAME_ART",
            "Names high and low poly pairs for baking.",
            "toolkit.html#quick-bake-name"),
    Feature("auto_lod", "Auto LOD", "GAME_ART",
            "Generates decimated LOD chains from selected meshes.",
            "toolkit.html#auto-lod"),
    Feature("cad_decimate", "CAD Decimate", "GAME_ART",
            "Decimates meshes with millions of triangles.",
            "toolkit.html#cad-decimate"),
    Feature("polycount_list", "Poly Count List", "GAME_ART",
            "Every object with its poly count and modifier evaluation time.",
            "toolkit.html#polycount-list"),

    # ---------------- Interface
    Feature("viewport_menu", "Viewport Menu", "INTERFACE",
            "Overlay menu with quick toggles and silhouette mode.",
            "extras.html#viewport-menu",
            keys=(_k("Alt V", "3D View", "Viewport menu", "Rip fill (Edit Mode)"),), keys_only=True),
    Feature("outliner_options", "Outliner Options", "INTERFACE",
            "Auto-focus and extra click behaviour in the Outliner.",
            "extras.html#outliner-options",
            keys=(_k("LMB / RMB click", "Outliner", "Outliner click", "Outliner select"),
                  _k("A / Alt A", "Outliner", "Select all / none")), keys_only=True,
            max_version=outliner_options.MAX_VERSION),
    Feature("legacy_shortcuts", "Legacy Shortcuts", "INTERFACE",
            "Shortcuts from Blender 2.7x: Alt P poke, < > grow and shrink, UV Ctrl A/P/C/V, optional W context menu.",
            "extras.html#legacy-shortcuts",
            keys=(_k("Alt P", "Mesh", "Poke faces"),
                  _k("< / Shift <", "Mesh / UV", "Select more / less"),
                  _k("Ctrl A / P / C / V", "UV Editor", "Average scale / pack / copy / paste UVs"),
                  _k("W", "Object / Mesh / Curve", "Context menu (optional)", "Select tool cycle")), keys_only=True),
)

FEATURE_BY_ID = {f.id: f for f in FEATURES}

# Where to find each feature, shown when its card is opened in the preferences
WHERE = {
    "merge_tool": "Toolbar in Edit Mode.",
    "fast_loop_cut": "Toolbar in Edit Mode.",
    "cutter_tool": "Toolbar in Object Mode and Edit Mode.",
    "push_pull": "Toolbar in Edit Mode. Smart Extrude is in the Extrude menu (Alt E).",
    "decal_tool": "Toolbar in Object Mode. Its settings are in N-panel › Toolkit › Decal.",
    "fast_merge": "Shortcuts in Edit Mode.",
    "auto_delete": "Shortcuts in Edit Mode and Object Mode.",
    "atri_op": "Properties › Mesh Data › Attributes.",
    "looptools_menu": "Edit Mode right-click menu › LoopTools.",
    "toolkit_panel": "N-panel › Toolkit, in Object Mode.",
    "edit_toolkit": "N-panel › Toolkit, in Edit Mode.",
    "modifier_toolkit": "N-panel › Toolkit › Modifiers button.",
    "material_index": "Alt M menu, Object › Clean Up and the material slot menu.",
    "modi_key": "Shortcuts while hovering the modifier list in the Properties editor.",
    "maya_navigation": "Shortcuts in the 3D View and 2D editors.",
    "maya_pivot": "Shortcut in Object Mode and Edit Mode.",
    "double_click_select_island": "Double-click in Edit Mode, the UV Editor and curves.",
    "uv_tools": "UV Editor shortcuts and right-click, and the UV pies.",
    "quick_export": "Shortcut in the 3D View.",
    "quick_bake_name": "N-panel › Toolkit › Object button.",
    "auto_lod": "N-panel › Toolkit › LOD button.",
    "cad_decimate": "N-panel › Toolkit › CAD Decimate button.",
    "polycount_list": "N-panel › Toolkit › Poly Count button, and Scene Properties.",
    "viewport_menu": "Shortcut in the 3D View.",
    "outliner_options": "Clicks and shortcuts in the Outliner.",
    "legacy_shortcuts": "Shortcuts in Edit Mode and the UV Editor, optional W context menu.",
}

# Settings that look like features (enable_*) but belong to another feature
SUB_SETTINGS = {"legacy_collection_shortcuts", "legacy_w_context_menu"}

# Features that change something in Blender itself while they are on. Each function takes on=True/False.
SET_ENABLED = {
    "auto_delete": auto_delete.set_enabled,              # applies the Object Mode X confirm setting
    "maya_navigation": maya_navigation.set_enabled,      # optional tablet and sculpt keys
    "legacy_shortcuts": legacy_shortcuts.set_enabled,    # optional collection number keys and W context menu
    "outliner_options": outliner_options.set_enabled,    # selection timer
    "polycount_list": poly_count_list.set_enabled,       # depsgraph handler that keeps the list current
    "uv_tools": uv_tools.set_enabled,                    # Seam by Angle in the UV Unwrap menu
    "merge_tool": merge_tool.set_enabled,                # toolbar tools
    "cutter_tool": cutter_tool.set_enabled,
    "fast_loop_cut": fast_loop_cut.set_enabled,
    "push_pull": smart_extrude.set_enabled,
    "decal_tool": decal_tool.set_enabled,
}

# The shortcuts each feature adds: the lists its module keeps of the keymap items it registered
FEATURE_KEYMAPS = {
    "fast_loop_cut": (fast_loop_cut.registered_fast_loop_cut_keymaps,),
    "fast_merge": (fast_merge.registered_fast_merge_keymaps,),
    "auto_delete": (auto_delete.registered_auto_delete_keymaps,),
    "toolkit_panel": (toolkit_panel.registered_toolkit_panel_keymaps, snap_to_floor.registered_snap_to_floor_keymaps),
    "edit_toolkit": (toolkit_panel.registered_edit_toolkit_keymaps,),
    "modi_key": (modi_key.registered_modi_key_keymaps,),
    "material_index": (material_index.registered_material_index_keymaps,),
    "maya_navigation": (maya_navigation.registered_maya_navigation_keymaps,),
    "maya_pivot": (maya_pivot.registered_maya_pivot_keymaps,),
    "double_click_select_island": (double_click_select_island.registered_double_click_select_island_keymaps,),
    "uv_tools": (uv_tools.registered_uv_tools_keymaps,),
    "quick_export": (quick_export.registered_quick_export_keymaps,),
    "viewport_menu": (viewport_menu.registered_viewport_menu_keymaps,),
    "legacy_shortcuts": (legacy_shortcuts.registered_legacy_shortcuts_keymaps,
                         legacy_shortcuts.registered_legacy_collection_shortcuts_keymaps,
                         legacy_shortcuts.registered_legacy_w_context_menu_keymaps),
}

_switched_on = set() # features whose set_enabled(True) has run
_suspend = 0         # >0 while presets/migration write props, so update callbacks stay quiet


def prefs():
    from .utils.pref_utils import get_keyops_prefs
    return get_keyops_prefs()


def visible_features(p=None):
    p = p or prefs()
    # experimental ones only with Experimental on
    return [f for f in FEATURES if f.available() and (not f.experimental or getattr(p, "experimental", False))]


# ---------------------------------------------------------------- shortcuts

def tracked_items(feature_id):
    """(KeyMap, KeyMapItem) pairs of the shortcuts a feature registered."""
    return [pair for keymaps in FEATURE_KEYMAPS.get(feature_id, ()) for pair in keymaps]


def is_enabled(feature_id, p=None):
    """Whether a feature is on. Before the preferences exist, it's on if its switch is on by
    default and it does something without shortcuts, so tools, panels and menus never wait
    for the preferences."""
    f = FEATURE_BY_ID[feature_id]
    p = p or prefs()
    if p is None:
        return (f.default_on and not f.optional and not f.keys_only and f.available()
                and not f.experimental)
    if f.experimental and not getattr(p, "experimental", False):
        return False  # (experimental: only with Experimental on)
    return getattr(p, f"enable_{feature_id}") and f.available()


def keys_active(feature_id, p=None):
    """Whether a feature's shortcuts are on. Never before the preferences exist."""
    p = p or prefs()
    if p is None:
        return False
    return is_enabled(feature_id, p) and getattr(p, f"keys_{feature_id}", False) and not p.pause_shortcuts


def apply_key_state(feature_id, p=None):
    on = keys_active(feature_id, p)
    for _km, kmi in tracked_items(feature_id):
        kmi.active = on


def apply_all_key_states():
    p = prefs()
    for fid in FEATURE_KEYMAPS:
        apply_key_state(fid, p)


# ---------------------------------------------------------------- switching features on and off

def switch(feature_id, on):
    """Turn a feature on or off: its shortcuts, plus its set_enabled() changes if it has any."""
    on = on and FEATURE_BY_ID[feature_id].available()
    set_enabled = SET_ENABLED.get(feature_id)
    if set_enabled is not None and on != (feature_id in _switched_on):
        set_enabled(on)
        if on:
            _switched_on.add(feature_id)
        else:
            _switched_on.discard(feature_id)
    apply_key_state(feature_id)


def apply_all():
    """Make every feature match its switch in the preferences."""
    p = prefs()
    for f in FEATURES:
        switch(f.id, is_enabled(f.id, p))


def switch_all_off():
    """Undo every set_enabled() change, when the add-on is disabled."""
    for feature_id in list(_switched_on):
        switch(feature_id, False)


# ---------------------------------------------------------------- presets

def style_values(style, f):
    """(enabled, keys) a welcome-screen preset gives one feature."""
    if f.optional or f.experimental or style not in PRESET_FEATURES:
        return False, False
    return f.id in PRESET_FEATURES[style], f.id in PRESET_KEYS[style] and bool(f.keys)


@contextmanager
def suspended():
    global _suspend
    _suspend += 1
    try:
        yield
    finally:
        _suspend -= 1


def is_suspended():
    return _suspend > 0


def apply_style(style):
    p = prefs()
    with suspended():
        for f in FEATURES:
            vals = style_values(style, f)
            if vals is None:
                continue
            setattr(p, f"enable_{f.id}", vals[0])
            if f.keys:
                setattr(p, f"keys_{f.id}", vals[1])
    apply_all()
    from . import pie_menus
    if not pie_menus.loaded_from_disk:  # pies saved by the user (pie_menus.json) are never overwritten
        pie_menus.install_presets(p, style)


# ---------------------------------------------------------------- update callbacks (used by preferences)

def on_enable_changed(feature_id):
    if is_suspended():
        return
    p = prefs()
    f = FEATURE_BY_ID[feature_id]
    on = getattr(p, f"enable_{feature_id}")
    if on and f.keys_only and f.keys and not getattr(p, f"keys_{feature_id}"):
        with suspended():
            setattr(p, f"keys_{feature_id}", True)  # a keys-only feature is useless without them
    switch(feature_id, on and is_enabled(feature_id, p))


def on_experimental_changed():
    """Experimental Features switched: the experimental features follow (on where their own switch is on)."""
    if is_suspended():
        return
    p = prefs()
    for f in FEATURES:
        if f.experimental:
            switch(f.id, is_enabled(f.id, p))


def on_keys_changed(feature_id):
    if is_suspended():
        return
    p = prefs()
    f = FEATURE_BY_ID[feature_id]
    if getattr(p, f"keys_{feature_id}") and f.keys_only and not getattr(p, f"enable_{feature_id}"):
        with suspended():
            setattr(p, f"enable_{feature_id}", True)  # ticking a keys-only feature's shortcuts turns it on
        switch(feature_id, True)
    apply_key_state(feature_id)


# ---------------------------------------------------------------- stats

def stats(p=None):
    p = p or prefs()
    feats = keys = repl = 0
    for f in FEATURES:
        if not f.available() or not getattr(p, f"enable_{f.id}", False):
            continue
        feats += 1
        if f.keys and keys_active(f.id, p):
            keys += len(f.keys)
            repl += len(f.replaced)
    return feats, keys, repl


def live_shortcut_count():
    return sum(1 for fid in FEATURE_KEYMAPS for _km, kmi in tracked_items(fid) if kmi.active)


# ---------------------------------------------------------------- first run / upgrade

def _saved_value(p, name):
    """A raw saved preference value, or None. Used for 0.2 settings that no longer exist as properties.
    Blender 5.0 moved the values of Python-defined properties out of p.get (it raises TypeError on
    add-on preferences) into bl_system_properties_get(), so read them from there when it exists."""
    system = getattr(p, "bl_system_properties_get", None)
    if system is not None:
        store = system()
        return None if store is None else store.get(name)
    try:
        return p.get(name)
    except TypeError:
        return None


def _loaded_earlier_this_session():
    """Whether another copy of Key Ops ran earlier in this Blender session: "0.2", "0.3" (0.3 or later) or None.

    Installing over an extension, or uninstalling and installing it again, unloads the old copy's modules
    from sys.modules, but the old module objects stay alive in memory. Only checked on a first run, so the
    scan over every object happens at most once."""
    import gc
    import sys
    import types
    prefix = __package__ + "."
    names = set()
    for obj in gc.get_objects():
        if isinstance(obj, types.ModuleType):
            name = getattr(obj, "__name__", "")
            if (name == __package__ or name.startswith(prefix)) and sys.modules.get(name) is not obj:
                names.add(name)
    if not names:
        return None
    return "0.3" if prefix + "features" in names else "0.2"  # features.py is new in 0.3


def migrate(background=None):
    """Decide between a fresh install (Essentials, welcome) and an upgrade (keep everything).
    background: whether Blender runs without a window (default bpy.app.background; tests pass False)."""
    if background is None:
        background = bpy.app.background
    p = prefs()
    if 0 < p.prefs_version < PREFS_VERSION:
        # Only development builds of 0.3 saved 1 or 2 (0.2 saved no number): nothing to convert
        with suspended():
            p.prefs_version = PREFS_VERSION
    if p.prefs_version >= PREFS_VERSION:
        return
    from .ui import welcome
    record = welcome.read_seen()
    if record.get("welcome_version"):
        # Key Ops 0.3 or later already ran here and showed its welcome screen, but Blender's preferences
        # weren't saved since (auto-save off), or it was uninstalled and installed again (the record then
        # comes from another repository or Blender version). Not an update from 0.2: restore the
        # shortcuts picked then, and keep the record in this install's own folder.
        welcome.write_seen(**record)
        style = {"BLENDER_PLUS": "PRO"}.get(record.get("style"), record.get("style"))  # Blender+ was retired
        style = style if style in {s[0] for s in STYLES} else "ESSENTIALS"
        with suspended():
            p.shortcut_style = style
            p.welcome_version = max(p.welcome_version, int(record["welcome_version"]))
            p.prefs_version = PREFS_VERSION
        apply_style(style)
        return
    legacy_names = [f"enable_{f.id}" for f in FEATURES] + [
        "enable_add_objects_pie", "enable_cursor_pie", "enable_workspace_pie",
        "auto_delete_dissolv_edge", "maya_pivot_behavior", "fast_merge_merge_options",
        "add_object_pie_use_relative", "material_list_type", "experimental"]
    changed_settings = any((p.is_property_set(n) if hasattr(p, n) else _saved_value(p, n) is not None) for n in legacy_names)
    earlier = _loaded_earlier_this_session()
    if earlier == "0.3":
        # Key Ops 0.3 or later ran earlier in this session and was uninstalled (which deleted its record):
        # not a new user. No welcome screen; it starts quiet, on Essentials.
        with suspended():
            p.shortcut_style = "ESSENTIALS"
            p.prefs_version = PREFS_VERSION
        welcome.mark_seen(p)
        apply_style("ESSENTIALS")
        return
    if earlier == "0.2":
        # Installed over Key Ops 0.2 in a running Blender: an update, even when 0.2 left no saved settings
        # and the preferences were already changed this session.
        changed_settings = True
    if background and not changed_settings:
        # Installed or updated from the command line: a new install and an untouched 0.2 look the same here
        # (startup re-enabling and Preferences enabling can't be told apart without a window). Decide at the
        # first start with a window, and keep nothing from this session that would sway that decision.
        if not record.get("undecided"):
            welcome.write_seen(undecided=True)
        return
    # A 0.2 user who never changed a setting leaves nothing saved. But Blender re-enables an installed
    # add-on at startup without marking the preferences as changed, while enabling it in Preferences
    # (a new install) marks them changed first. So "enabled at startup" means it was installed before.
    enabled_at_startup = not background and not bpy.context.preferences.is_dirty
    upgrading = changed_settings or enabled_at_startup
    # Installed from the command line and nothing but "enabled at startup" says it's an update: keep 0.2's
    # shortcuts to be safe, but still show the welcome screen so a new user can choose (it starts on
    # Advanced and says why). Saved 0.2 settings are proof enough: then it's a plain update.
    undecided = bool(record.get("undecided")) and not changed_settings
    if record.get("undecided") and not undecided:
        welcome.write_seen(undecided=None)
    with suspended():
        if upgrading:
            # Keep every feature and shortcut exactly as it was in 0.2.x
            for f in FEATURES:
                if f.keys:
                    setattr(p, f"keys_{f.id}", not f.optional)
            p.shortcut_style = "PRO"
            if not undecided:
                p.welcome_version = WELCOME_VERSION
        p.prefs_version = PREFS_VERSION
    if upgrading:
        from . import pie_menus
        if pie_menus.loaded_from_disk:
            return  # pies already saved in pie_menus.json
        pie_menus.install_presets(p, "PRO")  # Advanced is the closest to 0.2's keys
        # 0.2 had one switch per pie: use the user's saved value, else 0.2's default (Add Objects and
        # Cursor on, the rest off). Flatten is new on 0.2's Alt 3 (Snap to Floor) and keeps the preset.
        old_switches = {"add_objects": ("enable_add_objects_pie", True), "add_modifier": ("enable_add_modifier_pie", False),
                        "cursor": ("enable_cursor_pie", True), "workspace": ("enable_workspace_pie", False),
                        "utility": ("enable_utility_pie", False), "uv_space": ("enable_uv_pies", False),
                        "uv_islands": ("enable_uv_pies", False)}
        for pie in p.pies:
            name, default = old_switches.get(pie.preset, ("", None))
            if default is None:
                continue
            saved = _saved_value(p, name)
            pie["enabled"] = bool(saved) if saved is not None else default
        pie_menus.sync_keymaps()
    if not upgrading:
        if record.get("undecided"):
            welcome.write_seen(undecided=None)
        # Quiet until the welcome screen's choice: no shortcuts, no pies
        apply_style("ESSENTIALS")
