import bpy, sys, json, math, os, tempfile, numpy as np
FBX = os.path.join(tempfile.gettempdir(), "autonomic_export_test.fbx")
import addon_utils; addon_utils.enable("bl_ext.user_default.autonomic", default_set=True)
from bl_ext.user_default.autonomic import bake as BK
ARGS = sys.argv[sys.argv.index("--") + 1:]; RIGIFY, OUT = ARGS[0], ARGS[1]
bpy.ops.wm.open_mainfile(filepath=RIGIFY)
sc = bpy.context.scene; sc.frame_start = 1; sc.frame_end = 120; sc.render.fps = 30
rig = [o for o in bpy.data.objects if o.type == 'ARMATURE' and o.name != 'metarig'][0]
for o in bpy.data.objects:
    if o.name == 'metarig': bpy.data.objects.remove(o)
BK.bake(rig, {"profile": {"seed": 5, "ambient": 1.5}})
def heads(ob, name):
    Q = []
    for f in range(1, 121, 7): sc.frame_set(f); Q.append((ob.matrix_world @ ob.pose.bones[name].matrix).to_quaternion())
    return [Q[0].rotation_difference(q) for q in Q]
src = heads(rig, "DEF-spine.006")
for o in bpy.data.objects: o.select_set(o == rig)
bpy.context.view_layer.objects.active = rig
bpy.ops.export_scene.fbx(filepath=FBX, use_selection=True, bake_anim=True, bake_anim_use_nla_strips=False, bake_anim_use_all_actions=False, add_leaf_bones=False, use_armature_deform_only=True)
bpy.ops.object.select_all(action='DESELECT'); n0 = set(bpy.data.objects)
bpy.ops.import_scene.fbx(filepath=FBX); imp = [o for o in bpy.data.objects if o not in n0 and o.type == 'ARMATURE'][0]
got = heads(imp, "DEF-spine.006")
d = max(math.degrees(a.rotation_difference(b).angle) for a, b in zip(src, got)); rng_ = max(math.degrees(q.angle) for q in src)
r = dict(test="FBX export carries the layer (Bake Animation, NLA strips off)", ok=bool(d < 1.0 and rng_ > 1), detail="the head turns up to %.1f deg over 4 s in Blender; the FBX re-import differs by at most %.2f deg" % (rng_, d),
         caveat="Export with Bake Animation on and 'NLA Strips' off: the exporter then bakes the evaluated result, base plus Autonomic. With 'NLA Strips' on, each track exports as its own clip.")
print(("PASS " if r["ok"] else "FAIL ") + r["test"] + " | " + r["detail"]); json.dump([r], open(OUT, "w"), indent=1)
