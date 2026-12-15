"""Headless checks that Snap to Floor moves parented objects predictably.

Group mode (grid floor or surface) must move the whole selection rigidly: every
selected object, and every object that follows a selected ancestor, moves by the
same Z offset, the lowest selected point lands on the floor, and nothing else moves.
Individual mode must put each selected object's own lowest point on the floor.

Run: powershell -ExecutionPolicy Bypass -File scripts/test.ps1 -Tests tests/test_snap_floor_parenting.py
"""

import math
import random
import sys

import addon_utils
import bpy
from mathutils import Euler, Matrix, Vector

MOD = "bl_ext.user_default.Key_Ops_Toolkit"
addon_utils.enable(MOD, default_set=True)
ok = True
EPS = 1e-4


def check(name, cond, detail=""):
    global ok
    ok = ok and cond
    print(("PASS " if cond else "FAIL ") + name + f"  [{detail}]")


def clear():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    for a in list(bpy.data.armatures):
        bpy.data.armatures.remove(a)


def cube(name, loc, size=2.0):
    bpy.ops.mesh.primitive_cube_add(size=size, location=loc)
    o = bpy.context.active_object
    o.name = name
    return o


def empty(name, loc, rot=(0, 0, 0), scale=(1, 1, 1)):
    bpy.ops.object.empty_add(location=loc)
    o = bpy.context.active_object
    o.name = name
    o.rotation_euler = rot
    o.scale = scale
    return o


def parent(child, par, ptype='OBJECT', bone="", verts=None):
    """Parent like Ctrl+P: keep the child's world transform."""
    bpy.context.view_layer.update()
    world = child.matrix_world.copy()
    child.parent = par
    child.parent_type = ptype
    if bone:
        child.parent_bone = bone
    if verts:
        child.parent_vertices = verts
    child.matrix_parent_inverse = Matrix.Identity(4)
    bpy.context.view_layer.update()
    child.matrix_world = world
    bpy.context.view_layer.update()


def low_z(o):
    """Lowest world Z of an object: evaluated geometry, or its origin."""
    if o.type == 'MESH':
        dg = bpy.context.evaluated_depsgraph_get()
        ev = o.evaluated_get(dg)
        me = ev.to_mesh()
        z = min((o.matrix_world @ v.co).z for v in me.vertices)
        ev.to_mesh_clear()
        return z
    return o.matrix_world.translation.z


def follows(o, selected):
    p = o.parent
    while p is not None:
        if p in selected:
            return True
        p = p.parent
    return False


def run_group(name, sel, **kw):
    bpy.context.view_layer.update()
    selected = set(sel)
    for o in bpy.data.objects:
        o.select_set(o in selected)
    bpy.context.view_layer.objects.active = sel[0]
    before = {o: (low_z(o), o.matrix_world.copy()) for o in bpy.data.objects}
    bpy.ops.keyops.snap_to_floor('EXEC_DEFAULT', **kw)
    bpy.context.view_layer.update()

    moving = [o for o in bpy.data.objects if o in selected or follows(o, selected)]
    still = [o for o in bpy.data.objects if o not in moving]
    deltas = {o.name: low_z(o) - before[o][0] for o in moving}
    d = deltas[sel[0].name]
    rigid = all(abs(v - d) < EPS for v in deltas.values())
    # Only world Z may change: rotation, scale and X/Y stay
    xy_ok = True
    for o in moving:
        m0 = before[o][1]
        m1 = o.matrix_world
        expect = Matrix.Translation((0, 0, d)) @ m0
        for i in range(4):
            for j in range(4):
                if abs(m1[i][j] - expect[i][j]) > EPS:
                    xy_ok = False
    unmoved = all(
        all(abs(o.matrix_world[i][j] - before[o][1][i][j]) < EPS for i in range(4) for j in range(4))
        for o in still)
    floor = 0.0 if not kw.get("to_surface") else None
    landed = True
    if floor is not None:
        landed = abs(min(low_z(o) for o in sel) - floor) < EPS
    check(name, rigid and xy_ok and unmoved and landed,
          f"rigid={rigid} only_z={xy_ok} others_still={unmoved} landed={landed} "
          f"deltas={ {k: round(v, 4) for k, v in deltas.items()} }")


def run_individual(name, sel):
    bpy.context.view_layer.update()
    selected = set(sel)
    for o in bpy.data.objects:
        o.select_set(o in selected)
    bpy.context.view_layer.objects.active = sel[0]
    bpy.ops.keyops.snap_to_floor('EXEC_DEFAULT', individual=True)
    bpy.context.view_layer.update()
    lows = {o.name: round(low_z(o), 4) for o in sel}
    check(name, all(abs(v) < EPS for v in lows.values()), f"low_z={lows}")


ROT = (math.radians(35), math.radians(-20), math.radians(50))

# 1. Child of an unselected rotated, non-uniformly scaled parent
for mode in ("grid", "individual"):
    clear()
    p = empty("P", (3, 1, 6), ROT, (1, 2, 3))
    c = cube("C", (-2, 4, 9))
    parent(c, p)
    if mode == "grid":
        run_group("grid: child of unselected rotated/scaled parent", [c])
    else:
        run_individual("individual: child of unselected rotated/scaled parent", [c])

# 2. Negative scale parent
clear()
p = empty("P", (0, 0, 4), ROT, (-1, 1, 2))
c = cube("C", (1, 1, 7))
parent(c, p)
run_group("grid: child of unselected negative-scale parent", [c])

# 3. Two children of different unselected parents, plus a free object
clear()
p1 = empty("P1", (0, 0, 3), ROT)
p2 = empty("P2", (5, 0, -4), (0, 0, 1), (2, 2, 2))
a = cube("A", (0, 0, 10))
b = cube("B", (5, 0, 5))
f = cube("F", (-5, 0, 8))
parent(a, p1)
parent(b, p2)
run_group("grid: children of different unselected parents + free object", [a, b, f])

# 4. Parent and child both selected: child moves once
clear()
p = cube("P", (0, 0, 5))
p.rotation_euler = ROT
c = cube("C", (3, 0, 9))
parent(c, p)
run_group("grid: parent and child selected", [p, c])
clear()
p = cube("P", (0, 0, 5))
p.rotation_euler = ROT
c = cube("C", (3, 0, 9))
parent(c, p)
run_individual("individual: parent and child selected", [p, c])

# 5. Grandparent and grandchild selected, middle unselected
clear()
t = empty("T", (0, 0, 3), ROT)
m = empty("M", (1, 0, 5), (0.3, 0, 0), (1, 1, 2))
g = cube("G", (2, 0, 9))
parent(m, t)
parent(g, m)
run_group("grid: grandparent + grandchild selected", [t, g])

# 6. Middle and grandchild selected, top unselected and rotated
clear()
t = empty("T", (0, 0, 3), ROT, (2, 1, 1))
m = empty("M", (1, 0, 5), (0.3, 0.2, 0))
g = cube("G", (2, 0, 9))
parent(m, t)
parent(g, m)
run_group("grid: middle + grandchild selected, top unselected", [m, g])

# 7. Unselected parent's unselected child must not move; selected parent drags its child
clear()
p = cube("P", (0, 0, 6))
kid = cube("Kid", (0, 3, 9))
parent(kid, p)
run_group("grid: selected parent drags unselected child", [p])

# 8. Bone parent on a posed, rotated armature
clear()
bpy.ops.object.armature_add(location=(0, 0, 2))
arm = bpy.context.active_object
arm.rotation_euler = ROT
bpy.context.view_layer.update()
bone = arm.data.bones[0].name
arm.pose.bones[bone].rotation_mode = 'XYZ'
arm.pose.bones[bone].rotation_euler = (0.6, 0, 0.4)
c = cube("C", (1, 2, 8))
parent(c, arm, 'BONE', bone=bone)
run_group("grid: bone parent on posed armature", [c])
clear()
bpy.ops.object.armature_add(location=(0, 0, 2))
arm = bpy.context.active_object
arm.rotation_euler = ROT
bpy.context.view_layer.update()
bone = arm.data.bones[0].name
c = cube("C", (1, 2, 8))
parent(c, arm, 'BONE', bone=bone)
run_individual("individual: bone parent", [c])

# 9. Vertex parent on an unselected mesh
clear()
host = cube("Host", (0, 0, 4), size=4)
host.rotation_euler = ROT
c = cube("C", (3, 3, 10))
parent(c, host, 'VERTEX_3', verts=(0, 1, 2))
run_group("grid: vertex parent on unselected mesh", [c])

# 10. Delta transforms on a parented child
clear()
p = empty("P", (0, 0, 4), ROT)
c = cube("C", (1, 1, 8))
parent(c, p)
c.delta_location = (0, 0, 1.5)
c.delta_rotation_euler = (0.2, 0, 0)
run_group("grid: parented child with delta transforms", [c])

# 11. Surface mode, child of unselected parent lands on a ground plane
clear()
bpy.ops.mesh.primitive_plane_add(size=40, location=(0, 0, 1))
p = empty("P", (0, 0, 4), ROT, (1, 2, 1))
c = cube("C", (1, 1, 9))
parent(c, p)
run_group("surface: child of unselected parent", [c], to_surface=True)
check("surface: child lands on plane", abs(low_z(c) - 1.0) < EPS, round(low_z(c), 4))

# 12. Many objects: random hierarchy, random selection
random.seed(7)
for trial in range(5):
    clear()
    objs = []
    for i in range(60):
        loc = (random.uniform(-20, 20), random.uniform(-20, 20), random.uniform(1, 30))
        if random.random() < 0.3:
            o = empty(f"E{i}", loc, Euler([random.uniform(-3, 3) for _ in range(3)]),
                      [random.choice((1, 1.5, 0.5, -1)) for _ in range(3)])
        else:
            o = cube(f"C{i}", loc, size=random.uniform(0.5, 3))
            o.rotation_euler = [random.uniform(-3, 3) for _ in range(3)]
        if objs and random.random() < 0.6:
            parent(o, random.choice(objs))
        objs.append(o)
    sel = [o for o in objs if random.random() < 0.4] or objs[:1]
    run_group(f"grid: many objects random hierarchy #{trial}", sel)

sys.exit(0 if ok else 1)
