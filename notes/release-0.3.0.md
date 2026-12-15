# Key Ops: Toolkit 0.3.0 release notes (draft)

Paste-ready text for the extensions.blender.org "Release notes" field. Edit freely.

---

## New

- **Custom Menus**: a rebuilt menu editor. Make your own pie menus, marking menus, popup menus, dialogs and sidebar panels, with a live preview you can drag items around in. Built-in menus (Add Objects, Add Modifier, Cursor, Flatten, Workspace, View, Utility, UV) are presets you can edit.
- **Marking menus**: flick-and-release menus with presets; pies take extra items beyond their 8 directions; Blender or Marking style per menu.
- **Edge Trim v1.5** with live trim, **Face Trim**, **Push / Pull**, **Smart Extrude**, **Edges to Curve**.
- **Decal Tool**: place decals on surfaces, slide them and edit their UVs in the viewport.
- **Re-Align Rotation**, **Slide Scale**, **Operator Parameters**, **Hide Blender UI**, attribute overlay.
- **Double-click select**: full edge loop and ring, with options.
- **Snap to Floor** (Alt 3): snaps the selection as one group; Alt-click snaps each object.
- **Alt X**: remove the active material from every selected object.
- Rebuilt **Triplanar UV**: upright and never mirrored, World Scale by default.
- Welcome screen to pick a shortcut style (Essentials, Blender+, Industry).

## Improved

- About 3x faster to enable.
- Fast Mirror, Re-Bevel, Smart Apply Scale, Set Flow, Cutter and Auto LOD reworked.
- Polycount list: search, filters and visibility toggle.
- Settings are saved in their own files and survive reinstalls; export and import them.

## Changed

- All shortcuts are Key Ops' own: turning a feature off or disabling the add-on gives Blender's keys back unchanged. The old Rebind tab is gone.
- Alt Navigation's Tablet and Sculpt options no longer edit Blender's keymap.
- Pie animation speed is now Blender's own Animation Timeout setting, shown in Pie Menu Settings.
- Retopology Toggle is removed. It changed Blender's theme colors, which extensions may not do.

## Upgrading from 0.2

Your 0.2 preferences are carried over. If you used the old Rebind tab or Alt Navigation's Tablet/Sculpt options in 0.2, those edited Blender's own keymap: use **Preferences > Keymap > Restore** on the affected items if a key still behaves the old way.
