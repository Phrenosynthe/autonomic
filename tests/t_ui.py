# Headless UI check: every panel's draw() against a recording layout (catches wrong property names), and every operator.
import bpy, json, os, sys, tempfile
import addon_utils; addon_utils.enable("bl_ext.user_default.autonomic", default_set=True)
from bl_ext.user_default.autonomic import ui, ops, props
rig = [o for o in bpy.data.objects if o.type == 'ARMATURE' and o.name != 'metarig'][0]
bpy.context.view_layer.objects.active = rig; rig.select_set(True)
st = rig.data.autonomic; errors = []; calls = []
class Rec:
    def __init__(self, owner=None): self.scale_y = 1
    def __getattr__(self, name):
        def f(*a, **k):
            if name in ("prop", "prop_search") and len(a) >= 2:
                data, attr = a[0], a[1]
                if not hasattr(data, attr) and attr not in getattr(data, "bl_rna").properties: errors.append("%s.%s" % (type(data).__name__, attr))
            if name == "operator":
                idn = a[0]; mod, op = idn.split(".")
                if not hasattr(getattr(bpy.ops, mod), op): errors.append("operator " + idn)
            calls.append(name); return Rec()
        return f
class Ctx:  # minimal context
    object = rig; scene = bpy.context.scene
t = st.targets.add(); t.kind = "OBJECT"; t.object = rig; t.bone = "head"
t = st.targets.add(); t.kind = "ANGLES"
for P in ui.classes:
    if not issubclass(P, bpy.types.Panel): continue
    for idx in range(len(st.targets)):
        st.target_index = idx; st.use_scene_range = bool(idx); st.last_report = "a\nb"
        p = type('P', (), {'layout': Rec()})(); P.draw(p, Ctx)
print("UI draw calls", len(calls), "errors", errors)
# operators
ctx = dict(object=rig, active_object=rig, selected_objects=[rig])
with bpy.context.temp_override(**ctx):
    print("detect", bpy.ops.autonomic.detect())
    st.preset = "nervous"; print("preset", bpy.ops.autonomic.apply_preset(), round(st.stability, 2), round(st.arousal, 2))
    f = os.path.join(tempfile.gettempdir(), "char.json")
    print("save", bpy.ops.autonomic.save_preset(filepath=f)); st.stability = 0.99
    print("load", bpy.ops.autonomic.load_preset(filepath=f), round(st.stability, 2))
    bpy.context.scene.frame_set(30); print("key talk", bpy.ops.autonomic.key_talking()); bpy.context.scene.frame_set(80); bpy.ops.autonomic.key_talking()
    print("target add", bpy.ops.autonomic.target_add(), len(st.targets), st.targets[-1].kind); print("target rm", bpy.ops.autonomic.target_remove(), len(st.targets))
    st.targets.clear(); r = bpy.ops.autonomic.bake(); print("bake", r, st.last_report.split("\n")[0])
    # talking keyed on the ARMATURE data, not the pose action
    print("talk keys on", rig.data.animation_data.action.name if rig.data.animation_data else None, "pose action", rig.animation_data.action)
    st.mute = True; print("muted", [t.mute for t in rig.animation_data.nla_tracks if t.name == "Autonomic"]); st.mute = False
    st.influence = 0.3; print("influence", [round(s.influence, 2) for t in rig.animation_data.nla_tracks if t.name == "Autonomic" for s in t.strips])
    print("clear", bpy.ops.autonomic.clear(), [t.name for t in rig.animation_data.nla_tracks])
print("UI_OK" if not errors else "UI_ERRORS")
