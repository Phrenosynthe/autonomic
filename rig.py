# SPDX-License-Identifier: GPL-3.0-or-later
# Rig maps, rig detection, soft-bone discovery, and the character rest frame.
# Rotation axes are worked out from each rig's rest pose, so bone rolls, Y-up imports,
# centimetre scales, and Euler orders work automatically.
import json
import os
import re
import bpy
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
MAP_DIR = os.path.join(HERE, "rigmaps")

ARKIT = [
    "eyeBlinkLeft", "eyeLookDownLeft", "eyeLookInLeft", "eyeLookOutLeft", "eyeLookUpLeft",
    "eyeSquintLeft", "eyeWideLeft", "eyeBlinkRight", "eyeLookDownRight", "eyeLookInRight",
    "eyeLookOutRight", "eyeLookUpRight", "eyeSquintRight", "eyeWideRight",
    "jawForward", "jawLeft", "jawRight", "jawOpen", "mouthClose", "mouthFunnel",
    "mouthPucker", "mouthLeft", "mouthRight", "mouthSmileLeft", "mouthSmileRight",
    "mouthFrownLeft", "mouthFrownRight", "mouthDimpleLeft", "mouthDimpleRight",
    "mouthStretchLeft", "mouthStretchRight", "mouthRollLower", "mouthRollUpper",
    "mouthShrugLower", "mouthShrugUpper", "mouthPressLeft", "mouthPressRight",
    "mouthLowerDownLeft", "mouthLowerDownRight", "mouthUpperUpLeft", "mouthUpperUpRight",
    "browDownLeft", "browDownRight", "browInnerUp", "browOuterUpLeft", "browOuterUpRight",
    "cheekPuff", "cheekSquintLeft", "cheekSquintRight", "noseSneerLeft", "noseSneerRight",
    "tongueOut",
]
EXTRA_FACE = ["nasalFlare", "neckSwallow", "breathChest", "breathBelly"]


def norm_name(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def list_maps():
    out = []
    for fn in sorted(os.listdir(MAP_DIR)):
        if fn.endswith(".json"):
            with open(os.path.join(MAP_DIR, fn)) as fh:
                out.append(json.load(fh))
    return out


def load_map(name_or_path):
    p = name_or_path if name_or_path.endswith(".json") else os.path.join(MAP_DIR, name_or_path + ".json")
    with open(p) as fh:
        return json.load(fh)


def mixamo_prefix(rig):
    for b in rig.data.bones:
        m = re.match(r"^(.*?)Hips$", b.name)
        if m and (m.group(1) + "Spine") in rig.data.bones:
            return m.group(1)
    return None


def score_map(rig, m):
    """Fraction of required bones present (with prefix rule), lightly weighted by detect_props."""
    pre = (mixamo_prefix(rig) or "") if m.get("prefix") == "mixamo" else ""
    req = m.get("detect", {}).get("bones", [])
    if not req:
        return 0.0
    have = sum(1 for n in req if (pre + n) in rig.data.bones)
    s = have / len(req)
    for k in m.get("detect", {}).get("props", []) + m.get("detect_props", []):
        if not any(key.startswith(k) for key in rig.keys()):
            s *= 0.97
    return s


def detect(rig):
    """Best rig map for an armature, or None."""
    best = (0.0, None)
    for m in list_maps():
        s = score_map(rig, m)
        if s > best[0]:
            best = (s, m)
    return best[1] if best[0] >= 0.85 else None


def resolve_map(rig, rigmap="AUTO"):
    if rigmap not in (None, "", "AUTO"):
        return load_map(rigmap)
    return detect(rig)


def resolve_bones(rig, m):
    """role -> pose bone name, with prefixes and '|' fallbacks."""
    pre = (mixamo_prefix(rig) or "") if m.get("prefix") == "mixamo" else ""
    out = {}
    for role, spec in m.get("bones", {}).items():
        for cand in spec.split("|"):
            if (pre + cand) in rig.pose.bones:
                out[role] = pre + cand
                break
    return out


def rig_meshes(rig):
    """All mesh objects deformed by or parented to `rig`, largest vertex count first."""
    ms = [
        o for o in bpy.data.objects
        if o.type == 'MESH' and (
            o.parent == rig or any(md.type == 'ARMATURE' and md.object == rig for md in o.modifiers)
        )
    ]
    ms.sort(key=lambda o: len(o.data.vertices), reverse=True)
    return ms


def find_body_mesh(rig, name=""):
    """Locate the primary character skin mesh for `rig`."""
    if name:
        ob = bpy.data.objects.get(name)
        if ob is not None and ob.type == 'MESH':
            return ob
    ms = rig_meshes(rig)
    # Prefer the first rendered mesh
    for o in ms:
        if not o.hide_render:
            return o
    return ms[0] if ms else None


# ------------------------------------------------------------------------------------------------ character frame
class Frame:
    """Character-space rest axes in ARMATURE space: up = hips->head, left = right->left shoulder,
    forward = left x up. Every rotation from core.py is expressed about these."""

    def __init__(self, rig, bones):
        db = rig.data.bones

        def P(role, tail=False):
            n = bones.get(role)
            if not n:
                return None
            b = db[n]
            return (b.tail_local if tail else b.head_local).copy()

        hips = P("hips_rot") or P("hips")
        head = P("head")
        up = (head - hips).normalized() if hips and head else Vector((0, 0, 1))
        la = P("upper_arm_l") or P("shoulder_l")
        ra = P("upper_arm_r") or P("shoulder_r")
        left = (la - ra) if la and ra else Vector((1, 0, 0))
        left = (left - up * left.dot(up)).normalized()
        self.up, self.left = up, left
        self.fwd = left.cross(up).normalized()
        hs = [b.head_local.dot(up) for b in db] + [b.tail_local.dot(up) for b in db]
        self.height = (max(hs) - min(hs)) if hs else 1.7

    def axis(self, name):
        return {"pitch": self.left, "yaw": self.up, "roll": self.fwd}[name]

    def vec(self, x, y, z):
        """Character-frame offset (x left, y back, z up) -> armature-space Vector."""
        return self.left * x - self.fwd * y + self.up * z


def bone_rest_rot(rig, name):
    return rig.data.bones[name].matrix_local.to_3x3()


def bone_dir(rig, name):
    b = rig.data.bones[name]
    return (b.tail_local - b.head_local).normalized()


def limb_axes(rig, frame, bones, side):
    """Bone-relative rotation axes (armature space) for one arm/shoulder chain."""
    out = {}
    o = frame.left if side == "l" else -frame.left

    def k_for(role, motion):
        n = bones.get(role)
        if not n:
            return None
        d = bone_dir(rig, n)
        k = d.cross(motion)
        return k.normalized() if k.length > 1e-4 else None

    out["shoulder_%s.lift" % side] = k_for("shoulder_" + side, frame.up)
    out["shoulder_%s.back" % side] = k_for("shoulder_" + side, -frame.fwd)
    out["upper_arm_%s.swing" % side] = k_for("upper_arm_" + side, frame.fwd)
    out["upper_arm_%s.out" % side] = k_for("upper_arm_" + side, o)
    out["forearm_%s.bend" % side] = k_for("forearm_" + side, frame.fwd)
    out["hand_%s.bend" % side] = k_for("hand_" + side, frame.fwd)
    out["hand_%s.side" % side] = k_for("hand_" + side, o)
    return {k: v for k, v in out.items() if v is not None}


def palm_normal(rig, bones, side):
    """Armature-space palm normal (sign chosen so thumb lies on the palm side)."""
    db = rig.data.bones
    try:
        hand = db[bones["hand_" + side]]
        ix = db[bones["index1_" + side]]
        pk = db[bones["pinky1_" + side]]
    except KeyError:
        return None
    d = (((ix.head_local + pk.head_local) * 0.5) - hand.head_local).normalized()
    across = (pk.head_local - ix.head_local).normalized()
    n = d.cross(across).normalized()
    th = bones.get("thumb3_" + side) or bones.get("thumb2_" + side) or bones.get("thumb1_" + side)
    if th:
        t = db[th].tail_local - hand.head_local
        if t.dot(n) < 0:
            n = -n
    return n


def finger_chains(rig, bones, side):
    """[(finger, [bone names 1..3], [curl axes in armature space])]"""
    n = palm_normal(rig, bones, side)
    out = []
    if n is None:
        return out
    db = rig.data.bones
    ix = db[bones["index1_" + side]].head_local
    pk = db[bones["pinky1_" + side]].head_local
    for fn in ("thumb", "index", "middle", "ring", "pinky"):
        chain = [bones.get("%s%d_%s" % (fn, k, side)) for k in (1, 2, 3)]
        chain = [c for c in chain if c]
        if not chain:
            continue
        axes = []
        for c in chain:
            d = bone_dir(rig, c)
            motion = n if fn != "thumb" else ((pk - ix).normalized() + n * 0.6).normalized()
            k = d.cross(motion)
            axes.append(k.normalized() if k.length > 1e-4 else None)
        out.append((fn, chain, axes))
    return out


def face_targets(rig, m):
    """ARKit channel -> list of (kind, owner, name, gain): 'prop' on rig or 'key' on mesh."""
    out = {}
    for ch, tgts in m.get("face", {}).items():
        if not tgts:
            continue
        if isinstance(tgts, str):
            entries = [(tgts, 1.0)]
        elif isinstance(tgts, list) and isinstance(tgts[0], list):
            entries = [(t[0], t[1]) if len(t) > 1 else (t[0], 1.0) for t in tgts if t]
        elif isinstance(tgts, list):
            entries = [(tgts[0], tgts[1] if len(tgts) > 1 else 1.0)]
        else:
            continue
        for name, gain in entries:
            if isinstance(name, str) and name.startswith("prop:") and name[5:] in rig.keys():
                out.setdefault(ch, []).append(("prop", rig, name[5:], float(gain)))

    alias = {norm_name(c): c for c in ARKIT + EXTRA_FACE}
    for k, v in m.get("shape_key_aliases", {}).items():
        alias[norm_name(k)] = v

    def _match_alias(raw_name):
        nm = norm_name(raw_name)
        for suf in ("div2", "hd2"):
            if nm.endswith(suf) and len(nm) > len(suf):
                nm = nm[:-len(suf)]
        for pre in ("facsbs", "facsctrl", "facs", "ectrlv", "blendshape", "bs", "arkit"):
            if nm.startswith(pre) and nm[len(pre):] in alias:
                return alias[nm[len(pre):]]
        return alias.get(nm)

    # Fallback: discover matching FACS custom properties on the rig (e.g. unconverted G9 with FACS props)
    for k in rig.keys():
        if not isinstance(k, str) or k.startswith("_"):
            continue
        ch = _match_alias(k)
        if ch and ch not in out:
            out.setdefault(ch, []).append(("prop", rig, k, 1.0))

    # Discover matching ARKit/FACS shape keys on deformed meshes (only when no rig prop owns that channel)
    for o in rig_meshes(rig):
        if not o.data.shape_keys:
            continue
        for kb in o.data.shape_keys.key_blocks[1:]:
            ch = _match_alias(kb.name)
            if ch and not any(t[0] == "prop" for t in out.get(ch, [])):
                out.setdefault(ch, []).append(("key", o, kb.name, 1.0))
    return out


def describe(rig, rigmap="AUTO"):
    m = resolve_map(rig, rigmap)
    if not m:
        return "no rig map matched (bones not recognised)"
    b = resolve_bones(rig, m)
    f = face_targets(rig, m)
    return "%s: %d body parts, %d face channels" % (m.get("label", m["name"]), len(b), len(f))
