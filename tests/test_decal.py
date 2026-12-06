"""Decal tool (experimental): placement on surfaces, UV mapping, the UV cage math, the decal operators and the
feature switch that adds the tool to the toolbar.

    blender -b --factory-startup --python tests/test_decal.py   (with the add-on installed as an extension)

Exits non-zero on failure.
"""
import math
import sys
import traceback

import addon_utils
import bpy
from mathutils import Vector

MOD = "bl_ext.user_default.Key_Ops_Toolkit"
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def close(a, b, eps=1e-4):
    return all(abs(x - y) < eps for x, y in zip(a, b))


def uvs(obj):
    layer = obj.data.uv_layers[0]
    return [tuple(round(c, 4) for c in d.uv) for d in layer.data]


def run():
    addon_utils.enable(MOD, default_set=True)
    D = sys.modules[MOD + ".tools.decal_tool"]
    U = sys.modules[MOD + ".operators.decal_uv"]
    F = sys.modules[MOD + ".features"]
    p = sys.modules[MOD + ".utils.pref_utils"].get_keyops_prefs()

    # ---- the feature is experimental: hidden until Experimental is on, off by default, no tool in the toolbar
    f = F.FEATURE_BY_ID["decal_tool"]
    check("decal feature is experimental and off by default", f.experimental and not p.enable_decal_tool)
    p.experimental = False
    check("hidden while Experimental is off", f not in F.visible_features(p))
    p.experimental = True
    check("listed once Experimental is on", f in F.visible_features(p))
    check("no toolbar tool while off", not hasattr(D.WorkSpaceDecalTool, "_bl_tool"))
    p.enable_decal_tool = True
    check("toolbar tool added when switched on", hasattr(D.WorkSpaceDecalTool, "_bl_tool"))
    p.enable_decal_tool = False
    check("toolbar tool removed when switched off", not hasattr(D.WorkSpaceDecalTool, "_bl_tool"))
    p.enable_decal_tool = True

    # ---- a surface to place on: a plane tilted 30 degrees, and a cube
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    bpy.ops.mesh.primitive_plane_add(size=4, rotation=(math.radians(30), 0, 0))
    plane = bpy.context.active_object
    ctx = bpy.context
    settings = ctx.scene.keyops_decal
    settings.size = 0.5
    settings.offset = 0.01

    normal = (plane.matrix_world.to_3x3() @ Vector((0, 0, 1))).normalized()
    hit = D.ray_cast(ctx, normal * 5, -normal)
    check("ray hits the plane", hit is not None and hit[2] is plane)
    loc, n, surface = hit
    decal = D.create_decal(ctx, settings)
    D.place_on_surface(decal, loc, n, surface, settings, up_hint=Vector((0, 0, 1)), scale=(0.5, 0.5))
    ctx.view_layer.update()
    mw = decal.matrix_world
    check("decal is a decal", D.is_decal(decal) and not D.is_decal(plane))
    check("decal faces along the surface normal", mw.col[2].to_3d().normalized().dot(normal) > 0.9999)
    check("decal floats 'offset' above the surface", abs((mw.translation - loc).dot(normal) - 0.01) < 1e-5,
          f"{(mw.translation - loc).dot(normal)}")
    check("decal has the asked size", close((mw.col[0].to_3d().length, mw.col[1].to_3d().length), (0.5, 0.5)))
    check("decal is parented to the surface", decal.parent is plane and decal.keyops_decal.surface is plane)
    check("ray casts skip decals", D.ray_cast(ctx, normal * 5, -normal, skip=D.is_decal)[2] is plane)
    check("ray casts hit decals unless told to skip them", D.ray_cast(ctx, normal * 5, -normal)[2] is decal)

    # ---- UVs: fit 0-1 by default, then center / size / rotation
    check("fresh decal UVs fill 0-1", sorted(set(uvs(decal))) == [(0, 0), (0, 1), (1, 0), (1, 1)], str(uvs(decal)))
    props = decal.keyops_decal
    props.uv_size = (0.5, 0.25)
    props.uv_center = (0.25, 0.75)
    got = sorted(set(uvs(decal)))
    check("UV size and center map the quad", got == [(0.0, 0.625), (0.0, 0.875), (0.5, 0.625), (0.5, 0.875)], str(got))

    # ---- the UV cage: its matrix and back again gives the same UVs (with rotation and non-uniform size)
    props.uv_rotation = math.radians(30)
    before = (tuple(props.uv_center), tuple(props.uv_size), props.uv_rotation)
    m = D.cage_matrix(props)
    m2 = D._unflatten(D._flatten(m))
    check("gizmo matrix flatten round-trips", all(close(a, b) for a, b in zip(m, m2)))
    props.uv_center = (0, 0)
    props.uv_size = (1, 1)
    props.uv_rotation = 0
    D.set_from_cage(props, m2)
    after = (tuple(props.uv_center), tuple(props.uv_size), props.uv_rotation)
    check("cage matrix round-trips UV center, size and rotation",
          close(before[0], after[0]) and close(before[1], after[1]) and abs(before[2] - after[2]) < 1e-4,
          f"{before} -> {after}")
    # the cage corners are where the texture's corners land on the decal
    corner_local = m @ Vector((0.5, 0.5, 0, 1))  # cage corner (0.5, 0.5) = texture corner uv (1, 1)
    uv = D.uv_matrix(props) @ Vector((corner_local.x, corner_local.y, 1))
    check("cage corner is the texture corner", close((uv.x, uv.y), (1, 1)), f"{tuple(uv)}")

    # ---- operators
    for o in ctx.selected_objects:
        o.select_set(False)
    decal.select_set(True)
    ctx.view_layer.objects.active = decal
    check("fit UVs", bpy.ops.keyops.decal_uv_fit() == {'FINISHED'} and
          sorted(set(uvs(decal))) == [(0, 0), (0, 1), (1, 0), (1, 1)])
    props.atlas_columns, props.atlas_rows = 4, 2
    bpy.ops.keyops.decal_uv_cell(column=1, row=1)
    got = sorted(set(uvs(decal)))
    check("atlas cell picks that region", got == [(0.25, 0.5), (0.25, 1.0), (0.5, 0.5), (0.5, 1.0)], str(got))

    img = bpy.data.images.new("decal_test", 200, 100, alpha=True)
    mat = U.make_decal_material(img)
    decal.data.materials.append(mat)
    check("decal material uses the image", U.decal_image(decal) is img)
    bpy.ops.keyops.decal_uv_fit()
    bpy.ops.keyops.decal_match_aspect()
    ctx.view_layer.update()
    mw = decal.matrix_world
    ratio = mw.col[0].to_3d().length / mw.col[1].to_3d().length
    check("match aspect makes the decal as wide as the image", abs(ratio - 2.0) < 1e-4, f"{ratio}")

    # move it off the surface (as G would) and snap it back
    decal.matrix_world.translation += normal * 0.3 + Vector((0.2, 0, 0))
    ctx.view_layer.update()
    check("snap to surface", bpy.ops.keyops.decal_snap() == {'FINISHED'})
    ctx.view_layer.update()
    d = (decal.matrix_world.translation - plane.matrix_world.translation).dot(normal)
    check("snapped decal sits 'offset' above the surface", abs(d - 0.01) < 1e-4, f"{d}")

    # conform: subdivided grid with a shrinkwrap onto the surface, and back
    props.conform = True
    mod = decal.modifiers.get(D.CONFORM_MOD)
    check("conform adds a shrinkwrap onto the surface", mod is not None and mod.target is plane)
    check("conform subdivides the decal", len(decal.data.vertices) == (props.conform_subdivisions + 2) ** 2)
    check("conformed decal keeps its UVs", len(set(uvs(decal))) == len(decal.data.vertices))
    props.conform = False
    check("conform off: one quad, no modifier",
          decal.modifiers.get(D.CONFORM_MOD) is None and len(decal.data.vertices) == 4)

    check("decal settings exist on new scenes", hasattr(bpy.data.scenes.new("s2"), "keyops_decal"))

    p.enable_decal_tool = False
    p.experimental = False


try:
    run()
except Exception:
    traceback.print_exc()
    results.append(("no exception", False, ""))

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
