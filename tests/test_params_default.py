"""Operator options set back to their default are left out of the stored text and drawn greyed out."""
import sys
import addon_utils
import bpy

addon_utils.enable("bl_ext.user_default.Key_Ops_Toolkit", default_set=True)
pm = sys.modules["bl_ext.user_default.Key_Ops_Toolkit.pie_menus"]

fails = 0


def check(name, ok):
    global fails
    print(("PASS " if ok else "FAIL ") + name)
    fails += not ok


props = bpy.context.window_manager.operator_properties_last("mesh.primitive_cube_add")
for n in pm._param_names(props.bl_rna.properties):
    props.property_unset(n)
props.size = 7.0
check("changed option stored", pm._serialize_params(props) == "size=7.0")
check("changed option bright", pm._differs_from_default(props, "size"))
props.size = 2.0  # what Reset to Default Value does: back to the default, still flagged as set
check("default still flagged set", props.is_property_set("size"))
check("option at default not stored", pm._serialize_params(props) == "")
check("option at default dimmed", not pm._differs_from_default(props, "size"))
props.location = (0.0, 2.0, 0.0)
check("array option stored", pm._serialize_params(props) == "location=(0.0, 2.0, 0.0)")
props.location = (0.0, 0.0, 0.0)
check("array at default not stored", pm._serialize_params(props) == "")

print(f"SUMMARY fails={fails}")
sys.exit(1 if fails else 0)
