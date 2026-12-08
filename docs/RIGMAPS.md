# Rig maps

A rig map is a JSON file in `rigmaps/` that tells Autonomic which bones and controls on a rig play which part. It does not
list rotation axes: those come from the rig's rest pose (the character frame: up from the hips to the head, left from the
right shoulder to the left one, forward from the two), so bone rolls, Y-up imports and scale never need configuring.

To support a new rig, copy the closest map, rename it, and edit the bone names. Autonomic picks the map whose `detect`
bones best match the rig (at least 85 % of them present); you can also pick one by hand in the panel.

```json
{
 "name": "my_rig", "label": "My studio rig",
 "detect": {"bones": ["root", "pelvis", "spine_02", "head"]},
 "bones": {
  "hips": "root",            "hips_rot": "pelvis",       "spine": "spine_02",     "chest": "spine_03",
  "neck": "neck",            "head": "head",
  "shoulder_l": "clavicle_l", "upper_arm_l": "upperarm_l", "forearm_l": "lowerarm_l", "hand_l": "hand_l",
  "thigh_l": "thigh_l",       "foot_ik_l": "ik_foot_l",   "hand_ik_l": "ik_hand_l",
  "index1_l": "index_01_l",   "index2_l": "index_02_l",   "index3_l": "index_03_l",
  "eye_l": "eye_l",           "eye_target": "eyes_target", "eye_target_l": "eye_target_l"
 },
 "eyes": "bones",
 "ik_fk": {"arm_l": ["arm_settings_l", "ik_fk", "fk"]},
 "hips_translation": 1.0,
 "steps": true,
 "face": {"eyeBlinkLeft": [["prop:blink_l", 1.0]]}
}
```

| Key | Meaning |
|---|---|
| `bones` | role -> bone name. `a|b` tries `a`, then `b`. Roles: `hips` (moves the whole body), `hips_rot` (pelvis rotation), `spine`, `chest`, `neck`, `head`, and per side (`_l`, `_r`) `shoulder`, `upper_arm`, `forearm`, `hand`, `hand_ik`, `thigh`, `foot_ik`, `eye`, `eye_target`, finger chains `thumb1..3`, `index1..3`, `middle1..3`, `ring1..3`, `pinky1..3`; `eye_target` (both eyes). Missing roles are skipped. |
| `prefix` | `"mixamo"`: bone names carry a prefix such as `mixamorig:` that is detected per file. |
| `eyes` | `"bones"` rotates the eye bones; `"target"` moves the eye target bone (and the per-eye targets for convergence). Without either, ARKit `eyeLook*` shape keys are used. |
| `ik_fk` | limb -> [bone holding the switch ('' for the armature object), property, `"fk"` if 1 means FK or `"ik"` if 1 means IK]. Read per frame at bake time. |
| `hips_translation` | scale on the pelvis offsets (use about 0.25 on rigs with FK-only legs). |
| `steps` | `false` turns stepping in place off (FK-only legs). |
| `face` | ARKit channel -> list of `["prop:<custom property on the armature>", gain]`. Shape keys named after ARKit channels are found automatically on the meshes the armature deforms; list `shape_key_aliases` (`{"MyBlink_L": "eyeBlinkLeft"}`) for other names. |
| `finger_controls`, `switch_props`, `leg_ik`, `leg_ik_mhx` | MHX specifics: one curl control per hand, the gaze and finger-control switches, and the planted-leg setup. |

Face channels Autonomic writes: eyeBlink, eyeSquint, eyeWide (Left/Right), browInnerUp, browDown, browOuterUp (L/R),
cheekSquint (L/R), mouthSmile, mouthFrown, mouthPress, mouthStretch, noseSneer (L/R), mouthPucker, mouthRollLower,
jawOpen (breathing only, never while talking), eyeLookIn/Out/Up/Down (shape-key eyes only), plus `nasalFlare`,
`neckSwallow`, `breathChest` and `breathBelly` when the rig has something to put them on.
