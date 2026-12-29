# Autonomic 2.1: involuntary life for character animation

Autonomic is a Blender 5.1+ extension that adds the movement people make without thinking about it: breathing, eyes that lead the head to
what they look at, saccades and microsaccades, blinks, a resting face that is never quite still, small weight shifts, shoulder, arm and
finger drift, and beat nods while talking. Written by Claude (Anthropic), with a review and refactor pass by Gemini 4 Neon (Google),
directed by Phrenosynthe.

It bakes as one additive NLA layer on top of whatever animation the character already has. Mute it or set its influence to 0 and the base
animation comes back exactly.

[![Autonomic showcase: idle life, gaze, talking, a moving look target, keyed animation, and calm vs nervous, each side by side with the same shot without Autonomic](media/autonomic_preview.gif)](media/autonomic_showcase.mp4)

*Preview at double speed. Click it for the full showcase video (24 s, with captions). Left: the same shot without Autonomic.*

**Status: 2.1.** Tested on Rigify, Mixamo-style and Daz Genesis 9 (Diffeomorphic MHX and plain Daz bone names). Genesis 8 has a rig map but
is untested. Read Known concerns below before using it on motion capture.

## In plain language

A character holding still in 3D looks dead, because real people never hold still: they breathe, blink, glance around, shift their weight,
fidget. Autonomic generates that layer for you from a few sliders (mood, how restless, how expressive) and puts it on top of your
animation without touching it. Point the eyes at objects or the camera, mark when the character is talking, and bake.

## Using it with an AI agent

Everything in the panel is also one Python call or one command line (CLI below), so an agent that can run Python inside Blender, for
example Claude through a Blender MCP connector or Claude Code, can set it up from a plain request such as: *"Bake Autonomic on Armature,
nervous preset, looking at the camera from frame 1 and at the Cup from frame 120, talking 30 to 95, then render frames 1 to 200."* Point
the agent at this README and `docs/CAVEATS.md`.

## Install

Blender 5.1 or newer: **Edit > Preferences > Get Extensions > Install from Disk**, then pick the
`autonomic-<version>.zip` from the [Releases page](https://github.com/Phrenosynthe/autonomic/releases).
The panel is in **3D Viewport > Sidebar (N) > Autonomic**.

## Use

1. Select the character's armature. **Check Rig** shows which rig map matched and which face channels were found.
2. Pick a **Character** preset (neutral, calm, listener, nervous, hostile, cheerful, tired) or set Mood, Personality and Amounts yourself.
3. Add **Look Targets** (an object, a bone, the camera, wander, ahead, or fixed angles) from the frames where they start.
4. Key **Talking** on and off where the character speaks (or use the CLI's `talk=`).
5. **Bake Autonomic.** Influence and Mute act live on the baked layer; **Remove Layer** takes it off again.

## Command line

```bash
blender -b shot.blend --python-expr "import bl_ext.user_default.autonomic.cli as c; c.main()" -- \
  rig=Armature preset=nervous look=1:camera,120:Cup,200:wander talk=30-95 arousal=1:0.3,200:0.8 out=shot_alive.blend
```

`off=face,blinks,fingers,...` turns modules off, `set=<json>` overrides any profile value, `influence=` sets the layer's strength, and
`start=`/`end=` the frame range. The bake prints a one-line JSON report (`AUTONOMIC_REPORT ...`).

## What is in the box

| Module | Role |
|---|---|
| `core.py` | The simulation, pure NumPy, no Blender: attention, breathing, eye-head gaze with the vestibulo-ocular reflex, saccades and microsaccades, blinks, resting expressions, tics, talking beats, weight shifts, steps, arms and fingers. Deterministic per seed. |
| `bake.py` | Samples the base animation (walking speed, IK/FK switches, hands touching the body, face channels it already animates) and writes the layer. |
| `nla.py` | The NLA layer itself: Blender 5.1 slotted actions, the base kept in its own track, hand-set values held, vectorised quaternion math. |
| `rig.py` + `rigmaps/` | Rig detection and bone roles for MHX, Rigify, Mixamo and Daz Genesis 8/9 names; ARKit/FACS face channel discovery. |
| `props.py`, `ops.py`, `ui.py`, `cli.py`, `presets/` | Settings stored on the armature, operators, the sidebar panel, the command line, character presets. |

Not included: soft-tissue jiggle (breasts, belly, glutes) and cloth or hair secondary motion. Use Blender's cloth or a dedicated tool.

## Known concerns

- **It adds to motion capture, it does not replace any of it.** Autonomic only fades its standing behaviour while the hips travel faster
  than about 0.3 m/s. A mocap take that already sways, shifts weight or bobs its head gets Autonomic's sway on top, and the two can add up
  to visibly too much (we saw it on several characters in production). On mocap shots, start with Body and Head around 0.3 to 0.5,
  turn Steps off, and raise from there.
- **Head motion can fight a performed head.** Look targets turn the head as well as the eyes. On a take where the actor's head already
  aims somewhere, give Autonomic the same target, lower Head, or leave the targets out.
- **Cameras attached to the head hide it, and fixed cameras show all of it.** A camera parented or constrained to the head bone moves
  with the layer, so the head looks frozen on screen. A camera that holds still shows the whole body sway, which in a tight close-up
  is several centimetres of drift. Frame close-ups with that in mind, or turn Body down for them.
- **Every bake eases in.** The layer starts from zero at the first baked frame and reaches full strength after `Ease-in` (0.4 s by
  default). Shots baked separately and cut together each start with that dead moment. Bake the whole scene once and cut it, or set
  Ease-in to 0 for shots that continue from the previous one.
- **Arms can drift into the body.** Hand contact is detected with spheres around the bones, not the mesh, so on a very broad or very
  slim body the arms can drift into the torso or hold still too early. Lower Arms or turn Hand contact off where it shows.
- **Feet slide a little on FK-only skeletons.** Mixamo and plain Daz skeletons have no leg IK, so pelvis shifts are cut to a quarter and
  stepping is off, but some foot slide remains. MHX and Rigify plant the feet with their own IK.
- **Full-face mocap gets nothing on the face.** Face channels the base already animates are left to it, per channel. Lip sync alone
  still gets blinks, brows and resting expressions on top.
- **Later layers and constraints win.** A Replace NLA track added above the layer, a constraint at full influence (Copy Rotation, Child
  Of, IK) or a driver on a channel overrides it there. Re-bake after adding tracks.
- **Extending a shot needs a re-bake.** The layer does not extrapolate past its frame range, and a re-bake at a different frame rate
  draws a different take with the same statistics.
- **Nothing outside the armature moves.** Clothes, hair and soft tissue follow the skeleton as they normally would, with no secondary
  motion of their own.

The layering rules, measurements and test results are in `docs/CAVEATS.md`.

## License

GPL-3.0-or-later (see `LICENSE`). Copyright 2026 Phrenosynthe. Credits in `docs/CREDITS.md`.

## Forks and improved versions

Improved versions, forks and ports are welcome and encouraged. The license lets you change and share Autonomic freely, as long as what you
share stays under GPL-3.0-or-later with its source. Please carry the credit forward: Autonomic by Phrenosynthe, written by Claude
(Anthropic) with a review and refactor pass by Gemini 4 Neon (Google).
