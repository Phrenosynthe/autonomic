# SPDX-License-Identifier: GPL-3.0-or-later
# Autonomic core: deterministic, rig-independent physiological life simulation (pure numpy, no bpy).
#
# Converts a character profile and shot timeline into per-frame signals in the CHARACTER FRAME:
#   rotations  degrees per body part: pitch (nod down +), yaw (turn left +), roll (tilt right +)
#   offsets    metres: x = character's left, y = back, z = up
#   eyes       degrees relative to head: left +, down +
#   face       ARKit channel weights (0..1) + extras (nasalFlare, neckSwallow, breathChest, breathBelly)
import json
import math
import numpy as np

DEFAULT_PROFILE = {
    "name": "default",
    "seed": 7,
    "personality": {"extraversion": 0.5, "stability": 0.6},
    "mood": {"arousal": 0.3, "valence": 0.5},
    "scale": {
        "head": 1.0, "eyes": 1.0, "body": 1.0, "breath": 1.0, "face": 1.0,
        "blink": 1.0, "talk": 1.0, "tics": 1.0, "arms": 1.0, "fingers": 1.0,
    },
    "ambient": 0.8,
    "fade_in": 0.40,  # smoothstep ease-in (seconds) from base pose at frame 1 so there is no abrupt frame-1 pop/tilt
    "habit": {"head_roll": 0.0, "head_pitch": 0.0, "smile_side": "L", "weight_side": 1},
    "breath": {"bpm": 0.0, "depth": 1.0, "irregularity": 0.12, "sigh": 0.04, "belly": 0.4},
    "gaze": {"wander": 0.3, "eye_range": 1.0, "head_follow": 1.0},
    "blink": {"rate": 0.0},
    "micro": {"enable": True, "rate": 1.4, "amp": 0.3, "drift": 0.25, "gain": 1.0},
    "steps": {"enable": True, "rate": 1.0, "amp": 1.0},
}

EYE_RANGE = (18.0, 12.0)  # comfortable eye-only excursion (deg yaw, pitch)


def merge_profile(profile):
    P = json.loads(json.dumps(DEFAULT_PROFILE))
    for k, v in (profile or {}).items():
        if isinstance(v, dict) and isinstance(P.get(k), dict):
            P[k].update(v)
        else:
            P[k] = v
    return P


# ------------------------------------------------------------------------------------------------ signal helpers
def lerp(a, b, t):
    return a + (b - a) * np.clip(t, 0.0, 1.0)


def smoothstep(t):
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def ramp_hold(n_in, n_hold, n_out):
    n_in, n_out = max(int(n_in), 1), max(int(n_out), 1)
    return np.concatenate([
        smoothstep(np.linspace(0, 1, n_in + 1)[1:]),
        np.ones(max(int(n_hold), 0)),
        smoothstep(np.linspace(1, 0, n_out + 1)[1:]),
    ])


def bump(n):
    n = max(int(n), 3)
    return np.sin(np.pi * np.linspace(0, 1, n)) ** 2


def settle(n, rebound=0.3):
    n = max(int(n), 4)
    a = bump(int(n * 0.62))
    return np.concatenate([a, -rebound * bump(n - len(a))])


def muscle(n, rng, overshoot=0.08, noise=0.02):
    n = max(int(n), 10)
    t = np.linspace(0, 1, n)
    fa, fr = max(0.12, 4.0 / n), max(0.22, 5.0 / n)
    e = np.ones(n)
    a = t < fa
    e[a] = smoothstep(t[a] / fa)
    o = (t >= fa) & (t < fa + 0.25)
    e[o] += overshoot * np.sin(np.pi * (t[o] - fa) / 0.25)
    r0 = 1.0 - fr - 0.08
    r = (t >= r0) & (t < r0 + fr)
    e[r] = smoothstep(1.0 - (t[r] - r0) / fr)
    u = t >= r0 + fr
    e[u] = -0.05 * np.sin(np.pi * np.clip((t[u] - r0 - fr) / 0.08, 0, 1))
    e[:int(r0 * n)] += rng.normal(0, noise, int(r0 * n)) * 0.5
    return e


def add_at(sig, f0, env, amp=1.0):
    f0 = int(f0)
    a, b = max(f0, 0), min(f0 + len(env), len(sig))
    if b > a:
        sig[a:b] += amp * env[a - f0:b - f0]


def lowpass(x, tau, dt, y0=None):
    x = np.asarray(x, dtype=float)
    y = np.empty_like(x)
    y[0] = x[0] if y0 is None else y0
    tau_arr = np.broadcast_to(np.asarray(tau, dtype=float), x.shape)
    alpha = 1.0 - np.exp(-dt / np.maximum(tau_arr, 1e-4))
    for i in range(1, len(x)):
        y[i] = y[i - 1] + (x[i] - y[i - 1]) * alpha[i]
    return y


def asym_lowpass(x, tau_up, tau_down, dt):
    x = np.asarray(x, dtype=float)
    y = np.empty_like(x)
    y[0] = x[0]
    a_up = 1.0 - math.exp(-dt / max(tau_up, 1e-4))
    a_dn = 1.0 - math.exp(-dt / max(tau_down, 1e-4))
    for i in range(1, len(x)):
        y[i] = y[i - 1] + (x[i] - y[i - 1]) * (a_up if x[i] > y[i - 1] else a_dn)
    return y


def soft(x, tau, dt):
    """Cascaded low-pass so step targets ease in with smooth velocity."""
    return lowpass(lowpass(x, tau, dt), tau * 0.5, dt)


def spring(cur, tgt, vel, t_smooth, dt):
    """Critically damped spring step (closed form)."""
    w = 2.0 / max(t_smooth, 1e-4)
    x = w * dt
    e = 1.0 / (1.0 + x + 0.48 * x * x + 0.235 * x * x * x)
    d = cur - tgt
    tmp = (vel + w * d) * dt
    vel = (vel - w * tmp) * e
    out = tgt + (d + tmp) * e
    if (tgt - cur > 0) == (out > tgt):
        return tgt, 0.0
    return out, vel


def held_random(rng, n, dt, lo, hi, tmin, tmax):
    out = np.empty(n)
    f = 0
    while f < n:
        L = max(int(rng.uniform(tmin, tmax) / dt), 1)
        out[f:f + L] = rng.uniform(lo, hi)
        f += L
    return out


def gamma_interval(rng, mean, shape=2.0, minimum=0.0):
    return max(minimum, float(rng.gamma(shape, mean / shape)))


# ------------------------------------------------------------------------------------------------ simulation
class Sim:
    """Profile + timeline -> per-frame signals in character frame."""

    def __init__(self, profile, timeline, fps, n):
        self.P = merge_profile(profile)
        self.T = timeline or {}
        self.fps = float(fps)
        self.dt = 1.0 / self.fps
        self.n = int(n)
        self.seed = int(self.P.get("seed", 7))
        self.sig = {}
        self.events = []

    def S(self, name):
        if name not in self.sig:
            self.sig[name] = np.zeros(self.n)
        return self.sig[name]

    def F(self, s):
        return int(round(s * self.fps))

    def log(self, f, kind, note=""):
        self.events.append((round(f / self.fps, 2), kind, note))

    def sub_rng(self, k):
        # Independent streams so toggling any module never reshuffles another
        return np.random.default_rng(self.seed * 1009 + k)

    def run(self):
        n, P, T = self.n, self.P, self.T
        self.A = np.clip(np.asarray(T.get("arousal", np.full(n, P["mood"]["arousal"])), dtype=float)[:n], 0, 1)
        self.V = np.clip(np.asarray(T.get("valence", np.full(n, P["mood"]["valence"])), dtype=float)[:n], 0, 1)
        self.talk = np.asarray(T.get("talking", np.zeros(n, dtype=bool)), dtype=bool)[:n]
        self.loco = np.clip(np.asarray(T.get("locomotion", np.zeros(n)), dtype=float)[:n], 0, 1)
        self.stand = 1.0 - self.loco
        ex = float(P["personality"]["extraversion"])
        stb = float(P["personality"]["stability"])
        self.k_restless = float(lerp(1.4, 0.7, stb))
        self.k_express = float(lerp(0.75, 1.25, ex))
        self.amb = float(P.get("ambient", 1.0))
        t_int = self.talk.astype(int)
        self.talk_starts = np.where(np.diff(t_int, prepend=0) == 1)[0]
        self.talk_ends = np.where(np.diff(t_int, append=0) == -1)[0]
        self._attention()
        self._breathing()
        self._gaze_head()
        self._body()
        self._blinks()
        self._face()
        self._talking()
        return self

    def _attention(self):
        """Four held attention episodes: 0=engaged, 1=thinking, 2=idle, 3=absent."""
        n, rng, f = self.n, self.sub_rng(1), 0
        self.mode = np.zeros(n, dtype=int)
        self.mode_start = np.zeros(n, dtype=bool)
        self.var = np.ones((n, 3))
        ranges = (
            [(0.8, 1.2), (0.8, 1.2), (0.8, 1.2)],
            [(0.9, 1.3), (1.0, 1.4), (1.1, 1.4)],
            [(0.7, 1.1), (0.6, 1.0), (0.8, 1.1)],
            [(0.4, 0.7), (0.3, 0.6), (0.4, 0.6)],
        )
        names = ("engaged", "thinking", "idle", "absent")
        while f < n:
            a, v, tk = self.A[f], self.V[f], self.talk[f]
            w = np.array([
                0.45 + 0.5 * a,
                (0.45 if tk else 0.12) + 0.1 * (1 - v),
                0.25 + 0.3 * (1 - a),
                0.0 if tk else 0.04 + 0.12 * (1 - a) * (1 - v),
            ])
            m = int(rng.choice(4, p=w / w.sum()))
            dur = (rng.uniform(2.0, 6.0), rng.uniform(0.8, 2.5), rng.uniform(2.0, 5.0), rng.uniform(2.0, 4.0))[m]
            f1 = min(n, f + max(self.F(dur), 1))
            self.mode[f:f1] = m
            self.mode_start[f] = True
            self.var[f:f1] = [rng.uniform(*r) for r in ranges[m]]
            self.log(f, "attention", "%s %.1fs" % (names[m], dur))
            f = f1

    def _breathing(self):
        n, dt, rng = self.n, self.dt, self.sub_rng(2)
        BP, sc = self.P["breath"], self.P["scale"]["breath"]
        bpm = np.full(n, float(BP["bpm"])) if BP.get("bpm") else 12.0 + 12.0 * self.A
        depth = lerp(0.75, 1.3, self.A) * float(BP.get("depth", 1.0)) * sc
        clock, amp = np.zeros(n), np.ones(n)
        c, phase, left, cyc, camp = 0.3, "in", 0.0, 1.0, 1.0
        catch_frames = set()
        for s in self.talk_starts:
            catch_frames.update(range(max(s - self.F(0.45), 0), s))
        irr = float(BP.get("irregularity", 0.12))
        sigh_p = float(BP.get("sigh", 0.04))
        for i in range(n):
            T = 60.0 / max(bpm[i], 4.0) * cyc
            if self.talk[i]:
                c = max(c - dt / (T * 2.0), 0.1)
                phase, left = "out", 0.0
            elif i in catch_frames:
                c = min(c + dt / 0.45, 1.0)
                phase, left = "top", 0.0
            elif phase == "in":
                c += dt / (T * 0.40)
                if c >= 1.0:
                    c, phase, left = 1.0, "top", T * 0.05
            elif phase == "top":
                left -= dt
                if left <= 0:
                    phase = "out"
            elif phase == "out":
                c -= dt / (T * 0.45)
                if c <= 0.0:
                    c, phase = 0.0, "bottom"
                    left = T * float(lerp(0.15, 0.02, self.A[i]))
                    cyc, camp = float(rng.uniform(1 - irr, 1 + irr)), 1.0
                    if rng.uniform() < sigh_p and not self.talk[min(i + self.F(3), n - 1)]:
                        cyc *= 1.6
                        camp = 1.8
                        self.log(i, "breath", "sigh")
            else:
                left -= dt
                if left <= 0:
                    phase = "in"
            clock[i], amp[i] = c, camp

        clock = lowpass(clock, 0.18, dt)
        amp = lowpass(amp, 0.6, dt)
        b = smoothstep(clock) * amp * depth
        self.breath = b
        d = b - 0.4
        self.S("chest_pitch")[:] += d * -1.8
        self.S("spine_pitch")[:] += d * -0.6
        self.S("clav_lift_l")[:] += b * 2.2
        self.S("clav_lift_r")[:] += b * 2.2
        self.S("head_pitch")[:] += lowpass(d * -0.5, 0.25, dt)
        self.S("neck_pitch")[:] += lowpass(d * 0.3, 0.25, dt)
        self.S("hip_z")[:] += d * 0.0015
        self.S("breathChest")[:] += b * 0.35
        self.S("breathBelly")[:] += b * 0.25 * float(BP.get("belly", 0.4))

        last_flare = -10 ** 6
        for i in np.where((np.diff(clock) > 0) & (clock[:-1] < 0.04))[0]:
            if i - last_flare < self.F(1.5):
                continue
            last_flare = i
            add_at(self.S("nasalFlare"), i, bump(self.F(rng.uniform(0.5, 0.9))),
                   rng.uniform(0.1, 0.3) * min(float(depth[i]), 1.5))
        exh = (np.diff(clock, prepend=clock[0]) < 0) & (clock > 0.2) & (clock < 0.8) & (~self.talk)
        self.S("jaw_breath")[:] += lowpass(exh * lerp(0.012, 0.035, self.A), 0.5, dt)

    def _gaze_head(self):
        n, dt, rng, P, T = self.n, self.dt, self.sub_rng(3), self.P, self.T
        sh = P["scale"]["head"] * P["gaze"].get("head_follow", 1.0)
        se = P["scale"]["eyes"]
        ty = np.asarray(T.get("look_yaw", np.zeros(n)), dtype=float)[:n].copy()
        tp = np.asarray(T.get("look_pitch", np.zeros(n)), dtype=float)[:n].copy()
        kind = np.asarray(T.get("look_kind", np.ones(n, dtype=int) if "look_yaw" not in T else np.zeros(n, dtype=int)))[:n]

        # Gaze wander where no explicit look target holds
        wr = P["gaze"].get("wander", 0.3)
        f = 0
        while f < n:
            if kind[f] == 1:
                stay = gamma_interval(rng, float(lerp(1.5, 4.0, P["personality"]["stability"])), 3.0, 0.8)
                if self.mode[f] == 3:
                    y, p = rng.uniform(-6, 6), rng.uniform(2, 8)
                else:
                    r = rng.uniform()
                    if r < 0.4:
                        y, p = rng.uniform(-4, 4), rng.uniform(-2, 2)
                    elif r < 0.5:
                        y, p = rng.uniform(-6, 6), rng.uniform(-9, -4)
                    else:
                        y, p = rng.choice([-1, 1]) * rng.uniform(8, 20), rng.uniform(-3, 4)
                L = min(self.F(stay), n - f)
                ty[f:f + L] += y * wr * 2.0
                tp[f:f + L] += p * wr * 2.0
                f += max(L, 1)
            else:
                f += 1

        jump = np.abs(np.diff(ty, prepend=ty[0])) + np.abs(np.diff(tp, prepend=tp[0]))
        self.target_change = jump > 3.0
        for i in np.where(self.target_change & (kind == 0))[0]:
            L = self.F(rng.uniform(2.0, 4.0))
            self.mode[i:i + L] = 0
            self.var[i:i + L, 0] = np.maximum(self.var[i:i + L, 0], 1.0)

        # Glances away (thinking / speaking / idle)
        glance = np.zeros((n, 2))
        f = 0
        while f < n:
            m = self.mode[f]
            rate = (0.5 if self.talk[f] else 0.05) + (0.35 if m == 1 else 0.0) + (0.06 if m == 2 else 0.0)
            if rng.uniform() < 1.0 - math.exp(-rate * dt):
                down = rng.uniform() < 0.55
                y = rng.choice([-1, 1]) * rng.uniform(6, 15)
                p = rng.uniform(6, 12) * (1.0 if down else -0.8)
                L = self.F(rng.uniform(0.8, 2.2) * self.var[f, 2])
                e = ramp_hold(4, L, 5)
                add_at(glance[:, 0], f, e, y)
                add_at(glance[:, 1], f, e, p)
                self.log(f, "glance", "down" if down else "up")
                f += len(e) + self.F(0.8)
                continue
            f += 1

        # Fixational saccades around fixation point
        sac = np.zeros((n, 2))
        pos = np.zeros(2)
        f = 0
        while f < n:
            iv = gamma_interval(rng, float(lerp(1.1, 0.45, self.A[f])) / self.var[f, 2], 2.0, 0.18)
            a = float(rng.lognormal(math.log(1.4), 0.45)) * se
            th = rng.uniform(0, 2 * math.pi)
            step = np.array([math.cos(th), 0.55 * math.sin(th)]) * a
            pull = min(1.0, np.linalg.norm(pos) / (3.0 * se + 1e-6))
            pos = (pos + step) * (1.0 - 0.8 * pull)
            L = max(self.F(iv), 2)
            sac[f:f + L] = pos
            f += L
        for k in range(2):
            sac[:, k] = soft(sac[:, k], 0.03, dt)

        # Microsaccades + slow fixational drift
        trem = np.cumsum(rng.normal(0, 0.2, (n, 2)), axis=0)
        for k in range(2):
            trem[:, k] -= lowpass(trem[:, k], 1.5, dt)
        micro = np.zeros((n, 2))
        MS = P["micro"]
        if MS.get("enable", True):
            r2 = self.sub_rng(4)
            big = np.abs(np.diff(sac + glance, axis=0, prepend=(sac + glance)[:1])).sum(1) > 0.25
            near = np.convolve(big.astype(float), np.ones(2 * self.F(0.15) + 1), "same") > 0
            q = np.zeros(2)
            wd = r2.normal(0, 1, 2)
            refr, pend = 0.0, None
            amp0 = float(MS.get("amp", 0.3))
            drift = float(MS.get("drift", 0.25))
            mrate = float(MS.get("rate", 1.4))
            for i in range(n):
                wd = wd * 0.95 + r2.normal(0, 0.35, 2)
                q = q + wd / (np.linalg.norm(wd) + 1e-9) * drift * dt * np.array([1.0, 0.7])
                refr -= dt
                if pend is not None and i >= pend[0]:
                    q = q + pend[1]
                    pend = None
                    refr = r2.uniform(0.2, 0.45)
                elif pend is None and refr <= 0 and not near[i]:
                    off = float(np.linalg.norm(q))
                    if r2.uniform() < 1.0 - math.exp(-mrate * dt * (0.5 + off / (amp0 * 0.6))):
                        a = amp0 * float(r2.lognormal(0, 0.35))
                        if off > 0.3 * amp0 and r2.uniform() < 0.75:
                            th = math.atan2(-q[1], -q[0]) + r2.normal(0, 0.4)
                        else:
                            th = r2.choice([0.0, math.pi]) + r2.normal(0, 0.45)
                        if off > 0.3 * amp0:
                            a = min(a, off * 1.25)
                        s = np.array([math.cos(th), 0.7 * math.sin(th)]) * a
                        q = q + s
                        refr = r2.uniform(0.2, 0.45)
                        if r2.uniform() < 0.25:
                            pend = (i + self.F(r2.uniform(0.15, 0.3)), -s * r2.uniform(0.8, 1.0))
                micro[i] = q
            micro *= float(MS.get("gain", 1.0)) * se
            trem *= 0.3
        eye_rel = glance + sac + trem * 0.5 * se

        # Eye-head coordination: eyes lead; head follows large or held gaze shifts
        head = np.zeros((n, 2))
        vel = np.zeros(2)
        since = 10.0
        er = float(P["gaze"].get("eye_range", 1.0))

        def head_goal(i, since_s):
            g = np.array([ty[i] + glance[i, 0] * 0.35, tp[i] + glance[i, 1] * 0.3])
            keep = np.array([10.0, 6.0]) * er * float(lerp(1.0, 0.4, since_s / 5.0))
            return g - np.clip(g, -keep, keep)

        cur = head_goal(0, 10.0)
        for i in range(n):
            since = 0.0 if self.target_change[i] else since + dt
            goal = head_goal(i, since)
            off = float(np.hypot(*(goal - cur)))
            if off < 2.0 and not self.target_change[i]:
                goal = cur.copy()
            ts_ = float(lerp(0.55, 0.3, self.A[i])) * float(lerp(1.0, 1.6, (off - 10) / 40)) / self.var[i, 0]
            if kind[i] == 1:
                ts_ *= 1.8 if self.mode[i] >= 2 else 1.3
            for k in range(2):
                cur[k], vel[k] = spring(cur[k], goal[k], vel[k], ts_, dt)
            head[i] = cur

        # Target-arrival overshoot + habit drift + incidental head gestures
        kick = np.zeros((n, 2))
        for i in np.where(self.target_change)[0]:
            if i == 0:
                continue
            dv = np.sign([ty[i] - ty[i - 1], tp[i] - tp[i - 1]])
            k = rng.uniform(2.0, 3.5) * sh
            add_at(kick[:, 0], i + self.F(0.15), bump(self.F(0.6)), dv[0] * k)
            add_at(kick[:, 1], i + self.F(0.15), bump(self.F(0.6)), dv[1] * k * 0.5)
            self.log(i, "target", "%.0f/%.0f" % (ty[i], tp[i]))

        hab_p = soft(held_random(rng, n, dt, 0.5, 2.5, 1.5, 6), 2.0, dt) * self.k_restless * self.amb
        hab_y = soft(held_random(rng, n, dt, -5, 5, 2, 10), 2.5, dt) * self.k_restless * self.amb
        g = {k: self.S("gest_" + k) for k in ("pitch", "yaw", "roll")}
        f = self.F(rng.uniform(1, 4))
        while f < n:
            if not self.talk[f]:
                ax = rng.choice(["pitch", "yaw", "roll", "pitch yaw", "roll yaw"])
                a = rng.uniform(0.8, 2.5) * sh * self.k_restless * self.amb * rng.choice([-1, 1])
                L = self.F(rng.uniform(1.0, 2.5))
                e = settle(L)
                for k in ax.split():
                    add_at(g[k], f, e, a)
                add_at(self.S("mouthPress"), f, bump(L), rng.uniform(0.05, 0.12) * P["scale"]["face"])
                self.log(f, "gesture", ax)
            f += self.F(gamma_interval(rng, float(lerp(3.5, 7.0, P["personality"]["stability"])), 2.0, 1.0) / max(self.amb, 0.25)) + self.F(1.5)

        yaw = (head[:, 0] + hab_y) * sh + kick[:, 0] + g["yaw"]
        pitch = (head[:, 1] + hab_p) * sh + kick[:, 1] + P["habit"]["head_pitch"] + g["pitch"]
        roll = P["habit"]["head_roll"] + lowpass(-0.2 * yaw, 0.8, dt) + g["roll"]
        self.S("head_yaw")[:] += yaw * 0.72
        self.S("head_pitch")[:] += pitch * 0.8
        self.S("head_roll")[:] += roll
        self.S("neck_yaw")[:] += lowpass(yaw * 0.28, 0.25, dt)
        self.S("neck_pitch")[:] += lowpass(pitch * 0.2, 0.25, dt)
        self.S("neck_roll")[:] += lowpass(-roll * 0.15, 0.4, dt)
        self.S("chest_yaw")[:] += lowpass(np.clip(ty * 0.15, -10, 10), 0.8, dt) * self.stand
        self.S("chest_pitch")[:] += lowpass(np.clip(tp * 0.08, -3, 3), 0.8, dt)

        # Vestibulo-ocular reflex: eyes cancel incidental head motion to hold gaze on target
        ey = ty - yaw + eye_rel[:, 0]
        ep = tp - (pitch - P["habit"]["head_pitch"]) + eye_rel[:, 1]
        hold = max(self.F(0.05), 1)
        ey = np.repeat(ey[::hold], hold)[:n] + micro[:, 0]
        ep = np.repeat(ep[::hold], hold)[:n] + micro[:, 1]
        self.eye_yaw = np.clip(ey, -EYE_RANGE[0] * 1.6, EYE_RANGE[0] * 1.6)
        self.eye_pitch = np.clip(ep, -EYE_RANGE[1] * 1.6, EYE_RANGE[1] * 1.6)
        self.S("eye_yaw")[:] += self.eye_yaw
        self.S("eye_pitch")[:] += self.eye_pitch

        lp = np.clip(self.eye_pitch / 20.0, -1, 1)
        self.S("lid_follow")[:] += lowpass(np.where(lp > 0, 0.35 * lp, 0.0), 0.12, dt) * se
        self.S("eyeWide")[:] += lowpass(np.where(lp < 0, -0.12 * lp, 0.0), 0.12, dt) * se
        self.S("lid_follow")[:] += soft(held_random(rng, n, dt, 0.02, 0.1, 3, 8), 2.0, dt) * se
        dist = np.asarray(T.get("look_dist", np.full(n, 2.5)), dtype=float)[:n]
        self.focus = lowpass(np.where(self.mode == 3, 8.0, dist), 0.25, dt)

    def _body(self):
        n, dt, rng, P = self.n, self.dt, self.sub_rng(5), self.P
        sb = P["scale"]["body"] * self.amb
        ku = self.k_restless

        # Weight shifts onto alternating legs
        f, sgn = self.F(rng.uniform(0.5, 2.0)), P["habit"]["weight_side"]
        while f < n:
            amp = rng.uniform(0.015, 0.04) * sb * sgn
            ramp = self.F(rng.uniform(1.2, 2.2))
            e = ramp_hold(ramp, self.F(rng.uniform(0.3, 1.5)), ramp)
            add_at(self.S("hip_x"), f, e, amp)
            add_at(self.S("hip_z"), f, e, -abs(amp) * 0.2)
            add_at(self.S("hip_roll"), f, e, -sgn * rng.uniform(1.0, 2.2) * sb)
            add_at(self.S("hip_yaw"), f, e, rng.uniform(-1.2, 1.2) * sb)
            self.log(f, "weight", "%+.0f mm" % (amp * 1000))
            f += len(e) + self.F(rng.uniform(3, 9) / (ku * max(self.amb, 0.25)))
            sgn = -sgn if rng.uniform() < 0.75 else sgn

        # Fore/aft sway
        f, sgn = self.F(rng.uniform(0.5, 2.0)), 1
        while f < n:
            ramp = self.F(rng.uniform(2, 6) * 0.5)
            add_at(self.S("hip_y"), f, ramp_hold(ramp, 1, ramp), rng.uniform(0.004, 0.01) * sb * sgn)
            f += 2 * ramp
            sgn = -sgn

        self.S("spine_yaw")[:] += soft(held_random(rng, n, dt, -2.5, 2.5, 4, 12), 3.0, dt) * sb
        hr = self.S("head_roll") - P["habit"]["head_roll"]
        self.S("spine_roll")[:] += lowpass(hr * 0.12, 2.5, dt) * sb
        self.S("chest_roll")[:] += lowpass(hr * 0.15, 1.5, dt) * sb
        self.S("hip_yaw")[:] += lowpass(self.S("head_yaw") * 0.05, 3.0, dt) * sb
        lift = lowpass(lerp(0.0, 1.8, self.A) * P["scale"]["body"], 1.0, dt)
        for sd in "lr":
            self.S("clav_lift_" + sd)[:] += lift

        self._shoulders(rng, sb, ku)
        self._steps(rng, ku)
        self._arms(rng, ku)

        for k in ("hip_x", "hip_y", "hip_z", "hip_roll", "hip_yaw", "spine_yaw",
                  "foot_l_x", "foot_l_y", "foot_l_z", "foot_r_x", "foot_r_y", "foot_r_z"):
            if k in self.sig:
                self.sig[k] *= self.stand

    def _shoulders(self, rng, sb, ku):
        n, dt = self.n, self.dt
        for sd in "lr":
            self.S("clav_lift_" + sd)[:] += soft(held_random(rng, n, dt, -1.5, 1.5, 3, 8), 2.5, dt) * sb
            self.S("clav_back_" + sd)[:] += soft(held_random(rng, n, dt, -1.2, 1.2, 4, 10), 3.0, dt) * sb
        f = self.F(rng.uniform(1, 5))
        while f < n:
            kind = rng.choice(["shrug", "one", "roll", "settle"], p=[0.25, 0.25, 0.3, 0.2])
            a = sb * ku
            if kind == "shrug":
                L = self.F(rng.uniform(1.0, 1.8))
                e = ramp_hold(L * 0.35, L * 0.2, L * 0.45)
                amp = rng.uniform(3, 6) * a
                add_at(self.S("clav_lift_l"), f, e, amp)
                add_at(self.S("clav_lift_r"), f, e, amp * rng.uniform(0.7, 1.0))
            elif kind == "one":
                L = self.F(rng.uniform(0.8, 1.5))
                add_at(self.S("clav_lift_" + rng.choice(["l", "r"])), f, bump(L), rng.uniform(2.5, 5.0) * a)
            elif kind == "roll":
                sd = rng.choice(["l", "r"])
                L = self.F(rng.uniform(1.6, 2.6))
                amp = rng.uniform(2.5, 5.0) * a
                add_at(self.S("clav_lift_" + sd), f, bump(L), amp)
                add_at(self.S("clav_back_" + sd), f + int(L * 0.25), bump(int(L * 0.7)), amp * 0.8)
            else:
                L = self.F(rng.uniform(2.0, 4.0))
                e = ramp_hold(L * 0.3, L * 0.4, L * 0.3)
                amp = -rng.uniform(1.5, 3.0) * a
                add_at(self.S("clav_lift_l"), f, e, amp)
                add_at(self.S("clav_lift_r"), f, e, amp)
            self.log(f, "shoulder", kind)
            f += L + self.F(rng.uniform(5, 12) / max(ku * self.amb, 0.1))

    def _steps(self, rng, ku):
        ST, n = self.P["steps"], self.n
        if not ST.get("enable", True) or float(ST.get("rate", 1.0)) <= 0:
            return
        pos = {"l": np.zeros(2), "r": np.zeros(2)}
        f = self.F(rng.uniform(4, 10))
        sb = self.P["scale"]["body"]
        while f < n:
            sd = rng.choice(["l", "r"])
            sg = 1 if sd == "l" else -1
            tgt = np.array([rng.uniform(0.02, 0.05) * sg, rng.uniform(-0.03, 0.04)]) * float(ST.get("amp", 1.0))
            if np.linalg.norm(pos[sd] + tgt) > 0.07:
                tgt = -pos[sd] * rng.uniform(0.6, 1.0)
            pre, L = self.F(0.45), self.F(rng.uniform(0.45, 0.65))
            add_at(self.S("hip_x"), f - pre, ramp_hold(pre, L + self.F(0.3), self.F(1.2)), -sg * rng.uniform(0.012, 0.025) * sb)
            add_at(self.S("foot_%s_z" % sd), f, bump(L), rng.uniform(0.02, 0.03))
            tr = smoothstep(np.linspace(0, 1, max(L, 2)))
            for k, ax in enumerate("xy"):
                s = self.S("foot_%s_%s" % (sd, ax))
                add_at(s, f, tr, tgt[k])
                if f + len(tr) < n:
                    s[f + len(tr):] += tgt[k]
            pos[sd] = pos[sd] + tgt
            self.log(f, "step", sd)
            f += L + self.F(rng.uniform(8, 20) / max(float(ST.get("rate", 1.0)) * ku * self.amb, 0.1))

    def _arms(self, rng, ku):
        n, dt = self.n, self.dt
        sa = self.P["scale"]["arms"] * self.amb
        sfg = self.P["scale"]["fingers"]
        for sd in "lr":
            for name, lo, hi, a, b in (
                ("arm_%s_swing", -2.0, 2.0, 3, 9), ("arm_%s_out", -1.5, 1.5, 4, 10),
                ("arm_%s_elbow", -2.0, 3.0, 3, 8), ("hand_%s_flex", -4.0, 4.0, 2, 6),
                ("hand_%s_side", -3.0, 3.0, 3, 7),
            ):
                self.S(name % sd)[:] += soft(held_random(rng, n, dt, lo, hi, a, b), 2.5, dt) * sa
            self.S("fingers_%s" % sd)[:] += (8.0 + soft(held_random(rng, n, dt, -4, 6, 3, 8), 2.0, dt)) * sfg
            self.S("thumb_%s" % sd)[:] += (4.0 + soft(held_random(rng, n, dt, -2, 4, 3, 8), 2.0, dt)) * sfg
            for k, fn in enumerate(("index", "middle", "ring", "pinky")):
                self.S("finger_%s_%s" % (sd, fn))[:] += soft(held_random(rng, n, dt, -3, 3 + k, 4, 11), 2.0, dt) * sfg

        f = self.F(rng.uniform(2, 6))
        while f < n:
            sd = rng.choice(["l", "r"])
            kind = rng.choice(["curl", "wrist", "thumb", "elbow"], p=[0.35, 0.25, 0.2, 0.2])
            a = ku * self.amb
            if kind == "curl":
                L = self.F(rng.uniform(0.8, 1.6))
                add_at(self.S("fingers_" + sd), f, ramp_hold(L * 0.3, L * 0.3, L * 0.4), rng.uniform(8, 20) * a * sfg)
            elif kind == "wrist":
                L = self.F(rng.uniform(1.0, 2.0))
                add_at(self.S("hand_%s_side" % sd), f, bump(L), rng.uniform(5, 12) * a * rng.choice([-1, 1]) * self.P["scale"]["arms"])
            elif kind == "thumb":
                L = self.F(rng.uniform(0.25, 0.4))
                for k in range(int(rng.integers(2, 4))):
                    add_at(self.S("thumb_" + sd), f + k * L, bump(L), rng.uniform(6, 12) * a * sfg)
                L *= 3
            else:
                L = self.F(rng.uniform(1.2, 2.2))
                add_at(self.S("arm_%s_elbow" % sd), f, bump(L), rng.uniform(3, 6) * a * self.P["scale"]["arms"])
            self.log(f, "fidget", "%s %s" % (sd, kind))
            f += L + self.F(rng.uniform(4, 12) / max(ku * self.amb, 0.2))

        loco_fade = lerp(1.0, 0.3, self.loco)
        for sd in "lr":
            for k in ("arm_%s_swing", "arm_%s_out", "arm_%s_elbow", "hand_%s_flex", "hand_%s_side"):
                self.S(k % sd)[:] *= loco_fade

    def _blinks(self):
        n, dt, rng = self.n, self.dt, self.sub_rng(6)
        sc, out = self.P["scale"]["blink"], self.S("blink")
        if sc <= 1e-6:
            return
        base = float(self.P["blink"].get("rate", 0.0))
        shift = (np.abs(np.diff(self.eye_yaw, prepend=self.eye_yaw[0]))
                 + np.abs(np.diff(self.S("head_yaw"), prepend=self.S("head_yaw")[0])) * 2.0)
        ends = set(int(e) for e in self.talk_ends)
        i, last = 0, -10.0
        nxt = gamma_interval(rng, 60.0 / max(base or 14.0, 1.0), 2.5, 0.6)
        while i < n:
            t, since = i * dt, i * dt - last
            rate = (base or float(lerp(13, 20, self.A[i]))) * (1.4 if self.talk[i] else 1.0) * (
                0.7 if self.mode[i] == 0 and not self.talk[i] else 1.0) * sc
            why = None
            if since >= nxt:
                why = "spontaneous"
            elif since > 0.6 and shift[i] > 8.0 and rng.uniform() < 0.6:
                why = "gaze shift"
            elif since > 0.6 and i in ends and rng.uniform() < 0.6:
                why = "phrase end"
            if why:
                e = ramp_hold(max(self.F(0.09), 3), 1, max(self.F(rng.uniform(0.16, 0.24)), 5))
                add_at(out, i, e, 1.0)
                last = t
                self.log(i, "blink", why)
                if rng.uniform() < 0.08:
                    add_at(out, i + len(e) + self.F(0.1), e, 1.0)
                    last = t + 0.35
                nxt = gamma_interval(rng, 60.0 / max(rate, 1.0), 2.5, 0.6)
                i += len(e)
                continue
            i += 1
        np.clip(out, 0, 1, out=out)

    def _face(self):
        n, dt, rng = self.n, self.dt, self.sub_rng(7)
        sf, st = self.P["scale"]["face"] * self.k_express, self.P["scale"]["tics"]
        A, V = self.A, self.V
        REST = (
            ("mouthPress", 0.04, 0.12, lambda a, v: 1.0),
            ("smile", 0.03, 0.08, lambda a, v: 0.3 + 1.5 * v),
            ("frown", 0.03, 0.07, lambda a, v: 1.0 - v),
            ("browInnerUp", 0.04, 0.10, lambda a, v: 0.4 + a),
            ("browDown", 0.04, 0.12, lambda a, v: (1.0 - v) + a * 0.5),
            ("cheekSquint", 0.03, 0.08, lambda a, v: 0.4 + v),
            ("mouthPucker", 0.06, 0.16, lambda a, v: 0.5),
            ("noseSneer", 0.02, 0.05, lambda a, v: (1.0 - v) * 0.5 + 0.1),
            ("mouthStretch", 0.02, 0.05, lambda a, v: 0.3 + a),
        )
        f, cur = 0, None
        while f < n:
            w = np.maximum([r[3](A[f], V[f]) * (0.0 if r[0] == cur else 1.0) for r in REST], 0.0)
            w /= w.sum()
            r = REST[rng.choice(len(REST), p=w)]
            L, xf = self.F(gamma_interval(rng, 4.0, 3.0, 1.5)), self.F(0.8)
            add_at(self.S("rest_" + r[0]), f, ramp_hold(xf, max(L - xf, 1), xf), rng.uniform(r[1], r[2]) * sf * self.var[f, 1])
            cur = r[0]
            f += L

        bu, bd, bi, sm, sms = (np.zeros(n) for _ in range(5))
        side = 1 if self.P["habit"]["smile_side"] == "L" else -1
        for f in np.where(self.mode_start)[0]:
            m, a, v = self.mode[f], A[f], V[f]
            L, r = self.F(rng.uniform(1.0, 4.0)), rng.uniform()
            if m == 1 and r < 0.7:
                bd[f:f + L] = rng.uniform(0.15, 0.3) * (0.6 + a * 0.6)
            elif m == 0 and r < 0.4 and self.target_change[max(f - 5, 0):f + 5].any():
                bu[f:f + L] = rng.uniform(0.15, 0.3)
            elif a > 0.55 and v < 0.45 and r < 0.6:
                bi[f:f + L] = rng.uniform(0.2, 0.45)
            if v > lerp(0.75, 0.5, a) and rng.uniform() < lerp(0.2, 0.6, v):
                if rng.uniform() < 0.6:
                    sm[f:f + L] = lerp(0.15, 0.4, v)
                else:
                    sms[f:f + L] = lerp(0.15, 0.35, v)

        self.S("browUp")[:] += asym_lowpass(bu, 0.3, 1.2, dt) * sf
        self.S("browDown")[:] += asym_lowpass(bd, 0.9, 0.25, dt) * sf
        self.S("browInnerUp")[:] += asym_lowpass(bi, 1.5, 0.6, dt) * sf
        self.S("smile")[:] += asym_lowpass(sm, 0.5, lerp(0.5, 1.4, float(V.mean())), dt) * sf
        self.S("smile_side")[:] += asym_lowpass(sms, 0.5, 1.0, dt) * sf * side

        TICS = (
            ("nasalFlare", 1.0, (0.15, 0.35), (0.8, 1.3)),
            ("mouthPress_side", 1.5, (0.10, 0.20), (0.7, 1.1)),
            ("cheekSquint", 2.0, (0.10, 0.25), (0.6, 0.9)),
            ("eyeWide", 0.5, (0.05, 0.12), (0.5, 1.0)),
            ("eyeSquint", 1.0, (0.08, 0.20), (0.9, 1.4)),
            ("mouthRollLower", 0.3, (0.10, 0.20), (1.5, 3.0)),
            ("browDown", 2.5, (0.12, 0.30), (0.5, 1.2)),
            ("mouthPucker", 2.0, (0.15, 0.35), (0.6, 1.4)),
        )
        for name, per_min, (a0, a1), (d0, d1) in TICS:
            p_step = 1.0 - math.exp(-(per_min / 60.0) * st * self.k_restless * dt)
            f = 0
            while f < n:
                if rng.uniform() < p_step:
                    L = self.F(rng.uniform(d0, d1))
                    add_at(self.S("tic_" + name), f, muscle(L, rng), rng.uniform(a0, a1) * sf)
                    self.log(f, "tic", name)
                    f += L + self.F(0.5)
                else:
                    f += 1

        f = self.F(rng.uniform(15, 50))
        while f < n:
            add_at(self.S("neckSwallow"), f, bump(self.F(0.8)), rng.uniform(0.5, 0.8))
            self.log(f, "swallow")
            f += self.F(rng.uniform(40, 90))
        for e in self.talk_ends:
            if rng.uniform() < 0.25:
                add_at(self.S("neckSwallow"), e + self.F(rng.uniform(0.3, 0.8)), bump(self.F(0.8)), 0.6)

    def _talking(self):
        rng = self.sub_rng(8)
        st = self.P["scale"]["talk"] * self.k_express
        for s, e in zip(self.talk_starts, self.talk_ends):
            f = s
            while f < e:
                L = self.F(rng.uniform(0.35, 0.7))
                a = rng.uniform(0.4, 1.6) * st
                r = rng.uniform()
                if r < 0.4:
                    add_at(self.S("head_pitch"), f, settle(L, 0.35), a * rng.choice([1, 1, 1, -1]))
                elif r < 0.6:
                    add_at(self.S("head_roll"), f, settle(L, 0.35), a * 0.7 * rng.choice([-1, 1]))
                if rng.uniform() < 0.5:
                    add_at(self.S("cheekSquint"), f, bump(self.F(rng.uniform(0.3, 0.6))), rng.uniform(0.02, 0.15) * st)
                if rng.uniform() < 0.4:
                    add_at(self.S("eyeWide"), f, bump(self.F(rng.uniform(0.3, 0.5))), rng.uniform(0.03, 0.1) * st)
                f += max(L, 1)
            if rng.uniform() < 0.35:
                add_at(self.S("browUp"), s - self.F(0.1), ramp_hold(self.F(0.2), e - s, self.F(0.4)), rng.uniform(0.08, 0.18) * st)
            self.log(s, "talk", "phrase")


# ------------------------------------------------------------------------------------------------ output routing
BODY = {
    "head": {"pitch": [("head_pitch", 1)], "yaw": [("head_yaw", 1)], "roll": [("head_roll", 1)]},
    "neck": {"pitch": [("neck_pitch", 1)], "yaw": [("neck_yaw", 1)], "roll": [("neck_roll", 1)]},
    "chest": {"pitch": [("chest_pitch", 1)], "yaw": [("chest_yaw", 1)], "roll": [("chest_roll", 1)]},
    "spine": {"pitch": [("spine_pitch", 1)], "yaw": [("spine_yaw", 1)], "roll": [("spine_roll", 1)]},
    "hips": {"yaw": [("hip_yaw", 1)], "roll": [("hip_roll", 1)], "x": [("hip_x", 1)], "y": [("hip_y", 1)], "z": [("hip_z", 1)]},
}
for _s in "lr":
    BODY["shoulder_" + _s] = {"lift": [("clav_lift_" + _s, 1)], "back": [("clav_back_" + _s, 1)]}
    BODY["upper_arm_" + _s] = {"swing": [("arm_%s_swing" % _s, 1)], "out": [("arm_%s_out" % _s, 1)]}
    BODY["forearm_" + _s] = {"bend": [("arm_%s_elbow" % _s, 1)]}
    BODY["hand_" + _s] = {"bend": [("hand_%s_flex" % _s, 1)], "side": [("hand_%s_side" % _s, 1)]}
    BODY["foot_" + _s] = {"x": [("foot_%s_x" % _s, 1)], "y": [("foot_%s_y" % _s, 1)], "z": [("foot_%s_z" % _s, 1)]}

FACE = {
    "eyeBlinkLeft": [("blink", 1), ("lid_follow", 1)],
    "eyeBlinkRight": [("blink", 1), ("lid_follow", 1)],
    "eyeSquintLeft": [("tic_eyeSquint", 1), ("lid_follow", 0.4)],
    "eyeSquintRight": [("tic_eyeSquint", 1), ("lid_follow", 0.4)],
    "eyeWideLeft": [("eyeWide", 1), ("tic_eyeWide", 1)],
    "eyeWideRight": [("eyeWide", 1), ("tic_eyeWide", 1)],
    "browInnerUp": [("browInnerUp", 1), ("rest_browInnerUp", 1)],
    "browDownLeft": [("browDown", 1), ("rest_browDown", 1), ("tic_browDown", 1)],
    "browDownRight": [("browDown", 1), ("rest_browDown", 1), ("tic_browDown", 1)],
    "browOuterUpLeft": [("browUp", 1)],
    "browOuterUpRight": [("browUp", 1)],
    "cheekSquintLeft": [("rest_cheekSquint", 1), ("tic_cheekSquint", 1), ("cheekSquint", 1)],
    "cheekSquintRight": [("rest_cheekSquint", 1), ("tic_cheekSquint", 1), ("cheekSquint", 1)],
    "mouthSmileLeft": [("smile", 1), ("rest_smile", 1), ("smile_side", 1)],
    "mouthSmileRight": [("smile", 1), ("rest_smile", 1), ("smile_side", -1)],
    "mouthFrownLeft": [("rest_frown", 1)],
    "mouthFrownRight": [("rest_frown", 1)],
    "mouthPressLeft": [("rest_mouthPress", 1), ("mouthPress", 1), ("tic_mouthPress_side", 1)],
    "mouthPressRight": [("rest_mouthPress", 1), ("mouthPress", 1)],
    "mouthPucker": [("rest_mouthPucker", 1), ("tic_mouthPucker", 1)],
    "noseSneerLeft": [("rest_noseSneer", 1)],
    "noseSneerRight": [("rest_noseSneer", 1)],
    "mouthStretchLeft": [("rest_mouthStretch", 1)],
    "mouthStretchRight": [("rest_mouthStretch", 1)],
    "mouthRollLower": [("tic_mouthRollLower", 1)],
    "jawOpen": [("jaw_breath", 1)],
    "nasalFlare": [("nasalFlare", 1), ("tic_nasalFlare", 1)],
    "neckSwallow": [("neckSwallow", 1)],
    "breathChest": [("breathChest", 1)],
    "breathBelly": [("breathBelly", 1)],
}


def _compose(sig, terms, n):
    v = np.zeros(n)
    used = False
    for name, g in terms:
        if name in sig:
            v = v + g * sig[name]
            used = True
    return v if used else None


def simulate(profile, timeline, fps, n):
    s = Sim(profile, timeline, fps, n).run()
    # Smooth ease-in from exact 0.0 on frame 1 (with 2-frame zero anchor so Gaussian smoothing
    # in Writer never leaks non-zero motion back onto frame 1!)
    fade_s = float(s.P.get("fade_in", 0.40))
    if fade_s > 1e-4 and n > 2:
        n_fi = max(3, min(n, int(round(fade_s * fps))))
        fi = np.ones(n, dtype=float)
        fi[0] = 0.0
        fi[1:n_fi] = smoothstep(np.linspace(0.0, 1.0, n_fi - 1))
    else:
        fi = None

    body = {}
    for part, axes in BODY.items():
        d = {ax: (v * fi if fi is not None else v)
             for ax, terms in axes.items() for v in [_compose(s.sig, terms, n)] if v is not None}
        if d:
            body[part] = d
    finger = {
        sd: {fn: (s.sig.get("fingers_" + sd, np.zeros(n)) + s.sig.get("finger_%s_%s" % (sd, fn), 0)) * (fi if fi is not None else 1.0)
             for fn in ("index", "middle", "ring", "pinky")}
        for sd in "lr"
    }
    for sd in "lr":
        finger[sd]["thumb"] = s.sig.get("thumb_" + sd, np.zeros(n)) * (fi if fi is not None else 1.0)
    face = {}
    for ch, terms in FACE.items():
        v = _compose(s.sig, terms, n)
        if v is not None:
            if fi is not None and "blink" not in ch.lower():
                v = v * fi
            face[ch] = np.clip(v, 0.0, 1.0)
    ey = s.eye_yaw * fi if fi is not None else s.eye_yaw
    ep = s.eye_pitch * fi if fi is not None else s.eye_pitch
    return dict(
        body=body, fingers=finger, face=face,
        eyes={"yaw": ey, "pitch": ep},
        focus=s.focus, talking=s.talk, events=s.events, mode=s.mode, profile=s.P, fade_in_mask=fi,
    )
