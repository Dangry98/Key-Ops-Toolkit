"""Build tests/data/model_cases.blend: real, hand-modelled hard-surface props for the Edge Trim modifier stress test
(tests/test_live_trim_robust.py runs every mesh in it). The models are from Poly Haven (polyhaven.com), CC0: public
domain, free to keep and share. Re-run to rebuild the file (downloads the models again):

    blender -b --factory-startup --python tests/data/fetch_test_models.py

From each model the biggest mesh part is kept, and of it the PIECES biggest separate pieces (loose parts), each a
case of its own: a model's pieces (boards, legs, drawer fronts) are often pushed into each other with their hidden
faces left out, and where they overlap there's no clear inside or outside to judge a trim by. Each piece is scaled
to fit about 2 m and centred. Every object gets the case properties described in
make_live_trim_cases.py; KNOWN lists the issues not solved yet.
"""
import json
import os
import tempfile
import urllib.request

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "model_cases.blend")
API = "https://api.polyhaven.com/files/"
MODELS = (
    "Shelf_01", "wooden_table_02", "WetFloorSign_01", "painted_wooden_nightstand", "painted_wooden_shelves",
    "painted_wooden_table", "painted_wooden_bench", "painted_wooden_stool", "painted_wooden_chair_01", "CheeseBox_01",
    "WoodenTable_01", "painted_wooden_cabinet_02", "dining_table", "rollershutter_door", "rollershutter_window_01",
    "Television_01", "ClassicNightstand_01", "painted_wooden_cabinet", "WoodenTable_03", "steel_frame_shelves_01",
    "SchoolDesk_01", "wooden_display_shelves_01", "side_table_01", "small_wooden_table_01", "GothicCommode_01",
    "Drill_01", "medical_box",
    # second batch
    "chinese_stool", "chinese_tea_table", "painted_wooden_chair_02", "WoodenTable_02", "television_02", "bench_vice_01",
    "plastic_monobloc_chair_01", "coffee_table_round_01", "Ottoman_01", "round_wooden_table_02", "steel_frame_shelves_02",
    "ammo_box", "utility_box_01", "modern_coffee_table_01", "cassette_player", "SchoolChair_01", "wooden_crate_02",
    "vintage_wooden_drawer_01", "plastic_crate_02", "wooden_ladder_02", "folding_wooden_stool", "worn_metal_rack",
    "side_table_tall_01", "metal_stool_02", "wooden_crate_01", "chinese_commode", "metal_office_desk",
    "ClassicConsole_01", "vintage_microwave", "CashRegister_01", "wooden_bookshelf_worn", "boombox",
    "wooden_picnic_table", "CoffeeTable_01", "old_military_crate", "GothicCabinet_01", "hand_truck",
    "electric_stove", "metal_toolbox", "classic_laptop", "metal_tool_chest",
    # third batch
    "rollershutter_window_02", "Barrel_01", "barrel_03", "oil_tin", "measuring_tape_01", "propane_tank",
    "utility_box_02", "plastic_jerrycan", "metal_jerrycan_green", "wooden_bucket_01", "cleaner_tin_01",
    "industrial_pastic_container", "plastic_container", "fire_alarm", "wall_clock", "security_light",
    "industrial_wall_lamp", "modern_coffee_table_02", "chinese_console_table", "round_wooden_table_01",
    "wooden_stool_01", "wooden_stool_02", "metal_stool_01", "metal_stool_03", "steel_frame_shelves_03",
    "metal_trash_can", "gallinera_table", "gallinera_chair", "ArmChair_01", "painted_wooden_sofa", "projector_screen",
    "retro_multimeter", "security_camera_01", "portable_cassette_player", "vintage_electric_kettle",
)
ANGLE = 30.0
PIECES = 3
# Known issues, case: "variant, variant: why" (see make_live_trim_cases.py). Real props have what the generated
# cases don't: boards thinner than the trim, small grooves and steps, slanted strips, faceted low-poly rounds where a
# full-width flange crosses a gentle inside fold (Extra Edge Loops help there); these fail today (found 2026-12-01)
# and are the list to work through. A case not listed here must pass everything.
KNOWN = {
    'ArmChair_01 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'ArmChair_01 piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'ArmChair_01 piece3':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'Barrel_01 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'CashRegister_01 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'CheeseBox_01 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in, narrows where the test can't see a reason, sticks out)",
    'ClassicConsole_01 piece1':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in)',
    'ClassicConsole_01 piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'ClassicConsole_01 piece3':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'ClassicNightstand_01 piece1':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface, faces turned in)',
    'ClassicNightstand_01 piece2':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface)',
    'ClassicNightstand_01 piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface)',
    'CoffeeTable_01 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'CoffeeTable_01 piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'CoffeeTable_01 piece3':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (narrows where the test can't see a reason)",
    'Drill_01 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'GothicCabinet_01 piece1':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in)',
    'GothicCabinet_01 piece2':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface)',
    'GothicCabinet_01 piece3':
        'Wrap 3 loops: real model, not solved yet (faces turned in)',
    'GothicCommode_01 piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'GothicCommode_01 piece3':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'Ottoman_01 piece1':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in)',
    'Ottoman_01 piece2':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface)',
    'SchoolChair_01 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'SchoolChair_01 piece2':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in)',
    'SchoolDesk_01 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'SchoolDesk_01 piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: with Fit Tight Spots (2026-12-02), not solved yet (UVs stretched, faces turned in, narrows more than the test's probe explains)",
    'SchoolDesk_01 piece3':
        "Wrap, Wrap 3 loops, Wrap mitred: with Fit Tight Spots (2026-12-02), not solved yet (UVs stretched, faces turned in, narrows more than the test's probe explains)",
    'Shelf_01 piece1':
        'Wrap, Wrap 3 loops: real model, not solved yet (dips under the surface)',
    'Television_01 piece1':
        "Wrap, Wrap 3 loops: real model, not solved yet (collapsed faces, dips under the surface, faces turned in) | Wrap mitred: with Fit Tight Spots (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'Television_01 piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (no trim)',
    'WetFloorSign_01':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface)',
    'WoodenTable_01':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (collapsed faces, dips under the surface)',
    'WoodenTable_02':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'WoodenTable_03 piece1':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in)',
    'WoodenTable_03 piece2':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface)',
    'ammo_box piece1':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in)',
    'ammo_box piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'ammo_box piece3':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, faces turned in, narrows where the test can't see a reason)",
    'barrel_03 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (faces turned in, narrows more than the test's probe explains)",
    'bench_vice_01 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in, narrows where the test can't see a reason, sticks out)",
    'bench_vice_01 piece3':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface, narrows where the test can't see a reason)",
    'boombox piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in, narrows where the test can't see a reason, sticks out)",
    'boombox piece2':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in)',
    'boombox piece3':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface, narrows where the test can't see a reason)",
    'cassette_player piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'cassette_player piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface, narrows where the test can't see a reason)",
    'cassette_player piece3':
        "Wrap, Wrap 3 loops, Wrap mitred: with Fit Tight Spots (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'chinese_commode piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'chinese_console_table piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains, sticks out)",
    'chinese_console_table piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'chinese_console_table piece3':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'chinese_stool piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (faces turned in, narrows where the test can't see a reason)",
    'chinese_tea_table piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: with Fit Tight Spots (2026-12-02), not solved yet (UVs stretched, faces turned in, narrows more than the test's probe explains)",
    'chinese_tea_table piece2':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in)',
    'classic_laptop piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in, narrows where the test can't see a reason, sticks out)",
    'classic_laptop piece2':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (no trim)',
    'classic_laptop piece3':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in, narrows where the test can't see a reason, sticks out)",
    'cleaner_tin_01':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'coffee_table_round_01 piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (narrows where the test can't see a reason)",
    'dining_table':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'electric_stove piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'electric_stove piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in, narrows where the test can't see a reason, sticks out)",
    'fire_alarm piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'fire_alarm piece2':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface)',
    'folding_wooden_stool piece1':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched)',
    'folding_wooden_stool piece2':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched)',
    'folding_wooden_stool piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched)',
    'gallinera_chair piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'gallinera_chair piece3':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'gallinera_table piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'gallinera_table piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (faces turned in, narrows more than the test's probe explains)",
    'gallinera_table piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (collapsed faces, dips under the surface, faces turned in)',
    'hand_truck piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (faces turned in, narrows where the test can't see a reason)",
    'hand_truck piece3':
        'Wrap 3 loops: real model, not solved yet (faces turned in) | Wrap, Wrap mitred: with Fit Tight Spots (2026-12-02), not solved yet (UVs stretched, faces turned in)',
    'industrial_pastic_container piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'industrial_pastic_container piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'industrial_wall_lamp piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'measuring_tape_01 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'measuring_tape_01 piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched)',
    'medical_box piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (collapsed faces, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'medical_box piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface, narrows where the test can't see a reason)",
    'medical_box piece3':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'metal_jerrycan_green piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'metal_office_desk piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'metal_office_desk piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, faces turned in)',
    'metal_stool_01 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'metal_stool_01 piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (faces turned in, narrows more than the test's probe explains)",
    'metal_stool_02 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'metal_stool_03 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'metal_stool_03 piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (faces turned in, narrows more than the test's probe explains)",
    'metal_stool_03 piece3':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'metal_tool_chest piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'metal_tool_chest piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'metal_tool_chest piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in)',
    'metal_toolbox piece1':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in)',
    'metal_toolbox piece2':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface)',
    'metal_toolbox piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface)',
    'metal_trash_can piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'modern_coffee_table_01 piece1':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in)',
    'modern_coffee_table_01 piece2':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (no trim)',
    'modern_coffee_table_01 piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (no trim)',
    'modern_coffee_table_02 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'modern_coffee_table_02 piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: in Blender 4.2 only, not solved yet (narrows more than the test's probe explains)",
    'modern_coffee_table_02 piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched)',
    'oil_tin':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'old_military_crate piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'old_military_crate piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'painted_wooden_bench':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'painted_wooden_cabinet piece1':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in)',
    'painted_wooden_cabinet piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, faces turned in)',
    'painted_wooden_cabinet_02 piece1':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in)',
    'painted_wooden_chair_02 piece2':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface)',
    'painted_wooden_shelves piece1':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, faces turned in)',
    'painted_wooden_sofa piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'painted_wooden_sofa piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'painted_wooden_sofa piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, faces turned in)',
    'painted_wooden_stool piece2':
        'Wrap, Wrap mitred: real model, not solved yet (dips under the surface)',
    'painted_wooden_table piece1':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in)',
    'plastic_container piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'plastic_crate_02':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (collapsed faces, dips under the surface, faces turned in)',
    'plastic_jerrycan piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'plastic_jerrycan piece2':
        'Wrap mitred: in Blender 4.2 only, not solved yet (dips under the surface)',
    'plastic_monobloc_chair_01':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'portable_cassette_player piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'portable_cassette_player piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'portable_cassette_player piece3':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'projector_screen piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'projector_screen piece2':
        'Wrap, Wrap 3 loops: real model, not solved yet (dips under the surface)',
    'projector_screen piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface, faces turned in)',
    'propane_tank piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'propane_tank piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'propane_tank piece3':
        'Wrap, Wrap 3 loops: real model, not solved yet (dips under the surface)',
    'retro_multimeter piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'retro_multimeter piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in)',
    'round_wooden_table_01 piece1':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (no trim)',
    'round_wooden_table_01 piece2':
        'Wrap, Wrap 3 loops, Wrap mitred: in Blender 4.2 only, not solved yet (dips under the surface)',
    'round_wooden_table_02 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'round_wooden_table_02 piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface)',
    'security_camera_01 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'security_camera_01 piece2':
        'Wrap, Wrap 3 loops: real model, not solved yet (dips under the surface)',
    'security_camera_01 piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface)',
    'security_light piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'side_table_01 piece1':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (faces turned in)',
    'side_table_01 piece2':
        'Wrap 3 loops: real model, not solved yet (UVs stretched)',
    'side_table_01 piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (faces turned in)',
    'side_table_tall_01 piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface)',
    'small_wooden_table_01 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'small_wooden_table_01 piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'small_wooden_table_01 piece3':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (narrows where the test can't see a reason)",
    'steel_frame_shelves_01 piece1':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, faces turned in)',
    'steel_frame_shelves_02 piece1':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, faces turned in)',
    'steel_frame_shelves_03 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'steel_frame_shelves_03 piece2':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, faces turned in)',
    'steel_frame_shelves_03 piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in)',
    'television_02 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'television_02 piece2':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (no trim)',
    'utility_box_01 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (collapsed faces, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'utility_box_01 piece3':
        "Wrap, Wrap 3 loops, Wrap mitred: with Fit Tight Spots (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'utility_box_02 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'utility_box_02 piece3':
        "Wrap 3 loops: real model, not solved yet (faces turned in) | Wrap, Wrap mitred: in Blender 4.2 only, not solved yet (narrows more than the test's probe explains)",
    'vintage_electric_kettle piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'vintage_electric_kettle piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface, narrows more than the test's probe explains)",
    'vintage_microwave piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'vintage_microwave piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, collapsed faces, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'vintage_microwave piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface)',
    'vintage_wooden_drawer_01 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'vintage_wooden_drawer_01 piece2':
        'Wrap, Wrap mitred: real model, not solved yet (UVs stretched)',
    'vintage_wooden_drawer_01 piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, faces turned in)',
    'wall_clock piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface, narrows more than the test's probe explains)",
    'wall_clock piece2':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (no trim)',
    'wall_clock piece3':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'wooden_bookshelf_worn piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (collapsed faces, dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'wooden_bookshelf_worn piece2':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (faces turned in)',
    'wooden_bookshelf_worn piece3':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (narrows where the test can't see a reason)",
    'wooden_bucket_01 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains, sticks out)",
    'wooden_crate_01 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows where the test can't see a reason, sticks out)",
    'wooden_crate_01 piece3':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface, faces turned in, narrows where the test can't see a reason)",
    'wooden_crate_02 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows where the test can't see a reason, sticks out)",
    'wooden_crate_02 piece2':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in)',
    'wooden_crate_02 piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, faces turned in)',
    'wooden_display_shelves_01 piece1':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (collapsed faces, dips under the surface, faces turned in)',
    'wooden_display_shelves_01 piece2':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (collapsed faces, dips under the surface, faces turned in)',
    'wooden_ladder_02 piece1':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface)',
    'wooden_ladder_02 piece2':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (no trim)',
    'wooden_ladder_02 piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (no trim)',
    'wooden_picnic_table piece1':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, faces turned in)',
    'wooden_picnic_table piece3':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, faces turned in)',
    'wooden_stool_01 piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (faces turned in, narrows more than the test's probe explains)",
    'wooden_stool_01 piece2':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, faces turned in, narrows more than the test's probe explains)",
    'wooden_stool_01 piece3':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'wooden_stool_02':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'wooden_table_02 piece1':
        'Wrap, Wrap 3 loops: real model, not solved yet (dips under the surface)',
    'worn_metal_rack piece1':
        "Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (collapsed faces, dips under the surface, narrows where the test can't see a reason)",
    'worn_metal_rack piece2':
        'Wrap, Wrap 3 loops, Wrap mitred: real model, not solved yet (dips under the surface)',
}
# (4x Width variant and never sticking out, 2026-12-02)
for _name, _why in {
    'ArmChair_01 piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'ArmChair_01 piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'ArmChair_01 piece3': "Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface, narrows more than the test's probe explains)",
    'Barrel_01 piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, dips under the surface, faces turned in)',
    'CashRegister_01 piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'CashRegister_01 piece3': "Wrap wide: 4x Width (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'CheeseBox_01 piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'ClassicConsole_01 piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in)',
    'ClassicConsole_01 piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'ClassicConsole_01 piece3': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in)',
    'ClassicNightstand_01 piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'ClassicNightstand_01 piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, narrows more than the test's probe explains)",
    'CoffeeTable_01 piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in)',
    'CoffeeTable_01 piece2': 'Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in)',
    'Drill_01 piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'GothicCabinet_01 piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'GothicCabinet_01 piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, narrows more than the test's probe explains)",
    'GothicCabinet_01 piece3': "Wrap, Wrap mitred: never sticks out (2026-12-02), not solved yet (a flange end off the surface) | Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface, narrows more than the test's probe explains)",
    'GothicCommode_01 piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'GothicCommode_01 piece3': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface)',
    'Ottoman_01 piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'SchoolChair_01 piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'SchoolChair_01 piece2': 'Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface)',
    'SchoolDesk_01 piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'SchoolDesk_01 piece2': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface)',
    'SchoolDesk_01 piece3': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface)',
    'Television_01 piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'Television_01 piece3': 'Wrap wide: 4x Width (2026-12-02), not solved yet (no faces)',
    'WetFloorSign_01': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface)',
    'WoodenTable_01': 'Wrap wide: 4x Width (2026-12-02), not solved yet (collapsed faces, dips under the surface, faces turned in)',
    'WoodenTable_02': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'WoodenTable_03 piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, collapsed faces, dips under the surface, faces turned in)',
    'WoodenTable_03 piece2': 'Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface)',
    'ammo_box piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'ammo_box piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'ammo_box piece3': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, faces turned in, narrows more than the test's probe explains)",
    'bench_vice_01 piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'bench_vice_01 piece2': 'Wrap wide: 4x Width (2026-12-02), not solved yet (faces turned in)',
    'bench_vice_01 piece3': "Wrap wide: 4x Width (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'boombox piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'boombox piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'boombox piece3': 'Wrap wide: 4x Width (2026-12-02), not solved yet (faces turned in)',
    'cassette_player piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'cassette_player piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (faces turned in, narrows more than the test's probe explains)",
    'cassette_player piece3': "Wrap wide: 4x Width (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'chinese_commode piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'chinese_console_table piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'chinese_console_table piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'chinese_console_table piece3': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'chinese_stool piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'chinese_stool piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'chinese_stool piece3': 'Wrap, Wrap 3 loops, Wrap mitred: never sticks out (2026-12-02), not solved yet (faces turned in)',
    'chinese_tea_table piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface)',
    'chinese_tea_table piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'classic_laptop piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'classic_laptop piece2': 'Wrap wide: 4x Width (2026-12-02), not solved yet (no faces)',
    'classic_laptop piece3': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'dining_table': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'electric_stove piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface, faces turned in)',
    'electric_stove piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'electric_stove piece3': "Wrap, Wrap 3 loops, Wrap mitred: never sticks out (2026-12-02), not solved yet (a flange end off the surface, narrows more than the test's probe explains) | Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface)",
    'fire_alarm piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'fire_alarm piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface, narrows more than the test's probe explains)",
    'folding_wooden_stool piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface)',
    'folding_wooden_stool piece2': 'Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, dips under the surface, faces turned in)',
    'folding_wooden_stool piece3': 'Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface)',
    'gallinera_chair piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in)',
    'gallinera_chair piece3': 'Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface, faces turned in)',
    'gallinera_table piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, faces turned in)',
    'gallinera_table piece2': 'Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, faces turned in)',
    'gallinera_table piece3': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in)',
    'industrial_pastic_container piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface)',
    'industrial_pastic_container piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'industrial_wall_lamp piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, dips under the surface, faces turned in)',
    'measuring_tape_01 piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'measuring_tape_01 piece3': 'Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface)',
    'medical_box piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'medical_box piece3': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'metal_jerrycan_green piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'metal_jerrycan_green piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'metal_office_desk piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'metal_office_desk piece2': "Wrap, Wrap 3 loops, Wrap mitred: never sticks out (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'metal_office_desk piece3': 'Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, faces turned in)',
    'metal_stool_01 piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'metal_stool_02 piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'metal_stool_03 piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in)',
    'metal_stool_03 piece2': 'Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface)',
    'metal_stool_03 piece3': 'Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface)',
    'metal_tool_chest piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, narrows more than the test's probe explains)",
    'metal_tool_chest piece2': 'Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in)',
    'metal_tool_chest piece3': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'metal_toolbox piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in)',
    'metal_toolbox piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, narrows more than the test's probe explains)",
    'metal_toolbox piece3': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, narrows more than the test's probe explains)",
    'metal_trash_can piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'modern_coffee_table_01 piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface)',
    'modern_coffee_table_01 piece2': 'Wrap wide: 4x Width (2026-12-02), not solved yet (no faces)',
    'modern_coffee_table_01 piece3': 'Wrap wide: 4x Width (2026-12-02), not solved yet (no faces)',
    'modern_coffee_table_02 piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'modern_coffee_table_02 piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, faces turned in, narrows more than the test's probe explains)",
    'oil_tin': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'old_military_crate piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'old_military_crate piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'old_military_crate piece3': "Wrap, Wrap 3 loops, Wrap mitred: never sticks out (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'painted_wooden_bench': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'painted_wooden_cabinet piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'painted_wooden_cabinet piece2': "Wrap, Wrap 3 loops, Wrap mitred: never sticks out (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'painted_wooden_cabinet piece3': "Wrap wide: 4x Width (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'painted_wooden_cabinet_02 piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'painted_wooden_cabinet_02 piece2': "Wrap, Wrap 3 loops, Wrap mitred: never sticks out (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'painted_wooden_chair_01 piece3': 'Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface)',
    'painted_wooden_chair_02 piece1': "Wrap 3 loops: never sticks out (2026-12-02), not solved yet (faces turned in) | Wrap wide: 4x Width (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'painted_wooden_chair_02 piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface, narrows more than the test's probe explains)",
    'painted_wooden_chair_02 piece3': "Wrap, Wrap mitred: never sticks out (2026-12-02), not solved yet (narrows more than the test's probe explains) | Wrap 3 loops: never sticks out (2026-12-02), not solved yet (faces turned in, narrows more than the test's probe explains) | Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, dips under the surface, faces turned in)",
    'painted_wooden_nightstand piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'painted_wooden_shelves piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, faces turned in, narrows more than the test's probe explains)",
    'painted_wooden_shelves piece2': "Wrap, Wrap 3 loops, Wrap mitred: never sticks out (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'painted_wooden_sofa piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'painted_wooden_sofa piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, narrows more than the test's probe explains)",
    'painted_wooden_sofa piece3': 'Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, faces turned in)',
    'painted_wooden_stool piece1': "Wrap, Wrap 3 loops, Wrap mitred: never sticks out (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'painted_wooden_stool piece2': "Wrap 3 loops: never sticks out (2026-12-02), not solved yet (narrows more than the test's probe explains) | Wrap wide: 4x Width (2026-12-02), not solved yet (faces turned in)",
    'painted_wooden_table piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, faces turned in)',
    'painted_wooden_table piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, faces turned in, narrows more than the test's probe explains)",
    'painted_wooden_table piece3': "Wrap wide: 4x Width (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'plastic_container piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'plastic_container piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface, narrows more than the test's probe explains)",
    'plastic_crate_02': "Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'plastic_jerrycan piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'plastic_jerrycan piece2': "Wrap: never sticks out (2026-12-02), not solved yet (narrows more than the test's probe explains) | Wrap 3 loops: never sticks out (2026-12-02), not solved yet (faces turned in, narrows more than the test's probe explains) | Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface, narrows more than the test's probe explains)",
    'plastic_monobloc_chair_01': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'portable_cassette_player piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains, sticks out past Width)",
    'portable_cassette_player piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (faces turned in, narrows more than the test's probe explains)",
    'portable_cassette_player piece3': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'projector_screen piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'projector_screen piece2': "Wrap mitred: never sticks out (2026-12-02), not solved yet (narrows more than the test's probe explains) | Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'projector_screen piece3': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'propane_tank piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'propane_tank piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'propane_tank piece3': "Wrap mitred: never sticks out (2026-12-02), not solved yet (narrows more than the test's probe explains) | Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface, narrows more than the test's probe explains)",
    'retro_multimeter piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface)',
    'retro_multimeter piece3': 'Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, dips under the surface)',
    'rollershutter_door piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'rollershutter_window_01 piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'rollershutter_window_02 piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'round_wooden_table_01 piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (no faces)',
    'round_wooden_table_01 piece3': 'Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface)',
    'round_wooden_table_02 piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface)',
    'round_wooden_table_02 piece3': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in)',
    'security_camera_01 piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'security_camera_01 piece2': "Wrap mitred: never sticks out (2026-12-02), not solved yet (narrows more than the test's probe explains) | Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'security_light piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'security_light piece2': "Wrap, Wrap mitred, Wrap wide: never sticks out (2026-12-02), not solved yet (narrows more than the test's probe explains) | Wrap 3 loops: never sticks out (2026-12-02), not solved yet (faces turned in, narrows more than the test's probe explains)",
    'side_table_01 piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, faces turned in)',
    'side_table_01 piece2': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface)',
    'side_table_01 piece3': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, faces turned in)',
    'small_wooden_table_01 piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (faces turned in, narrows more than the test's probe explains)",
    'small_wooden_table_01 piece2': 'Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface)',
    'steel_frame_shelves_01 piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (faces turned in)',
    'steel_frame_shelves_01 piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'steel_frame_shelves_02 piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (faces turned in)',
    'steel_frame_shelves_02 piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'steel_frame_shelves_03 piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'steel_frame_shelves_03 piece2': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in)',
    'steel_frame_shelves_03 piece3': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, faces turned in)',
    'television_02 piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'television_02 piece2': 'Wrap wide: 4x Width (2026-12-02), not solved yet (no faces)',
    'utility_box_01 piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'utility_box_01 piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, narrows more than the test's probe explains)",
    'utility_box_02 piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'utility_box_02 piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, narrows more than the test's probe explains)",
    'vintage_electric_kettle piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in)',
    'vintage_electric_kettle piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'vintage_electric_kettle piece3': "Wrap, Wrap 3 loops, Wrap mitred: never sticks out (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'vintage_microwave piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface, faces turned in)',
    'vintage_microwave piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, collapsed faces, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'vintage_microwave piece3': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'vintage_wooden_drawer_01 piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in)',
    'vintage_wooden_drawer_01 piece3': 'Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, faces turned in)',
    'wall_clock piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface)',
    'wall_clock piece2': 'Wrap wide: 4x Width (2026-12-02), not solved yet (no faces)',
    'wall_clock piece3': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'wooden_bookshelf_worn piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface)',
    'wooden_bookshelf_worn piece2': 'Wrap wide: 4x Width (2026-12-02), not solved yet (faces turned in)',
    'wooden_bookshelf_worn piece3': 'Wrap wide: 4x Width (2026-12-02), not solved yet (faces turned in)',
    'wooden_bucket_01 piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'wooden_bucket_01 piece2': "Wrap, Wrap mitred: never sticks out (2026-12-02), not solved yet (narrows more than the test's probe explains) | Wrap 3 loops: never sticks out (2026-12-02), not solved yet (faces turned in, narrows more than the test's probe explains)",
    'wooden_bucket_01 piece3': "Wrap, Wrap mitred, Wrap wide: never sticks out (2026-12-02), not solved yet (narrows more than the test's probe explains) | Wrap 3 loops: never sticks out (2026-12-02), not solved yet (faces turned in, narrows more than the test's probe explains)",
    'wooden_crate_01 piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in)',
    'wooden_crate_01 piece2': "Wrap 3 loops: never sticks out (2026-12-02), not solved yet (faces turned in) | Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, faces turned in, narrows more than the test's probe explains)",
    'wooden_crate_01 piece3': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, dips under the surface, narrows more than the test's probe explains)",
    'wooden_crate_02 piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in)',
    'wooden_crate_02 piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (faces turned in, narrows more than the test's probe explains)",
    'wooden_display_shelves_01 piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (collapsed faces, dips under the surface)',
    'wooden_display_shelves_01 piece3': "Wrap wide: 4x Width (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'wooden_ladder_02 piece2': 'Wrap wide: 4x Width (2026-12-02), not solved yet (no faces)',
    'wooden_ladder_02 piece3': 'Wrap wide: 4x Width (2026-12-02), not solved yet (no faces)',
    'wooden_picnic_table piece1': 'Wrap wide: 4x Width (2026-12-02), not solved yet (faces turned in)',
    'wooden_stool_01 piece2': "Wrap wide: 4x Width (2026-12-02), not solved yet (UVs stretched, a flange end off the surface, dips under the surface, faces turned in, narrows more than the test's probe explains)",
    'wooden_stool_01 piece3': "Wrap wide: 4x Width (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'wooden_stool_02': 'Wrap wide: 4x Width (2026-12-02), not solved yet (a flange end off the surface, dips under the surface, faces turned in)',
    'worn_metal_rack piece1': "Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface, narrows more than the test's probe explains)",
    'worn_metal_rack piece2': 'Wrap wide: 4x Width (2026-12-02), not solved yet (dips under the surface)',
}.items():
    KNOWN[_name] = ' | '.join(x for x in (KNOWN.get(_name, ''), _why) if x)
# (both sides even, 2026-12-02)
KNOWN['WoodenTable_03 piece3'] = ' | '.join(x for x in (KNOWN.get('WoodenTable_03 piece3', ''), 'Wrap wide: both sides even (2026-12-02), not solved yet (dips under the surface)') if x)
KNOWN['hand_truck piece1'] = ' | '.join(x for x in (KNOWN.get('hand_truck piece1', ''), 'Wrap 3 loops: both sides even (2026-12-02), not solved yet (collapsed faces)') if x)
KNOWN['painted_wooden_shelves piece2'] = ' | '.join(x for x in (KNOWN.get('painted_wooden_shelves piece2', ''), "Wrap wide: both sides even (2026-12-02), not solved yet (narrows more than the test's probe explains)") if x)
KNOWN['ClassicNightstand_01 piece3'] = ' | '.join(x for x in (KNOWN.get('ClassicNightstand_01 piece3', ''), "Wrap wide: own width per side (2026-12-02), not solved yet (narrows more than the test's probe explains)") if x)
KNOWN['metal_office_desk piece2'] = ' | '.join(x for x in (KNOWN.get('metal_office_desk piece2', ''), "Wrap wide: own width per side (2026-12-02), not solved yet (narrows more than the test's probe explains)") if x)
KNOWN['Shelf_01 piece1'] = ' | '.join(x for x in (KNOWN.get('Shelf_01 piece1', ''), 'Wrap wide: own width per side (2026-12-02), not solved yet (dips under the surface between points)') if x)
KNOWN['security_camera_01 piece3'] = ' | '.join(x for x in (KNOWN.get('security_camera_01 piece3', ''), 'Wrap wide: own width per side (2026-12-02), not solved yet (dips under the surface)') if x)
# (following the surface, 2026-12-02)
for _name, _why in {
    'CashRegister_01 piece2': 'Wrap 3 loops: follows the surface (2026-12-02), not solved yet (faces turned in)',
    'barrel_03 piece1': 'Wrap wide: follows the surface (2026-12-02), not solved yet (a flange end off the surface, a point under Offset)',
    'cleaner_tin_01': 'Wrap wide: follows the surface (2026-12-02), not solved yet (a flange end off the surface, a point under Offset, faces turned in)',
    'coffee_table_round_01 piece3': 'Wrap 3 loops: follows the surface (2026-12-02), not solved yet (faces turned in)',
    'hand_truck piece1': 'Wrap wide: follows the surface (2026-12-02), not solved yet (a flange end off the surface, a point under Offset)',
    'hand_truck piece2': 'Wrap wide: follows the surface (2026-12-02), not solved yet (a flange end off the surface)',
    'metal_stool_01 piece2': 'Wrap wide: follows the surface (2026-12-02), not solved yet (a flange end off the surface, collapsed faces)',
    'painted_wooden_nightstand piece3': 'Wrap 3 loops: follows the surface (2026-12-02), not solved yet (faces turned in)',
    'retro_multimeter piece2': 'Wrap wide: follows the surface (2026-12-02), not solved yet (a point under Offset)',
    'rollershutter_door piece3': 'Wrap, Wrap 3 loops, Wrap mitred, Wrap wide: follows the surface (2026-12-02), not solved yet (faces turned in)',
    'round_wooden_table_01 piece2': 'Wrap wide: follows the surface (2026-12-02), not solved yet (a flange end off the surface, a point under Offset)',
    'side_table_01 piece2': "Wrap, Wrap mitred: follows the surface (2026-12-02), not solved yet (narrows more than the test's probe explains)",
    'side_table_tall_01 piece3': 'Wrap wide: follows the surface (2026-12-02), not solved yet (a point under Offset)',
    'vintage_electric_kettle piece3': 'Wrap wide: follows the surface (2026-12-02), not solved yet (a flange end off the surface, a point under Offset)',
    'wooden_crate_02 piece3': "Wrap wide: follows the surface (2026-12-02), not solved yet (a flange end off the surface, a point under Offset, faces turned in, narrows more than the test's probe explains)",
    'wooden_picnic_table piece2': 'Wrap 3 loops: follows the surface (2026-12-02), not solved yet (faces turned in)',
    'wooden_picnic_table piece3': 'Wrap wide: follows the surface (2026-12-02), not solved yet (a flange end off the surface)',
    'wooden_stool_01 piece1': 'Wrap wide: follows the surface (2026-12-02), not solved yet (a flange end off the surface)',
    'wooden_table_02 piece1': 'Wrap wide: follows the surface (2026-12-02), not solved yet (a flange end off the surface)',
    'worn_metal_rack piece3': "Wrap wide: follows the surface (2026-12-02), not solved yet (narrows more than the test's probe explains)",
}.items():
    KNOWN[_name] = ' | '.join(x for x in (KNOWN.get(_name, ''), _why) if x)
# (Blender 5.3 differences, 2026-12-06)
for _name, _why in {
    'chinese_commode piece1': 'Wrap wide: Blender 5.3 (2026-12-06), not solved yet (a flange end off the surface)',
    'medical_box piece1': "Wrap wide: Blender 5.3 (2026-12-06), not solved yet (a flange end off the surface, faces turned in, narrows more than the test's probe explains)",
    'metal_jerrycan_green piece2': 'Wrap 3 loops: Blender 5.3 (2026-12-06), not solved yet (faces turned in)',
    'metal_stool_02 piece3': "Wrap, Wrap mitred: Blender 5.3 (2026-12-06), not solved yet (narrows more than the test's probe explains) | Wrap 3 loops: Blender 5.3 (2026-12-06), not solved yet (faces turned in, narrows more than the test's probe explains) | Wrap wide: Blender 5.3 (2026-12-06), not solved yet (a flange end off the surface)",
    'rollershutter_window_01 piece2': "Wrap, Wrap 3 loops, Wrap mitred: Blender 5.3 (2026-12-06), not solved yet (narrows more than the test's probe explains)",
    'side_table_tall_01 piece2': "Wrap, Wrap 3 loops, Wrap mitred: Blender 5.3 (2026-12-06), not solved yet (narrows more than the test's probe explains) | Wrap wide: Blender 5.3 (2026-12-06), not solved yet (a flange end off the surface, narrows more than the test's probe explains)",
    'utility_box_01 piece3': 'Wrap wide: Blender 5.3 (2026-12-06), not solved yet (a flange end off the surface)',
    'utility_box_02 piece3': 'Wrap wide: Blender 5.3 (2026-12-06), not solved yet (a flange end off the surface)',
    'vintage_wooden_drawer_01 piece2': 'Wrap 3 loops: Blender 5.3 (2026-12-06), not solved yet (faces turned in) | Wrap wide: Blender 5.3 (2026-12-06), not solved yet (a flange end off the surface)',
    'wooden_display_shelves_01 piece2': 'Wrap wide: Blender 5.3 (2026-12-06), not solved yet (UVs stretched, a flange end off the surface)',
    'wooden_table_02 piece2': 'Wrap wide: Blender 5.3 (2026-12-06), not solved yet (a flange end off the surface)',
}.items():
    KNOWN[_name] = ' | '.join(x for x in (KNOWN.get(_name, ''), _why) if x)
# (never sticking out, 2026-12-02)
KNOWN['chinese_tea_table piece3'] = ' | '.join(x for x in (KNOWN.get('chinese_tea_table piece3', ''), "*: never sticks out (2026-12-02): narrows where the surface curves away under it, more than the test's probe explains") if x)
KNOWN['metal_trash_can piece2'] = ' | '.join(x for x in (KNOWN.get('metal_trash_can piece2', ''), "*: never sticks out (2026-12-02): narrows where the surface curves away under it, more than the test's probe explains") if x)
KNOWN['measuring_tape_01 piece2'] = ' | '.join(x for x in (KNOWN.get('measuring_tape_01 piece2', ''), "*: never sticks out (2026-12-02): narrows where the surface curves away under it, more than the test's probe explains") if x)
KNOWN['barrel_03 piece2'] = ' | '.join(x for x in (KNOWN.get('barrel_03 piece2', ''), "*: never sticks out (2026-12-02): narrows where the surface curves away under it, more than the test's probe explains") if x)
KNOWN['painted_wooden_chair_01 piece2'] = ' | '.join(x for x in (KNOWN.get('painted_wooden_chair_01 piece2', ''), '*: never sticks out (2026-12-02), not solved yet (on a fan of faces round a cap, wider flanges cross: faces turned in, UVs mirrored)') if x)
HEADERS = {"User-Agent": "key-ops-tests"}


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=60) as r:
        return r.read()


def _meshes(name, cache):
    """The model's meshes: from its .blend, or (a .blend saved by a newer Blender than this one) its glTF."""
    path = os.path.join(cache, name + ".blend")
    files = None
    if not os.path.exists(path):
        files = json.loads(get(API + name))
        with open(path, "wb") as f:
            f.write(get(files["blend"]["1k"]["blend"]["url"]))
    try:
        with bpy.data.libraries.load(path, link=False) as (src, dst):
            dst.meshes = list(src.meshes)
        return [m for m in dst.meshes if m is not None]
    except OSError:
        pass
    # glTF: the .gltf and its buffers (the textures aren't needed)
    folder = os.path.join(cache, name + "_gltf")
    gltf = os.path.join(folder, name + ".gltf")
    if not os.path.exists(gltf):
        files = files or json.loads(get(API + name))
        entry = files["gltf"]["1k"]["gltf"]
        os.makedirs(folder, exist_ok=True)
        for rel, inc in entry.get("include", {}).items():
            if rel.lower().endswith(".bin"):
                os.makedirs(os.path.dirname(os.path.join(folder, rel)) or folder, exist_ok=True)
                with open(os.path.join(folder, rel), "wb") as f:
                    f.write(get(inc["url"]))
        with open(gltf, "wb") as f:
            f.write(get(entry["url"]))
    before = set(bpy.data.meshes)
    objs_before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=gltf)
    for o in [o for o in bpy.data.objects if o not in objs_before]:
        if o.type == 'MESH':
            o.data.transform(o.matrix_world)  # (glTF parts come with their own transforms)
        bpy.data.objects.remove(o)
    return [m for m in bpy.data.meshes if m not in before]


def pieces(name, cache):
    """The PIECES biggest loose parts of the model's biggest mesh (from its .blend, cached in `cache`), as objects."""
    import bmesh
    meshes = _meshes(name, cache)
    if not meshes:
        return []
    me = max(meshes, key=lambda m: len(m.polygons))
    bm = bmesh.new()
    bm.from_mesh(me)
    for m in meshes:
        bpy.data.meshes.remove(m)
    # (glTF keeps each face's corners apart at seams and hard edges: weld them, so faces share their edges again)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
    # loose parts (faces connected through edges), biggest first; pieces with the same face count are taken once
    # (a model's legs or boards are usually copies of each other)
    bm.faces.ensure_lookup_table()
    seen, parts = set(), []
    for f in bm.faces:
        if f.index in seen:
            continue
        part, stack = [], [f]
        while stack:
            g = stack.pop()
            if g.index in seen:
                continue
            seen.add(g.index)
            part.append(g.index)
            stack += [h for e in g.edges for h in e.link_faces if h.index not in seen]
        parts.append(part)
    parts.sort(key=len, reverse=True)
    out, counts = [], set()
    for part in parts:
        if len(out) >= PIECES or len(part) < 6:
            break
        if len(part) in counts:
            continue
        counts.add(len(part))
        keep = set(part)
        piece = bm.copy()
        piece.faces.ensure_lookup_table()
        bmesh.ops.delete(piece, geom=[f for f in piece.faces if f.index not in keep], context='FACES')
        bmesh.ops.delete(piece, geom=[v for v in piece.verts if not v.link_faces], context='VERTS')
        label = name if len(parts) == 1 else f"{name} piece{len(out) + 1}"
        pme = bpy.data.meshes.new(label)
        piece.to_mesh(pme)
        piece.free()
        obj = bpy.data.objects.new(label, pme)
        bpy.context.collection.objects.link(obj)
        co = [v.co for v in pme.vertices]
        lo = [min(c[k] for c in co) for k in range(3)]
        hi = [max(c[k] for c in co) for k in range(3)]
        size = max(h - l for h, l in zip(hi, lo)) or 1.0
        mid = [(h + l) / 2 for h, l in zip(hi, lo)]
        for v in pme.vertices:
            v.co = [(v.co[k] - mid[k]) * 2.0 / size for k in range(3)]
        for p in pme.polygons:
            p.use_smooth = False
        out.append(obj)
    bm.free()
    return out


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    cache = os.path.join(tempfile.gettempdir(), "keyops_polyhaven")
    os.makedirs(cache, exist_ok=True)
    made = 0
    objs = []
    for name in MODELS:
        try:
            objs += pieces(name, cache)
        except Exception as e:  # noqa: BLE001 - no network, a model that moved: the rest still
            print(f"skipped {name}: {e}")
    for k, obj in enumerate(objs):
        name = obj.name
        obj.location = (4.0 * (k % 8) - 300.0, 4.0 * (k // 8) - 300.0, 0.0)  # (away from the generated cases)
        obj["keyops_mode"] = "ANGLE"
        obj["keyops_angle"] = ANGLE
        obj["keyops_width"] = 0.03
        obj["keyops_above"] = 1
        obj["keyops_faces"] = 1
        obj["keyops_edge_tol"] = 0.0
        obj["keyops_outline"] = 0
        obj["keyops_known"] = KNOWN.get(name, "")
        print(f"case {name}: {len(obj.data.polygons)} faces")
        made += 1
    for img in list(bpy.data.images):
        bpy.data.images.remove(img)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=OUT, compress=True)
    print(f"saved {made} model cases to {OUT}")


if __name__ == "__main__":
    main()
