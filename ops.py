# SPDX-License-Identifier: GPL-3.0-or-later
import json
import os
import bpy
from bpy.props import StringProperty
from . import bake as BK, nla, props as PR, rig as R


def _rig(context):
    ob = context.object
    if ob and ob.type == 'ARMATURE':
        return ob
    if ob and ob.parent and ob.parent.type == 'ARMATURE':
        return ob.parent
    return None


class _RigOp:
    @classmethod
    def poll(cls, context):
        return _rig(context) is not None


class AUTONOMIC_OT_bake(_RigOp, bpy.types.Operator):
    bl_idname = "autonomic.bake"
    bl_label = "Bake Autonomic"
    bl_options = {'REGISTER', 'UNDO'}
    bl_description = "Simulate and bake Autonomic as an additive NLA layer"

    def execute(self, context):
        rig = _rig(context)
        st = rig.data.autonomic
        msgs = []
        frame = context.scene.frame_current
        try:
            BK.bake(rig, PR.to_cfg(st, context.scene), report=msgs.append)
        except Exception as e:
            self.report({'ERROR'}, str(e))
            st.last_report = "ERROR: " + str(e)
            return {'CANCELLED'}
        finally:
            context.scene.frame_set(frame)
        st.mute = False
        st.last_report = "\n".join(msgs)
        self.report({'INFO'}, msgs[0] if msgs else "Autonomic baked")
        return {'FINISHED'}


class AUTONOMIC_OT_clear(_RigOp, bpy.types.Operator):
    bl_idname = "autonomic.clear"
    bl_label = "Remove Layer"
    bl_options = {'REGISTER', 'UNDO'}
    bl_description = "Delete the baked Autonomic layer (and restore hand-set values)"

    def execute(self, context):
        rig = _rig(context)
        st = rig.data.autonomic
        m = R.resolve_map(rig, st.rigmap) or {"face": {}}
        keys = {t[1].data.shape_keys for lst in R.face_targets(rig, m).values() for t in lst if t[0] == "key"}
        n = BK.remove_layer(rig) + sum(BK.remove_layer(k) for k in keys)
        for idb in [rig] + list(keys):
            nla.restore_static(idb, drop=True)
        st.last_report = "removed %d layer track(s)" % n
        self.report({'INFO'}, st.last_report)
        return {'FINISHED'}


class AUTONOMIC_OT_detect(_RigOp, bpy.types.Operator):
    bl_idname = "autonomic.detect"
    bl_label = "Check Rig"
    bl_description = "Show the matched rig map, body roles and face channels"

    def execute(self, context):
        rig = _rig(context)
        st = rig.data.autonomic
        m = R.resolve_map(rig, st.rigmap)
        if not m:
            st.last_report = "No rig map matches this armature's bone names."
            self.report({'WARNING'}, st.last_report)
            return {'CANCELLED'}
        B = R.resolve_bones(rig, m)
        f = R.face_targets(rig, m)
        lines = [
            "%s: %d of %d bone roles found" % (m.get("label", m["name"]), len(B), len(m.get("bones", {}))),
            "face: %d channels (%s)" % (len(f), ", ".join(sorted(f))[:160] or "none"),
            "missing: " + (", ".join(sorted(set(m.get("bones", {})) - set(B)))[:180] or "nothing"),
        ]
        st.last_report = "\n".join(lines)
        self.report({'INFO'}, lines[0])
        return {'FINISHED'}


class AUTONOMIC_OT_apply_preset(_RigOp, bpy.types.Operator):
    bl_idname = "autonomic.apply_preset"
    bl_label = "Apply Character"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        st = _rig(context).data.autonomic
        with open(os.path.join(PR.PRESET_DIR, st.preset + ".json")) as fh:
            PR.from_profile(st, json.load(fh))
        return {'FINISHED'}


class AUTONOMIC_OT_save_preset(_RigOp, bpy.types.Operator):
    bl_idname = "autonomic.save_preset"
    bl_label = "Save Character"
    filepath: StringProperty(subtype='FILE_PATH', default="character.json")
    filter_glob: StringProperty(default="*.json", options={'HIDDEN'})

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        P = PR.to_profile(_rig(context).data.autonomic)
        P["label"] = os.path.splitext(os.path.basename(self.filepath))[0]
        with open(self.filepath, "w") as fh:
            json.dump(P, fh, indent=1)
        self.report({'INFO'}, "saved " + self.filepath)
        return {'FINISHED'}


class AUTONOMIC_OT_load_preset(_RigOp, bpy.types.Operator):
    bl_idname = "autonomic.load_preset"
    bl_label = "Load Character"
    bl_options = {'REGISTER', 'UNDO'}
    filepath: StringProperty(subtype='FILE_PATH')
    filter_glob: StringProperty(default="*.json", options={'HIDDEN'})

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        with open(self.filepath) as fh:
            PR.from_profile(_rig(context).data.autonomic, json.load(fh))
        return {'FINISHED'}


class AUTONOMIC_OT_target_add(_RigOp, bpy.types.Operator):
    bl_idname = "autonomic.target_add"
    bl_label = "Add Look Target"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        rig = _rig(context)
        st = rig.data.autonomic
        t = st.targets.add()
        t.frame = context.scene.frame_current
        other = [o for o in context.selected_objects if o != rig]
        if other:
            t.kind = "OBJECT"
            t.object = other[0]
            if other[0].type == 'ARMATURE':
                t.bone = "head" if "head" in other[0].pose.bones else (
                    other[0].data.bones.active.name if other[0].data.bones.active else ""
                )
                mm = R.detect(other[0])
                if mm:
                    t.bone = R.resolve_bones(other[0], mm).get("head", t.bone)
        else:
            t.kind = "CAMERA"
        st.target_index = len(st.targets) - 1
        return {'FINISHED'}


class AUTONOMIC_OT_target_remove(_RigOp, bpy.types.Operator):
    bl_idname = "autonomic.target_remove"
    bl_label = "Remove Look Target"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        st = _rig(context).data.autonomic
        if 0 <= st.target_index < len(st.targets):
            st.targets.remove(st.target_index)
            st.target_index = max(0, st.target_index - 1)
        return {'FINISHED'}


class AUTONOMIC_OT_key_talking(_RigOp, bpy.types.Operator):
    bl_idname = "autonomic.key_talking"
    bl_label = "Key Talking"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        arm = _rig(context).data
        st = arm.autonomic
        st.talking = not st.talking
        st.keyframe_insert("talking", frame=context.scene.frame_current)
        ad = arm.animation_data
        if ad and ad.action:
            for fc in nla.fcurves(ad.action):
                if fc.data_path.endswith("talking"):
                    for kp in fc.keyframe_points:
                        kp.interpolation = 'CONSTANT'
        return {'FINISHED'}


classes = (
    AUTONOMIC_OT_bake, AUTONOMIC_OT_clear, AUTONOMIC_OT_detect,
    AUTONOMIC_OT_apply_preset, AUTONOMIC_OT_save_preset, AUTONOMIC_OT_load_preset,
    AUTONOMIC_OT_target_add, AUTONOMIC_OT_target_remove, AUTONOMIC_OT_key_talking,
)
