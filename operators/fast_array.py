import bpy
from bpy_extras import view3d_utils
from mathutils import Vector, geometry

from ..utils.modifier_order import can_move, place_shape_modifier, sort_shading_last

ARRAY_SLOTS = ("Array", "Array.001", "Array.002")
AXIS_NAMES = ("X", "Y", "Z")
EPS = 1e-6

_running_op = None  # the FastArray instance whose keymap is drawn in the status bar


from ..utils.utilities import safe_icon as _valid_icon  # noqa: E402

# Curves, surfaces and text take this modifier on their generated mesh, like in Blender's Add Modifier menu
ARRAY_OBJECT_TYPES = {'MESH', 'CURVE', 'SURFACE', 'FONT'}


def _draw_status(header, context):
    layout = header.layout
    op = _running_op
    if op is None:
        return

    row = layout.row(align=True)

    def item(icons, text):
        for icon in icons:
            row.label(text="", icon=_valid_icon(icon))
        row.label(text=text)
        row.separator(factor=2.0)

    item(('MOUSE_LMB',), "Confirm")
    item(('MOUSE_RMB',), "Cancel")
    item(('MOUSE_MOVE',), "End at Cursor" if op.to_cursor else "Offset")
    item(('EVENT_SHIFT',), "Precise")
    item(('EVENT_CTRL',), "Snap")
    item(('MOUSE_MMB_SCROLL',), f"Count ({op.current_count()})")
    item(('EVENT_SHIFT', 'MOUSE_MMB_SCROLL'), "Move Modifier")
    item(('EVENT_X', 'EVENT_Y', 'EVENT_Z'), "Axis")
    item(('EVENT_SHIFT', 'EVENT_X'), "Toggle Axis")
    item(('EVENT_R',), "Relative" + (" ✓" if op.relative else ""))
    item(('EVENT_C',), "Constant" + ("" if op.relative else " ✓"))
    item(('EVENT_V',), "To Cursor" + (" ✓" if op.to_cursor else ""))
    item(('EVENT_ONE',), "End to End")
    row.label(text="Shift 1 / 2 / 3")
    row.label(text=f"Array Slot ({op.active_name})")
    row.separator(factor=2.0)
    item(('EVENT_Q', 'EVENT_W'), "Modifier Up / Down")
    if context.mode == 'OBJECT':
        item(('EVENT_S',), "Apply Scale")


class FastArray(bpy.types.Operator):
    bl_idname = "keyops.fast_array"
    bl_label = "Fast Array"
    bl_description = ("Add or adjust an Array modifier interactively.\n"
                      "Drag to set the offset, scroll for count, X/Y/Z for axis, "
                      "R/C for relative/constant, V to end the array at the mouse cursor, "
                      "1 to line the copies up end to end, Shift 1/2/3 for up to three arrays")
    bl_options = {'REGISTER', 'UNDO', 'BLOCKING'}

    @classmethod
    def poll(cls, context):
        return any(o.type in ARRAY_OBJECT_TYPES for o in context.selected_objects)

    # ------------------------------------------------------------------ setup

    def invoke(self, context, event):
        global _running_op

        if context.area is None or context.area.type != 'VIEW_3D':
            self.report({'WARNING'}, "Active space must be a 3D Viewport")
            return {'CANCELLED'}

        self.objects = [o for o in context.selected_objects if o.type in ARRAY_OBJECT_TYPES]
        if not self.objects:
            self.report({'WARNING'}, "Select at least one mesh object")
            return {'CANCELLED'}

        active = context.active_object
        self.ref_obj = active if active in self.objects else self.objects[0]
        self.area = context.area
        self.region = context.region

        self.backup = {}       # (obj, mod name) -> original state, for cancel
        self.base = {}         # obj -> offset vector the current drag starts from
        self.drag = 0.0
        self.relative = True
        self.axes = [True, False, False]
        self.last_x = event.mouse_x
        self.skip_next_move = False
        self.to_cursor = False     # V: last copy follows the mouse cursor
        self.mouse_region = (event.mouse_region_x, event.mouse_region_y)
        self.input_size = {}       # (obj, mod name) -> local bbox size of the array's input

        self.activate_slot(0)

        context.window_manager.modal_handler_add(self)
        context.window.cursor_modal_set('SCROLL_X')
        _running_op = self
        try:
            context.workspace.status_text_set(_draw_status)
        except Exception:
            context.workspace.status_text_set(
                "LMB Confirm | RMB Cancel | Move Offset | Wheel Count | X/Y/Z Axis | R/C Relative/Constant | V To Cursor | 1/2/3 Slot")
        self.update_header()
        return {'RUNNING_MODAL'}

    # ------------------------------------------------------------- modifiers

    def nonzero_axes(self, obj):
        axes = [i for i in range(3) if obj.dimensions[i] > EPS]
        return axes

    def default_axis(self, obj, slot):
        axes = self.nonzero_axes(obj)
        if not axes:
            return 0
        return axes[min(slot, len(axes) - 1)]

    def get_or_create(self, obj, name, slot):
        mod = obj.modifiers.get(name)
        created = False
        if mod is None or mod.type != 'ARRAY':
            if mod is not None:  # name taken by another modifier type
                name = name + "_Array"
                mod = obj.modifiers.get(name)
            if mod is None:
                mod = obj.modifiers.new(name=name, type='ARRAY')
                created = True
                self.setup_new_array(obj, mod, slot)

        key = (obj, mod.name)
        if key not in self.backup:
            self.backup[key] = {
                "created": created,
                "count": mod.count,
                "use_relative": mod.use_relative_offset,
                "use_constant": mod.use_constant_offset,
                "relative": Vector(mod.relative_offset_displace),
                "constant": Vector(mod.constant_offset_displace),
                "index": obj.modifiers.find(mod.name),
            }
        return mod

    def setup_new_array(self, obj, mod, slot):
        mod.count = 2
        axis = self.default_axis(obj, slot)
        mod.relative_offset_displace = (0.0, 0.0, 0.0)
        mod.constant_offset_displace = (0.0, 0.0, 0.0)
        if obj.dimensions[axis] > EPS:
            mod.use_relative_offset = True
            mod.use_constant_offset = False
            vec = [0.0, 0.0, 0.0]
            vec[axis] = 1.0
            mod.relative_offset_displace = vec
        else:  # flat / degenerate mesh: relative offset would do nothing
            mod.use_relative_offset = False
            mod.use_constant_offset = True

        # above the shading and pinned modifiers, so the copies shade right
        place_shape_modifier(obj, mod)
        sort_shading_last(obj)

    def active_mods(self):
        for obj in self.objects:
            mod = obj.modifiers.get(self.mod_names.get(obj, self.active_name))
            if mod is not None and mod.type == 'ARRAY':
                yield obj, mod

    def activate_slot(self, slot):
        self.slot = slot
        self.active_name = ARRAY_SLOTS[slot]
        self.mod_names = {}
        for obj in self.objects:
            mod = self.get_or_create(obj, self.active_name, slot)
            self.mod_names[obj] = mod.name
            obj.modifiers.active = mod
            mod.show_expanded = True

        # Read the mode/axes from the reference object's modifier
        mod = self.ref_obj.modifiers.get(self.mod_names[self.ref_obj])
        if mod.use_relative_offset or not mod.use_constant_offset:
            self.relative = True
        else:
            self.relative = False
        for obj, m in self.active_mods():
            m.use_relative_offset = self.relative
            m.use_constant_offset = not self.relative

        vec = mod.relative_offset_displace if self.relative else mod.constant_offset_displace
        self.axes = [abs(v) > EPS for v in vec]
        if not any(self.axes):
            self.axes = [False, False, False]
            self.axes[self.default_axis(self.ref_obj, slot)] = True
        self.capture_base()

    def capture_base(self):
        self.drag = 0.0
        self.base = {}
        for obj, mod in self.active_mods():
            vec = mod.relative_offset_displace if self.relative else mod.constant_offset_displace
            self.base[obj] = Vector(vec)

    def apply_offset(self, snap=False):
        for obj, mod in self.active_mods():
            base = self.base.get(obj, Vector((0.0, 0.0, 0.0)))
            vec = Vector(base)
            for i in range(3):
                if self.axes[i]:
                    v = base[i] + self.drag
                    vec[i] = round(v * 10.0) / 10.0 if snap else round(v, 4)
            if self.relative:
                mod.relative_offset_displace = vec
            else:
                mod.constant_offset_displace = vec

    def set_axis(self, axis, toggle):
        if toggle:
            self.axes[axis] = not self.axes[axis]
            if not any(self.axes):
                self.axes[axis] = True
        else:
            self.axes = [i == axis for i in range(3)]
            for obj, mod in self.active_mods():
                vec = [0.0, 0.0, 0.0]
                if self.relative:
                    vec[axis] = 1.0
                    mod.relative_offset_displace = vec
                else:
                    mod.constant_offset_displace = vec
        self.capture_base()

    def set_relative(self, relative):
        self.relative = relative
        axis = next((i for i in range(3) if self.axes[i]), 0)
        for obj, mod in self.active_mods():
            mod.use_relative_offset = relative
            mod.use_constant_offset = not relative
            vec = [0.0, 0.0, 0.0]
            if relative:
                for i in range(3):
                    if self.axes[i]:
                        vec[i] = 1.0
                mod.relative_offset_displace = vec
            else:
                mod.constant_offset_displace = vec
        if not any(self.axes):
            self.axes[axis] = True
        self.capture_base()
        self.report({'INFO'}, "Relative Offset" if relative else "Constant Offset")

    def snap_end_to_end(self, context):
        """Each copy starts exactly where the one before ends: an offset of the mesh's own length along the
        array's axes, measured from the start of the mesh (its bounding box), not from its origin."""
        self.to_cursor = False
        for obj, mod in self.active_mods():
            vec = mod.relative_offset_displace if self.relative else mod.constant_offset_displace
            size = None if self.relative else self.array_input_size(context, obj, mod)
            new = [0.0, 0.0, 0.0]
            for i in range(3):
                if self.axes[i]:
                    sign = -1.0 if vec[i] < -EPS else 1.0
                    new[i] = sign * (1.0 if self.relative else size[i])
            if self.relative:
                mod.relative_offset_displace = new
            else:
                mod.constant_offset_displace = new
            if mod.count < 2:
                mod.count = 2
        self.capture_base()
        self.report({'INFO'}, "End to End")

    def change_count(self, step):
        for obj, mod in self.active_mods():
            mod.count = max(1, mod.count + step)

    def move_modifier(self, direction):
        for obj, mod in self.active_mods():
            idx = obj.modifiers.find(mod.name)
            new = idx + direction
            if can_move(obj, mod, new):  # never into the modifiers pinned to the end
                obj.modifiers.move(idx, new)

    def current_count(self):
        mod = self.ref_obj.modifiers.get(self.mod_names.get(self.ref_obj, self.active_name))
        return mod.count if mod is not None else 0

    # ---------------------------------------------------------- to cursor

    def array_input_size(self, context, obj, mod):
        """Local bounding box size of the mesh entering this Array modifier.

        Relative offset is a multiple of this size, so it is needed to turn a
        cursor distance into a relative offset. Modifiers from this one down are
        hidden for a single evaluation to measure it."""
        key = (obj, mod.name)
        if key in self.input_size:
            return self.input_size[key]
        idx = obj.modifiers.find(mod.name)
        hidden = [m for m in obj.modifiers[idx:] if m.show_viewport]
        for m in hidden:
            m.show_viewport = False
        try:
            depsgraph = context.evaluated_depsgraph_get()
            depsgraph.update()
            corners = [Vector(c) for c in obj.evaluated_get(depsgraph).bound_box]
        finally:
            for m in hidden:
                m.show_viewport = True
        size = Vector(max(c[i] for c in corners) - min(c[i] for c in corners) for i in range(3))
        self.input_size[key] = size
        return size

    def cursor_target(self, context, obj):
        """Point (object local space) under the mouse, constrained to the active axes."""
        region, rv3d = self.region, context.region_data
        if region is None or rv3d is None:
            return None
        coord = self.mouse_region
        mw = obj.matrix_world
        origin = mw.translation
        ray_o = view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)
        ray_d = view3d_utils.region_2d_to_vector_3d(region, rv3d, coord)
        axes = [i for i in range(3) if self.axes[i]]
        dirs = [(mw.to_3x3() @ Vector([1.0 if j == i else 0.0 for j in range(3)])).normalized()
                for i in axes]

        point = None
        if len(dirs) == 1:
            # Closest point on the axis line to the view ray
            hit = geometry.intersect_line_line(origin, origin + dirs[0], ray_o, ray_o + ray_d)
            if hit is not None:
                point = hit[0]
        elif len(dirs) == 2:
            normal = dirs[0].cross(dirs[1])
            if normal.length > EPS and abs(normal.normalized().dot(ray_d)) > 1e-3:
                point = geometry.intersect_line_plane(ray_o, ray_o + ray_d, origin, normal)
        if point is None:  # three axes, or the ray runs along the line/plane
            point = view3d_utils.region_2d_to_location_3d(region, rv3d, coord, origin)
        return mw.inverted_safe() @ point

    def apply_cursor(self, context, snap=False):
        for obj, mod in self.active_mods():
            target = self.cursor_target(context, obj)
            if target is None:
                continue
            steps = max(mod.count - 1, 1)
            base = self.base.get(obj, Vector((0.0, 0.0, 0.0)))
            vec = Vector(base)
            size = self.array_input_size(context, obj, mod) if self.relative else None
            for i in range(3):
                if not self.axes[i]:
                    continue
                v = target[i] / steps
                if self.relative:
                    v = v / size[i] if size[i] > EPS else base[i]
                vec[i] = round(v * 10.0) / 10.0 if snap else round(v, 4)
            if self.relative:
                mod.relative_offset_displace = vec
            else:
                mod.constant_offset_displace = vec

    def toggle_to_cursor(self, context, snap=False):
        self.to_cursor = not self.to_cursor
        if self.to_cursor:
            for obj, mod in self.active_mods():
                if mod.count < 2:
                    mod.count = 2
            self.input_size.clear()
            self.apply_cursor(context, snap)
            context.window.cursor_modal_set('CROSSHAIR')
        else:
            # Carry on dragging from where the cursor left the offset
            self.capture_base()
            self.last_x = self.region.x + self.mouse_region[0] if self.region else self.last_x
            context.window.cursor_modal_set('SCROLL_X')
        self.report({'INFO'}, "Array to Cursor" if self.to_cursor else "Array Offset Drag")

    # ---------------------------------------------------------------- modal

    def pixel_scale(self, context):
        if self.relative:
            return 0.01
        rv3d = context.region_data
        width = max(self.region.width, 1) if self.region else 1000
        dist = rv3d.view_distance if rv3d else 10.0
        return dist * 1.5 / width

    def wrap_cursor(self, context, event):
        region = self.region
        if region is None:
            return
        margin = 40
        if event.mouse_x < region.x + margin or event.mouse_x > region.x + region.width - margin:
            cx = region.x + region.width // 2
            context.window.cursor_warp(cx, event.mouse_y)
            self.last_x = cx

    def modal(self, context, event):
        # Let viewport navigation through
        if event.type in {'MIDDLEMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'} or event.type.startswith('NDOF'):
            self.skip_next_move = True
            return {'PASS_THROUGH'}
        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and (event.ctrl or event.alt):
            return {'PASS_THROUGH'}

        if event.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
            self.mouse_region = (event.mouse_region_x, event.mouse_region_y)
            if self.to_cursor:
                self.skip_next_move = False
                self.last_x = event.mouse_x
                self.apply_cursor(context, snap=event.ctrl)
                self.update_header()
                return {'RUNNING_MODAL'}
            if self.skip_next_move:
                self.skip_next_move = False
                self.last_x = event.mouse_x
                return {'RUNNING_MODAL'}
            delta = event.mouse_x - self.last_x
            self.last_x = event.mouse_x
            step = self.pixel_scale(context) * (0.1 if event.shift else 1.0)
            self.drag += delta * step
            self.apply_offset(snap=event.ctrl)
            self.wrap_cursor(context, event)
            self.update_header()
            return {'RUNNING_MODAL'}

        if event.type in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER', 'SPACE'} and event.value == 'PRESS':
            self.finish(context)
            return {'FINISHED'}

        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self.restore()
            self.finish(context)
            return {'CANCELLED'}

        if event.value != 'PRESS':
            return {'RUNNING_MODAL'}

        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'NUMPAD_PLUS', 'NUMPAD_MINUS', 'EQUAL', 'MINUS'}:
            step = 1 if event.type in {'WHEELUPMOUSE', 'NUMPAD_PLUS', 'EQUAL'} else -1
            if event.shift and event.type.startswith('WHEEL'):
                self.move_modifier(-step)
            else:
                self.change_count(step)

        elif event.type in {'X', 'Y', 'Z'}:
            self.set_axis(AXIS_NAMES.index(event.type), toggle=event.shift)

        elif event.type == 'R':
            self.set_relative(True)

        elif event.type == 'C':
            self.set_relative(False)

        elif event.type == 'V':
            self.toggle_to_cursor(context, snap=event.ctrl)

        elif event.type in {'ONE', 'TWO', 'THREE'} and event.shift:
            self.activate_slot(('ONE', 'TWO', 'THREE').index(event.type))

        elif event.type == 'ONE':
            self.snap_end_to_end(context)

        elif event.type == 'Q':
            self.move_modifier(-1)

        elif event.type == 'W':
            self.move_modifier(1)

        elif event.type == 'S' and context.mode == 'OBJECT':
            try:
                bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
                self.report({'INFO'}, "Applied Scale")
            except RuntimeError as e:
                self.report({'WARNING'}, str(e).replace("Error: ", "").strip())
            self.capture_base()
            self.input_size.clear()

        else:
            return {'RUNNING_MODAL'}

        if event.type in {'Q', 'W', 'ONE', 'TWO', 'THREE'} or (event.shift and event.type.startswith('WHEEL')):
            self.input_size.clear()  # stack order changed what feeds the array
        if self.to_cursor and event.type != 'V':
            # Count, axis, mode or slot changed: keep the last copy on the cursor
            for obj, mod in self.active_mods():
                if mod.count < 2:
                    mod.count = 2
            self.apply_cursor(context, snap=event.ctrl)

        self.update_header()
        return {'RUNNING_MODAL'}

    # ------------------------------------------------------------------ UI

    def update_header(self):
        mod = self.ref_obj.modifiers.get(self.mod_names.get(self.ref_obj, self.active_name))
        if mod is None or self.area is None:
            return
        vec = mod.relative_offset_displace if self.relative else mod.constant_offset_displace
        axes = "".join(a for a, on in zip(AXIS_NAMES, self.axes) if on)
        text = (f"{mod.name}    Count: {mod.count}    "
                f"{'Relative' if self.relative else 'Constant'}: "
                f"X {vec[0]:.3f}  Y {vec[1]:.3f}  Z {vec[2]:.3f}    Axis: {axes}")
        if self.to_cursor:
            text += "    To Cursor"

        if len(self.objects) > 1:
            text += f"    ({len(self.objects)} objects)"
        self.area.header_text_set(text)
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                if area.type in {'STATUSBAR', 'PROPERTIES'}:
                    area.tag_redraw()

    def finish(self, context):
        global _running_op
        _running_op = None
        try:
            context.workspace.status_text_set(None)
        except Exception:
            pass
        if self.area is not None:
            self.area.header_text_set(None)
        context.window.cursor_modal_restore()

    def restore(self):
        # Remove arrays we created, then restore the rest
        for (obj, name), data in list(self.backup.items()):
            if data["created"]:
                mod = obj.modifiers.get(name)
                if mod is not None:
                    obj.modifiers.remove(mod)

        existing = [(k, d) for k, d in self.backup.items() if not d["created"]]
        existing.sort(key=lambda kd: kd[1]["index"])
        for (obj, name), data in existing:
            mod = obj.modifiers.get(name)
            if mod is None:
                continue
            mod.count = data["count"]
            mod.use_relative_offset = data["use_relative"]
            mod.use_constant_offset = data["use_constant"]
            mod.relative_offset_displace = data["relative"]
            mod.constant_offset_displace = data["constant"]
            idx = obj.modifiers.find(name)
            target = min(data["index"], len(obj.modifiers) - 1)
            if idx != target:
                obj.modifiers.move(idx, target)
