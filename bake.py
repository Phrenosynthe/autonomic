# SPDX-License-Identifier: GPL-3.0-or-later
# Bake: simulate Autonomic life for an armature and write it as an additive NLA layer via nla.py.
import math
import time
import bpy
import numpy as np
from mathutils import Vector

from . import core, nla, rig as R

TRACK = nla.TRACK
remove_layer = lambda idb: nla.remove_tracks(idb, (nla.TRACK, nla.TRACK + " hold"))
push_down = nla.push_down
set_influence = nla.set_influence
restore_static = nla.restore_static
_fcurves = nla.fcurves

DEFAULTS = {
    "rigmap": "AUTO", "frame_start": None, "frame_end": None, "influence": 1.0, "smooth": 0.8,
    "modules": {
        "body": True, "breathing": True, "head": True, "eyes": True, "blinks": True, "face": True,
        "arms": True, "fingers": True, "steps": True, "vergence": True, "plant_feet": True,
        "contact": True, "locomotion": True, "yield_face": True,
    },
    "targets": [],
    "mood": None,
    "profile": {},
}


def _merge(cfg):
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULTS.items()}
    for k, v in (cfg or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict) and k != "profile":
            out[k].update(v)
        else:
            out[k] = v
    return out


def bake(rig, cfg=None, report=print):
    t0 = time.time()
    cfg = _merge(cfg)
    M = cfg["modules"]
    sc = bpy.context.scene
    fps = sc.render.fps / sc.render.fps_base

    m = R.resolve_map(rig, cfg["rigmap"])
    if m is None:
        raise RuntimeError("Autonomic: no rig map matches '%s'. Pick one in the panel or add a rig map." % rig.name)
    B = R.resolve_bones(rig, m)
    fr = R.Frame(rig, B)
    F0 = int(cfg["frame_start"] if cfg["frame_start"] is not None else sc.frame_start)
    F1 = int(cfg["frame_end"] if cfg["frame_end"] is not None else sc.frame_end)
    N = F1 - F0 + 1
    frames = np.arange(F0, F1 + 1)
    if N < 2:
        raise RuntimeError("Autonomic: the frame range is empty")
    notes = []

    # Remove earlier layers and push down active base actions
    faces = R.face_targets(rig, m)
    keys = {t[1].data.shape_keys for lst in faces.values() for t in lst if t[0] == "key"}
    removed = remove_layer(rig) + sum(remove_layer(k) for k in keys)
    for idb in [rig] + list(keys):
        nla.restore_static(idb)
    base_act = nla.push_down(rig)
    for k in keys:
        nla.push_down(k)

    # Sample base motion, IK/FK state, contact clearance, face yield, and look targets
    S = _sample(rig, m, B, fr, cfg, frames, sc, faces)

    tl = {
        "arousal": S["arousal"], "valence": S["valence"], "talking": S["talking"],
        "locomotion": S["loco"] if M["locomotion"] else np.zeros(N),
    }
    if S["look"] is not None:
        tl.update(look_yaw=S["look"][0], look_pitch=S["look"][1], look_kind=S["look"][2], look_dist=S["look"][3])

    prof = core.merge_profile(cfg["profile"])
    if not M["steps"] or m.get("steps") is False:
        prof["steps"]["enable"] = False
    for mod, keys_ in (
        ("breathing", ["breath"]), ("blinks", ["blink"]), ("face", ["face", "tics", "talk"]),
        ("head", ["head"]), ("eyes", ["eyes"]), ("body", ["body"]), ("arms", ["arms"]), ("fingers", ["fingers"]),
    ):
        if not M[mod]:
            for k in keys_:
                prof["scale"][k] = 0.0
    if not M["eyes"]:
        prof["micro"]["enable"] = False

    res = core.simulate(prof, tl, fps, N)
    W = nla.Writer(rig, frames, float(cfg["smooth"]), track_name=nla.TRACK)

    # Head stabilisation: cancel trunk ancestor rotations from the head so gaze holds steady
    hb_ = rig.data.bones.get(B.get("head", ""))
    anc = set()
    while hb_ is not None and hb_.parent is not None:
        hb_ = hb_.parent
        anc.add(hb_.name)
    H = res["body"].get("head")
    if H is not None:
        for part, role in (("hips", "hips_rot"), ("spine", "spine"), ("chest", "chest")):
            d = res["body"].get(part)
            if d is None or B.get(role) not in anc:
                continue
            for ax, k in (("yaw", 1.0), ("pitch", 1.0), ("roll", 0.5)):
                if ax in d:
                    H[ax] = H.get(ax, 0.0 * d[ax]) - k * d[ax]

    # Trunk, neck, head, and hip translations
    hips_tr = float(m.get("hips_translation", 1.0))
    for part, axes in res["body"].items():
        if part.startswith(("upper_arm_", "forearm_", "hand_", "shoulder_", "foot_")):
            continue
        bone = B.get("hips_rot" if part == "hips" else part)
        if not bone:
            continue
        rot = [(fr.axis(a), v) for a, v in axes.items() if a in ("pitch", "yaw", "roll")]
        if rot:
            qs = nla.to_local_quats(nla.compose_quats(rot, N), R.bone_rest_rot(rig, bone))
            nla.write_rotation(W, rig, bone, qs)
        if part == "hips" and B.get("hips"):
            off = np.zeros((N, 3))
            for a, k in (("x", 0), ("y", 1), ("z", 2)):
                if a in axes:
                    off[:, k] = axes[a]
            if np.abs(off).max() > 0:
                v = np.array([fr.vec(*row)[:] for row in off]) * hips_tr
                nla.write_location(W, rig, B["hips"], v, R.bone_rest_rot(rig, B["hips"]))

    # Shoulders and arms (FK/IK aware + contact holding)
    for sd in "lr":
        LA = R.limb_axes(rig, fr, B, sd)
        fk_w = S["arm_fk"][sd]
        for part, motions in (("shoulder", ("lift", "back")), ("upper_arm", ("swing", "out")),
                              ("forearm", ("bend",)), ("hand", ("bend", "side"))):
            d = res["body"].get("%s_%s" % (part, sd))
            bone = B.get("%s_%s" % (part, sd))
            if not d or not bone:
                continue
            rot = [(LA[k], d[mo]) for mo in motions for k in ["%s_%s.%s" % (part, sd, mo)] if k in LA and mo in d]
            w = None
            if part != "shoulder":
                w = fk_w if S["contact"][sd] is None else S["contact"][sd] * fk_w
            if rot:
                qs = nla.to_local_quats(nla.compose_quats(rot, N), R.bone_rest_rot(rig, bone))
                nla.write_rotation(W, rig, bone, qs, w)

        ik = B.get("hand_ik_" + sd)
        d = res["body"].get("upper_arm_" + sd)
        if ik and d and (1.0 - fk_w).max() > 0.01:
            L = (rig.data.bones[B["upper_arm_" + sd]].length + rig.data.bones[B["forearm_" + sd]].length) if B.get("forearm_" + sd) else 0.5
            o = 1.0 if sd == "l" else -1.0
            off = np.stack([np.radians(d.get("out", 0 * fk_w)) * L * o, -np.radians(d.get("swing", 0 * fk_w)) * L, np.zeros(N)], 1)
            cw = S["contact"][sd] if S["contact"][sd] is not None else np.ones(N)
            v = np.array([fr.vec(*row)[:] for row in off]) * ((1.0 - fk_w) * cw)[:, None]
            nla.write_location(W, rig, ik, v, R.bone_rest_rot(rig, ik))

    if M["fingers"]:
        _write_fingers(W, rig, m, B, res, N)

    for sd in "lr":
        d = res["body"].get("foot_" + sd)
        bone = B.get("foot_ik_" + sd)
        if d and bone and M["steps"] and m.get("steps", True) is not False:
            off = np.stack([d.get("x", np.zeros(N)), d.get("y", np.zeros(N)), d.get("z", np.zeros(N))], 1)
            v = np.array([fr.vec(*row)[:] for row in off]) * (1.0 - S["leg_fk"][sd])[:, None]
            nla.write_location(W, rig, bone, v, R.bone_rest_rot(rig, bone))
    if S["plant"]:
        _write_plant(W, rig, S["plant"], frames)

    if M["eyes"] or M["head"]:
        _write_eyes(W, rig, m, B, fr, res, S, N, faces, cfg, notes)

    # Face channels -> rig props or mesh shape keys
    KW = {k: nla.Writer(k, frames, float(cfg["smooth"]), track_name=nla.TRACK) for k in keys}
    face_n = 0
    for ch, arr in res["face"].items():
        for kind, owner, name, gain in faces.get(ch, []):
            v = arr * gain
            if ch == "jawOpen":
                v = v * (~res["talking"])
            y = S["yield"].get((kind, owner.name, name))
            if y is not None and M["yield_face"]:
                v = v * (1.0 - y)
            if kind == "prop":
                W.add('["%s"]' % name, 0, v, smooth="Blink" not in name)
                face_n += 1
            else:
                KW[owner.data.shape_keys].add('key_blocks["%s"].value' % name, 0, v, smooth="blink" not in name.lower())
                face_n += 1

    infl = float(cfg["influence"])
    nch = W.write(infl) or 0
    for w in KW.values():
        nch += w.write(infl) or 0

    sc.frame_set(F0)
    rep = dict(
        rig=rig.name, rigmap=m["name"], frames=[F0, F1], channels=nch, face_channels=face_n,
        removed_layers=removed, base=(base_act.name if base_act else None),
        seconds=round(time.time() - t0, 2), events=len(res["events"]),
        locomotion_frames=int((S["loco"] > 0.5).sum()), notes=notes + S["notes"],
    )
    report("Autonomic: %s on %s (%s), frames %d-%d, %d channels, %.1f s" % (
        nla.TRACK, rig.name, m["name"], F0, F1, nch, rep["seconds"]))
    for note in rep["notes"]:
        report("  note: " + note)
    return rep, res


# ------------------------------------------------------------------------------------------------ sampling pass
def _sample(rig, m, B, fr, cfg, frames, sc, faces):
    N, pb, M, notes = len(frames), rig.pose.bones, cfg["modules"], []
    st = getattr(rig.data, "autonomic", None)
    prof = core.merge_profile(cfg["profile"])
    ar = np.full(N, float(prof["mood"]["arousal"]))
    va = np.full(N, float(prof["mood"]["valence"]))
    tk = np.zeros(N, dtype=bool)

    mood = cfg.get("mood")
    if mood:
        def interp(lst, d):
            if not lst:
                return np.full(N, d)
            lst = sorted(lst)
            return np.interp(frames, [a for a, _ in lst], [b for _, b in lst])
        ar = interp(mood.get("arousal"), ar[0])
        va = interp(mood.get("valence"), va[0])
        tl_ = sorted(mood.get("talking", []))
        for i, f in enumerate(frames):
            on = [v for a, v in tl_ if a <= f]
            tk[i] = bool(on[-1]) if on else False

    tg = sorted(cfg.get("targets") or [], key=lambda d: d.get("frame", 0))
    if tg:
        ly, lp, lk, ld = np.zeros(N), np.zeros(N), np.zeros(N, dtype=int), np.full(N, 2.5)
    hb = B.get("hips") and pb[B["hips"]]
    head = B.get("head")
    hips_w = np.zeros((N, 3))
    arm_fk = {"l": np.ones(N), "r": np.ones(N)}
    leg_fk = {"l": np.ones(N), "r": np.ones(N)}
    IKF = m.get("ik_fk", {})

    want_contact = M["contact"] and M["arms"]
    contact = {"l": None, "r": None}
    clear = {"l": np.ones(N), "r": np.ones(N)}

    def W_(name, t=0.0):
        b = pb[name]
        return rig.matrix_world @ (b.head + (b.tail - b.head) * t)

    torso_lm = [
        (B.get(r), t, rad)
        for r, t, rad in (("chest", 0.0, 0.20), ("chest", 0.8, 0.18), ("spine", 0.5, 0.15), ("hips_rot", 0.5, 0.17),
                          ("thigh_l", 0.35, 0.11), ("thigh_r", 0.35, 0.11), ("thigh_l", 0.75, 0.09), ("thigh_r", 0.75, 0.09))
        if B.get(r)
    ]
    scale = rig.matrix_world.to_scale()[0]

    LEG = m.get("leg_ik") if m.get("leg_ik_mhx") and M["plant_feet"] else None
    plant = _plant_prepare(rig, LEG) if (LEG and all(n in pb for n in LEG["foot_ik"] + LEG["foot"] + LEG["foot_inv_ik"])) else None

    hidden = [
        o for o in sc.objects
        if o != rig and o.type in ('MESH', 'CURVES', 'CURVE') and not o.hide_viewport
        and not (tg and any(t.get("object") == o.name for t in tg))
    ]
    for o in hidden:
        o.hide_viewport = True
    try:
        for i, f in enumerate(frames):
            sc.frame_set(int(f))
            if st is not None and cfg.get("mood_from_rig") and not mood:
                ar[i], va[i], tk[i] = st.arousal, st.valence, st.talking
            if hb:
                hips_w[i] = (rig.matrix_world @ hb.head)[:]
            for key, (bone, prop, kind) in IKF.items():
                holder = pb[bone] if bone else rig
                if prop in holder.keys():
                    v = float(holder[prop])
                    fkw = v if kind == "fk" else 1.0 - v
                    (arm_fk if key.startswith("arm") else leg_fk)[key[-1]][i] = min(max(fkw, 0.0), 1.0)
            if tg and head:
                _look_frame(rig, B, fr, tg, f, i, ly, lp, lk, ld, sc)
            if want_contact and torso_lm:
                lms = [(W_(b, t), rad * scale) for b, t, rad in torso_lm]
                for sd in "lr":
                    pts = []
                    if B.get("hand_" + sd):
                        pts += [W_(B["hand_" + sd], 0.6), W_(B["hand_" + sd], 1.3)]
                    if B.get("forearm_" + sd):
                        pts.append(W_(B["forearm_" + sd], 0.5))
                    if pts:
                        clear[sd][i] = min((p - q).length - r for p in pts for q, r in lms)
            if plant:
                _plant_sample(rig, plant)
    finally:
        for o in hidden:
            o.hide_viewport = False

    fps = sc.render.fps / sc.render.fps_base
    sp = np.r_[np.linalg.norm(np.diff(hips_w[:, :2], axis=0), axis=1), 0.0] * fps / max(scale, 1e-6)
    k = max(int(0.5 * fps), 1)
    spm = np.convolve(sp, np.ones(k) / k, mode="same")
    loco = np.clip((spm - 0.2) / 0.3, 0, 1)
    loco = core.lowpass(loco, 0.3, 1.0 / fps) if loco.any() else loco
    if loco.max() > 0.5:
        notes.append("the base travels on %d frames: standing behaviour faded there" % int((loco > 0.5).sum()))

    if want_contact:
        r_ = np.ones(max(int(0.3 * fps), 1))
        r_ /= r_.sum()
        for sd in "lr":
            x = np.clip(clear[sd] / (0.04 * scale), 0, 1)
            mm = x * x * (3.0 - 2.0 * x)
            contact[sd] = np.convolve(np.pad(mm, len(r_) // 2, mode="edge"), r_, mode="valid")[:N]
            if mm.min() < 0.5:
                notes.append("%s hand touches the body on %d frames: arm drift held there" % (
                    "left" if sd == "l" else "right", int((mm < 0.5).sum())))

    # Face yield: leave base-animated channels (and their L/R pairs) to the base animation
    yld = {}
    ker = np.ones(max(int(0.3 * fps), 1))
    ker /= ker.sum()
    for ch, lst in faces.items():
        for kind, owner, name, _ in lst:
            idb = rig if kind == "prop" else owner.data.shape_keys
            path = '["%s"]' % name if kind == "prop" else 'key_blocks["%s"].value' % name
            vals = nla.base_values(idb, path, frames)
            if vals is None or np.abs(vals).max() < 1e-3:
                continue
            yv = np.clip(np.convolve((np.abs(vals) > 0.01).astype(float), ker, mode="same") * 3.0, 0, 1)
            if "blink" in name.lower():
                yv = np.ones(N) if (np.abs(vals) > 0.01).any() else yv
            yld[(kind, owner.name, name)] = yv

    pairs = {}
    for ch, lst in faces.items():
        base_ch = ch.replace("Left", "").replace("Right", "")
        for kind, owner, name, _ in lst:
            pairs.setdefault(base_ch, []).append((kind, owner.name, name))
    for grp in pairs.values():
        ys = [yld[k] for k in grp if k in yld]
        if ys:
            u = np.max(np.stack(ys), 0)
            for k in grp:
                yld[k] = u
    if yld:
        notes.append("face channels animated by the base were left to it: " + ", ".join(sorted({n for _, _, n in yld}))[:300])

    for sd in "lr":
        if arm_fk[sd].min() < 0.5 and B.get("hand_ik_" + sd) is None:
            notes.append("%s arm is in IK: FK arm drift has no effect there" % ("left" if sd == "l" else "right"))

    return {
        "arousal": ar, "valence": va, "talking": tk, "loco": loco,
        "arm_fk": arm_fk, "leg_fk": leg_fk, "contact": contact,
        "yield": yld, "plant": plant, "look": (ly, lp, lk, ld) if tg else None,
        "notes": notes,
    }


def _look_frame(rig, B, fr, tg, f, i, ly, lp, lk, ld, sc):
    cur = next((t for t in reversed(tg) if t.get("frame", 0) <= f), tg[0])
    kind = cur.get("kind", "object")
    if kind == "wander":
        lk[i], ly[i], lp[i] = 1, 0.0, 0.0
        return
    if kind == "ahead":
        lk[i], ly[i], lp[i] = 0, 0.0, 0.0
        return
    if kind == "angles":
        lk[i], ly[i], lp[i], ld[i] = 0, float(cur.get("yaw", 0)), float(cur.get("pitch", 0)), float(cur.get("distance", 2.5))
        return
    obj = sc.camera if kind == "camera" else bpy.data.objects.get(cur.get("object") or "")
    if obj is None:
        lk[i] = 1
        return
    if cur.get("bone") and obj.type == 'ARMATURE' and cur["bone"] in obj.pose.bones:
        p = obj.matrix_world @ obj.pose.bones[cur["bone"]].head
    else:
        p = obj.matrix_world.translation
    hb = rig.pose.bones[B["head"]]
    Mh = rig.matrix_world @ hb.matrix
    R3 = Mh.to_3x3().normalized()
    Rr = R.bone_rest_rot(rig, B["head"]).transposed()
    fw = (R3 @ (Rr @ fr.fwd)).normalized()
    up = (R3 @ (Rr @ fr.up)).normalized()
    lf = (R3 @ (Rr @ fr.left)).normalized()
    hw = fr.height * rig.matrix_world.to_scale()[0] / 1.7
    eye = Mh.translation + up * (0.07 * hw) + fw * (0.08 * hw)
    d = p - eye
    dist = d.length
    d.normalize()
    ly[i] = max(-70.0, min(70.0, math.degrees(math.atan2(d.dot(lf), d.dot(fw)))))
    lp[i] = max(-40.0, min(40.0, math.degrees(math.atan2(-d.dot(up), math.hypot(d.dot(lf), d.dot(fw))))))
    ld[i] = max(0.15, dist)
    lk[i] = 0


def _switch_on(rig, m, key, side_index):
    names = m.get("switch_props", {}).get(key)
    if not names:
        return None
    n = names[side_index]
    return bool(float(rig.get(n, 0.0)) > 0.5) if n in rig.keys() else None


def _write_fingers(W, rig, m, B, res, N):
    fc_on = _switch_on(rig, m, "finger_control", 0)
    if m.get("finger_controls") and fc_on is not False:
        gain = float(m["finger_controls"].get("gain", 1.0))
        for sd in "lr":
            for role, key in (("finger_ctrl_" + sd, "index"), ("thumb_ctrl_" + sd, "thumb")):
                b = B.get(role)
                if not b:
                    continue
                v = res["fingers"][sd][key] if key == "thumb" else np.mean(
                    [res["fingers"][sd][k] for k in ("index", "middle", "ring", "pinky")], axis=0)
                ax = rig.data.bones[b].matrix_local.to_3x3() @ Vector((1, 0, 0))
                qs = nla.to_local_quats(nla.compose_quats([(ax, v * gain)], N), R.bone_rest_rot(rig, b))
                nla.write_rotation(W, rig, b, qs)
        return
    for sd in "lr":
        for fn, chain, axes in R.finger_chains(rig, B, sd):
            v = res["fingers"][sd][fn]
            weights = (0.5, 1.0, 0.8) if fn != "thumb" else (0.3, 0.8, 1.0)
            for b, ax, w in zip(chain, axes, weights):
                if ax is None:
                    continue
                qs = nla.to_local_quats(nla.compose_quats([(ax, v * w)], N), R.bone_rest_rot(rig, b))
                nla.write_rotation(W, rig, b, qs)


def _write_eyes(W, rig, m, B, fr, res, S, N, faces, cfg, notes):
    ey, ep, focus, M = res["eyes"]["yaw"], res["eyes"]["pitch"], res["focus"], cfg["modules"]
    if not M["eyes"]:
        ey, ep = ey * 0.0, ep * 0.0
    ws = rig.matrix_world.to_scale()[0]
    half = 0.031 * fr.height / 1.7
    focus_arm = np.maximum(focus, 0.1) / max(ws, 1e-9)
    verge = np.degrees(np.arctan(half / focus_arm)) if M["vergence"] else np.zeros(N)
    fi = res.get("fade_in_mask")
    if fi is not None:
        verge = verge * fi
    mode = m.get("eyes", "bones")

    if any("eyelook" in k[2].lower() for k in S["yield"]):
        notes.append("the base animation moves the eyes (eye-look channels keyed): Autonomic leaves the eyes alone")
        return

    gz = m.get("switch_props", {}).get("gaze")
    if mode == "target" and gz and B.get("eye_target"):
        for n in gz:
            if n in rig.keys():
                b = nla.base_values(rig, '["%s"]' % n, W.frames)
                cur = b if b is not None else np.full(N, float(rig[n]))
                W.add('["%s"]' % n, 0, 1.0 - cur, smooth=False)

    if mode == "target" and B.get("eye_target"):
        tb = rig.data.bones[B["eye_target"]]
        el, er = B.get("eye_l"), B.get("eye_r")
        mid = ((rig.data.bones[el].head_local + rig.data.bones[er].head_local) * 0.5
               if (el and er) else rig.data.bones[B["head"]].head_local + fr.up * 0.08 + fr.fwd * 0.08)
        dist = max((tb.head_local - mid).dot(fr.fwd), 0.05)
        off = np.stack([dist * np.tan(np.radians(ey)), np.zeros(N), -dist * np.tan(np.radians(ep))], 1)
        v = np.array([fr.vec(x, 0.0, z)[:] for x, _, z in off])
        nla.write_location(W, rig, B["eye_target"], v, R.bone_rest_rot(rig, B["eye_target"]))
        for sd, sg in (("l", -1.0), ("r", 1.0)):
            b = B.get("eye_target_" + sd)
            if b and M["vergence"]:
                conv = half * dist / focus_arm * sg
                nla.write_location(W, rig, b, np.array([fr.vec(c, 0, 0)[:] for c in conv]), R.bone_rest_rot(rig, b))
        return

    if mode == "bones" and B.get("eye_l") and B.get("eye_r"):
        for sd, sg in (("l", -1.0), ("r", 1.0)):
            b = B["eye_" + sd]
            qs = nla.to_local_quats(nla.compose_quats([(fr.up, ey + sg * verge), (fr.left, ep)], N), R.bone_rest_rot(rig, b))
            nla.write_rotation(W, rig, b, qs)
        return

    got = False
    for sd, S_ in (("l", "Left"), ("r", "Right")):
        yaw = ey + (-1.0 if sd == "l" else 1.0) * verge
        outward = yaw if sd == "l" else -yaw
        for ch, v in (
            ("eyeLookOut" + S_, np.clip(outward / 30.0, 0, 1)),
            ("eyeLookIn" + S_, np.clip(-outward / 30.0, 0, 1)),
            ("eyeLookDown" + S_, np.clip(ep / 25.0, 0, 1)),
            ("eyeLookUp" + S_, np.clip(-ep / 25.0, 0, 1)),
        ):
            for kind, _, _, _ in faces.get(ch, []):
                if kind == "key":
                    res["face"][ch] = v
                    got = True
    if not got:
        notes.append("no eye bones, eye target or eyeLook shape keys found: eyes not driven")


def _plant_prepare(rig, LEG):
    P = {"LEG": LEG, "samp": {n: [] for n in LEG["foot_ik"] + LEG["thigh_ik"] + LEG["shin_ik"]}, "saved": {}}
    for k in LEG.get("ik_props", []) + LEG.get("stretch_props", []):
        if k in rig.keys():
            P["saved"][k] = rig[k]
            rig[k] = 0.0
    return P


def _plant_sample(rig, P):
    pb, L = rig.pose.bones, P["LEG"]
    for fik, foot, finv, tik, tfk, sik, sfk in zip(
        L["foot_ik"], L["foot"], L["foot_inv_ik"], L["thigh_ik"], L["thigh_fk"], L["shin_ik"], L["shin_fk"]
    ):
        bik, bft, binv = pb[fik], pb[foot], pb[finv]
        par = bik.parent
        pose = bft.matrix @ binv.bone.matrix_local.inverted() @ bik.bone.matrix_local
        basis = bik.bone.matrix_local.inverted() @ (par.bone.matrix_local @ par.matrix.inverted() @ pose if par else pose)
        P["samp"][fik].append(basis.copy())
        P["samp"][tik].append(pb[tfk].matrix_basis.copy())
        P["samp"][sik].append(pb[sfk].matrix_basis.copy())


def _write_plant(W, rig, P, frames):
    pb, L, N = rig.pose.bones, P["LEG"], len(frames)
    for n, mats in P["samp"].items():
        if not mats:
            continue
        b = pb[n]
        locs = np.array([mm.to_translation()[:] for mm in mats])
        for k in range(3):
            W.add('pose.bones["%s"].location' % n, k, locs[:, k], smooth=False)
        if b.rotation_mode == 'QUATERNION':
            q = np.array([mm.to_quaternion()[:] for mm in mats])
            for k in range(4):
                W.add('pose.bones["%s"].rotation_quaternion' % n, k, q[:, k], smooth=False)
        else:
            e = np.array([mm.to_euler(b.rotation_mode)[:] for mm in mats])
            for k in range(3):
                W.add('pose.bones["%s"].rotation_euler' % n, k, e[:, k], smooth=False)
    for k, v0 in P["saved"].items():
        rig[k] = v0
        target = 1.0 if k in L.get("ik_props", []) else 0.0
        b = nla.base_values(rig, '["%s"]' % k, frames)
        W.add('["%s"]' % k, 0, target - (b if b is not None else np.full(N, float(v0))), smooth=False)
