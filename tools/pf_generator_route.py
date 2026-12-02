# Pathfynder network generator, ROUTE layout (v10): the light hero reference rebuilt 1:1.
# "See The Route. Stop The Attack."
# Pure Python (no numpy) so the SAME code runs inside Houdini (Python SOP) and outside it.
#
# Input: the 2D trace of the reference frame (pf_ref_trace_v001.json, made by pf_trace_reference.py): every survey
# line of the landform with its ink per vertex, the grey sub-paths, the hosts, the specks, the attack path and the
# labels, all in the reference's page pixels (1134 x 791).
# This generator builds the landform in 3D (a dome where the reference's contour rings sit, a ridge along the fold,
# a gentle swell) and lifts every traced point onto it through the render camera: each point travels down its
# camera ray until it lands on the land. From the home camera the scene is the reference, line for line; move the
# camera and it is a real landform (parallax, the dome rising, the ridge folding).
import math

DEFAULTS = dict(
    dome=3.2,           # summit height (where the contour rings are)
    dome_w=5.5,         # summit footprint
    ridge=1.4,          # the fold running from DC-03 up to the summit
    swell=0.35,         # gentle undulation of the land
    lift_path=0.35,     # the attack path floats this far above the land
    lift_net=0.12,      # grey sub-paths and hosts
    lift_stray=0.6,     # hosts floating off the edge
    overscan=300.0,     # px: survey lines that touch the reference's right/bottom border carry on this far past it
)

# render camera (home pose): a real lens on a real sensor. 35 mm on full frame, 16:9 extraction (36 x 20.25 mm), the
# height of a drone over the land (1 unit = 1 m: 24 m up, 38 m from the target). The reference frame is the
# camera's full frame height (791 px); the 16:9 plate extends it to the left with a lens shift.
CAM_POS = (0.0, 24.0, 30.0)
CAM_TGT = (0.0, 0.0, -2.0)
FOCAL_MM = 35.0
SENSOR_MM = (36.0, 20.25)
PLATE_ASPECT = SENSOR_MM[0] / SENSOR_MM[1]
VFOV = math.degrees(2 * math.atan(SENSOR_MM[1] / 2 / FOCAL_MM))
REF_W, REF_H = 1134.0, 791.0

# reference anchors (page px): the contour rings' centre, the fold
RINGS_PX = (1040.0, 212.0)
FOLD_PX = ((790.0, 270.0), (960.0, 158.0))


def _sub(a, b):
    return [a[i] - b[i] for i in range(3)]


def _norm(v):
    L = math.sqrt(sum(c * c for c in v))
    return [c / L for c in v]


def cam_basis():
    f = _norm(_sub(CAM_TGT, CAM_POS))
    r = _norm([-f[2], 0.0, f[0]])
    u = [r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0]]
    return f, r, u


_B = cam_basis()


def ray(px, py):
    tv = math.tan(math.radians(VFOV) / 2)
    u = (px - REF_W / 2) / (REF_H / 2) * tv
    v = -(py - REF_H / 2) / (REF_H / 2) * tv
    f, r, up = _B
    return _norm([f[i] + r[i] * u + up[i] * v for i in range(3)])


def plane_hit(px, py, y):
    d = ray(px, py)
    t = (y - CAM_POS[1]) / d[1]
    return [CAM_POS[i] + d[i] * t for i in range(3)]


class Land:
    def __init__(self, P):
        self.P = P
        c = plane_hit(RINGS_PX[0], RINGS_PX[1], P["dome"])        # the rings' centre sits on the summit
        self.dx, self.dz = c[0], c[2]
        a = plane_hit(FOLD_PX[0][0], FOLD_PX[0][1], P["ridge"] * 0.5)
        b = plane_hit(FOLD_PX[1][0], FOLD_PX[1][1], P["ridge"])
        self.ra, self.rb = (a[0], a[2]), (b[0], b[2])

    def height(self, x, z):
        P = self.P
        w = P["dome_w"]
        h = P["dome"] * math.exp(-((x - self.dx) / w) ** 2 - ((z - self.dz) / (w * 0.8)) ** 2)
        ax, az = self.ra
        bx, bz = self.rb
        vx, vz = bx - ax, bz - az
        t = max(0.0, min(1.0, ((x - ax) * vx + (z - az) * vz) / (vx * vx + vz * vz)))
        d2 = (x - ax - vx * t) ** 2 + (z - az - vz * t) ** 2
        h += P["ridge"] * (0.45 + 0.55 * t) * math.exp(-d2 / 1.2)
        h += P["swell"] * math.sin(0.31 * x + 0.7) * math.sin(0.23 * z + 1.3)
        return h

    def land_on(self, px, py, lift=0.0):
        """walk down the camera ray through (px, py) until it meets the land (+ lift): the first hit"""
        d = ray(px, py)
        C = CAM_POS
        f = lambda t: C[1] + d[1] * t - self.height(C[0] + d[0] * t, C[2] + d[2] * t) - lift
        t0, step = 5.0, 0.4
        f0 = f(t0)
        t1 = t0
        for _ in range(600):
            t1 = t0 + step
            f1 = f(t1)
            if f1 <= 0:
                break
            t0, f0 = t1, f1
        else:
            t1 = (lift - C[1]) / d[1]           # never met it: the base level
            return [C[i] + d[i] * t1 for i in range(3)]
        for _ in range(24):                    # bisection
            tm = 0.5 * (t0 + t1)
            if f(tm) > 0:
                t0 = tm
            else:
                t1 = tm
        t = 0.5 * (t0 + t1)
        return [C[i] + d[i] * t for i in range(3)]


def extend_past_frame(lines, ext):
    """lines that run into the reference's right or bottom border carry on past it along their own direction (ext px),
    so a little camera orbit never shows where the trace was cut"""
    out = []
    for fl in lines:
        pts = [fl[k:k + 3] for k in range(0, len(fl), 3)]
        if all(p[0] > REF_W - 10 for p in pts):          # slivers along the screenshot's right border: not land
            continue
        for end in (0, 1):
            seq = pts if end == 1 else pts[::-1]
            x, y = seq[-1][0], seq[-1][1]
            right, bottom = x > REF_W - 8, y > REF_H - 8
            if (right or bottom) and len(seq) >= 3 and ext > 0:
                j = max(0, len(seq) - 6)
                dx, dy = x - seq[j][0], y - seq[j][1]
                L = math.hypot(dx, dy)
                if L > 1e-6:
                    dx, dy = dx / L, dy / L
                    if (right and dx > 0.3) or (bottom and dy > 0.3):    # heading out through that border
                        ink = seq[-1][2]
                        n = int(ext / 8.0)
                        seq = seq + [[x + dx * 8 * i, y + dy * 8 * i, ink] for i in range(1, n + 1)]
            pts = seq if end == 1 else seq[::-1]
        out.append([c for p in pts for c in p])
    return out


def r3(v):
    return [round(v[0], 3), round(v[1], 3), round(v[2], 3)]


def make_network(trace, params=None):
    P = dict(DEFAULTS)
    if params:
        P.update(params)
    land = Land(P)
    lines = []
    for fl in extend_past_frame(trace["lines"], P["overscan"]):
        out = []
        for k in range(0, len(fl), 3):
            p = land.land_on(fl[k], fl[k + 1])
            out += r3(p) + [fl[k + 2]]
        lines.append(out)
    net = []
    for n in trace["net"]:
        pts = []
        for x, y in n["pts"]:
            stray = any(abs(x - s[0]) < 1 and abs(y - s[1]) < 1 for s in trace["strays"])
            pts.append(r3(land.land_on(x, y, P["lift_stray"] if stray else P["lift_net"])))
        net.append(dict(kind=n["kind"], pts=pts))
    hosts = [r3(land.land_on(x, y, P["lift_net"])) + [ink] for x, y, ink in trace["nodes"]]
    netnodes = [r3(land.land_on(x, y, P["lift_net"])) for x, y in trace["netnodes"]]
    strays = [r3(land.land_on(x, y, P["lift_stray"])) for x, y in trace["strays"]]
    dust = [r3(land.land_on(x, y)) + [ink] for x, y, ink in trace["dust"]]
    route = [r3(land.land_on(x, y, P["lift_path"])) for x, y in trace["route"]]
    ctx = [dict(p=r3(land.land_on(c["p"][0], c["p"][1], P["lift_net"])), text=c["text"]) for c in trace["ctx"]]
    return dict(
        schema=5,
        layout="route",
        params=P,
        camera=dict(pos=list(CAM_POS), target=list(CAM_TGT), vfov=round(VFOV, 5), focal_mm=FOCAL_MM, sensor_mm=list(SENSOR_MM), plate_aspect=round(PLATE_ASPECT, 6), ref=[REF_W, REF_H]),
        land=dict(dome=[round(land.dx, 3), round(land.dz, 3)], fold=[list(land.ra), list(land.rb)]),
        lines=lines, net=net, hosts=hosts, netnodes=netnodes, strays=strays, dust=dust,
        route=route, labels=trace["labels"], ctx=ctx,
        note="Sample scenario for exploration. Hosts and addresses are illustrative.",
    )


if __name__ == "__main__":
    import json
    import sys
    trace = json.load(open(sys.argv[1] if len(sys.argv) > 1 else "pf_ref_trace_v001.json"))
    data = make_network(trace)
    out = sys.argv[2] if len(sys.argv) > 2 else "pf_route_v001.json"
    with open(out, "w") as f:
        json.dump(data, f, separators=(",", ":"))
    print(out, len(data["lines"]), "lines", len(data["hosts"]), "hosts", len(data["net"]), "net")
