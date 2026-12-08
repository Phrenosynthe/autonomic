"""Autonomic 2.1 checks on a Diffeomorphic MHX Genesis 9 character (Blender 5.1+), run against the installed extension.
   blender -b --factory-startup --python tests/test_g9.py -- <genesis9_mhx.blend> [rig object] [body mesh object]"""
import math
import os
import sys
import time

import bpy
import numpy as np
from mathutils import Euler, Vector
import addon_utils
addon_utils.enable("bl_ext.user_default.autonomic", default_set=True)
from bl_ext.user_default.autonomic import bake as BK, core, nla, ops, props as PR, rig as RG, ui

ARGS = sys.argv[sys.argv.index("--") + 1:]
BASE_G9 = ARGS[0]
RIG_NAME = ARGS[1] if len(ARGS) > 1 else "Genesis9_Generic"
BODY_NAME = ARGS[2] if len(ARGS) > 2 else "Genesis9_Generic_Mesh"
RESULTS = []


def check(name, ok, detail):
    RESULTS.append(dict(test=name, ok=bool(ok), detail=detail))
    print(("PASS " if ok else "FAIL ") + name + " | " + detail, flush=True)


def load_g9(n_frames=120):
    bpy.ops.wm.open_mainfile(filepath=BASE_G9)
    sc = bpy.context.scene
    sc.frame_start = 1
    sc.frame_end = n_frames
    sc.render.fps = 30
    sc.render.fps_base = 1
    rig = bpy.data.objects[RIG_NAME]
    body = bpy.data.objects[BODY_NAME]
    if rig.animation_data:
        rig.animation_data_clear()
    if body.data.shape_keys and body.data.shape_keys.animation_data:
        body.data.shape_keys.animation_data_clear()
    return rig, body, sc


def pose_snap(rig, frames):
    sc = bpy.context.scene
    out = []
    for f in frames:
        sc.frame_set(f)
        out.append(np.array([np.array(b.matrix) for b in rig.pose.bones]))
    return np.array(out)


# 1. G9 MHX detection + enhanced FACS face discovery (54 channels vs 47 in v1)
rig, body, sc = load_g9(120)
m = RG.detect(rig)
ft = RG.face_targets(rig, m)
check("G9 MHX detection & FACS discovery",
      m and m["name"] == "mhx_diffeomorphic" and len(ft) >= 50,
      "map=%s, face_ch=%d" % (m["name"] if m else None, len(ft)))

# 2. Frame-1 zero tilt / smooth fade_in + mute/influence exact base restoration
F = [1, 15, 35, 60, 90, 120]
head_idx = [i for i, b in enumerate(rig.pose.bones) if b.name == "head"][0]
base = pose_snap(rig, F)
rep, res = BK.bake(rig, {"profile": {"seed": 11}})
on = pose_snap(rig, F)
f1_head_diff = float(np.abs(on[0, head_idx] - base[0, head_idx]).max())
f1_diff = float(np.abs(on[0] - base[0]).max())
d_on = float(np.abs(on[2:] - base[2:]).max())
check("Frame-1 zero head tilt / smooth fade_in", f1_head_diff < 1e-5 and f1_diff < 5e-3 and d_on > 0.05,
      "f1_head=%.2e, f1_all=%.2e, mid_shot_diff=%.3f" % (f1_head_diff, f1_diff, d_on))

rig.data.autonomic.mute = True
muted = pose_snap(rig, F)
d_mute = float(np.abs(muted - base).max())
rig.data.autonomic.mute = False
rig.data.autonomic.influence = 0.0
inf0 = pose_snap(rig, F)
d_inf0 = float(np.abs(inf0 - base).max())
rig.data.autonomic.influence = 0.5
half = pose_snap(rig, F)
d_half = float(np.abs(half[2:] - base[2:]).max())
rig.data.autonomic.influence = 1.0
check("Mute & Influence 0 restore base exactly",
      d_mute < 1e-5 and d_inf0 < 1e-5 and 0.15 * d_on < d_half < 0.85 * d_on,
      "mute=%.2e, inf0=%.2e, half=%.3f, full=%.3f" % (d_mute, d_inf0, d_half, d_on))

# 3. Re-bake determinism & single track replacement
rep2, _ = BK.bake(rig, {"profile": {"seed": 11}})
on2 = pose_snap(rig, F)
n_aut = sum(1 for t in rig.animation_data.nla_tracks if t.name == nla.TRACK)
check("Re-bake deterministic & replaces track cleanly",
      n_aut == 1 and float(np.abs(on2 - on).max()) < 1e-6,
      "tracks=%d, diff=%.2e" % (n_aut, float(np.abs(on2 - on).max())))

# 4. Profile roundtrip preserves smile_side, weight_side, and fade_in
st = rig.data.autonomic
st.smile_side = "R"
st.weight_side = "-1"
st.fade_in = 0.75
P_saved = PR.to_profile(st)
st.smile_side = "L"
st.weight_side = "1"
st.fade_in = 0.0
PR.from_profile(st, P_saved)
check("Profile roundtrip preserves habits & fade_in",
      st.smile_side == "R" and st.weight_side == "-1" and abs(st.fade_in - 0.75) < 1e-3,
      "smile=%s weight=%s fade_in=%.2f" % (st.smile_side, st.weight_side, st.fade_in))

# 5. Gaze target direction sign & vectorized rotation math
rig, body, sc = load_g9(90)
tg = bpy.data.objects.new("LookTarget", None)
sc.collection.objects.link(tg)
tg.location = (1.0, -2.0, 1.55)
BK.bake(rig, {"profile": {"seed": 11}, "targets": [{"frame": 1, "kind": "object", "object": "LookTarget"}]})
sc.frame_set(85)
B = RG.resolve_bones(rig, RG.detect(rig))
fr = RG.Frame(rig, B)
Rr = RG.bone_rest_rot(rig, B["head"]).transposed()
Mh = rig.matrix_world @ rig.pose.bones[B["head"]].matrix
fwd_q = (Mh.to_3x3().normalized() @ (Rr @ fr.fwd)).normalized()
yaw_deg = math.degrees(math.atan2(fwd_q.x, -fwd_q.y))
check("Gaze target head turn sign & vectorized math",
      8.0 < yaw_deg < 35.0,
      "target ~26.6 deg left, head turned %.1f deg left" % yaw_deg)

# 6. Headless UI draw + operators + clean removal
bpy.context.view_layer.objects.active = rig
rig.select_set(True)
st = rig.data.autonomic
ui_errors = []


class Rec:
    def __init__(self):
        self.scale_y = 1.0
        self.enabled = True

    def __getattr__(self, name):
        def fn(*a, **k):
            if name in ("prop", "prop_search") and len(a) >= 2:
                data, attr = a[0], a[1]
                if not hasattr(data, attr) and attr not in getattr(data, "bl_rna").properties:
                    ui_errors.append("%s.%s" % (type(data).__name__, attr))
            if name == "operator":
                mod, op = a[0].split(".")
                if not hasattr(getattr(bpy.ops, mod), op):
                    ui_errors.append("operator " + a[0])
            return Rec()
        return fn


class Ctx:
    object = rig
    scene = sc


for P in ui.classes:
    if issubclass(P, bpy.types.Panel):
        p = type("P", (), {"layout": Rec()})()
        P.draw(p, Ctx)

ctx = dict(object=rig, active_object=rig, selected_objects=[rig])
with bpy.context.temp_override(**ctx):
    bpy.ops.autonomic.detect()
    r_bk = bpy.ops.autonomic.bake()
    r_cl = bpy.ops.autonomic.clear()

left_tracks = [t.name for t in (rig.animation_data.nla_tracks if rig.animation_data else []) if t.name.startswith("Autonomic")]
check("UI panels, operators & clean removal",
      not ui_errors and r_bk == {'FINISHED'} and r_cl == {'FINISHED'} and not left_tracks,
      "ui_errors=%s, bake=%s, clear=%s, left_tracks=%d" % (ui_errors, r_bk, r_cl, len(left_tracks)))

# 7. Frame-rate invariance + 3000-frame vectorized bake speed benchmark
stats = {}
for fps in (24, 30, 60):
    r_ = core.simulate({"seed": 5}, {}, fps, int(fps * 60))
    blinks = int(((r_["face"]["eyeBlinkLeft"][1:] > 0.5) & (r_["face"]["eyeBlinkLeft"][:-1] <= 0.5)).sum())
    stats[fps] = blinks
check("Frame-rate invariance (24/30/60 fps)", max(stats.values()) - min(stats.values()) <= 6, "blinks/min=%s" % stats)

rig, body, sc = load_g9(3000)
t0 = time.time()
rep_fast, _ = BK.bake(rig, {"profile": {"seed": 7}})
dt_fast = time.time() - t0
check("3000-frame vectorized bake speed", dt_fast < 25.0,
      "3000 frames baked in %.2fs (%d channels)" % (dt_fast, rep_fast["channels"]))

n_pass = sum(r["ok"] for r in RESULTS)
print("SUMMARY %d / %d PASS" % (n_pass, len(RESULTS)), flush=True)
if n_pass != len(RESULTS):
    sys.exit(1)
