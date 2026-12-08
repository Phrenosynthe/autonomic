# SPDX-License-Identifier: GPL-3.0-or-later
# Settings stored on the armature DATA (Armature > Autonomic), so keyframes on mood and talking
# live on the armature datablock and never mix with object pose animation.
import json
import os
import bpy
from bpy.props import (
    BoolProperty, CollectionProperty, EnumProperty, FloatProperty,
    IntProperty, PointerProperty, StringProperty,
)
from . import nla, rig as R

PRESET_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "presets")


def preset_items(self, context):
    items = []
    for fn in sorted(os.listdir(PRESET_DIR)):
        if fn.endswith(".json"):
            try:
                with open(os.path.join(PRESET_DIR, fn)) as fh:
                    d = json.load(fh)
                items.append((fn[:-5], d.get("label", fn[:-5]), d.get("description", "")))
            except Exception:
                pass
    return items or [("neutral", "Neutral", "")]


def rigmap_items(self, context):
    items = [("AUTO", "Auto-detect", "Pick the rig map from the bone names")]
    for m in R.list_maps():
        items.append((m["name"], m.get("label", m["name"]), m.get("notes", "")[:250]))
    return items


class AUTONOMIC_Target(bpy.types.PropertyGroup):
    frame: IntProperty(name="From frame", default=1, description="Character looks here from this frame until the next target")
    kind: EnumProperty(
        name="Look at",
        items=[
            ("OBJECT", "Object / bone", "Object or bone of another armature; followed every frame"),
            ("CAMERA", "Camera", "Scene camera"),
            ("ANGLES", "Direction", "Fixed yaw/pitch direction relative to base head"),
            ("AHEAD", "Ahead", "Keep base animation head direction"),
            ("WANDER", "Wander", "Attention drifts between spontaneous points"),
        ],
        default="OBJECT",
    )
    object: PointerProperty(name="Object", type=bpy.types.Object)
    bone: StringProperty(name="Bone", description="Bone name when target object is an armature")
    yaw: FloatProperty(name="Yaw", default=0.0, min=-70, max=70, description="Degrees left (+) or right (-)")
    pitch: FloatProperty(name="Pitch", default=0.0, min=-40, max=40, description="Degrees down (+) or up (-)")
    distance: FloatProperty(name="Distance", default=2.5, min=0.15, max=50, unit='LENGTH', description="Focus distance for vergence")


def layer_owners(arm):
    """Armature objects using this armature data + shape-key datablocks of meshes they deform."""
    rigs = [o for o in bpy.data.objects if o.type == 'ARMATURE' and o.data == arm]
    keys = {
        o.data.shape_keys
        for o in bpy.data.objects
        if o.type == 'MESH' and o.data.shape_keys and any(
            o.parent == r or any(md.type == 'ARMATURE' and md.object == r for md in o.modifiers)
            for r in rigs
        )
    }
    return rigs + list(keys)


def _layer_tracks(arm):
    for idb in layer_owners(arm):
        ad = idb.animation_data
        if ad:
            for tr in ad.nla_tracks:
                if tr.name == nla.TRACK:
                    yield tr


def _upd_influence(self, context):
    for tr in _layer_tracks(self.id_data):
        for st in tr.strips:
            nla.set_influence(st, self.influence)


def _upd_mute(self, context):
    for tr in _layer_tracks(self.id_data):
        tr.mute = self.mute
    if self.mute:
        for idb in layer_owners(self.id_data):
            nla.restore_static(idb)


def F(name, default, lo, hi, desc, **kw):
    return FloatProperty(name=name, default=default, min=lo, max=hi, description=desc, **kw)


class AUTONOMIC_Settings(bpy.types.PropertyGroup):
    rigmap: EnumProperty(name="Rig map", items=rigmap_items)
    preset: EnumProperty(name="Character", items=preset_items)

    # Time range
    use_scene_range: BoolProperty(name="Scene range", default=True)
    frame_start: IntProperty(name="Start", default=1)
    frame_end: IntProperty(name="End", default=250)

    # Mood & talking (keyable)
    arousal: F("Arousal", 0.3, 0, 1, "Calm (0) to agitated/excited (1)", options={'ANIMATABLE'})
    valence: F("Valence", 0.5, 0, 1, "Unhappy (0) to happy (1)", options={'ANIMATABLE'})
    talking: BoolProperty(name="Talking", default=False, options={'ANIMATABLE'}, description="Key on while character speaks")

    # Personality & habits (neutral 0.0 default head tilt so frame 1 never pops away from base pose)
    extraversion: F("Extraversion", 0.5, 0, 1, "Expressiveness of face and talking gestures")
    stability: F("Stability", 0.6, 0, 1, "Restless (0) to composed (1)")
    head_roll: F("Head tilt habit", 0.0, -8, 8, "Resting head tilt in degrees (+ right)")
    head_pitch: F("Head nod habit", 0.0, -8, 8, "Resting chin down (+) or up (-) in degrees")
    smile_side: EnumProperty(name="Smile side", items=[("L", "Left", ""), ("R", "Right", "")], default="L")
    weight_side: EnumProperty(name="Weight side", items=[("1", "Left", ""), ("-1", "Right", "")], default="1")

    # Amounts & rhythms
    ambient: F("Ambient motion", 0.8, 0, 2, "Size and frequency of incidental body movement")
    s_head: F("Head", 1.0, 0, 2, "Head and neck movement")
    s_eyes: F("Eyes", 1.0, 0, 2, "Saccades and glances")
    s_body: F("Body", 1.0, 0, 2, "Pelvis, spine and shoulders")
    s_breath: F("Breathing", 1.0, 0, 2, "Breathing depth")
    s_face: F("Face", 1.0, 0, 2, "Resting expressions, brows, mouth")
    s_blink: F("Blinks", 1.0, 0, 2, "Blink rate")
    s_talk: F("Talking", 1.0, 0, 2, "Beat nods and flickers while talking")
    s_tics: F("Tics", 1.0, 0, 3, "Small facial twitches")
    s_arms: F("Arms", 1.0, 0, 2, "Arm and wrist drift, fidgets")
    s_fingers: F("Fingers", 1.0, 0, 2, "Resting finger curl and drift")
    breath_bpm: F("Breaths/min", 0.0, 0, 40, "0 = from arousal (12 to 24)")
    breath_sigh: F("Sighs", 0.04, 0, 0.5, "Chance per breath of a sigh when idle")
    blink_rate: F("Blinks/min", 0.0, 0, 40, "0 = from mood and talking")
    wander: F("Gaze wander", 0.3, 0, 1, "How far attention drifts when untargeted")
    eye_range: F("Eye range", 1.0, 0.3, 2, "How far eyes go before head follows")
    micro_gain: F("Microsaccades", 1.0, 0, 3, "Fixational eye movement (0 = off)")

    # Modules
    m_body: BoolProperty(name="Body", default=True)
    m_breathing: BoolProperty(name="Breathing", default=True)
    m_head: BoolProperty(name="Head", default=True)
    m_eyes: BoolProperty(name="Eyes", default=True)
    m_blinks: BoolProperty(name="Blinks", default=True)
    m_face: BoolProperty(name="Face", default=True)
    m_arms: BoolProperty(name="Arms", default=True)
    m_fingers: BoolProperty(name="Fingers", default=True)
    m_steps: BoolProperty(name="Steps", default=True)
    m_vergence: BoolProperty(name="Vergence", default=True)
    m_plant: BoolProperty(name="Plant feet", default=True)
    m_contact: BoolProperty(name="Hand contact", default=True)
    m_loco: BoolProperty(name="Fade while walking", default=True)
    m_yield: BoolProperty(name="Yield face to base", default=True)

    # Output
    seed: IntProperty(name="Seed", default=7, min=0)
    fade_in: F("Ease-in (s)", 0.40, 0.0, 2.0, "Smooth ease-in duration from base pose at frame 1 (0 = instant)")
    influence: F("Influence", 1.0, 0, 1, "Live strength of baked Autonomic layer", update=_upd_influence)
    smooth: F("Smoothing", 0.8, 0, 3, "Gaussian smoothing in frames")
    mute: BoolProperty(name="Mute layer", default=False, update=_upd_mute)
    targets: CollectionProperty(type=AUTONOMIC_Target)
    target_index: IntProperty(default=0)
    last_report: StringProperty(default="")


def to_profile(st):
    return {
        "name": st.preset,
        "seed": st.seed,
        "fade_in": st.fade_in,
        "personality": {"extraversion": st.extraversion, "stability": st.stability},
        "mood": {"arousal": st.arousal, "valence": st.valence},
        "scale": {
            "head": st.s_head, "eyes": st.s_eyes, "body": st.s_body, "breath": st.s_breath,
            "face": st.s_face, "blink": st.s_blink, "talk": st.s_talk, "tics": st.s_tics,
            "arms": st.s_arms, "fingers": st.s_fingers,
        },
        "ambient": st.ambient,
        "habit": {
            "head_roll": st.head_roll, "head_pitch": st.head_pitch,
            "smile_side": st.smile_side, "weight_side": int(st.weight_side),
        },
        "breath": {"bpm": st.breath_bpm, "sigh": st.breath_sigh},
        "gaze": {"wander": st.wander, "eye_range": st.eye_range},
        "blink": {"rate": st.blink_rate},
        "micro": {"enable": st.micro_gain > 0, "gain": st.micro_gain},
    }


def from_profile(st, P):
    g = lambda d, k, dflt=None: (P.get(d, {}) or {}).get(k, dflt)

    def s(attr, val):
        if val is not None:
            setattr(st, attr, val)

    s("extraversion", g("personality", "extraversion"))
    s("stability", g("personality", "stability"))
    s("arousal", g("mood", "arousal"))
    s("valence", g("mood", "valence"))
    for k in ("head", "eyes", "body", "breath", "face", "blink", "talk", "tics", "arms", "fingers"):
        s("s_" + k, g("scale", k, 1.0))
    s("ambient", P.get("ambient", 0.8))
    s("fade_in", P.get("fade_in", 0.40))
    s("head_roll", g("habit", "head_roll", 0.0))
    s("head_pitch", g("habit", "head_pitch", 0.0))
    if g("habit", "smile_side") in ("L", "R"):
        st.smile_side = g("habit", "smile_side")
    if g("habit", "weight_side") is not None:
        st.weight_side = "1" if int(g("habit", "weight_side")) >= 0 else "-1"
    s("breath_bpm", g("breath", "bpm", 0.0))
    s("breath_sigh", g("breath", "sigh", 0.04))
    s("wander", g("gaze", "wander", 0.3))
    s("eye_range", g("gaze", "eye_range", 1.0))
    s("blink_rate", g("blink", "rate", 0.0))
    s("micro_gain", g("micro", "gain", 1.0))
    if "seed" in P:
        s("seed", P["seed"])


def to_cfg(st, scene):
    tg = []
    for t in sorted(st.targets, key=lambda x: x.frame):
        d = {"frame": t.frame, "kind": t.kind.lower()}
        if t.kind == "OBJECT":
            if not t.object:
                continue
            d.update(object=t.object.name, bone=t.bone)
        if t.kind == "ANGLES":
            d.update(yaw=t.yaw, pitch=t.pitch, distance=t.distance)
        tg.append(d)
    return {
        "rigmap": st.rigmap,
        "profile": to_profile(st),
        "mood_from_rig": True,
        "targets": tg,
        "influence": st.influence,
        "smooth": st.smooth,
        "frame_start": None if st.use_scene_range else st.frame_start,
        "frame_end": None if st.use_scene_range else st.frame_end,
        "modules": {
            "body": st.m_body, "breathing": st.m_breathing, "head": st.m_head, "eyes": st.m_eyes,
            "blinks": st.m_blinks, "face": st.m_face, "arms": st.m_arms, "fingers": st.m_fingers,
            "steps": st.m_steps, "vergence": st.m_vergence, "plant_feet": st.m_plant,
            "contact": st.m_contact, "locomotion": st.m_loco, "yield_face": st.m_yield,
        },
    }


classes = (AUTONOMIC_Target, AUTONOMIC_Settings)
