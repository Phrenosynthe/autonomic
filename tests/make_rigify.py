import bpy, sys
bpy.ops.wm.read_factory_settings(use_empty=True)
import addon_utils; addon_utils.enable("rigify", default_set=True, persistent=True); print("ENABLED", "rigify" in bpy.context.preferences.addons)
bpy.ops.object.armature_human_metarig_add()
meta = bpy.context.active_object
bpy.ops.pose.rigify_generate()
rig = bpy.data.objects.get("rig") or [o for o in bpy.data.objects if o.type=='ARMATURE' and o!=meta][0]
names=[b.name for b in rig.pose.bones if not b.name.startswith(("ORG-","DEF-","MCH-","VIS_"))]
print("NCTRL",len(names)); print("CTRL", " ".join(sorted(names)))
print("PROPS", {b.name:list(b.keys()) for b in rig.pose.bones if b.keys() and not b.name.startswith(("ORG-","DEF-","MCH-"))})
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
