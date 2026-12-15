"""Headless checks for the 1.0 preferences/shortcut redesign.

Run with the add-on installed as an extension in the user_default repository:
    blender -b --factory-startup --python tests/test_redesign.py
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


def user_keymap_snapshot():
    """Blender's own (non add-on) user keymap items, to prove we never edit them."""
    wm = bpy.context.window_manager
    snap = []
    for km in wm.keyconfigs.user.keymaps:
        for kmi in km.keymap_items:
            if kmi.idname.startswith("keyops.") or getattr(kmi.properties, "name", "").startswith("KEYOPS_"):
                continue
            snap.append((km.name, kmi.idname, kmi.type, kmi.value, kmi.ctrl, kmi.shift, kmi.alt, kmi.active))
    return sorted(snap, key=repr)


def call_menu(uid):
    """Open a Key Ops menu like a key press would (invoke needs a window, even in background mode)."""
    win = bpy.context.window_manager.windows[0]
    with bpy.context.temp_override(window=win, screen=win.screen):
        return bpy.ops.wm.keyops_call_pie('INVOKE_DEFAULT', pie=uid)


def addon_items():
    kc = bpy.context.window_manager.keyconfigs.addon
    return [(km.name, kmi) for km in kc.keymaps for kmi in km.keymap_items]


def active_addon_items():
    return [x for x in addon_items() if x[1].active]


def run():
    import os, shutil
    # start like a fresh install: no settings files from an earlier run
    user_dir = bpy.utils.extension_path_user(MOD)
    if os.path.isdir(user_dir):
        shutil.rmtree(user_dir)
    before = user_keymap_snapshot()
    addon_utils.enable(MOD, default_set=True)
    pkg = sys.modules[MOD]
    F = pkg.features
    PM = pkg.pie_menus
    p = bpy.context.preferences.addons[MOD].preferences
    W = sys.modules[MOD + ".ui.welcome"]

    # ---- installed from the command line: a new install and an untouched 0.2 look the same without a
    # window, so the choice waits for the first start with one
    check("command-line install leaves the first-run choice open", p.prefs_version == 0
          and W.read_seen().get("undecided") is True, f"{p.prefs_version} {W.read_seen()}")
    check("...and binds no shortcuts meanwhile", F.live_shortcut_count() == 0, str(F.live_shortcut_count()))
    # first start with a window, enabled in Preferences (which marks them changed): a new install
    bpy.context.preferences.is_dirty = True
    F.migrate(background=False)
    check("first start with a window decides: new install", p.prefs_version == F.PREFS_VERSION
          and p.shortcut_style == "ESSENTIALS" and "undecided" not in W.read_seen(), str(W.read_seen()))

    # ---- fresh install (before the welcome screen)
    check("fresh install binds zero shortcuts", F.live_shortcut_count() == 0, str(F.live_shortcut_count()))
    check("fresh install: pies listed but none active", len(p.pies) == 14 and PM.live_count() == 0,
          f"{len(p.pies)} pies, {PM.live_count()} keys")
    feats, keys, repl = F.stats(p)
    check("fresh install turns on the Essentials features", feats == len(F.ESSENTIALS_FEATURES), f"{feats} features")
    check("toolkit N-panel registered (original design)", hasattr(bpy.types, "KEYOPS_PT_new_toolkit_panel"))
    tabs = [i.identifier for i in p.bl_rna.properties["ui_tab"].enum_items]
    check("tabs: Features, Pie Menus, Shortcuts last", tabs == ["FEATURES", "PIES", "SHORTCUTS"], str(tabs))
    BR = sys.modules[MOD + ".ui.branding"]
    if os.path.isfile(W._seen_path()):
        os.remove(W._seen_path())  # a fresh install has no record of screens shown
    check("new install shows the welcome screen", W.first_screen(p) == 'WELCOME')
    W.mark_seen(p)
    p.welcome_version = 0   # Blender didn't save its preferences...
    check("the welcome screen never shows twice, even if preferences weren't saved", W.first_screen(p) is None)
    check("no What's New screen any more", not hasattr(bpy.types, "KEYOPS_OT_show_whats_new")
          and MOD + ".ui.splash" not in sys.modules and not hasattr(W, "_show_whats_new"))
    check("the welcome screen is Blender UI (a dialog with a draw method, no overlay drawing)",
          hasattr(W.KEYOPS_OT_welcome, "draw") and not hasattr(W.KEYOPS_OT_welcome, "modal"))
    os.remove(W._seen_path())
    p.welcome_version = 0
    check("pies not in Features", not any(f.category == "PIES" or "pie" in f.id for f in F.FEATURES))

    # ---- welcome preset: Essentials
    F.apply_style("ESSENTIALS")
    on = {f.id for f in F.FEATURES if getattr(p, f"enable_{f.id}")}
    check("Essentials turns on exactly its six features", on == set(F.ESSENTIALS_FEATURES), str(sorted(on)))
    check("Essentials adds no shortcuts", F.live_shortcut_count() == 0, str(F.live_shortcut_count()))
    check("every preset feature id exists", set(F.PRESET_FEATURES["PRO"]) <= set(F.FEATURE_BY_ID))

    # ---- welcome preset: Industry (0.2 parity)
    F.apply_style("INDUSTRY")
    feats, keys, repl = F.stats(p)
    names = {(km, kmi.type) for km, kmi in active_addon_items()}
    check("Industry replaces Blender keys", repl > 0, f"{keys} keys, {repl} replacing")
    check("Industry has Delete auto delete", ("Mesh", "DEL") in names)
    check("Industry enables Cursor pie on Shift S", any(kmi.type == "S" and kmi.shift for _km, kmi in PM._pie_keymaps))
    industry_live = F.live_shortcut_count()
    on = {f.id for f in F.FEATURES if getattr(p, f"enable_{f.id}")}
    check("Industry = Essentials + industry tools", on == set(F.ESSENTIALS_FEATURES | F.INDUSTRY_ADDS), str(sorted(on)))
    check("Industry leaves the Essentials features' keys off", not any(
        getattr(p, f"keys_{fid}", False) for fid in F.ESSENTIALS_FEATURES), "")
    check("Industry does not turn on UV Tools", not p.enable_uv_tools)

    # ---- welcome preset: Pro
    F.apply_style("PRO")
    on = {f.id for f in F.FEATURES if getattr(p, f"enable_{f.id}")}
    check("Pro = Industry + most features", set(F.PRESET_FEATURES["PRO"]) <= on, str(sorted(on)))
    check("Pro turns on more shortcuts than Industry", F.live_shortcut_count() > industry_live,
          f"{F.live_shortcut_count()} vs {industry_live}")
    check("Pro has the Add Objects pie on Shift Alt A",
          any(kmi.type == "A" and kmi.shift and kmi.alt for _km, kmi in PM._pie_keymaps))
    F.apply_style("INDUSTRY")

    # ---- per-feature shortcut switch
    p.keys_auto_delete = False
    check("keys off -> auto delete operator still registered", hasattr(bpy.ops.keyops, "auto_delete"))
    check("keys off -> Delete inactive", not any(kmi.type == "DEL" and kmi.active for _k, kmi in addon_items()))
    p.keys_auto_delete = True

    # ---- pause all (features + pies)
    p.pause_shortcuts = True
    check("pause -> zero live shortcuts and pie keys", F.live_shortcut_count() == 0 and PM.live_count() == 0)
    p.pause_shortcuts = False
    check("resume -> shortcuts back", F.live_shortcut_count() == industry_live and PM.live_count() > 0)

    # ---- feature off/on
    p.enable_maya_pivot = False
    check("feature off switches its keys off", not any(kmi.idname == "keyops.pivot_press" and kmi.active for _k, kmi in addon_items()))
    p.enable_maya_pivot = True
    check("feature on switches its keys back on", any(kmi.idname == "keyops.pivot_press" and kmi.active for _k, kmi in addon_items()))

    # ---- pies are editable
    pie = next(x for x in p.pies if x.preset == "add_objects")
    pie.key, pie.shift, pie.alt = "A", True, False
    PM.sync_keymaps()
    check("pie key can be changed (Add Objects on Shift A)",
          any(kmi.type == "A" and kmi.shift and not kmi.alt and kmi.properties.pie == pie.uid for _km, kmi in PM._pie_keymaps))
    pie.items[1].label = "Big Cube"
    check("pie slots are editable", pie.items[1].label == "Big Cube")
    check("renamed slot shows as 'your own' in the dropdown", pie.items[1].choice == "CUSTOM")
    pie.items[1].choice = "EMPTY"
    check("dropdown can empty a slot", pie.items[1].kind == "NONE")
    weld = next(f"C{i}" for i, c in enumerate(PM._CATALOG) if c[2] == "Weld")
    pie.items[1].choice = weld
    check("dropdown fills a slot from any preset (Weld into Add Objects)",
          pie.items[1].idname == "keyops.add_modifier" and pie.items[1].props == "type='WELD'" and pie.items[1].choice == weld)
    p.active_pie = list(p.pies).index(pie)
    bpy.ops.keyops.pie_reset()
    check("reset to preset restores slots and key", pie.items[1].label == "Cube" and pie.alt)

    # ---- searchable pickers and icon palette
    it = pie.items[0]
    PM.apply_action(it, "O:mesh.primitive_monkey_add")
    check("search: any Blender operator fills a slot", it.idname == "mesh.primitive_monkey_add" and it.label == "Add Monkey" and it.icon == "")
    p.pie_slot = 0
    bpy.ops.keyops.pie_set_icon(icon="MONKEY", slot=0)
    check("icon palette sets the slot icon", it.icon == "MONKEY")
    cats = {c for c in PM.icon_categories().values()}
    check("icon palette has category tabs", {"OBJECTS", "MODIFIERS", "EDITING", "VIEW", "KEYS"} <= cats and "ARROWS" not in cats, str(sorted(cats)))
    check("Modifier icons land in the Modifiers tab", PM.icon_categories().get("MOD_ARRAY") == "MODIFIERS" and PM.icon_categories().get("MESH_CUBE") == "OBJECTS")
    bpy.context.window_manager.keyops.keyops_icon_category = "MODIFIERS"
    check("the category tabs switch the palette category", bpy.context.window_manager.keyops.keyops_icon_category == "MODIFIERS")
    check("operator search list includes Blender operators", any(i[0] == "O:mesh.primitive_monkey_add" for i in PM._all_operator_items()))
    PM.apply_action(it, "EMPTY")
    check("search: Empty clears a slot", it.kind == "NONE" and it.idname == "")

    # ---- users can add their own pie
    n = len(p.pies)
    bpy.ops.keyops.pie_add()
    mine = p.pies[-1]
    mine.name = "My Pie"
    mine.items[0].kind, mine.items[0].label, mine.items[0].idname = "OPERATOR", "Cube", "mesh.primitive_cube_add"
    mine.items[1].kind, mine.items[1].idname = "PROPERTY", "scene.tool_settings.use_snap"
    mine.key, mine.ctrl = "J", True
    mine.enabled = True
    check("user can add a pie", len(p.pies) == n + 1)
    check("user pie gets its key", any(kmi.properties.pie == mine.uid and kmi.type == "J" and kmi.ctrl
                                        for _km, kmi in PM._pie_keymaps))
    check("pie option parsing", PM._parse_props("type='WELD', segments=4") == {"type": "WELD", "segments": 4})
    check("pie command operator registered", hasattr(bpy.ops.wm, "keyops_call_pie"))
    check("preset operators registered (add_mesh, fast_array, flatten)",
          all(hasattr(bpy.ops.keyops, o) for o in ("add_mesh", "fast_array", "flatten", "switch_workspace")))
    check("old fixed pie keys not registered", not any(kmi.idname == "wm.call_menu_pie" and
          getattr(kmi.properties, "name", "").startswith("KEYOPS_MT_") for _k, kmi in addon_items()))
    bpy.ops.keyops.pie_remove()
    check("user can delete a pie", len(p.pies) == n)

    # ---- settings files in the add-on's user folder, export / import
    import json, os, tempfile
    S = sys.modules[MOD + ".settings_store"]
    S.flush_now()
    pie_file = S.section_path("pie_menus")
    user_dir = bpy.utils.extension_path_user(MOD)
    check("pie menus are saved as JSON in the add-on's user folder",
          os.path.isfile(pie_file) and os.path.dirname(pie_file) == os.path.normpath(user_dir), pie_file)
    p.pies[0].name = "Renamed Pie"
    S.flush_now()
    saved = json.load(open(pie_file))
    check("a change is written to pie_menus.json", saved["data"]["pies"][0]["name"] == "Renamed Pie")
    p.pies.clear()
    PM.load_from_disk()
    check("pies come back from the file (e.g. after reinstalling)", len(p.pies) >= 9 and p.pies[0].name == "Renamed Pie")
    tmp = os.path.join(tempfile.mkdtemp(), "keyops.json")
    bpy.ops.keyops.settings_export(filepath=tmp, scope="ALL")
    bundle = json.load(open(tmp))
    check("export writes every section", {"preferences", "pie_menus"} <= set(bundle["sections"]), str(list(bundle["sections"])))
    check("export includes feature switches automatically", "enable_auto_delete" in bundle["sections"]["preferences"]["data"])
    cad_before = p.enable_cad_decimate
    p.enable_cad_decimate = not cad_before
    p.pies[0].name = "Changed"
    bpy.ops.keyops.settings_import(filepath=tmp, scope="ALL", mode="REPLACE")
    check("import restores feature settings", p.enable_cad_decimate == cad_before)
    check("import restores pie menus", p.pies[0].name == "Renamed Pie")
    n_pies = len(p.pies)
    bundle["sections"]["pie_menus"]["data"]["pies"][0]["uid"] = "imported01"
    bundle["sections"]["pie_menus"]["data"]["pies"][0]["name"] = "Shared Pie"
    json.dump(bundle, open(tmp, "w"))
    bpy.ops.keyops.settings_import(filepath=tmp, scope="PIES", mode="ADD")
    check("import with Add keeps your pies and adds new ones", len(p.pies) == n_pies + 1 and p.pies[-1].name == "Shared Pie")
    bad = os.path.join(os.path.dirname(tmp), "bad.json")
    json.dump({"hello": 1}, open(bad, "w"))
    try:
        res = bpy.ops.keyops.settings_import(filepath=bad, scope="ALL")
    except RuntimeError as e:
        res = str(e)
    check("importing a wrong file is refused with a clear message", "not a Key Ops settings file" in str(res), str(res))

    # ---- file versioning: files from development builds are kept aside, newer files are never overwritten
    import glob
    v1 = {"format": "keyops-settings", "version": 1, "section": "pie_menus", "schema": 1,
          "data": {"pies": [{"uid": "old1", "name": "Old Pie", "enabled": True, "editor": "3D View Generic",
                             "key": "J", "ctrl": True, "items": []}]}}
    json.dump(v1, open(pie_file, "w"))
    for f in glob.glob(os.path.join(user_dir, "pie_menus.*-schema*")):
        os.remove(f)
    got = PM.load_from_disk()
    check("a file from a development build (older than 0.3's schema) isn't read", not got
          and "Old Pie" not in [x.name for x in p.pies])
    check("...and is kept as a copy", len(glob.glob(os.path.join(user_dir, "pie_menus.devbuild-schema1-*"))) == 1)
    # a current file with a field this version doesn't know (written by a newer minor build): read, field kept
    cur = {"format": "keyops-settings", "version": 2, "section": "pie_menus", "schema": PM.PIE_SCHEMA,
           "data": {"pies": [{"uid": "cur1", "name": "Current Pie", "enabled": True, "editor": "3D View Generic",
                              "key": "J", "ctrl": True, "future_field": "keep me", "menu_type": "PIE",
                              "items": [{"kind": "OPERATOR", "label": "Cube", "idname": "mesh.primitive_cube_add",
                                         "props": "", "icon": "MESH_CUBE"}]}],
                    "presets_seen": list(PM.FIRST_PRESETS)}}
    json.dump(cur, open(pie_file, "w"))
    PM.load_from_disk()
    names = [x.name for x in p.pies]
    check("a 0.3 file loads", "Current Pie" in names, str(names))
    check("presets added since that file appear once, switched off",
          any(x.preset == "view" and not x.enabled for x in p.pies) and sum(x.preset == "view" for x in p.pies) == 1)
    PM._changed()
    S.flush_now()
    resaved = json.load(open(pie_file))
    check("the file is saved in the current schema", resaved["schema"] == PM.PIE_SCHEMA)
    check("unknown fields from other versions are kept", resaved["data"]["pies"][0].get("future_field") == "keep me")
    bad_import = os.path.join(user_dir, "devbuild_export.json")
    json.dump({"format": "keyops-settings", "version": 2, "sections": {
        "preferences": {"schema": 1, "data": {"enable_auto_delete": not p.enable_auto_delete}},
        "pie_menus": {"schema": 3, "data": {"pies": []}}}}, open(bad_import, "w"))
    before_ad = p.enable_auto_delete
    try:
        S.import_file(bad_import)
        msg = ""
    except ValueError as e:
        msg = str(e)
    check("importing a development build's export is refused, and nothing in it is applied",
          "development build" in msg and p.enable_auto_delete == before_ad, msg)

    # button looks and layout items survive saving, and shape the layout
    m = PM._new_pie(p)
    m.name, m.menu_type = "Look Test", "MENU"
    for kind, kw in ((PM.BOX, {"label": "Add"}),
                     (PM.O, {"idname": "mesh.primitive_cube_add", "icon": "MESH_CUBE", "label": ""}),
                     (PM.O, {"idname": "mesh.primitive_uv_sphere_add", "icon": "MESH_UVSPHERE", "label": "",
                             "same_row": True}),
                     (PM.BOX_END, {}),
                     (PM.BREAK, {}),
                     (PM.O, {"idname": "object.delete", "alert": True, "emboss": False, "height": 1.5}),
                     (PM.P, {"idname": "scene.tool_settings.use_snap", "setting_style": "CHECKBOX"})):
        it = m.items.add()
        it.kind = kind
        for k, v in kw.items():
            setattr(it, k, v)
    saved = PM.pies_to_data(p)
    entry = next(e for e in saved["pies"] if e["name"] == "Look Test")
    PM.pies_from_data(p, saved, merge=False)
    m = next(x for x in p.pies if x.name == "Look Test")
    check("button looks are saved and loaded", [PM.item_text(it, "x") for it in m.items][1:3] == ["", ""]
          and m.items[2].same_row and m.items[5].alert and not m.items[5].emboss and m.items[5].height == 1.5
          and m.items[6].setting_style == "CHECKBOX", str(entry["items"][5]))
    g = PM._new_pie(p)
    g.name, g.menu_type = "Group Test", "DIALOG"
    for kind, kw in ((PM.BOX, {"group_type": "BOX"}), (PM.BOX, {"group_type": "ROW", "align": True}),
                     (PM.O, {"idname": "object.delete"}), (PM.O, {"idname": "object.delete"}), (PM.BOX_END, {}),
                     (PM.O, {"idname": "object.delete"}), (PM.BOX_END, {})):
        it = g.items.add()
        it.kind = kind
        for k, v in kw.items():
            setattr(it, k, v)
    tree = PM.layout_tree(list(g.items), list(enumerate(g.items)))
    check("groups nest: a box holding an aligned row of two and one more item",
          tree == [[["GROUP", 0, [["GROUP", 1, [["ITEM", 2], ["ITEM", 3]], 4], ["ITEM", 5]], 6]]], str(tree))
    p.pies.remove(len(p.pies) - 1)
    cols = PM.layout_groups(list(enumerate(m.items)))
    check("layout: two columns, a box holding one row of two buttons",
          len(cols) == 2 and cols[0][0][0] == "BOX" and len(cols[0][0][2]) == 1 and len(cols[0][0][2][0][1]) == 2
          and [b[0] for b in cols[1]] == ["RUN", "RUN"], str(cols))
    check("a menu with rows or boxes opens as a popup panel", PM.needs_panel_popup(m.items)
          and not PM.needs_panel_popup([x for x in m.items if x.kind == PM.O and not x.same_row and x.height == 1.0]))
    p.pies.remove(list(p.pies).index(m))
    newer = dict(resaved, schema=99)
    json.dump(newer, open(pie_file, "w"))
    PM.load_from_disk()
    p.pies[0].name = "Should not be saved"
    S.flush_now()
    check("a file from a newer Key Ops is never overwritten", json.load(open(pie_file))["schema"] == 99 and S.read_only("pie_menus"))
    S._read_only.clear()
    open(pie_file, "w").write("{ not json")
    ok = PM.load_from_disk()
    check("a broken file is set aside, not deleted", not ok and glob.glob(os.path.join(user_dir, "pie_menus.unreadable-*")))
    p.pies.clear()
    PM.install_presets(p, "PRO")
    S.flush_now()

    # ---- popup menus and macros
    view = next(x for x in p.pies if x.preset == "view")
    blender_view = ["view3d.view_axis"] * 6 + ["view3d.view_camera", "view3d.view_selected"]
    check("View pie matches Blender's View pie slot for slot", [i.idname for i in view.items] == blender_view and view.key == "SPACE")

    # ---- Q Menu presets: popup menus whose items pick themselves with Show If
    qm = next((x for x in p.pies if x.preset == "q_menu"), None)
    check("Q Menu is in the list on new installs, switched off", qm is not None and not qm.enabled)
    subs = [PM.find_pie(i.idname) for i in qm.items if i.kind == PM.SUB]
    check("Q Menu: one column, its sections as popup-menu submenus",
          not any(i.kind in (PM.BREAK, PM.LABEL) for i in qm.items) and len(subs) == 4
          and all(s is not None and s.menu_type == "MENU" and s.preset.startswith("q_") and not s.enabled for s in subs),
          str([s and s.preset for s in subs]))
    check("Q Menu submenus are not offered in Add Preset", all(PM.PRESET_BY_ID[s.preset].get("sub") for s in subs))
    check("submenus open on hover inside popup menus", hasattr(bpy.types, "KEYOPS_MT_pie_submenu"))
    bpy.ops.keyops.pie_add(preset="q_menu_columns")
    qc = p.pies[-1]
    check("Q Menu (Columns): headings and three columns (curve items at the top, no Curve column)", qc.menu_type == "MENU"
          and sum(1 for i in qc.items if i.kind == PM.BREAK) == 2 and sum(1 for i in qc.items if i.kind == PM.LABEL) == 5)
    every = [i for m in [qm, qc, *subs] for i in m.items]
    bad_ops = [i.idname for i in every if i.kind == PM.O
               and i.idname.partition(".")[2] not in dir(getattr(bpy.ops, i.idname.partition(".")[0]))]
    bad_icons = [i.icon for i in every if i.icon and PM._icon(i.icon) == "NONE"]
    check("Q Menu: popup menu on Q, every item has a Show If", qm.menu_type == "MENU" and qm.key == "Q"
          and all(i.show_if for i in every), str([i.label for i in every if not i.show_if]))
    check("Q Menu: every operator and icon exists", not bad_ops and not bad_icons, f"{bad_ops} {bad_icons}")
    check("Q Menu: no Cutter Tool", not any("cutter" in i.idname or i.label == "Cutter Tool" for i in every))
    bad_tests = []
    for i in every:
        try:
            PM.safe_test(i.show_if, bpy.context)
        except Exception as e:  # noqa: BLE001
            bad_tests.append(f"{i.label}: {e}")
    check("Q Menu: every Show If test reads", not bad_tests, str(bad_tests))
    check("tests can use len(), mods and sel", PM.safe_test("len(mods) >= 0 and sel >= 0 and len(C.selected_objects) == sel",
                                                         bpy.context))
    check("Q Menu: no More Modifiers, no Active Modifier submenu, no Shade Auto Smooth",
          not any(i.kind == PM.SUB for s in subs for i in s.items)
          and not any(x.preset == "q_active_modifier" for x in p.pies)
          and not any(i.idname == "object.shade_auto_smooth" for i in every))
    top = list(qm.items)[:4]
    check("Q Menu: no Curve submenu; Edges to Curve and Radius sit at the top when they apply; opens in curve Edit Mode",
          not any(x.preset == "q_curve" for x in p.pies) and "Curve" in PM.editor_names(qm)
          and any(i.idname == "keyops.edges_to_curve" for i in top) and any(i.idname == "keyops.curve_radius" for i in top))
    # only the Object section shown: the columns before it must not leave empty columns
    shown = [(n, i) for n, i in enumerate(qc.items) if i.kind == PM.BREAK or i.label == "Object"]
    check("hidden items never leave an empty column", len(PM.layout_tree(list(qc.items), shown)) == 1)
    check("Q Menu: no expanded settings, popup menus can't lay them out",
          not any(i.setting_style == "EXPAND" for i in every))
    p.pies.remove(list(p.pies).index(qc))

    # ---- submenus that belong to a menu: one entry in the list, edited from inside it
    # (adding menus moves them in memory: look them up by id each time)
    at = lambda uid: next(i for i, x in enumerate(p.pies) if x.uid == uid)
    get = lambda uid: p.pies[at(uid)]
    q_uid, sub_uids = qm.uid, [x.uid for x in subs]
    n_before = len(p.pies)
    check("Q Menu's submenus belong to it and aren't listed on their own",
          all(get(u).owner == q_uid and not PM.listed(get(u)) for u in sub_uids) and PM.listed(get(q_uid))
          and len(PM.menu_family(p, get(q_uid))) == 5)
    check("a submenu knows the menu above it", [x.uid for x in PM.owner_chain(p, get(sub_uids[0]))] == [q_uid])
    p.active_pie = at(q_uid)
    bpy.ops.keyops.submenu_add()
    added_uid = p.pies[p.active_pie].uid
    check("Add Submenu: a popup menu owned by this menu, a button that opens it, and you're in it",
          get(added_uid).owner == q_uid and get(added_uid).menu_type == "MENU" and not PM.listed(get(added_uid))
          and any(i.kind == PM.SUB and i.idname == added_uid for i in get(q_uid).items))
    bpy.ops.keyops.submenu_add()  # a submenu of the new submenu: two levels deep
    deep_uid = p.pies[p.active_pie].uid
    check("submenus can have submenus", [x.uid for x in PM.owner_chain(p, get(deep_uid))] == [q_uid, added_uid])
    pie_uid = next((x.uid for x in p.pies if x.menu_type == "PIE" and PM.listed(x)), None)
    if pie_uid is not None:
        p.active_pie = at(pie_uid)
        bpy.ops.keyops.submenu_add()
        subpie_uid = p.pies[p.active_pie].uid
        check("Add Sub-pie: in a pie menu it makes another pie with 8 empty directions, opened from the pie",
              get(subpie_uid).menu_type == "PIE" and get(subpie_uid).owner == pie_uid and len(get(subpie_uid).items) == 8
              and any(i.kind == PM.SUB and i.idname == subpie_uid for i in get(pie_uid).items))
        bpy.ops.keyops.pie_remove()  # the sub-pie is active: gone again, with its button, so the counts below hold
    p.active_pie = at(q_uid)
    bpy.ops.keyops.pie_duplicate()
    copy_uid = p.pies[p.active_pie].uid
    family = PM.menu_family(p, get(copy_uid))
    copied = {x.uid for x in family}
    check("Duplicate copies the menu with its own submenus", len(family) == 7 and copy_uid != q_uid
          and PM.listed(get(copy_uid)) and all(x.owner in copied for x in family[1:]), str(len(family)))
    targets = [i.idname for x in family for i in x.items if i.kind == PM.SUB
               and PM.find_pie(i.idname) is not None and PM.find_pie(i.idname).preset != "add_modifier"]
    check("the copy's submenu buttons open the copies, never the original's submenus",
          targets and all(u in copied for u in targets), str(targets))
    bpy.ops.keyops.pie_remove()
    check("Delete takes the menu's own submenus along", len(p.pies) == n_before + 2 and PM.find_pie(q_uid) is not None,
          f"{len(p.pies)} vs {n_before + 2}")
    p.active_pie = at(added_uid)
    bpy.ops.keyops.pie_remove()
    check("deleting a submenu goes back to the menu it belonged to, and its button there goes too",
          p.pies[p.active_pie].uid == q_uid and len(p.pies) == n_before and PM.find_pie(deep_uid) is None
          and all(PM.find_pie(i.idname) is not None for i in get(q_uid).items if i.kind == PM.SUB))
    bpy.ops.mesh.primitive_cube_add()
    ob = bpy.context.active_object
    ob.modifiers.new("A", 'BEVEL')
    ob.modifiers.active = ob.modifiers.new("B", 'BOOLEAN')
    check("tests see the active modifier", PM.safe_test(
        "'BOOLEAN' in mods and obj.modifiers.active.type == 'BOOLEAN'", bpy.context))
    data, prop = PM._resolve(bpy.context, "object.modifiers.active.show_viewport")
    check("Q Menu settings reach the active modifier", data == ob.modifiers["B"] and prop == "show_viewport")
    bpy.ops.keyops.active_modifier(action='DUPLICATE')
    bpy.ops.keyops.active_modifier(action='MOVE_UP')
    # the copy's name differs between Blender versions ("B.001", or "Boolean" in 4.2)
    names = [m.name for m in ob.modifiers]
    check("Active Modifier: duplicate and move up", len(names) == 3 and names[0] == "A" and names[2] == "B"
          and ob.modifiers.active == ob.modifiers[1], str(names))
    bpy.ops.keyops.active_modifier(action='REMOVE')
    ob.modifiers.active = ob.modifiers["A"]
    bpy.ops.keyops.active_modifier(action='APPLY')
    check("Active Modifier: remove and apply", [m.name for m in ob.modifiers] == ["B"], str([m.name for m in ob.modifiers]))
    bpy.data.objects.remove(ob)
    bpy.ops.keyops.pie_add(menu_type="MENU")
    menu = p.pies[-1]
    p.active_pie = len(p.pies) - 1
    bpy.ops.keyops.menu_item_add()
    bpy.ops.keyops.menu_item_add()
    PM.apply_action(menu.items[0], "O:mesh.primitive_cube_add")
    PM.apply_action(menu.items[2], "O:mesh.primitive_uv_sphere_add")
    p.pie_slot = 2
    bpy.ops.keyops.menu_item_move(direction=-1)
    check("popup menus hold any number of items and can be reordered",
          menu.menu_type == "MENU" and len(menu.items) == 3 and menu.items[1].idname == "mesh.primitive_uv_sphere_add")
    p.pie_slot = 0
    bpy.ops.keyops.slot_make_macro()
    it = menu.items[0]
    bpy.ops.keyops.macro_step_add()
    it.steps[1].idname, it.steps[1].props = "transform.translate", "value=(3, 0, 0)"
    check("an item becomes a macro, keeping its operator as step 1", it.kind == "MACRO" and it.steps[0].idname == "mesh.primitive_cube_add")
    n_obj = len(bpy.data.objects)
    bpy.ops.wm.keyops_run_macro(pie=menu.uid, slot=0)
    newest = bpy.context.object
    check("running a macro runs every step", len(bpy.data.objects) == n_obj + 1 and abs(newest.location.x - 3) < 1e-4,
          f"{len(bpy.data.objects) - n_obj} new, x={newest.location.x:.2f}")
    # (background Blender keeps no operator history, so the macro type it ran is checked instead)
    made = [key for key in PM._blender_macros if key[1] == ("MESH_OT_primitive_cube_add", "TRANSFORM_OT_translate")]
    check("a macro runs as one Blender macro, so one Adjust Last Operation panel shows every step's settings",
          made and hasattr(bpy.types, PM._blender_macros[made[0]].__name__), str(list(PM._blender_macros)))
    bpy.ops.keyops.menu_item_insert(kind="MACRO", at_end=True)
    added = menu.items[-1]
    check("the Add menu offers Macro: a macro item with one step to fill in",
          added.kind == "MACRO" and added.label == "Macro" and len(added.steps) == 1)
    added.steps[0].idname = "mesh.select_all"
    check("macro steps show Blender's operator name", PM.step_name(added.steps[0]) not in ("", "mesh.select_all"),
          PM.step_name(added.steps[0]))
    bpy.ops.keyops.menu_item_remove(slot=len(menu.items) - 1)
    p.pie_slot = 0
    check("commands from the Info editor are understood",
          PM.parse_command("bpy.ops.mesh.primitive_monkey_add(size=2, location=(0, 0, 1))")
          == ("mesh.primitive_monkey_add", "size=2, location=(0, 0, 1)"))
    bpy.context.window_manager.keyops.keyops_paste_command = "bpy.ops.object.shade_smooth()"
    check("pasting a command adds it to the macro", it.steps[-1].idname == "object.shade_smooth")
    S.flush_now()
    saved = json.load(open(pie_file))["data"]["pies"][-1]
    check("popup menus and macro steps are saved", saved["menu_type"] == "MENU" and len(saved["items"][0]["steps"]) == 3)
    tmp2 = os.path.join(tempfile.mkdtemp(), "one.json")
    S.export_file(tmp2, ["pie_menus"], {"pie_menus": lambda d: dict(d, pies=[x for x in d["pies"] if x["uid"] == menu.uid])})
    check("export can include just the menus you pick", [x["name"] for x in json.load(open(tmp2))["sections"]["pie_menus"]["data"]["pies"]] == ["My Menu"])

    old_export = {"format": "keyops-settings", "version": 1,
                  "sections": {"pie_menus": {"pies": [{"uid": "fromold", "name": "From Old Export", "key": "K",
                                                       "items": []}]}}}
    tmp3 = os.path.join(tempfile.mkdtemp(), "old.json")
    json.dump(old_export, open(tmp3, "w"))
    try:
        res = bpy.ops.keyops.settings_import(filepath=tmp3, scope="PIES", mode="ADD")
    except RuntimeError as e:
        res = str(e)
    check("an export from a development build is refused with a clear message, nothing added",
          "development build" in str(res) and not any(x.name == "From Old Export" for x in p.pies), str(res))

    # ---- more menu types
    ts = bpy.context.scene.tool_settings
    ts.use_snap, ts.use_mesh_automerge = False, False
    bpy.ops.keyops.pie_add(menu_type="STACK")
    stack = p.pies[-1]
    p.active_pie = len(p.pies) - 1
    PM.apply_action(stack.items[0], "C0")
    stack.items[0].kind, stack.items[0].idname = "PROPERTY", "scene.tool_settings.use_snap"
    stack.items[1].kind, stack.items[1].idname = "PROPERTY", "scene.tool_settings.use_mesh_automerge"
    stack.stack_reset = 0
    call_menu(stack.uid)
    first = (ts.use_snap, ts.use_mesh_automerge)
    call_menu(stack.uid)
    second = (ts.use_snap, ts.use_mesh_automerge)
    call_menu(stack.uid)
    check("stack key runs the next item on each press, then starts over",
          first == (True, False) and second == (True, True) and ts.use_snap is False, f"{first} {second}")
    stack.only_mode = "EDIT_MESH"
    res = call_menu(stack.uid)
    check("'Only in' lets Blender's own key through in other modes", res == {'PASS_THROUGH'}, str(res))
    bpy.ops.keyops.pie_add(menu_type="PANEL")
    panel = p.pies[-1]
    panel.items[0].kind, panel.items[0].idname = "PROPERTY", "scene.render.resolution_percentage"
    panel.enabled = True
    PM.sync_user_panels()
    cls = next((c for c in PM._user_panels if c.bl_space_type == 'VIEW_3D' and c.bl_label == panel.name), None)
    check("sidebar panels are panels of their own in the 3D View sidebar, in their tab",
          cls is not None and cls.bl_category == panel.tab and cls.poll(bpy.context), str(PM._user_panels))
    bpy.ops.keyops.pie_add(menu_type="DIALOG")
    dialog = p.pies[-1]
    PM.apply_action(dialog.items[0], "O:mesh.primitive_cube_add")
    res = bpy.ops.wm.keyops_call_pie('INVOKE_DEFAULT', pie=dialog.uid)
    check("dialogs open", res in ({'RUNNING_MODAL'}, {'FINISHED'}), str(res))
    PM.apply_action(dialog.items[1], f"K:{stack.uid}")
    check("an item can open another Key Ops menu", dialog.items[1].kind == "SUBMENU" and dialog.items[1].idname == stack.uid)
    bpy.ops.keyops.pie_add(menu_type="STICKY")
    check("sticky keys have a press and a release item", len(p.pies[-1].items) == 2)
    bpy.ops.keyops.pie_add(menu_type="MODAL")
    check("modal values hold one setting", len(p.pies[-1].items) == 1 and p.pies[-1].items[0].kind == "PROPERTY")
    S.flush_now()
    saved_types = {x["menu_type"] for x in json.load(open(pie_file))["data"]["pies"]}
    check("every menu type is saved", {"PIE", "STACK", "PANEL", "DIALOG", "STICKY", "MODAL"} <= saved_types, str(saved_types))
    v2 = json.load(open(pie_file))
    for x in v2["data"]["pies"]:
        x.pop("key_event", None); x.pop("only_mode", None)
    json.dump(v2, open(pie_file, "w"))
    PM.load_from_disk()
    check("a saved menu missing optional fields loads with their defaults",
          all(x.key_event == "PRESS" and x.only_mode == "ANY" for x in p.pies))

    # ---- Python, Blender panel and label items, your own values, duplicate, two-key shortcuts
    bpy.ops.keyops.pie_add(menu_type="MENU")
    m = p.pies[-1]
    p.active_pie = len(p.pies) - 1
    while len(m.items) < 3:
        bpy.ops.keyops.menu_item_add()
    p.pie_slot = 0
    res = bpy.ops.keyops.slot_set_kind(kind="SCRIPT")
    check("an item can't be made a Python script", res == {'CANCELLED'} and m.items[0].kind != "SCRIPT", str(res))
    check("there is no operator that runs a Python item", "keyops_run_script" not in dir(bpy.ops.wm))
    m.items[0].kind, m.items[0].script = "SCRIPT", "import bpy\n"  # a Python item from a saved file is kept
    check("a kept Python item counts as empty (never run)", PM._is_empty(m.items[0]) and m.items[0].script == "import bpy\n")
    PM.apply_action(m.items[1], "P:VIEW3D_PT_overlay")
    check("an item can open one of Blender's panels", m.items[1].kind == "POPOVER" and m.items[1].idname == "VIEW3D_PT_overlay")
    check("Blender's panels can be searched", any(i[0] == "P:VIEW3D_PT_overlay" for i in PM._blender_panel_items()))
    p.pie_slot = 2
    bpy.ops.keyops.slot_set_kind(kind="LABEL")
    check("an item can be a label", m.items[2].kind == "LABEL" and m.items[2].label)
    bpy.ops.keyops.value_add()
    vals = bpy.context.window_manager.keyops.keyops_values
    v = vals[-1]
    v.name, v.vtype = "Size", "FLOAT"
    v.float_value = 2.5
    data, prop = PM._resolve(bpy.context, "values:Size")
    check("your own values can be used as values:Name", getattr(data, prop) == 2.5)
    S.flush_now()
    vfile = S.section_path("values")
    check("your own values are saved to values.json",
          os.path.isfile(vfile) and json.load(open(vfile))["data"]["values"][0]["value"] == 2.5)
    vals.clear()
    S.load_section("values")
    check("your own values load back", vals.get("Size") is not None and vals["Size"].float_value == 2.5)
    n = len(p.pies)
    bpy.ops.keyops.pie_duplicate()
    dup = p.pies[-1]
    check("menus can be duplicated", len(p.pies) == n + 1 and dup.name == m.name + " Copy" and dup.uid != m.uid
          and [i.kind for i in dup.items] == [i.kind for i in m.items] and not dup.enabled)
    m.key, m.key_mod, m.enabled = "F", "W", True
    PM.sync_keymaps()
    kmis = [kmi for _k, kmi in addon_items() if kmi.idname == "wm.keyops_call_pie" and kmi.properties.pie == m.uid]
    check("a menu can need a second held key", kmis and all(k.key_modifier == "W" for k in kmis))
    held = {i.identifier for i in type(m).bl_rna.properties["key_mod"].enum_items}
    check("only keyboard keys can be held", {"W", "NONE", "F1"} <= held
          and not held & {"BUTTON4MOUSE", "LEFTMOUSE", "LEFT_SHIFT", "TIMER", "WINDOW_DEACTIVATE"}, sorted(held))
    check("the held key is shown", PM.key_text(m).endswith("+ F"), PM.key_text(m))
    check("the key slot can leave out the held key", PM.key_text(m, hold=False) == "F", PM.key_text(m, hold=False))
    # One shortcut button: fake key events through its modal
    class Ev:
        def __init__(self, type, value="PRESS", ctrl=False, shift=False, alt=False, oskey=False):
            self.type, self.value, self.ctrl, self.shift, self.alt, self.oskey = type, value, ctrl, shift, alt, oskey
    SK = PM.KEYOPS_OT_pie_set_key
    idx = list(p.pies).index(m)

    def record(*events):
        SK.capturing, SK.held = idx, ()
        op = type("FakeOp", (), {"_finish": SK._finish, "_redraw": staticmethod(SK._redraw)})()
        res = None
        for e in events:
            res = SK.modal(op, bpy.context, e)
            if res == {'FINISHED'}:
                break
        return res
    record(Ev("LEFT_CTRL"), Ev("R", ctrl=True), Ev("R", "RELEASE", ctrl=True))
    check("Ctrl R records as one shortcut", (m.key, m.key_mod, m.ctrl) == ("R", "NONE", True), PM.key_text(m))
    record(Ev("R"), Ev("R"), Ev("LEFTMOUSE"))
    check("hold R and click records R + Left Mouse", (m.key, m.key_mod, m.ctrl) == ("LEFTMOUSE", "R", False),
          PM.key_text(m))
    check("the held key is shown first", PM.key_text(m) == "R + Left Mouse", PM.key_text(m))
    res = record(Ev("LEFTMOUSE"))
    check("a plain click cancels", res == {'FINISHED'} and m.key == "LEFTMOUSE" and SK.capturing == -1)
    record(Ev("TRACKPADPAN"), Ev("MOUSEMOVE"), Ev("NDOF_MOTION"), Ev("WHEELUPMOUSE", ctrl=True))
    check("trackpad and mouse moves are skipped, Ctrl Wheel records", (m.key, m.ctrl) == ("WHEELUPMOUSE", True),
          PM.key_text(m))
    record(Ev("S", oskey=True), Ev("S", "RELEASE", oskey=True))
    check("Cmd S records with Cmd", (m.key, m.oskey, m.ctrl) == ("S", True, False), PM.key_text(m))
    PM.sync_keymaps()
    check("Cmd goes into the keymap", any(k.oskey and k.type == "S" for _k, k in addon_items()
                                          if k.idname == "wm.keyops_call_pie" and k.properties.pie == m.uid))
    record(Ev("E"), Ev("ESC"))
    check("Esc cancels even with a key held", m.key == "S" and SK.held == () and SK.capturing == -1)
    record(Ev("BACK_SPACE", ctrl=True))
    check("Ctrl Backspace is a shortcut, not clear", (m.key, m.ctrl) == ("BACK_SPACE", True))
    record(Ev("BACK_SPACE"))
    check("Backspace removes the whole shortcut", (m.key, m.key_mod) == ("NONE", "NONE"))
    m.key_type, m.key_mod = "LEFTMOUSE", "E"
    m.key_mods = (False, True, False, False)
    kmis = [k for _k, k in addon_items() if k.idname == "wm.keyops_call_pie" and k.properties.pie == m.uid]
    check("Advanced fields set Shift E + Left Mouse and rebuild the keymap",
          (m.key, m.shift, m.ctrl, m.key_type) == ("LEFTMOUSE", True, False, "LEFTMOUSE") and kmis
          and all((k.type, k.shift, k.key_modifier) == ("LEFTMOUSE", True, "E") for k in kmis), PM.key_text(m))
    m.key_type = "NONE"
    check("Advanced Key can remove the shortcut", m.key == "NONE" and tuple(m.key_mods) == (False, True, False, False))
    m.shift, m.key_mod = False, "NONE"

    class AnyLayout:  # accepts every layout call, records the props drawn
        drawn = []

        def __getattr__(self, name):
            return lambda *a, **k: AnyLayout.drawn.append(a[1]) if name == "prop" and len(a) > 1 else self

        def __setattr__(self, name, value):
            pass
    bpy.context.window_manager.keyops.keyops_shortcut_advanced = True
    PM._draw_shortcut_row(p, AnyLayout(), m)
    bpy.context.window_manager.keyops.keyops_shortcut_advanced = False
    check("the Advanced fold draws key, modifiers and held key",
          {"key_type", "key_mods", "key_mod"} <= set(AnyLayout.drawn), str(AnyLayout.drawn))
    check("only real keys are recordable", {"A", "LEFTMOUSE", "WHEELUPMOUSE", "BUTTON4MOUSE", "F12"}
          <= PM.BINDABLE_KEYS and not PM.BINDABLE_KEYS & {"MOUSEMOVE", "TRACKPADPAN", "LEFT_CTRL", "TIMER", "NONE"})
    m.key_mod = "W"
    m.key, m.key_mod = "BUTTON5MOUSE", "NONE"
    PM.sync_keymaps()
    check("side mouse buttons can open menus",
          any(kmi.type == "BUTTON5MOUSE" for _k, kmi in addon_items() if kmi.idname == "wm.keyops_call_pie"))
    m.enabled = False
    S.flush_now()
    saved = next(x for x in json.load(open(pie_file))["data"]["pies"] if x["uid"] == m.uid)
    check("new item fields are saved", saved["items"][0]["script"] and saved["items"][1]["kind"] == "POPOVER"
          and "key_mod" in saved)
    v3 = json.load(open(pie_file))
    for x in v3["data"]["pies"]:
        x.pop("key_mod", None)
        for it in x["items"]:
            it.pop("script", None)
    json.dump(v3, open(pie_file, "w"))
    PM.load_from_disk()
    check("saved menus and items missing newer fields load with defaults", all(x.key_mod == "NONE" for x in p.pies))
    bpy.context.window_manager.keyops.keyops_menu_filter = "zzz-no-match"
    bpy.context.window_manager.keyops.keyops_menu_filter = ""

    # ---- Alt Navigation extras (Tablet, Sculpt): Key Ops' own items only, never Blender's keymap
    nav = sys.modules[MOD + ".operators.maya_navigation"]
    saved = (p.enable_maya_navigation, p.maya_navigation_tablet_navigation, p.maya_navigation_sculpt_navigation)
    p.enable_maya_navigation = True
    p.maya_navigation_tablet_navigation = True
    p.maya_navigation_sculpt_navigation = True
    nav.set_enabled(True)
    own = [kmi for _km, kmi in nav.registered_optional_keymaps]
    in_addon = {kmi.as_pointer() for _n, kmi in addon_items()}
    check("Alt Navigation extras add their items to Key Ops' own keymap", own and all(
        kmi.as_pointer() in in_addon for kmi in own), f"{len(own)} items")
    nav.set_enabled(True)
    check("switching the extras on twice doesn't add them twice", len(nav.registered_optional_keymaps) == len(own))
    p.enable_maya_navigation, p.maya_navigation_tablet_navigation, p.maya_navigation_sculpt_navigation = saved

    # ---- disable: Blender's own keymap untouched, our items gone
    addon_utils.disable(MOD, default_set=True)
    after = user_keymap_snapshot()
    check("Blender's own keymap unchanged after enable/disable", before == after,
          f"{len(before)} vs {len(after)} items")
    check("no Key Ops items left in add-on keyconfig",
          not any(kmi.idname.startswith("keyops.") for _k, kmi in addon_items()))

    # ---- upgrade path: saved 0.2 prefs keep their shortcuts
    addon_utils.enable(MOD, default_set=True)
    F = sys.modules[MOD].features
    p = bpy.context.preferences.addons[MOD].preferences
    p.prefs_version = 0
    # a real 0.2 user has no pie_menus.json yet
    S2 = sys.modules[MOD + ".settings_store"]
    if os.path.isfile(S2.section_path("pie_menus")):
        os.remove(S2.section_path("pie_menus"))
    PM.loaded_from_disk = False
    with F.suspended():
        p.enable_auto_delete = True   # an explicitly saved 0.2 setting
    # Newer Blender builds (seen in 5.2.2 and 5.4) dropped IDProperty access on add-on preferences,
    # so raw 0.2 pie switches can't be saved (or read back by features._saved_value) there.
    # Only test the carry-over where Blender still allows it.
    try:
        p["enable_cursor_pie"] = 0        # a 0.2 user who had switched the Cursor pie off
        p["enable_workspace_pie"] = 1     # ...and the Workspace pie on
        raw_props = True
    except TypeError:
        raw_props = False
    F.migrate()
    F.apply_all()
    PM = sys.modules[MOD].pie_menus
    check("upgrade keeps 0.2 pies on", PM.live_count() >= 3, str(PM.live_count()))
    states = {x.preset: x.enabled for x in p.pies}
    if raw_props:
        check("upgrade keeps a pie the user switched off in 0.2 (Cursor)", states["cursor"] is False, str(states))
        check("upgrade keeps a pie the user switched on in 0.2 (Workspace)", states["workspace"] is True)
    check("upgrade keeps 0.2 shortcuts on", any(kmi.type == "DEL" and kmi.active for _k, kmi in addon_items()))
    check("upgrade shows no screen (no welcome, no What's New)", sys.modules[MOD + ".ui.welcome"].first_screen(p) is None)
    check("upgrade keeps 0.2's pie defaults: Add Modifier pie stays off, Add Objects on",
          states["add_modifier"] is False and states["add_objects"] is True, str(states))

    # ---- untouched 0.2 updated from the command line, then Blender started: keep 0.2's keys, but ask
    W = sys.modules[MOD + ".ui.welcome"]
    with F.suspended():
        p.property_unset("enable_auto_delete")
    if raw_props:
        del p["enable_cursor_pie"], p["enable_workspace_pie"]
    p.prefs_version = p.welcome_version = 0
    if os.path.isfile(S2.section_path("pie_menus")):
        os.remove(S2.section_path("pie_menus"))
    PM.loaded_from_disk = False
    if os.path.isfile(W._seen_path()):
        os.remove(W._seen_path())
    F.migrate()  # the command-line install: no window
    check("untouched 0.2 updated from the command line: choice left open", p.prefs_version == 0
          and W.read_seen().get("undecided") is True)
    bpy.context.preferences.is_dirty = False  # Blender re-enabled it at startup
    F.migrate(background=False)
    F.apply_all()
    check("...first start keeps 0.2's shortcuts", p.shortcut_style == "PRO"
          and any(kmi.type == "DEL" and kmi.active for _k, kmi in addon_items()))
    check("...and shows the welcome screen to choose", W.first_screen(p) == 'WELCOME')
    W.mark_seen(p)
    check("...once", W.first_screen(p) is None and "undecided" not in W.read_seen())

    # ---- 0.3 already set up, but Blender's preferences weren't saved: the welcome choice is restored
    W.write_seen(style="BLENDER_PLUS")  # retired preset: comes back as Pro
    p.prefs_version = p.welcome_version = 0
    bpy.context.preferences.is_dirty = False
    F.migrate(background=False)
    check("unsaved preferences: the welcome choice comes back, not an 0.2 upgrade",
          p.shortcut_style == "PRO" and p.prefs_version == F.PREFS_VERSION and W.first_screen(p) is None,
          p.shortcut_style)

    # ---- uninstalled (user folder deleted) and installed again: an earlier install's record is found
    import json, shutil
    other = os.path.join(bpy.utils.user_resource('EXTENSIONS'), ".user", "some_other_repo", "Key_Ops_Toolkit")
    os.makedirs(other, exist_ok=True)
    with open(os.path.join(other, "seen.json"), "w", encoding="utf-8") as fh:
        json.dump({"welcome_version": F.WELCOME_VERSION, "style": "INDUSTRY"}, fh)
    os.remove(W._seen_path())
    W._previous_record = None
    p.prefs_version = p.welcome_version = 0
    bpy.context.preferences.is_dirty = True  # enabled by hand in Preferences, like a new install
    F.migrate(background=False)
    check("reinstall: no welcome screen, the earlier choice comes back",
          W.first_screen(p) is None and p.shortcut_style == "INDUSTRY", p.shortcut_style)
    check("...and the record is kept in this install's own folder", os.path.isfile(W._seen_path()))
    shutil.rmtree(os.path.dirname(other))
    W._previous_record = None

    # ---- installed over an older copy in a running Blender: the old copy's modules are still in memory
    import types
    check("a first install finds no earlier copy", F._loaded_earlier_this_session() is None)
    old = [types.ModuleType(MOD + ".operators")]  # 0.2 had no features module
    check("installed over 0.2 in a running Blender is found", F._loaded_earlier_this_session() == "0.2")
    old.append(types.ModuleType(MOD + ".features"))
    check("...and 0.3 or later is told apart", F._loaded_earlier_this_session() == "0.3")
    del old
    W.write_seen(style="PRO")
    with F.suspended():
        p.shortcut_style = "PRO"
    F.apply_style("PRO")

    # previews draw what the real menus draw
    MC = sys.modules[MOD + ".ui.menu_canvas"]
    bpy.ops.keyops.pie_add(menu_type="PIE")
    pie = p.pies[p.active_pie]
    it = pie.items[0]
    it.kind, it.idname, it.label = PM.P, "tool_settings.use_snap", ""
    check("a setting with no label is named the way Blender names it", PM.action_name(it) == "Snap",
          PM.action_name(it))
    it.idname, it.setting_style = "tool_settings.transform_pivot_point", "EXPAND"
    segs = MC._segments(it)
    check("an expanded setting previews as its row of choices",
          segs is not None and len(segs) > 2 and sum(c for _t, _i, c in segs) == 1, str(segs))
    lab = pie.items[3]
    lab.kind, lab.label = PM.LABEL, "Heading"
    sc = MC.build_blender_pie(pie)
    check("a pie's label keeps its slot", sc.els[3].style.startswith("LABEL") and len(sc.els) == len(pie.items))
    op = pie.items[1]
    op.kind, op.idname, op.label = PM.O, "object.delete", "Delete"
    w1 = MC.build_blender_pie(pie).els[1].w
    op.width = 2.0
    w2 = MC.build_blender_pie(pie).els[1].w
    check("a wider pie button grows like Blender's (more than its scale)", w2 > 2 * (w1 - 1.5 * MC.unit()),
          f"{w1} -> {w2}")

    # pies: extra items after the 8 directions
    bpy.ops.keyops.menu_item_add()
    ex = pie.items[-1]
    ex.kind, ex.idname, ex.label = PM.O, "object.select_all", "Extra"
    check("a pie takes extra items after its 8 directions", len(pie.items) == 9 and PM.slot_name(8) == "Extra 1")
    sc = MC.build_blender_pie(pie)
    check("Blender style: the extra items show on top of the pie", any(e.index == 8 for e in sc.els) and sc.boxes)
    pie.pie_style = "MARKING"
    sc = MC.build(pie, p)
    check("Marking style: the extra items show as a list under the menu", any(b[8] == 8 for b in sc.marking))
    pie.pie_style = "BLENDER"
    p.pie_slot = 3
    bpy.ops.keyops.menu_item_remove()
    check("a pie's direction can't be removed", len(pie.items) == 9)
    bpy.ops.keyops.menu_item_remove(slot=8)
    check("an extra item can be removed", len(pie.items) == 8)
    bpy.ops.keyops.pie_add(preset="marking_move")
    added = p.pies[p.active_pie]
    check("a Maya preset is added with the Marking style", added.pie_style == "MARKING" and PM.uses_marking(added)
          and PM.key_text(added) == "W + Left Mouse", PM.key_text(added))
    check("the style is per pie: other pies keep theirs", not PM.uses_marking(pie) and pie.pie_style == "BLENDER")
    addon_utils.disable(MOD, default_set=True)


try:
    run()
except Exception:
    traceback.print_exc()
    results.append(("no exceptions", False, "see traceback"))

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
sys.exit(1 if failed else 0)
