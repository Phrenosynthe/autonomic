# SPDX-License-Identifier: GPL-3.0-or-later
# 3D Viewport > Sidebar (N) > Autonomic
import bpy
from .ops import _rig


class _Panel:
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Autonomic"

    @classmethod
    def poll(cls, context):
        return _rig(context) is not None


class AUTONOMIC_UL_targets(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        r = layout.row(align=True)
        r.label(text="%d" % item.frame, icon='TIME')
        what = {
            "OBJECT": (item.object.name + ((" : " + item.bone) if item.bone else "")) if item.object else "(pick an object)",
            "CAMERA": "camera",
            "ANGLES": "%.0f / %.0f deg" % (item.yaw, item.pitch),
            "AHEAD": "ahead",
            "WANDER": "wander",
        }[item.kind]
        r.label(text=what)


class AUTONOMIC_PT_main(_Panel, bpy.types.Panel):
    bl_label = "Autonomic"

    def draw(self, context):
        rig = _rig(context)
        st = rig.data.autonomic
        L = self.layout
        L.label(text=rig.name, icon='ARMATURE_DATA')
        r = L.row(align=True)
        r.prop(st, "rigmap", text="")
        r.operator("autonomic.detect", text="", icon='VIEWZOOM')
        r = L.row(align=True)
        r.prop(st, "preset", text="")
        r.operator("autonomic.apply_preset", text="Apply")
        r = L.row(align=True)
        r.operator("autonomic.load_preset", text="Load", icon='FILEBROWSER')
        r.operator("autonomic.save_preset", text="Save", icon='FILE_TICK')
        c = L.column(align=True)
        c.prop(st, "use_scene_range")
        if not st.use_scene_range:
            r = c.row(align=True)
            r.prop(st, "frame_start")
            r.prop(st, "frame_end")
        L.separator()
        c = L.column()
        c.scale_y = 1.5
        c.operator("autonomic.bake", icon='PLAY')
        r = L.row(align=True)
        r.prop(st, "mute", toggle=True, icon='HIDE_ON' if st.mute else 'HIDE_OFF')
        r.operator("autonomic.clear", icon='TRASH')
        L.prop(st, "influence", slider=True)
        if st.last_report:
            b = L.box()
            for line in st.last_report.split("\n")[:8]:
                b.label(text=line[:90])


class AUTONOMIC_PT_mood(_Panel, bpy.types.Panel):
    bl_label = "Mood and Talking"
    bl_parent_id = "AUTONOMIC_PT_main"

    def draw(self, context):
        st = _rig(context).data.autonomic
        L = self.layout
        L.label(text="Keyframe these to change over the shot", icon='KEYFRAME')
        c = L.column(align=True)
        c.prop(st, "arousal", slider=True)
        c.prop(st, "valence", slider=True)
        r = L.row(align=True)
        r.prop(st, "talking", toggle=True)
        r.operator("autonomic.key_talking", text="Key Toggle", icon='KEY_HLT')


class AUTONOMIC_PT_look(_Panel, bpy.types.Panel):
    bl_label = "Look Targets"
    bl_parent_id = "AUTONOMIC_PT_main"

    def draw(self, context):
        st = _rig(context).data.autonomic
        L = self.layout
        r = L.row()
        r.template_list("AUTONOMIC_UL_targets", "", st, "targets", st, "target_index", rows=3)
        c = r.column(align=True)
        c.operator("autonomic.target_add", text="", icon='ADD')
        c.operator("autonomic.target_remove", text="", icon='REMOVE')
        if not st.targets:
            L.label(text="No targets: head keeps base direction, gaze wanders", icon='INFO')
        elif 0 <= st.target_index < len(st.targets):
            t = st.targets[st.target_index]
            c = L.column(align=True)
            c.prop(t, "frame")
            c.prop(t, "kind")
            if t.kind == "OBJECT":
                c.prop(t, "object")
                if t.object and t.object.type == 'ARMATURE':
                    c.prop_search(t, "bone", t.object.data, "bones")
            if t.kind == "ANGLES":
                c.prop(t, "yaw")
                c.prop(t, "pitch")
                c.prop(t, "distance")


class AUTONOMIC_PT_character(_Panel, bpy.types.Panel):
    bl_label = "Personality and Habits"
    bl_parent_id = "AUTONOMIC_PT_main"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        st = _rig(context).data.autonomic
        c = self.layout.column(align=True)
        c.prop(st, "extraversion", slider=True)
        c.prop(st, "stability", slider=True)
        c.separator()
        c.prop(st, "head_roll")
        c.prop(st, "head_pitch")
        c.row().prop(st, "smile_side", expand=True)
        c.row().prop(st, "weight_side", expand=True)


class AUTONOMIC_PT_amounts(_Panel, bpy.types.Panel):
    bl_label = "Amounts"
    bl_parent_id = "AUTONOMIC_PT_main"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        st = _rig(context).data.autonomic
        L = self.layout
        L.prop(st, "ambient", slider=True)
        g = L.grid_flow(columns=2, align=True)
        for k in ("head", "eyes", "body", "breath", "face", "blink", "talk", "tics", "arms", "fingers"):
            g.prop(st, "s_" + k, slider=True)
        c = L.column(align=True)
        for k in ("breath_bpm", "breath_sigh", "blink_rate", "wander", "eye_range", "micro_gain"):
            c.prop(st, k)


class AUTONOMIC_PT_modules(_Panel, bpy.types.Panel):
    bl_label = "Modules"
    bl_parent_id = "AUTONOMIC_PT_main"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        st = _rig(context).data.autonomic
        g = self.layout.grid_flow(columns=2, align=True)
        for k in ("body", "breathing", "head", "eyes", "blinks", "face", "arms", "fingers",
                  "steps", "vergence", "plant", "contact", "loco", "yield"):
            g.prop(st, "m_" + k, toggle=True)


class AUTONOMIC_PT_advanced(_Panel, bpy.types.Panel):
    bl_label = "Advanced"
    bl_parent_id = "AUTONOMIC_PT_main"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        st = _rig(context).data.autonomic
        c = self.layout.column(align=True)
        c.prop(st, "seed")
        c.prop(st, "fade_in")
        c.prop(st, "smooth")


classes = (
    AUTONOMIC_UL_targets, AUTONOMIC_PT_main, AUTONOMIC_PT_mood, AUTONOMIC_PT_look,
    AUTONOMIC_PT_character, AUTONOMIC_PT_amounts,
    AUTONOMIC_PT_modules, AUTONOMIC_PT_advanced,
)
