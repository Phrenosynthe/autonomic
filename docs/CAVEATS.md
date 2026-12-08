# Autonomic: how it layers with other animation, and its limits

Everything below was measured with the test scripts in `tests/` (Blender 5.1.2) on a generated Rigify human, on Mixamo-style
and Daz-named skeletons built by the tests, and on a Diffeomorphic MHX Genesis 9 character. The table at the end has the numbers.

## The stack, bottom to top

On the armature object, Autonomic leaves this order:

1. **Your NLA tracks**, untouched, in their order.
2. **"Base: <action>"**: the action that was active when you baked, moved into its own track with the same blend mode and
   influence it had. An active action is evaluated above every NLA track, so this keeps the evaluation order exactly.
3. **"Autonomic hold"**: holds the hand-set (unkeyed) values of the channels Autonomic writes but nothing below animates.
   Without it, the NLA would evaluate those channels from their defaults and a hand-posed finger or a static face slider
   would be lost.
4. **"Autonomic"**: the layer itself, in Combine mode: it adds to Euler rotations, locations and properties, and multiplies
   quaternions. Each face mesh's shape keys get the same pair of tracks.

Muting the Autonomic track (or influence 0) gives the base back exactly (0.0 difference in the tests). Remove Layer deletes
both tracks and puts the hand-set values back.

## Things that override or bypass the layer

- **NLA tracks added above it later.** A Replace track above "Autonomic" hides it on every channel that track animates.
  Re-bake after adding tracks (a re-bake puts the layer on top again), or make later tracks Combine/Add.
- **Constraints at full influence.** Constraints evaluate after the NLA. A bone held by Copy Rotation, Copy Transforms,
  Child Of or an IK chain at influence 1 ignores the layer. A Damped Track or Track To still leaves the roll about its
  axis free, so the layer's head tilt survives there.
- **Driven channels.** A channel with a driver ignores keyframes entirely. On Diffeomorphic characters the FACS shape keys
  (`facs_bs_*` on the meshes) are driven by the rig's FACS properties, so the MHX rig map writes the properties, not the
  shape keys. If your own rig drives shape keys, point the rig map at the driving property.
- **IK/FK switches read at bake time.** The arm and leg switches are sampled per frame when you bake: drift goes to the FK
  controls while a limb is in FK and, on Rigify and MHX, to the IK hand target while it is in IK. On rigs without an IK hand
  in the rig map, an arm in IK gets no drift (the bake report says so). Switch a limb after baking and you need to re-bake.
- **Feet on FK-only rigs.** Weight shifts move the pelvis; with IK legs the feet stay planted (MHX: Autonomic switches the
  leg IK on in its own layer and keys it to reproduce the base's FK legs exactly, measured foot drift 0.0 mm under a 29 mm
  weight shift). Mixamo and unconverted Daz skeletons have FK legs only, so the pelvis offsets are cut to a quarter and
  stepping is off; there is still a little foot slide. Turn Body down further for shots where the feet are in close-up.

## Things to know about face mocap and lip sync

- **The jaw is never driven while Talking is on**, and Autonomic writes no visemes. Outside speech it only parts the lips a
  few percent on exhales.
- **Face channels the base animation already keys are left to it**, per channel and per left/right pair, with 0.3 s ramps:
  a blink keyed on one eye suppresses the layer's blinks on both. Channels the take never touches still get the layer, so
  a lip-sync-only take gets blinks, brows and resting expressions on top. For a full-face mocap take this means the layer
  adds nothing to the face; turn Face and Blinks off to be explicit.
- **Eyes on MHX characters:** the layer switches the MHX gaze on (MhaGaze) and steers the gaze target. If the base keys any
  eye-look channel (face mocap with eye tracking), the eyes are left alone completely.
- **Rigify face bones are not driven.** On Rigify characters the face moves only through ARKit-named shape keys.

## Things to know about timing and repeatability

- **Ease-in.** Each bake starts at zero on its first frame and reaches full strength after `Ease-in` (0.4 s by default), so a
  shot never pops at frame 1. For shots that continue from the previous one, bake the whole scene once or set Ease-in to 0.

- **The strip does not extrapolate.** Outside the baked frame range the base plays alone. Extend a shot, re-bake.
- **Deterministic.** The same settings and seed give the same take, every time; each module draws from its own random
  stream, so switching one module off does not reshuffle the others. A different frame rate draws a different take with the
  same statistics (blink rate, sway size).
- **Hand-set poses changed after baking**: the hold track remembers the values from the first bake (stored on the armature
  as `_autonomic_static`). If you re-pose an unkeyed channel by hand afterwards, Remove Layer, then bake again.
- **Walking.** Standing behaviour (weight shifts, sway, twist, steps, most arm drift) fades while the base moves the hips
  faster than about 0.3 m/s, and comes back when it stops. Breathing, gaze, blinks and face carry on.
- **Contact.** Arm drift is held while a hand is within 4 cm of the chest, belly, pelvis or thighs. Those are spheres around
  the bones, not the mesh, so a very broad or very slim body can trigger too early or too late; the bake report lists the
  frames. Turn Hand contact off where it gets in the way.

## Export

FBX: export with Bake Animation on and NLA Strips off. The exporter then bakes the evaluated pose, base plus Autonomic
(re-import matched to within half a degree). With NLA Strips on, each track becomes its own clip. Alembic and USD caches
record the evaluated result and carry the layer as is.

## Other limits

- Settings live on the armature data. Two armature objects sharing one armature datablock share their settings.
- Linked (library) characters need a library override on the armature data before the panel can store settings.
- In NLA tweak mode the bake refuses to run; leave tweak mode first.
- Look targets are directions resolved every frame from the base animation's head; a target behind the character is
  clamped to 70 degrees to the side.
- Two characters looking at each other: bake them one after the other; the second sees the first one's baked head.

## Test results

| Test | Result | Measured |
|---|---|---|
| base preserved (mute) | pass | max matrix diff muted 0.00e+00, influence 0 0.00e+00, layer on 1.133 |
| influence slider scales the layer | pass | influence 0: 0.00e+00 from base; 0.5: 0.561 (full 1.133) |
| re-bake replaces the layer | pass | Autonomic tracks 1, base tracks 1, diff vs first bake 0.00e+00 |
| seed changes the take | pass | diff 1.200 |
| euler bones = quaternion bones | pass | head direction differs by 0.000 deg (euler deltas are added per axis) |
| head turns toward the target (sign) | pass | target 26.6 deg left, head (without eyes) 18.0 deg left |
| existing NLA stack and an ADD active action preserved | pass | track order bottom->top ['Walk', 'Acting', 'Base: rigAction.002', 'Autonomic hold', 'Autonomic']; muted diff 0.00e+00 |
| a REPLACE track above the layer overrides it (expected) | pass | head differs by 1.9580 with the later track on |
| a full-influence constraint on a bone overrides the layer on that bone (expected) | pass | head rotation change 0.0000 with Copy Rotation at 1.0 (a Damped Track still leaves the roll about its axis free) |
| Rigify arms drift in both IK and FK | pass | left hand wander over 30 s from the arm drift alone: 18 mm in IK (switch 0), 38 mm in FK |
| face channels the base animates are left to it | pass | eyeBlinkLeft (base-keyed) changed by 0.000; eyeBlinkRight (not keyed, but its pair is) got 0 extra blinks; jawOpen during the base's mouth motion changed by 0.004 |
| standing weight shifts fade while the base travels | pass | hip side shift standing 30.8 mm, walking 1.2 mm; ['the base travels on 86 frames: standing behaviour faded there'] |
| hand resting on the body holds still | pass | hand 298 mm from the mid spine; notes: ['left hand touches the body on 240 frames: arm drift held there'] |
| frame-rate independent | pass | per minute at 24/30/60 fps: blinks [14, 17, 16], head yaw sd [1.68, 1.14, 1.29] deg, hip sway sd [9.2, 9.2, 9.2] mm |
| outside the baked range the base is untouched | pass | diff outside 0.00e+00, inside 0.831 |
| bones driven from layered bones follow the layer | pass | driven channel range 0.0219 |
| hand-set (unkeyed) pose kept under the layer | pass | a 40 deg hand-set finger curl stays (layer adds 12.7 deg on top); a re-bake gives the same (12.7); muted it is back exactly (0.000) |
| speed | pass | 3000 frames (100 s at 30 fps) baked in 3.1 s, 166 channels |
| Mixamo (Y-up, cm, quaternion): detected | pass | mixamo, 48 roles; character forward in world (0.0, -1.0, -0.0) |
| Mixamo (Y-up, cm, quaternion): faces -Y in world | pass | dot 1.000 |
| Mixamo (Y-up, cm, quaternion): head and eyes turn toward a target on the left | pass | target 26.6 deg left; head [26.5, 27.0] deg, left eye (head + eye) [27.2, 26.7] deg |
| Mixamo (Y-up, cm, quaternion): fingers rest slightly curled | pass | index joint bend 7.4 deg |
| Daz Genesis 9 names (Z-up, euler YZX): detected | pass | daz_genesis9, 47 roles; character forward in world (0.0, -1.0, 0.0) |
| Daz Genesis 9 names (Z-up, euler YZX): faces -Y in world | pass | dot 1.000 |
| Daz Genesis 9 names (Z-up, euler YZX): head and eyes turn toward a target on the left | pass | target 26.6 deg left; head [26.5, 27.0] deg, left eye (head + eye) [27.2, 26.7] deg |
| Daz Genesis 9 names (Z-up, euler YZX): fingers rest slightly curled | pass | index joint bend 7.4 deg |
| FBX export carries the layer (Bake Animation, NLA strips off) | pass | the head turns up to 6.1 deg over 4 s in Blender; the FBX re-import differs by at most 0.69 deg |
| Genesis 9 MHX: detected, face channels found | pass | mhx_diffeomorphic, 54 face channels |
| Genesis 9 MHX: the first frame is the base pose (ease-in) | pass | head at frame 1 differs by 0.0, whole pose by 0.0023; mid-shot 0.529 |
| Genesis 9 MHX: mute and influence 0 give the base back | pass | mute 0.00e+00, influence 0 0.00e+00, influence 0.5: 0.264 of 0.529 |
| Genesis 9 MHX: head turns toward a target on the left | pass | target 26.6 deg left, head 23.6 deg left |
| Genesis 9 MHX: 3000-frame bake | pass | 0.57 s, 139 channels |
