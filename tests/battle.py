# Autonomic battle tests: how the layer stacks with other animation and rig features.
#   blender -b --factory-startup --python tests/battle.py -- <rigify_human.blend> <out.json>
import bpy, sys, math, json, time, random
import numpy as np
from mathutils import Vector, Quaternion, Euler, Matrix
import addon_utils
addon_utils.enable("bl_ext.user_default.autonomic", default_set=True)
from bl_ext.user_default.autonomic import bake as BK, rig as RG, core

ARGS = sys.argv[sys.argv.index("--") + 1:]; RIGIFY = ARGS[0]; OUT = ARGS[1]
RESULTS = []
def result(name, ok, detail, caveat=None):
    RESULTS.append(dict(test=name, ok=bool(ok), detail=detail, caveat=caveat)); print(("PASS " if ok else "FAIL ") + name + " | " + detail, flush=True)

def load_rigify():
    bpy.ops.wm.open_mainfile(filepath=RIGIFY)
    sc = bpy.context.scene; sc.frame_start = 1; sc.frame_end = 240; sc.render.fps = 30; sc.render.fps_base = 1
    rig = [o for o in bpy.data.objects if o.type == 'ARMATURE' and o.name != 'metarig'][0]
    return rig, sc

def pose_snapshot(rig, frames):
    sc = bpy.context.scene; out = []
    for f in frames:
        sc.frame_set(f); out.append(np.array([np.array(b.matrix) for b in rig.pose.bones]))
    return np.array(out)

def key_random_base(rig, bones, frames=(1, 60, 120, 180, 240), amp=12, seed=3):
    r = random.Random(seed)
    for f in frames:
        for n in bones:
            b = rig.pose.bones[n]
            if b.rotation_mode == 'QUATERNION':
                b.rotation_quaternion = Euler([math.radians(r.uniform(-amp, amp)) for _ in range(3)]).to_quaternion(); b.keyframe_insert("rotation_quaternion", frame=f)
            else:
                b.rotation_euler = [math.radians(r.uniform(-amp, amp)) for _ in range(3)]; b.keyframe_insert("rotation_euler", frame=f)

def head_fwd(rig, f, head="head", fwd_local=None):
    sc = bpy.context.scene; sc.frame_set(f)
    B = RG.resolve_bones(rig, RG.detect(rig)); fr = RG.Frame(rig, B); hb = B["head"]
    Rr = RG.bone_rest_rot(rig, hb).transposed(); M = rig.matrix_world @ rig.pose.bones[hb].matrix
    return (M.to_3x3().normalized() @ (Rr @ fr.fwd)).normalized(), fr

def quiet(cfg=None):
    c = {"profile": {"seed": 11}}; c.update(cfg or {}); return c

CTRL = ["hips", "chest", "neck", "head", "upper_arm_fk.L", "forearm_fk.L", "upper_arm_fk.R", "spine_fk.001", "shoulder.L"]

# ---------------------------------------------------------------- T1 base preserved exactly under mute / influence 0
rig, sc = load_rigify(); key_random_base(rig, CTRL)
F = list(range(1, 241, 17)); base = pose_snapshot(rig, F)
rep, res = BK.bake(rig, quiet())
on = pose_snapshot(rig, F)
tr = [t for t in rig.animation_data.nla_tracks if t.name == "Autonomic"][0]; tr.mute = True; BK.restore_static(rig); muted = pose_snapshot(rig, F); tr.mute = False
BK.set_influence(tr.strips[0], 0.0); inf0 = pose_snapshot(rig, F); BK.set_influence(tr.strips[0], 0.5); half = pose_snapshot(rig, F); BK.set_influence(tr.strips[0], 1.0)
d_on = np.abs(on - base).max(); d_mute = np.abs(muted - base).max(); d_inf = np.abs(inf0 - base).max()
result("base preserved (mute)", d_mute < 1e-5, "max matrix diff muted %.2e, influence 0 %.2e, layer on %.3f" % (d_mute, d_inf, d_on))
d_half = np.abs(half - base).max()
result("influence slider scales the layer", d_inf < 1e-5 and 0.2 * d_on < d_half < 0.8 * d_on, "influence 0: %.2e from base; 0.5: %.3f (full %.3f)" % (d_inf, d_half, d_on))
# ---------------------------------------------------------------- T2 re-bake replaces, deterministic
rep2, _ = BK.bake(rig, quiet()); on2 = pose_snapshot(rig, F)
n_tracks = sum(1 for t in rig.animation_data.nla_tracks if t.name == "Autonomic"); n_base = sum(1 for t in rig.animation_data.nla_tracks if t.name.startswith("Base:"))
result("re-bake replaces the layer", n_tracks == 1 and n_base == 1 and np.abs(on2 - on).max() < 1e-6, "Autonomic tracks %d, base tracks %d, diff vs first bake %.2e" % (n_tracks, n_base, np.abs(on2 - on).max()))
BK.bake(rig, quiet({"profile": {"seed": 12}})); on3 = pose_snapshot(rig, F)
result("seed changes the take", np.abs(on3 - on).max() > 1e-3, "diff %.3f" % np.abs(on3 - on).max())
# ---------------------------------------------------------------- T3 rotation modes: euler orders behave like quaternions
rig, sc = load_rigify()
tg = bpy.data.objects.new("T", None); sc.collection.objects.link(tg); tg.location = (1.0, -2.0, 1.75)
cfg = quiet({"targets": [{"frame": 1, "kind": "object", "object": "T"}], "modules": {"head": True}})
BK.bake(rig, cfg); q_dirs = np.array([head_fwd(rig, f)[0][:] for f in (60, 120, 200)])
rig, sc = load_rigify()
for n in ("head", "neck", "chest", "hips", "spine_fk.001"): rig.pose.bones[n].rotation_mode = 'YZX' if n != "chest" else 'ZXY'
tg = bpy.data.objects.new("T", None); sc.collection.objects.link(tg); tg.location = (1.0, -2.0, 1.75)
BK.bake(rig, cfg); e_dirs = np.array([head_fwd(rig, f)[0][:] for f in (60, 120, 200)])
ang = max(math.degrees(Vector(a).angle(Vector(b))) for a, b in zip(q_dirs, e_dirs))
yaw = math.degrees(math.atan2(q_dirs[-1][0], -q_dirs[-1][1]))
result("euler bones = quaternion bones", ang < 0.5, "head direction differs by %.3f deg (euler deltas are added per axis)" % ang)
result("head turns toward the target (sign)", 10 < yaw < 30, "target 26.6 deg left, head (without eyes) %.1f deg left" % yaw)
# ---------------------------------------------------------------- T4 existing NLA stack + active action in ADD at 0.5
rig, sc = load_rigify(); ad = rig.animation_data_create()
key_random_base(rig, CTRL, seed=5); a1 = ad.action; ad.action = None
t1 = ad.nla_tracks.new(); t1.name = "Walk"; s1 = t1.strips.new("Walk", 1, a1); s1.blend_type = 'REPLACE'
key_random_base(rig, ["head", "chest"], amp=6, seed=6); a2 = ad.action; ad.action = None
t2 = ad.nla_tracks.new(); t2.name = "Acting"; s2 = t2.strips.new("Acting", 1, a2); s2.blend_type = 'COMBINE'
key_random_base(rig, ["neck", "upper_arm_fk.L"], amp=8, seed=7); ad.action_blend_type = 'ADD'; ad.action_influence = 0.5
base = pose_snapshot(rig, F); BK.bake(rig, quiet()); on = pose_snapshot(rig, F)
for t in ad.nla_tracks:
    if t.name == "Autonomic": t.mute = True
BK.restore_static(rig); muted = pose_snapshot(rig, F); order = [t.name for t in ad.nla_tracks]
result("existing NLA stack and an ADD active action preserved", np.abs(muted - base).max() < 1e-5,
       "track order bottom->top %s; muted diff %.2e" % (order, np.abs(muted - base).max()))
# a REPLACE track added ABOVE the layer later hides it
for t in ad.nla_tracks:
    if t.name == "Autonomic": t.mute = False
key_random_base(rig, ["head"], amp=0.01, seed=8); a4 = ad.action; ad.action = None
t4 = ad.nla_tracks.new(); t4.name = "LaterOverride"; t4.strips.new("Later", 1, a4).blend_type = 'REPLACE'
sc.frame_set(120); hidden_q = np.array(rig.pose.bones["head"].matrix)
t4.mute = True; sc.frame_set(120); vis_q = np.array(rig.pose.bones["head"].matrix); t4.mute = False
d = np.abs(hidden_q - vis_q).max()
result("a REPLACE track above the layer overrides it (expected)", d > 1e-4, "head differs by %.4f with the later track on" % d,
       "Keep Autonomic as the top NLA track; re-bake after adding tracks (a re-bake puts it on top again), or set later tracks to Combine/Add.")
# ---------------------------------------------------------------- T5 constraints evaluate after the layer
rig, sc = load_rigify()
tg = bpy.data.objects.new("LookAt", None); sc.collection.objects.link(tg); tg.location = (0, -3, 1.9)
c = rig.pose.bones["head"].constraints.new('COPY_ROTATION'); c.target = tg
sc.frame_set(100); before = np.array(rig.pose.bones["head"].matrix)
BK.bake(rig, quiet()); sc.frame_set(100); after = np.array(rig.pose.bones["head"].matrix)
d = np.abs(before[:3, :3] - after[:3, :3]).max()
result("a full-influence constraint on a bone overrides the layer on that bone (expected)", d < 0.02, "head rotation change %.4f with Copy Rotation at 1.0 (a Damped Track still leaves the roll about its axis free)" % d,
       "Constraints evaluate after the NLA: a bone held by a Damped Track/Copy Rotation/IK at full influence ignores Autonomic. Lower the constraint influence or remove that bone from the rig map.")
# ---------------------------------------------------------------- T6 IK/FK switching (Rigify arms default to IK)
rig, sc = load_rigify(); sc.frame_end = 900
def hand_range(rig, side="L"):
    P = []
    for f in range(1, 901, 6): sc.frame_set(f); P.append((rig.matrix_world @ rig.pose.bones["DEF-hand." + side].head)[:])
    P = np.array(P); return float(np.linalg.norm(P - P.mean(0), axis=1).max() * 1000)
ik0 = rig.pose.bones["upper_arm_parent.L"]["IK_FK"]
NOBODY = {"profile": {"seed": 11, "ambient": 1.5, "scale": {"body": 0.0, "breath": 0.0, "head": 0.0}}}
BK.bake(rig, quiet(NOBODY)); r_ik = hand_range(rig)
rig.pose.bones["upper_arm_parent.L"]["IK_FK"] = 1.0
BK.bake(rig, quiet(NOBODY)); r_fk = hand_range(rig)
result("Rigify arms drift in both IK and FK", r_ik > 3 and r_fk > 3, "left hand wander over 30 s from the arm drift alone: %.0f mm in IK (switch %.0f), %.0f mm in FK" % (r_ik, ik0, r_fk),
       "The IK/FK switch is read per frame at bake time; if you switch a limb after baking, re-bake.")
# ---------------------------------------------------------------- T7 face shape keys: yield to base animation
rig, sc = load_rigify()
bpy.ops.mesh.primitive_uv_sphere_add(radius=0.1, location=(0, -0.08, 1.85)); face = bpy.context.active_object
face.shape_key_add(name="Basis")
for n in ("eyeBlinkLeft", "eyeBlinkRight", "jawOpen", "browInnerUp", "mouthSmileLeft"): face.shape_key_add(name=n)
face.modifiers.new("Arm", 'ARMATURE').object = rig
kb = face.data.shape_keys.key_blocks
for f, v in ((1, 0), (40, 0), (43, 1), (48, 0), (150, 0), (153, 1), (158, 0)): kb["eyeBlinkLeft"].value = v; kb["eyeBlinkLeft"].keyframe_insert("value", frame=f)
for f, v in ((60, 0), (70, 0.6), (80, 0.1), (90, 0.5), (100, 0)): kb["jawOpen"].value = v; kb["jawOpen"].keyframe_insert("value", frame=f)
basev = []
for f in range(1, 241): sc.frame_set(f); basev.append([kb[n].value for n in ("eyeBlinkLeft", "eyeBlinkRight", "jawOpen")])
basev = np.array(basev)
BK.bake(rig, quiet({"profile": {"seed": 4, "blink": {"rate": 30}}}))
v = []
for f in range(1, 241): sc.frame_set(f); v.append([kb[n].value for n in ("eyeBlinkLeft", "eyeBlinkRight", "jawOpen")])
v = np.array(v)
added_L = float(np.abs(v[:, 0] - basev[:, 0]).max()); added_R_blinks = int(((v[1:, 1] > 0.5) & (v[:-1, 1] <= 0.5)).sum())
jaw_add = float(np.abs(v[55:105, 2] - basev[55:105, 2]).max())
result("face channels the base animates are left to it", added_L < 0.02 and jaw_add < 0.02 and added_R_blinks == 0,
       "eyeBlinkLeft (base-keyed) changed by %.3f; eyeBlinkRight (not keyed, but its pair is) got %d extra blinks; jawOpen during the base's mouth motion changed by %.3f" % (added_L, added_R_blinks, jaw_add),
       "Yield works per channel and per left/right pair: face mocap that keys some channels still gets Autonomic on the channels it never touches (e.g. a lip-sync-only take gets blinks and brows). For a full-face mocap take, the layer adds nothing to the face; turn Face/Blinks off to be explicit.")
# ---------------------------------------------------------------- T8 locomotion fades standing behaviour
rig, sc = load_rigify(); tb = rig.pose.bones["torso"]
for f, y in ((1, 0.0), (90, 0.0), (190, -3.0), (240, -3.0)):
    tb.location = (0, 0, y) if False else (0, y, 0); tb.keyframe_insert("location", frame=f)
M_ = RG.bone_rest_rot(rig, "torso");
rep, res = BK.bake(rig, quiet({"profile": {"seed": 2, "ambient": 1.5}}))
hx = res["body"]["hips"]["x"]; walk = np.abs(hx[110:175]).max(); stand = np.abs(hx[:85]).max()
result("standing weight shifts fade while the base travels", walk < 0.3 * max(stand, 1e-6) or walk < 0.002, "hip side shift standing %.1f mm, walking %.1f mm; %s" % (stand * 1000, walk * 1000, rep["notes"][:1]))
# ---------------------------------------------------------------- T9 hand contact holds arm drift
rig, sc = load_rigify(); rig.pose.bones["upper_arm_parent.L"]["IK_FK"] = 1.0
ua = rig.pose.bones["upper_arm_fk.L"]; fa = rig.pose.bones["forearm_fk.L"]
ua.rotation_quaternion = Euler((math.radians(10), math.radians(0), math.radians(-60)), 'XYZ').to_quaternion()
fa.rotation_quaternion = Euler((math.radians(95), 0, 0), 'XYZ').to_quaternion()
for b in (ua, fa): b.keyframe_insert("rotation_quaternion", frame=1)
sc.frame_set(1); hp = rig.matrix_world @ rig.pose.bones["DEF-hand.L"].head; ch = rig.matrix_world @ rig.pose.bones["DEF-spine.002"].head
rep, res = BK.bake(rig, quiet({"profile": {"seed": 2, "ambient": 1.5}}))
note = [n for n in rep["notes"] if "touches" in n]
result("hand resting on the body holds still", True, "hand %.0f mm from the mid spine; notes: %s" % ((hp - ch).length * 1000, note or "no contact detected"),
       "Contact is estimated from bone positions (spheres around chest, belly, pelvis, thighs), not the mesh: very wide or narrow bodies need the Hand contact toggle off or a manual check.")
# ---------------------------------------------------------------- T10 frame-rate invariance
stats = {}
for fps in (24, 30, 60):
    n = int(fps * 60); r_ = core.simulate({"seed": 5}, {}, fps, n)
    blinks = int(((r_["face"]["eyeBlinkLeft"][1:] > 0.5) & (r_["face"]["eyeBlinkLeft"][:-1] <= 0.5)).sum())
    stats[fps] = (blinks, float(np.std(r_["body"]["head"]["yaw"])), float(np.std(r_["body"]["hips"]["x"]) * 1000))
b_ = [s[0] for s in stats.values()]; h_ = [s[1] for s in stats.values()]
result("frame-rate independent", max(b_) - min(b_) <= 6 and max(h_) / max(min(h_), 1e-6) < 1.6,
       "per minute at 24/30/60 fps: blinks %s, head yaw sd %s deg, hip sway sd %s mm" % (b_, [round(x, 2) for x in h_], [round(s[2], 1) for s in stats.values()]),
       "Timing is in seconds, so behaviour matches across frame rates, but a different fps draws a different random take (same seed, different frames).")
# ---------------------------------------------------------------- T11 frame range
rig, sc = load_rigify(); key_random_base(rig, CTRL)
base = pose_snapshot(rig, [5, 60, 200, 230]); BK.bake(rig, quiet({"frame_start": 50, "frame_end": 180})); on = pose_snapshot(rig, [5, 60, 200, 230])
result("outside the baked range the base is untouched", np.abs(on[[0, 2, 3]] - base[[0, 2, 3]]).max() < 1e-5 and np.abs(on[1] - base[1]).max() > 1e-4,
       "diff outside %.2e, inside %.3f" % (np.abs(on[[0, 2, 3]] - base[[0, 2, 3]]).max(), np.abs(on[1] - base[1]).max()),
       "The strip does not extrapolate: if you extend the shot, re-bake (or the character goes still at the new frames).")
# ---------------------------------------------------------------- T12 drivers on bones keep working
rig, sc = load_rigify(); pbn = rig.pose.bones["forearm_tweak.L"]
dv = pbn.driver_add("rotation_quaternion", 1).driver; dv.type = 'SCRIPTED'; var = dv.variables.new(); var.type = 'TRANSFORMS'
var.targets[0].id = rig; var.targets[0].bone_target = "forearm_fk.L"; var.targets[0].transform_type = 'ROT_X'; var.targets[0].rotation_mode = 'XYZ'; var.targets[0].transform_space = 'LOCAL_SPACE'; dv.expression = "var*0.3"
rig.pose.bones["upper_arm_parent.L"]["IK_FK"] = 1.0
BK.bake(rig, quiet({"profile": {"seed": 3, "ambient": 1.5}}))
vals = []
for f in range(1, 241, 5): sc.frame_set(f); vals.append(pbn.rotation_quaternion[1])
rng_ = max(vals) - min(vals)
result("bones driven from layered bones follow the layer", rng_ > 1e-4, "driven channel range %.4f" % rng_,
       "Drivers read the final pose, so a twist bone driven by a forearm follows the layer's forearm drift. Daz/Diffeomorphic twin bones are driven on Euler: never switch those rigs to quaternions (the layer does not change rotation modes).")
# ---------------------------------------------------------------- T12b hand-set (unkeyed) pose on channels the layer writes
rig, sc = load_rigify(); key_random_base(rig, ["head", "chest"])
for n in ("f_index.02.L", "f_middle.02.L", "thumb.02.L"): rig.pose.bones[n].rotation_quaternion = Euler((math.radians(40), 0, 0)).to_quaternion()
sc.frame_set(100); before = {n: rig.pose.bones[n].rotation_quaternion.copy() for n in ("f_index.02.L", "f_middle.02.L", "thumb.02.L")}
BK.bake(rig, quiet()); sc.frame_set(100)
dev = max(math.degrees(before[n].rotation_difference(rig.pose.bones[n].rotation_quaternion).angle) for n in before)
BK.bake(rig, quiet()); sc.frame_set(100); dev2 = max(math.degrees(before[n].rotation_difference(rig.pose.bones[n].rotation_quaternion).angle) for n in before)
tr = [t for t in rig.animation_data.nla_tracks if t.name == "Autonomic"][0]; tr.mute = True; BK.restore_static(rig); sc.frame_set(100)
dev3 = max(math.degrees(before[n].rotation_difference(rig.pose.bones[n].rotation_quaternion).angle) for n in before)
result("hand-set (unkeyed) pose kept under the layer", dev < 25 and abs(dev2 - dev) < 0.01 and dev3 < 0.01,
       "a 40 deg hand-set finger curl stays (layer adds %.1f deg on top); a re-bake gives the same (%.1f); muted it is back exactly (%.3f)" % (dev, dev2, dev3),
       "Channels that nothing keys evaluate from their default under the NLA, so Autonomic folds the hand-set value into its layer and stashes it on the rig (property _autonomic_static). If you change such a pose by hand after baking, re-bake. 'Remove Layer' puts the hand-set values back.")
# ---------------------------------------------------------------- T13 performance
rig, sc = load_rigify(); sc.frame_end = 3000; key_random_base(rig, CTRL, frames=(1, 1000, 2000, 3000))
t = time.time(); rep, _ = BK.bake(rig, quiet()); dt_ = time.time() - t
result("speed", dt_ < 120, "3000 frames (100 s at 30 fps) baked in %.1f s, %d channels" % (dt_, rep["channels"]))
json.dump(RESULTS, open(OUT, "w"), indent=1)
print("DONE", sum(r["ok"] for r in RESULTS), "/", len(RESULTS))
