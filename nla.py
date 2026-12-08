# SPDX-License-Identifier: GPL-3.0-or-later
# Shared NLA layering, static-pose stashing, dense channel Writer, and vectorized rotation helpers.
# Used by bake.py (the Autonomic life layer) so zero
# NLA or rotation-conversion logic is duplicated across modules.
import json
import math
import bpy
import numpy as np
from mathutils import Quaternion, Vector

TRACK = "Autonomic"
STASH = "_autonomic_static"


def fcurves(act):
    """Return all FCurves from a Blender 4.x or 5.x layered/slotted Action."""
    try:
        if len(act.fcurves):
            return list(act.fcurves)
    except Exception:
        pass
    out = []
    for layer in getattr(act, "layers", []):
        for strip in layer.strips:
            for cb in strip.channelbags:
                out.extend(cb.fcurves)
    return out


def set_influence(strip, value):
    """NLA strip influence only evaluates when animated: maintain a flat keyframe curve."""
    strip.use_animated_influence = True
    fc = next((f for f in strip.fcurves if f.data_path == "influence"), None)
    if fc is None:
        strip.influence = value
        strip.keyframe_insert("influence", frame=strip.frame_start)
        fc = next(f for f in strip.fcurves if f.data_path == "influence")
    for kp in fc.keyframe_points:
        kp.co[1] = value
        kp.handle_left[1] = value
        kp.handle_right[1] = value
    fc.update()
    strip.influence = value


def remove_tracks(idb, names=(TRACK, TRACK + " hold")):
    """Remove named NLA tracks and their single-user actions from an ID datablock."""
    ad = idb.animation_data
    if not ad:
        return 0
    removed = 0
    name_set = set(names)
    for tr in list(ad.nla_tracks):
        if tr.name in name_set:
            for st in list(tr.strips):
                if st.action and st.action.users <= 1:
                    bpy.data.actions.remove(st.action)
                else:
                    tr.strips.remove(st)
            ad.nla_tracks.remove(tr)
            removed += 1
    return removed


def push_down(idb):
    """Move an active action into its own top NLA track so additive layers sit above it."""
    ad = idb.animation_data
    if not ad or not ad.action:
        return None
    if ad.use_tweak_mode:
        raise RuntimeError("Autonomic: leave NLA tweak mode on '%s' first" % idb.name)
    act, slot = ad.action, getattr(ad, "action_slot", None)
    if not any(st.action == act for tr in ad.nla_tracks for st in tr.strips):
        tr = ad.nla_tracks.new()
        tr.name = "Base: " + act.name
        st = tr.strips.new(act.name, int(act.frame_range[0]), act)
        st.blend_type = ad.action_blend_type
        st.extrapolation = 'HOLD'
        if ad.action_influence < 0.9999:
            set_influence(st, ad.action_influence)
        try:
            if slot is not None:
                st.action_slot = slot
        except Exception:
            pass
    ad.action = None
    return act


def base_channels(idb, ignore_prefixes=(TRACK,)):
    """Set of (data_path, array_index) animated by base actions/tracks below Autonomic."""
    ad = idb.animation_data
    out = set()
    if not ad:
        return out
    acts = [
        st.action
        for tr in ad.nla_tracks
        if not any(tr.name.startswith(p) for p in ignore_prefixes)
        for st in tr.strips
        if st.action and not st.mute
    ]
    if ad.action:
        acts.append(ad.action)
    for act in acts:
        for fc in fcurves(act):
            out.add((fc.data_path, fc.array_index))
    return out


def base_values(idb, path, frames, ignore_prefixes=(TRACK,)):
    """Evaluate peak-magnitude base animation values for a data_path across frames."""
    ad = idb.animation_data
    if not ad:
        return None
    acc = None
    f_arr = np.asarray(frames, dtype=float)
    for tr in ad.nla_tracks:
        if tr.mute or any(tr.name.startswith(p) for p in ignore_prefixes):
            continue
        for st in tr.strips:
            if st.mute or not st.action:
                continue
            for fc in fcurves(st.action):
                if fc.data_path != path:
                    continue
                scale = max(float(getattr(st, "scale", 1.0)), 1e-6)
                v = np.array([
                    fc.evaluate(
                        np.clip((f - st.frame_start) / scale + st.action_frame_start,
                                st.action_frame_start, st.action_frame_end)
                    )
                    for f in f_arr
                ], dtype=float)
                if acc is None:
                    acc = v
                else:
                    # Keep whichever strip has larger magnitude (preserves negative base curves too)
                    acc = np.where(np.abs(v) > np.abs(acc), v, acc)
    return acc


def _get(idb, path, index):
    v = idb.path_resolve(path)
    try:
        return float(v[index])
    except TypeError:
        return float(v)


def _set(idb, path, index, value):
    if path.startswith('["'):
        idb[path[2:-2]] = value
        return
    head, attr = path.rsplit(".", 1)
    owner = idb.path_resolve(head)
    cur = getattr(owner, attr)
    try:
        cur[index] = value
        setattr(owner, attr, cur)
    except TypeError:
        setattr(owner, attr, value)


def prop_default(idb, path):
    if not path.startswith('["'):
        return 0.0
    try:
        return float(idb.id_properties_ui(path[2:-2]).as_dict().get("default", 0.0))
    except Exception:
        return 0.0


def load_stash(idb):
    try:
        return {tuple(json.loads(k)): v for k, v in json.loads(idb.get(STASH, "{}")).items()}
    except Exception:
        return {}


def save_stash(idb, st):
    idb[STASH] = json.dumps({json.dumps([k[0], k[1]]): v for k, v in st.items()})


def restore_static(idb, drop=False):
    """Restore stashed hand-set (unkeyed) channel values after muting or removing a layer."""
    st = load_stash(idb)
    n = 0
    for (path, index), v in st.items():
        try:
            _set(idb, path, index, v)
            n += 1
        except Exception:
            pass
    if drop and STASH in idb.keys():
        del idb[STASH]
    return n


class Writer:
    """Collects dense per-frame channels for one datablock and writes one COMBINE NLA strip."""

    def __init__(self, idb, frames, sigma=0.0, track_name=TRACK):
        self.idb = idb
        self.frames = np.asarray(frames, dtype=float)
        self.ch = {}
        self.sigma = float(sigma)
        self.track_name = track_name

    def add(self, path, index, values, smooth=True):
        key = (path, index)
        v = np.asarray(values, dtype=float)
        if key in self.ch:
            self.ch[key] = (self.ch[key][0] + v, smooth and self.ch[key][1])
        else:
            self.ch[key] = (v, smooth)

    def _collect_statics(self):
        base = base_channels(self.idb)
        stash = load_stash(self.idb)
        hold = {}
        for path, index in list(self.ch):
            if path.startswith('["'):
                # Blender COMBINE blends (value - default) on custom properties
                v, sm = self.ch[(path, index)]
                self.ch[(path, index)] = (v + prop_default(self.idb, path), sm)
            if (path, index) in base:
                continue
            if (path, index) not in stash:
                try:
                    stash[(path, index)] = _get(self.idb, path, index)
                except Exception:
                    continue
            hold[(path, index)] = stash[(path, index)]
        for path in {p for p, _ in hold if p.endswith("rotation_quaternion")}:
            for k in range(4):
                if (path, k) not in hold:
                    hold[(path, k)] = stash.get((path, k), _get(self.idb, path, k))
        if stash:
            save_stash(self.idb, stash)
        return hold

    def _new_action(self, name, slot_name):
        act = bpy.data.actions.new(name)
        slot = act.slots.new(self.idb.id_type, slot_name)
        cb = act.layers.new("Layer").strips.new(type='KEYFRAME').channelbag(slot, ensure=True)
        return act, slot, cb

    def write(self, influence=1.0, write_hold=True):
        if not self.ch:
            return 0
        hold = self._collect_statics() if write_hold else {}
        g = None
        if self.sigma > 0:
            r = int(math.ceil(3 * self.sigma))
            x = np.arange(-r, r + 1)
            g = np.exp(-0.5 * (x / self.sigma) ** 2)
            g /= g.sum()

        ad = self.idb.animation_data or self.idb.animation_data_create()
        if hold:
            hact, hslot, hcb = self._new_action(self.track_name + " hold " + self.idb.name, self.idb.name)
            for (path, index), v in hold.items():
                fc = hcb.fcurves.new(path, index=index)
                fc.keyframe_points.add(1)
                fc.keyframe_points[0].co = (self.frames[0], v)
            htr = ad.nla_tracks.new()
            htr.name = self.track_name + " hold"
            hst = htr.strips.new("hold", int(self.frames[0]), hact)
            hst.blend_type = 'REPLACE'
            hst.extrapolation = 'HOLD'
            hst.action_slot = hslot
            hst.frame_end = max(hst.frame_start + 1, float(self.frames[-1]))

        act, slot, cb = self._new_action(self.track_name + " " + self.idb.name, self.idb.name)
        n = 0
        for (path, index), (v, sm) in self.ch.items():
            if sm and g is not None and len(v) > len(g):
                v0 = v[0]
                v = np.convolve(np.pad(v, len(g) // 2, mode="edge"), g, mode="valid")
                # Preserve exact frame-1 anchor (prevents smoothing leaking motion onto frame 1 when faded in)
                if abs(v0) < 1e-9 or (path.endswith("rotation_quaternion") and index == 0 and abs(v0 - 1.0) < 1e-9):
                    v[0] = v0
            fc = cb.fcurves.new(path, index=index)
            fc.keyframe_points.clear()
            fc.keyframe_points.add(len(v))
            co = np.empty(2 * len(v))
            co[0::2] = self.frames
            co[1::2] = v
            fc.keyframe_points.foreach_set("co", co)
            fc.keyframe_points.foreach_set("interpolation", [1] * len(v))  # LINEAR
            fc.update()
            n += 1

        tr = ad.nla_tracks.new()
        tr.name = self.track_name
        st = tr.strips.new(self.track_name, int(self.frames[0]), act)
        st.blend_type = 'COMBINE'
        st.extrapolation = 'NOTHING'
        st.action_slot = slot
        set_influence(st, float(influence))
        return n


# ------------------------------------------------------------------------------------------------ vectorized rotations
def _qmul(a, b):
    """Vectorized Hamilton product for (..., 4) [w, x, y, z] quaternion arrays."""
    aw, ax, ay, az = a[..., 0], a[..., 1], a[..., 2], a[..., 3]
    bw, bx, by, bz = b[..., 0], b[..., 1], b[..., 2], b[..., 3]
    return np.stack([
        aw * bw - ax * bx - ay * by - az * bz,
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
    ], axis=-1)


def compose_quats(axes_angles, n):
    """Vectorized composition of [(armature_axis Vector, deg_array)] -> (n, 4) [w, x, y, z]."""
    q = np.zeros((n, 4), dtype=float)
    q[:, 0] = 1.0
    for ax, deg in axes_angles:
        d = np.asarray(deg, dtype=float)
        if np.abs(d).max() < 1e-9:
            continue
        ax_n = np.asarray(ax, dtype=float)
        ln = np.linalg.norm(ax_n)
        if ln < 1e-9:
            continue
        ax_n = ax_n / ln
        half = np.radians(d) * 0.5
        s = np.sin(half)
        qi = np.empty((n, 4), dtype=float)
        qi[:, 0] = np.cos(half)
        qi[:, 1] = ax_n[0] * s
        qi[:, 2] = ax_n[1] * s
        qi[:, 3] = ax_n[2] * s
        q = _qmul(qi, q)
    return q


def to_local_quats(qs_arm, rest3):
    """Conjugate (n, 4) armature-space quaternions into bone-local rest frame: R^T Q R."""
    rq = np.array(rest3.to_quaternion()[:], dtype=float)
    ri = np.array([rq[0], -rq[1], -rq[2], -rq[3]], dtype=float)
    out = _qmul(_qmul(ri, qs_arm), rq)
    # Keep shortest-arc hemisphere w >= 0 so linear interpolation never flips
    flip = out[:, 0] < 0.0
    if np.any(flip):
        out[flip] *= -1.0
    return out


def scale_quats(qs, weight):
    """Scale (n, 4) unit delta quaternions' rotation angle by per-frame weight in [0, 1]."""
    w = np.clip(np.asarray(weight, dtype=float), 0.0, 1.0)
    qw = np.clip(qs[:, 0], -1.0, 1.0)
    half = np.arccos(qw)
    sin_h = np.sin(half)
    safe = sin_h > 1e-8
    ax = np.zeros((len(qs), 3), dtype=float)
    ax[safe] = qs[safe, 1:4] / sin_h[safe, None]
    nh = half * w
    out = np.empty_like(qs)
    out[:, 0] = np.cos(nh)
    out[:, 1:4] = ax * np.sin(nh)[:, None]
    return out


def write_rotation(W, rig, bone, qs_local, weight=None):
    pb = rig.pose.bones[bone]
    if weight is not None:
        qs_local = scale_quats(qs_local, weight)
    if np.abs(qs_local[:, 1:]).max() < 1e-7:
        return
    if pb.rotation_mode == 'QUATERNION':
        for k in range(4):
            W.add('pose.bones["%s"].rotation_quaternion' % bone, k, qs_local[:, k])
    elif pb.rotation_mode == 'AXIS_ANGLE':
        return
    else:
        # Track previous Euler so consecutive frames stay continuous
        mode = pb.rotation_mode
        e = np.empty((len(qs_local), 3), dtype=float)
        prev = None
        for i, q in enumerate(qs_local):
            eu = Quaternion(q).to_euler(mode, prev) if prev is not None else Quaternion(q).to_euler(mode)
            e[i] = eu[:]
            prev = eu
        for k in range(3):
            W.add('pose.bones["%s"].rotation_euler' % bone, k, e[:, k])


def write_location(W, rig, bone, vec_arm, rest3, weight=None):
    """Convert (n, 3) armature-space offsets into bone-local location channels."""
    R3 = np.array(rest3, dtype=float)
    loc = vec_arm @ R3
    if weight is not None:
        loc = loc * np.asarray(weight, dtype=float)[:, None]
    for k in range(3):
        if np.abs(loc[:, k]).max() > 1e-7:
            W.add('pose.bones["%s"].location' % bone, k, loc[:, k])
