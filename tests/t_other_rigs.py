# Mixamo-like (Y-up armature, object rotated, cm scale, quaternion bones) and Daz G9-named (euler) rigs: detection, character
# frame, head and eye direction toward a target on the character's left.
import bpy, math, sys, json
import numpy as np
from mathutils import Vector, Matrix
import addon_utils; addon_utils.enable("bl_ext.user_default.autonomic", default_set=True)
from bl_ext.user_default.autonomic import bake as BK, rig as RG
OUT = sys.argv[sys.argv.index("--") + 1]; RES = []
def result(name, ok, detail, caveat=None):
    RES.append(dict(test=name, ok=bool(ok), detail=detail, caveat=caveat)); print(("PASS " if ok else "FAIL ") + name + " | " + detail, flush=True)
def build(names, yup, scale, mode, prefix=""):
    bpy.ops.wm.read_factory_settings(use_empty=True); sc = bpy.context.scene; sc.frame_start = 1; sc.frame_end = 300; sc.render.fps = 30
    arm = bpy.data.armatures.new("A"); ob = bpy.data.objects.new("Char", arm); sc.collection.objects.link(ob)
    bpy.context.view_layer.objects.active = ob; bpy.ops.object.mode_set(mode='EDIT')
    def P(x, y, z):   # character frame cm: x left, y up, z forward
        v = Vector((x, y, z)) * (1.0 if yup else 0.01)
        return v if yup else Vector((v.x, -v.z, v.y))
    E = {}
    for n, par, h, t in names:
        b = arm.edit_bones.new(prefix + n); b.head = P(*h); b.tail = P(*t)
        if par: b.parent = E[par]
        E[n] = b
    bpy.ops.object.mode_set(mode='OBJECT')
    if yup: ob.rotation_euler = (math.radians(90), 0, 0); ob.scale = (scale,) * 3
    for pb in ob.pose.bones: pb.rotation_mode = mode
    bpy.context.view_layer.update()
    return ob, sc
def body(N):   # (name, parent, head, tail) in cm, character frame
    L = lambda n: N[n]
    out = [(L("hips"), None, (0, 100, 0), (0, 110, 0)), (L("spine"), L("hips"), (0, 110, 0), (0, 122, 0)), (L("spine1"), L("spine"), (0, 122, 0), (0, 135, 0)),
           (L("chest"), L("spine1"), (0, 135, 0), (0, 150, 0)), (L("neck"), L("chest"), (0, 150, 0), (0, 160, 0)), (L("head"), L("neck"), (0, 160, 0), (0, 180, 0))]
    for s, sg in (("L", 1), ("R", -1)):
        out += [(N["eye" + s], L("head"), (3.2 * sg, 167, 8), (3.2 * sg, 167, 10)), (N["clav" + s], L("chest"), (5 * sg, 146, 2), (17 * sg, 144, 0)),
                (N["upper" + s], N["clav" + s], (17 * sg, 144, 0), (42 * sg, 120, 0)), (N["fore" + s], N["upper" + s], (42 * sg, 120, 0), (58 * sg, 98, 3)),
                (N["hand" + s], N["fore" + s], (58 * sg, 98, 3), (62 * sg, 90, 4)), (N["thigh" + s], L("hips"), (9 * sg, 95, 0), (10 * sg, 52, 0))]
        for fi, (fn, dx) in enumerate((("index", 1.5), ("middle", 0), ("ring", -1.5), ("pinky", -3))):
            prev = N["hand" + s]; base = Vector((62 * sg, 90, 4 + dx))
            for k in (1, 2, 3):
                h = base + Vector((0.5 * sg, -3.0 * (k - 1), 0)); t = h + Vector((0.5 * sg, -3.0, 0))
                out.append((N[fn + s] % k, prev, tuple(h), tuple(t))); prev = N[fn + s] % k
        prev = N["hand" + s]; base = Vector((60 * sg, 94, 7))
        for k in (1, 2, 3):
            h = base + Vector((0, -2.0 * (k - 1), 1.5 * (k - 1))); t = h + Vector((0, -2.0, 1.5)); out.append((N["thumb" + s] % k, prev, tuple(h), tuple(t))); prev = N["thumb" + s] % k
    return out
MIX = {"hips": "Hips", "spine": "Spine", "spine1": "Spine1", "chest": "Spine2", "neck": "Neck", "head": "Head"}
for s, S in (("L", "Left"), ("R", "Right")):
    MIX.update({"eye" + s: S + "Eye", "clav" + s: S + "Shoulder", "upper" + s: S + "Arm", "fore" + s: S + "ForeArm", "hand" + s: S + "Hand", "thigh" + s: S + "UpLeg",
                "index" + s: S + "HandIndex%d", "middle" + s: S + "HandMiddle%d", "ring" + s: S + "HandRing%d", "pinky" + s: S + "HandPinky%d", "thumb" + s: S + "HandThumb%d"})
G9 = {"hips": "hip", "spine": "spine1", "spine1": "spine2", "chest": "spine4", "neck": "neck1", "head": "head"}
for s in ("L", "R"):
    p = s.lower() + "_"
    G9.update({"eye" + s: p + "eye", "clav" + s: p + "shoulder", "upper" + s: p + "upperarm", "fore" + s: p + "forearm", "hand" + s: p + "hand", "thigh" + s: p + "thigh",
               "index" + s: p + "index%d", "middle" + s: p + "mid%d", "ring" + s: p + "ring%d", "pinky" + s: p + "pinky%d", "thumb" + s: p + "thumb%d"})
def check(label, ob, sc, head_name, eye_name):
    m = RG.detect(ob); B = RG.resolve_bones(ob, m) if m else {}
    fr = RG.Frame(ob, B) if m else None
    wf = (ob.matrix_world.to_3x3().normalized() @ fr.fwd).normalized() if fr else None
    result(label + ": detected", m is not None, "%s, %d roles; character forward in world %s" % (m and m["name"], len(B), wf and tuple(round(x, 2) for x in wf)))
    if not m: return
    result(label + ": faces -Y in world", wf.dot(Vector((0, -1, 0))) > 0.99, "dot %.3f" % wf.dot(Vector((0, -1, 0))))
    tg = bpy.data.objects.new("T", None); sc.collection.objects.link(tg)
    hw = ob.matrix_world @ ob.pose.bones[B["head"]].head; tg.location = hw + Vector((1.0, -2.0, 0.0))
    BK.bake(ob, {"profile": {"seed": 3}, "targets": [{"frame": 1, "kind": "object", "object": "T"}]})
    yaws = []; eyes = []
    for f in (150, 250):
        sc.frame_set(f); M = ob.matrix_world @ ob.pose.bones[B["head"]].matrix
        d = (M.to_3x3().normalized() @ (RG.bone_rest_rot(ob, B["head"]).transposed() @ fr.fwd)).normalized(); yaws.append(math.degrees(math.atan2(d.x, -d.y)))
        e = ob.matrix_world @ ob.pose.bones[B["eye_l"]].matrix; ed = (e.to_3x3().normalized() @ (RG.bone_rest_rot(ob, B["eye_l"]).transposed() @ fr.fwd)).normalized()
        eyes.append(math.degrees(math.atan2(ed.x, -ed.y)))
    result(label + ": head and eyes turn toward a target on the left", all(8 < y < 35 for y in yaws) and all(abs(e - 26.6) < 8 for e in eyes),
           "target 26.6 deg left; head %s deg, left eye (head + eye) %s deg" % ([round(y, 1) for y in yaws], [round(e, 1) for e in eyes]))
    sc.frame_set(150)
    a_ = math.degrees(ob.pose.bones[B["index2_l"]].matrix.to_quaternion().rotation_difference(ob.pose.bones[B["index1_l"]].matrix.to_quaternion()).angle)
    fing = [min(a_, 360 - a_)]
    result(label + ": fingers rest slightly curled", 3 < fing[0] < 40, "index joint bend %.1f deg" % fing[0])
ob, sc = build(body(MIX), True, 0.01, 'QUATERNION', "mixamorig:"); check("Mixamo (Y-up, cm, quaternion)", ob, sc, "Head", "LeftEye")
ob, sc = build(body(G9), False, 1.0, 'YZX'); check("Daz Genesis 9 names (Z-up, euler YZX)", ob, sc, "head", "l_eye")
json.dump(RES, open(OUT, "w"), indent=1); print("DONE", sum(r["ok"] for r in RES), "/", len(RES))
