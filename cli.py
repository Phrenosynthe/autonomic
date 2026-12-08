# SPDX-License-Identifier: GPL-3.0-or-later
# Command-line / agent entry point for Autonomic:
#   blender -b shot.blend --python-expr "import bl_ext.user_default.autonomic.cli as c; c.main()" -- \
#     rig=<Armature> [out=<file.blend>] [preset=neutral|calm|listener|nervous|hostile|cheerful|tired] \
#     [profile=<char.json>] [rigmap=AUTO|<name>|<path.json>] [start=F0] [end=F1] [seed=N] [influence=1.0] \
#     [look=<f>:<obj>[:<bone>],<f>:camera,<f>:wander,<f>:ahead,<f>:angles:<yaw>:<pitch>] \
#     [talk=<f0>-<f1>,...] [arousal=<f>:<v>,...] [valence=<f>:<v>,...] \
#     [off=face,blinks,fingers,...] [set=<json overrides>]
import json
import os
import sys
import bpy
from . import bake as BK, props as PR


def _pairs(s):
    return [tuple(x.split(":")) for x in s.split(",") if x]


def main(argv=None):
    argv = argv if argv is not None else (sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    kv = dict(a.split("=", 1) for a in argv if "=" in a)
    rig = bpy.data.objects[kv["rig"]]
    prof = {}
    if "preset" in kv:
        with open(os.path.join(PR.PRESET_DIR, kv["preset"] + ".json")) as fh:
            prof = json.load(fh)
    if "profile" in kv:
        with open(kv["profile"]) as fh:
            prof = json.load(fh)
    if "set" in kv:
        for k, v in json.loads(kv["set"]).items():
            if isinstance(v, dict):
                prof.setdefault(k, {}).update(v)
            else:
                prof[k] = v
    if "seed" in kv:
        prof["seed"] = int(kv["seed"])

    tg = []
    for p in _pairs(kv.get("look", "")):
        f, k = int(p[0]), p[1].lower()
        if k in ("camera", "wander", "ahead"):
            tg.append({"frame": f, "kind": k})
        elif k == "angles":
            tg.append({"frame": f, "kind": "angles", "yaw": float(p[2]), "pitch": float(p[3]) if len(p) > 3 else 0.0})
        else:
            tg.append({"frame": f, "kind": "object", "object": p[1], "bone": p[2] if len(p) > 2 else ""})

    mood = None
    if any(k in kv for k in ("talk", "arousal", "valence")):
        talk = []
        for seg in [x for x in kv.get("talk", "").split(",") if x]:
            a, b = seg.split("-")
            talk += [(int(a), 1), (int(b), 0)]
        mood = {
            "talking": talk,
            "arousal": [(int(a), float(b)) for a, b in _pairs(kv.get("arousal", ""))],
            "valence": [(int(a), float(b)) for a, b in _pairs(kv.get("valence", ""))],
        }

    cfg = {
        "rigmap": kv.get("rigmap", "AUTO"),
        "profile": prof,
        "targets": tg,
        "mood": mood,
        "influence": float(kv.get("influence", 1.0)),
        "frame_start": int(kv["start"]) if "start" in kv else None,
        "frame_end": int(kv["end"]) if "end" in kv else None,
        "modules": {m: False for m in kv.get("off", "").split(",") if m},
    }
    rep, _ = BK.bake(rig, cfg)

    print("AUTONOMIC_REPORT " + json.dumps(rep), flush=True)
    out = kv.get("out", bpy.data.filepath)
    if out:
        bpy.ops.wm.save_as_mainfile(filepath=out)
    return rep
