"""Headless checks for Snap to Floor's Snap to Surface option.

Run: powershell -ExecutionPolicy Bypass -File scripts/test.ps1 -Tests tests/test_snap_surface.py
"""

import sys
import addon_utils
import bpy

MOD = "bl_ext.user_default.Key_Ops_Toolkit"
addon_utils.enable(MOD, default_set=True)
ok = True

def check(name, cond, detail=""):
    global ok
    ok = ok and cond
    print(("PASS " if cond else "FAIL ") + name + f"  [{detail}]")

for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)

bpy.ops.mesh.primitive_plane_add(size=10, location=(0, 0, 2))
ground = bpy.context.active_object
bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 0, 8))
cube = bpy.context.active_object
bpy.ops.mesh.primitive_cube_add(size=2, location=(20, 0, 8))
far = bpy.context.active_object

def select(*objs):
    for o in bpy.data.objects:
        o.select_set(o in objs)
    bpy.context.view_layer.objects.active = objs[0]

select(cube)
bpy.ops.keyops.snap_to_floor('EXEC_DEFAULT', to_surface=True)
check("cube lands on plane", abs(cube.location.z - 3.0) < 1e-3, cube.location.z)

select(far)
bpy.ops.keyops.snap_to_floor('EXEC_DEFAULT', to_surface=True)
check("no surface falls back to floor", abs(far.location.z - 1.0) < 1e-3, far.location.z)

cube.location.z = 8
far.location.z = 8
select(cube, far)
bpy.ops.keyops.snap_to_floor('EXEC_DEFAULT', to_surface=True, individual=True)
check("individual", abs(cube.location.z - 3.0) < 1e-3 and abs(far.location.z - 1.0) < 1e-3,
      (cube.location.z, far.location.z))

cube.location.z = 8
select(cube)
bpy.ops.keyops.snap_to_floor('EXEC_DEFAULT', to_surface=False)
check("default grid floor unchanged", abs(cube.location.z - 1.0) < 1e-3, cube.location.z)

# Grid floor, group mode, with parenting: objects under an unselected parent
# must move, and objects under a selected grandparent must move only once.
def world_min_z(o):
    return min((o.matrix_world @ v.co).z for v in o.data.vertices)

bpy.ops.object.empty_add(location=(0, 0, 5))
rig = bpy.context.active_object
bpy.ops.mesh.primitive_cube_add(size=2, location=(-5, 5, 10))
child_a = bpy.context.active_object
bpy.ops.mesh.primitive_cube_add(size=2, location=(5, 5, 12))
child_b = bpy.context.active_object
for c in (child_a, child_b):
    c.parent = rig
    c.matrix_parent_inverse = rig.matrix_world.inverted()
bpy.context.view_layer.update()
select(child_a, child_b)
bpy.ops.keyops.snap_to_floor('EXEC_DEFAULT')
bpy.context.view_layer.update()
check("grid group: children of unselected parent move",
      abs(world_min_z(child_a)) < 1e-3 and abs(world_min_z(child_b) - 2.0) < 1e-3,
      (world_min_z(child_a), world_min_z(child_b)))

bpy.ops.object.empty_add(location=(0, -5, 3))
top = bpy.context.active_object
bpy.ops.object.empty_add(location=(0, -5, 3))
mid = bpy.context.active_object
bpy.ops.mesh.primitive_cube_add(size=2, location=(0, -5, 9))
leaf = bpy.context.active_object
mid.parent = top
mid.matrix_parent_inverse = top.matrix_world.inverted()
bpy.context.view_layer.update()
leaf.parent = mid
leaf.matrix_parent_inverse = mid.matrix_world.inverted()
bpy.context.view_layer.update()
top_z0 = top.matrix_world.translation.z
leaf_z0 = world_min_z(leaf)
select(top, leaf)
bpy.ops.keyops.snap_to_floor('EXEC_DEFAULT')
bpy.context.view_layer.update()
top_dz = top.matrix_world.translation.z - top_z0
leaf_dz = world_min_z(leaf) - leaf_z0
check("grid group: selected grandparent, leaf moves once",
      abs(top.matrix_world.translation.z) < 1e-3 and abs(leaf_dz - top_dz) < 1e-3,
      (top_z0, leaf_z0, top_dz, leaf_dz))

sys.exit(0 if ok else 1)
