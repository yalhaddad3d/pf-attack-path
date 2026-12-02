# Pathfynder WEB PLATE, ROUTE (Maya + Arnold): the Arnold render behind the v10 light hero (1:1 with the reference)
# Run in Maya's Script Editor (Python tab) in a NEW scene saved in the Pathfynder project
# (e.g. scenes/pathfynder-route-01.ma), after pressing Export to Web on /obj/pf_web_route in Houdini.
#
# Nothing existing is deleted. What it does:
#   import    the newest data/web/pf_route_vNNN.abc as PFR_vNNN (hidden; the plate renders copies)
#   look      paper #f2f3ee; every survey line keeps the reference's ink (Cd.r from Houdini) as a flat colour (aiFlat),
#             so what renders is the reference's tone, line for line. Grey sub-paths, hosts, the dark attack path
#   motion    16 s seamless loop, the same maths as the website:
#               1.0-6.2 s  the path draws itself from 10.7.205.251 up to DC-03, a survey scan sweeps out with it
#               6.2-7.6 s  DC-03 locks (the website draws the crosshair pulse on top)
#               8.0 s      HOME: camera, path and lines sit exactly on the reference
#               14.6-15.8  the path fades back to its faint trace
#             the camera breathes around the land (yaw / tilt / dolly sines, all zero at 8 s) + a little handheld
#   framing   16:9 plate (full frame 36 x 20.25 mm). Its height is the reference's height, the land anchored right
#             (film offset), so the website crops it for any window and the labels stay locked
#   web data  web/data/pf_plate_vNNN.json + a "plates" entry (layout "route") in manifest.json
#
# Then: Render > Batch Render. Frames go to images/plate/pf_plate_vNNN/. Tell Claude when they exist (they get
# encoded to pf_plate_vNNN.mp4 for the page).
# COLOUR: the flat colours assume the plain sRGB view (not ACES); the script sets that for the render output.

import os
import re
import json
import math
import datetime
import maya.cmds as cmds
import maya.api.OpenMaya as om
import maya.api.OpenMayaAnim as oma

PROJECT = "E:/Studio Freight/Pathfynder"
WEB_DATA = PROJECT + "/web/data"
ABC_DIR = PROJECT + "/data/web"
PREVIEW = True            # True: 1280x720, lighter sampling. False: 1920x1080 final
FPS = 24

# ---- the loop: identical maths on the website (v10) ----
LOOP_T, HOME_T = 16.0, 8.0
ROUTE_RUN = (1.0, 6.2)
LIT_IN, LIT_OUT = (0.0, 0.6), (14.6, 15.8)
SCAN = (0.6, 6.6)
ORBIT, TILT, DOLLY, SHAKE = 1.5, 0.5, 0.01, 0.05     # very slight: the land's cut edge stays >70 px off frame

# ---- look (sRGB 0-255) ----
PAPER = (242, 243, 238)
INK = (40, 40, 38)        # survey lines: paper -> INK by the traced ink
LINE_GAIN = 0.8
NET = (110, 111, 108)
PATH_LIT, PATH_DIM = (78, 78, 77), (200, 201, 197)
HOST = (130, 131, 127)
NETNODE = (168, 169, 165)
DOF = True
DOF_APERTURE = 0.04       # gentle: the reference is crisp
MOTION_BLUR = True
VIEW = "sRGB"

SIG = dict(spacing=5.0, speed=3.2, length=1.2, beads=7, head=6.5)    # head size in reference px
NSIG = dict(spacing=7.0, speed=1.4, length=0.8, beads=4, head=3.2)
SIG_HEAD, SIG_TAIL = (14, 14, 14), (150, 151, 146)
NSIG_HEAD, NSIG_TAIL = (70, 71, 68), (190, 191, 186)


def ss(e0, e1, x):
    t = min(max((x - e0) / max(e1 - e0, 1e-9), 0.0), 1.0)
    return t * t * (3 - 2 * t)


def lit_at(t):
    return ss(*LIT_IN, t) * (1 - ss(*LIT_OUT, t))


def lin(c):
    c = c / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def L3(rgb):
    return tuple(lin(c) for c in rgb)


def hsh(a, b):
    x = math.sin(a * 12.9898 + b * 78.233) * 43758.5453
    return x - math.floor(x)


def ph(t, k=1):
    return 2 * math.pi * k * (t - HOME_T) / LOOP_T


def latest(pattern, folder):
    best, bv = None, -1
    for f in os.listdir(folder) if os.path.isdir(folder) else []:
        m = re.match(pattern, f)
        if m and int(m.group(1)) > bv:
            best, bv = f, int(m.group(1))
    return best, bv


def try_set(attr, *val, **kw):
    try:
        if cmds.objExists(attr):
            cmds.setAttr(attr, *val, **kw)
            return True
    except Exception as e:
        print("plate: could not set %s (%s)" % (attr, e))
    return False


def sg_for(mtl, shapes):
    sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=mtl.replace("_MTL", "_SG"))
    cmds.connectAttr(mtl + ".outColor", sg + ".surfaceShader")
    for s in shapes:
        cmds.sets(s, edit=True, forceElement=sg)
    return sg


# =========================================================================== source
abc, av = latest(r"pf_route_v(\d{3})\.abc$", ABC_DIR)
if not abc:
    raise RuntimeError("No Houdini export found (data/web/pf_route_vNNN.abc). Press Export to Web on /obj/pf_web_route first.")
SRC = "PFR_v%03d" % av
if not cmds.objExists(SRC):
    if not cmds.pluginInfo("AbcImport", q=True, loaded=True):
        cmds.loadPlugin("AbcImport")
    before = set(cmds.ls(assemblies=True))
    cmds.AbcImport(ABC_DIR + "/" + abc, mode="import")
    new = [n for n in cmds.ls(assemblies=True) if n not in before]
    cmds.group(new, name=SRC) if new else cmds.group(empty=True, name=SRC)
NET_JSON = json.load(open("%s/pf_route_v%03d.json" % (WEB_DATA, av)))
CAMD = NET_JSON["camera"]
HOME, TGT, VFOV = tuple(CAMD["pos"]), tuple(CAMD["target"]), CAMD["vfov"]
REF_W, REF_H = CAMD["ref"]

for base in ("PLATE_GEO", "PF_PLATE_CAM"):          # keep an earlier build, hidden
    if cmds.objExists(base):
        n = 1
        while cmds.objExists("%s_prev%d" % (base, n)):
            n += 1
        old = cmds.rename(base, "%s_prev%d" % (base, n))
        if base == "PLATE_GEO":
            cmds.setAttr(old + ".visibility", 0)
        for c in cmds.listRelatives(old, shapes=True, type="camera") or []:
            cmds.setAttr(c + ".renderable", 0)
        print("plate: earlier %s kept as %s" % (base, old))

ROUTE = [tuple(p) for p in NET_JSON["route"]]
CUM = [0.0]
for a, b in zip(ROUTE, ROUTE[1:]):
    CUM.append(CUM[-1] + math.dist(a, b))
RT = CUM[-1]


def d_on(pts, cum, p):
    best, bd = 0.0, 1e18
    for i, (a, b) in enumerate(zip(pts, pts[1:])):
        v = [b[k] - a[k] for k in range(3)]
        L2 = sum(x * x for x in v)
        t = 0.0 if L2 < 1e-12 else max(0.0, min(1.0, sum((p[k] - a[k]) * v[k] for k in range(3)) / L2))
        dd = sum((p[k] - a[k] - v[k] * t) ** 2 for k in range(3))
        if dd < bd:
            bd, best = dd, cum[i] + math.sqrt(L2) * t
    return best


def at(pts, cum, d):
    d = max(0.0, min(cum[-1], d))
    for i in range(len(cum) - 1):
        if cum[i + 1] >= d:
            t = (d - cum[i]) / max(cum[i + 1] - cum[i], 1e-9)
            return tuple(pts[i][k] + (pts[i + 1][k] - pts[i][k]) * t for k in range(3))
    return tuple(pts[-1])


NFR = int(round(LOOP_T * FPS))

# =========================================================================== PLATE_GEO: copies of the import, one per kind
cmds.setAttr(SRC + ".visibility", 0)
plate = cmds.group(empty=True, name="PLATE_GEO")
KINDS = ("grid", "net", "link", "route", "host", "netnode", "rnode")
KIND = {}
for m in cmds.listRelatives(SRC, allDescendents=True, type="mesh", fullPath=True) or []:
    if cmds.getAttr(m + ".intermediateObject"):
        continue
    names = m.split("|")
    kind = next((k for k in KINDS if any(n == k or n.startswith(k + "Shape") or n == k + "Shape" for n in names[-2:])), None)
    if not kind:
        continue
    tr = cmds.duplicate(cmds.listRelatives(m, parent=True, fullPath=True)[0], name="PLATE_" + kind)[0]
    tr = cmds.parent(tr, plate)[0]
    KIND.setdefault(kind, []).append(cmds.listRelatives(tr, shapes=True, fullPath=True, type="mesh")[0])
print("plate: " + ", ".join("%s x%d" % (k, len(v)) for k, v in sorted(KIND.items())))
for k in ("grid", "route"):
    if k not in KIND:
        raise RuntimeError("No %s mesh found under %s." % (k, SRC))


def write_arc(shape, fn):
    sel = om.MSelectionList()
    sel.add(shape)
    mesh = om.MFnMesh(sel.getDagPath(0))
    pts = mesh.getPoints(om.MSpace.kWorld)
    if "arc" not in (cmds.polyColorSet(shape, q=True, allColorSets=True) or []):
        cmds.polyColorSet(shape, create=True, colorSet="arc", representation="RGBA")
    cols = om.MColorArray()
    for p in pts:
        a = fn((p.x, p.y, p.z))
        cols.append(om.MColor((a, a, a, 1.0)))
    mesh.setCurrentColorSetName("arc")
    mesh.setVertexColors(cols, om.MIntArray(list(range(len(pts)))))


for s in KIND.get("route", []):
    write_arc(s, lambda p: d_on(ROUTE, CUM, p) / RT)
for s in KIND.get("rnode", []):
    write_arc(s, lambda p: CUM[min(range(len(ROUTE)), key=lambda k: math.dist(p, ROUTE[k]))] / RT)
for shapes in KIND.values():
    for s in shapes:
        for a_, v in (("aiExportColors", 1), ("castsShadows", 0), ("receiveShadows", 0)):
            try_set(s + "." + a_, v)

ctrl = cmds.parent(cmds.spaceLocator(name="PLATE_CTRL")[0], plate)[0]
for a_ in ("progress", "lit", "scanR", "scanK"):
    cmds.addAttr(ctrl, longName=a_, attributeType="double", keyable=True, defaultValue=0)


# =========================================================================== shaders (flat: what you set is what renders)
def ud(name, attr, default=0.0):
    n = cmds.shadingNode("aiUserDataColor", asUtility=True, name=name)
    cmds.setAttr(n + ".attribute", attr, type="string")
    try_set(n + ".default", default, default, default, type="double3")
    return n


def mix_paper(name, col, k_plug):
    """flat colour = paper + (col - paper) * k   (k a 0..1 float plug)"""
    m = cmds.shadingNode("aiFlat", asShader=True, name=name + "_MTL")
    bl = cmds.shadingNode("blendColors", asUtility=True, name=name + "_blend")
    cmds.setAttr(bl + ".color1", *L3(col), type="double3")
    cmds.setAttr(bl + ".color2", *L3(PAPER), type="double3")
    cmds.connectAttr(k_plug, bl + ".blender")
    cmds.connectAttr(bl + ".output", m + ".color")
    return m


def grid_shader():
    """ink (Cd.r) x gain x (1 + scan band); the band rides Cd.g = distance from 10.7.205.251 / reach"""
    cd = ud("PLATE_grid_Cd", "Cd")
    d = cmds.shadingNode("plusMinusAverage", asUtility=True, name="PLATE_scan_d")
    cmds.setAttr(d + ".operation", 2)
    cmds.connectAttr(cd + ".outColorG", d + ".input1D[0]")
    cmds.connectAttr(ctrl + ".scanR", d + ".input1D[1]")
    sq = cmds.shadingNode("multiplyDivide", asUtility=True, name="PLATE_scan_sq")
    cmds.connectAttr(d + ".output1D", sq + ".input1X")
    cmds.connectAttr(d + ".output1D", sq + ".input2X")
    band = cmds.shadingNode("setRange", asUtility=True, name="PLATE_scan_band")       # 1 at the ring, 0 at +-0.06
    cmds.connectAttr(sq + ".outputX", band + ".valueX")
    for a_, v in (("oldMinX", 0), ("oldMaxX", 0.0036), ("minX", 1.6), ("maxX", 0)):
        cmds.setAttr(band + "." + a_, v)
    kb = cmds.shadingNode("multiplyDivide", asUtility=True, name="PLATE_scan_k")
    cmds.connectAttr(band + ".outValueX", kb + ".input1X")
    cmds.connectAttr(ctrl + ".scanK", kb + ".input2X")
    one = cmds.shadingNode("plusMinusAverage", asUtility=True, name="PLATE_scan_1")
    cmds.setAttr(one + ".input1D[0]", 1.0)
    cmds.connectAttr(kb + ".outputX", one + ".input1D[1]")
    k = cmds.shadingNode("multiplyDivide", asUtility=True, name="PLATE_grid_k")
    cmds.connectAttr(cd + ".outColorR", k + ".input1X")
    cmds.setAttr(k + ".input2X", LINE_GAIN)
    cmds.connectAttr(one + ".output1D", k + ".input1Y")
    cmds.connectAttr(k + ".outputX", k + ".input2Y")
    cl = cmds.shadingNode("clamp", asUtility=True, name="PLATE_grid_clamp")
    cmds.setAttr(cl + ".maxR", 1)
    cmds.connectAttr(k + ".outputY", cl + ".inputR")
    return mix_paper("PLATE_grid", INK, cl + ".outputR")


def const_shader(name, col, k):
    m = cmds.shadingNode("aiFlat", asShader=True, name=name + "_MTL")
    c = [PAPER[i] + (col[i] - PAPER[i]) * k for i in range(3)]
    cmds.setAttr(m + ".color", *L3(c), type="double3")
    return m


def host_shader():
    cd = ud("PLATE_host_Cd", "Cd")
    return mix_paper("PLATE_host", HOST, cd + ".outColorR")


def path_shader(name):
    """drawn where arc <= progress (times lit), else the faint trace"""
    arc = ud(name + "_arc", "arc", 2.0)
    edge = cmds.shadingNode("addDoubleLinear", asUtility=True, name=name + "_edge")
    cmds.connectAttr(ctrl + ".progress", edge + ".input1")
    cmds.setAttr(edge + ".input2", 0.004)
    rng = cmds.shadingNode("setRange", asUtility=True, name=name + "_mask")
    cmds.connectAttr(arc + ".outColorR", rng + ".valueX")
    cmds.connectAttr(ctrl + ".progress", rng + ".oldMinX")
    cmds.connectAttr(edge + ".output", rng + ".oldMaxX")
    cmds.setAttr(rng + ".minX", 1)
    cmds.setAttr(rng + ".maxX", 0)
    md = cmds.shadingNode("multiplyDivide", asUtility=True, name=name + "_lit")
    cmds.connectAttr(rng + ".outValueX", md + ".input1X")
    cmds.connectAttr(ctrl + ".lit", md + ".input2X")
    m = cmds.shadingNode("aiFlat", asShader=True, name=name + "_MTL")
    bl = cmds.shadingNode("blendColors", asUtility=True, name=name + "_blend")
    cmds.setAttr(bl + ".color1", *L3(PATH_LIT), type="double3")
    cmds.setAttr(bl + ".color2", *L3(PATH_DIM), type="double3")
    cmds.connectAttr(md + ".outputX", bl + ".blender")
    cmds.connectAttr(bl + ".output", m + ".color")
    return m


sg_for(grid_shader(), KIND.get("grid", []))
sg_for(const_shader("PLATE_net", NET, 0.34), KIND.get("net", []))
sg_for(const_shader("PLATE_link", INK, 0.07), KIND.get("link", []))
sg_for(host_shader(), KIND.get("host", []))
sg_for(const_shader("PLATE_netnode", (178, 179, 175), 0.8), KIND.get("netnode", []))
sg_for(path_shader("PLATE_route"), KIND.get("route", []) + KIND.get("rnode", []))

# =========================================================================== camera: the reference frame, 16:9 plate anchored right
cam = cmds.rename(cmds.camera(name="PF_PLATE_CAM")[0], "PF_PLATE_CAM")
cs = cmds.listRelatives(cam, shapes=True)[0]
VA = 20.25 / 25.4                               # full frame, 16:9 extraction (inches)
FOCAL = VA * 25.4 / 2 / math.tan(math.radians(VFOV) / 2)
PW = REF_H * 16.0 / 9.0                         # plate width in reference px (16:9)
cmds.setAttr(cs + ".focalLength", FOCAL)
cmds.setAttr(cs + ".verticalFilmAperture", VA)
cmds.setAttr(cs + ".horizontalFilmAperture", VA * 16.0 / 9.0)
cmds.setAttr(cs + ".filmFit", 2)                # vertical
cmds.setAttr(cs + ".horizontalFilmOffset", -((REF_W / 2.0) - (REF_W - PW / 2.0)) * VA / REF_H)
cmds.setAttr(cs + ".nearClipPlane", 0.05)
cmds.setAttr(cs + ".farClipPlane", 2000)
aim = cmds.parent(cmds.spaceLocator(name="PF_PLATE_CAM_target")[0], plate)[0]
cmds.xform(aim, worldSpace=True, translation=TGT)
AIMC = cmds.aimConstraint(aim, cam, aimVector=(0, 0, -1), upVector=(0, 1, 0), worldUpType="scene")[0]


def rot(v, axis, deg):
    a = math.radians(deg)
    x, y, z = axis
    c, s = math.cos(a), math.sin(a)
    d = x * v[0] + y * v[1] + z * v[2]
    cr = (y * v[2] - z * v[1], z * v[0] - x * v[2], x * v[1] - y * v[0])
    return tuple(v[i] * c + cr[i] * s + (x, y, z)[i] * d * (1 - c) for i in range(3))


def cam_at(t):
    yaw = ORBIT * math.sin(ph(t)) + 0.35 * ORBIT * math.sin(ph(t, 2))
    pitch = TILT * math.sin(ph(t, 2))
    dolly = DOLLY * math.sin(ph(t)) * math.cos(ph(t)) * 2
    v = tuple(HOME[i] - TGT[i] for i in range(3))
    v = rot(v, (0, 1, 0), yaw)
    side = (v[2], 0.0, -v[0])
    L = math.hypot(side[0], side[2])
    v = rot(v, (side[0] / L, 0, side[2] / L), pitch)
    return tuple(TGT[i] + v[i] * (1 - dolly) for i in range(3))


def shake_at(t):
    return [SHAKE * sum(a * math.sin(ph(t, k)) * (-1 if hsh(ax + 1.0, k) < 0.5 else 1)
                        for k, a in ((3, 0.5), (5, 0.3), (8, 0.15), (13, 0.07))) for ax in (0, 1)]


mid = at(ROUTE, CUM, RT * 0.5)
for a_, v in (("aiEnableDOF", 1 if DOF else 0), ("aiFocusDistance", math.dist(HOME, mid)), ("aiApertureSize", DOF_APERTURE)):
    try_set(cs + "." + a_, v)

# =========================================================================== keys
times = om.MTimeArray([om.MTime(f + 1, om.MTime.uiUnit()) for f in range(NFR)])
TL, TU = oma.MFnAnimCurve.kAnimCurveTL, oma.MFnAnimCurve.kAnimCurveTU


def bake(node, attr, vals, kind):
    sel = om.MSelectionList()
    sel.add(node + "." + attr)
    fn = oma.MFnAnimCurve()
    fn.create(sel.getPlug(0), kind)
    fn.addKeys(times, vals, oma.MFnAnimCurve.kTangentLinear, oma.MFnAnimCurve.kTangentLinear)


T = [f / float(FPS) for f in range(NFR)]
LIT = [lit_at(t) for t in T]
PROG = [ss(*ROUTE_RUN, t) for t in T]
CP = [cam_at(t) for t in T]
for i, ax in enumerate("xyz"):
    bake(cam, "t" + ax, [p[i] for p in CP], TL)
bake(ctrl, "progress", PROG, TU)
bake(ctrl, "lit", LIT, TU)
bake(ctrl, "scanK", [ss(SCAN[0], SCAN[0] + 0.5, t) * (1 - ss(SCAN[1] - 1, SCAN[1], t)) for t in T], TU)
bake(ctrl, "scanR", [ss(*SCAN, t) * 1.1 for t in T], TU)
for f, s_ in enumerate(shake_at(t) for t in T):
    cmds.setKeyframe(AIMC, attribute="offsetX", time=f + 1, value=s_[0])
    cmds.setKeyframe(AIMC, attribute="offsetY", time=f + 1, value=s_[1])

# =========================================================================== signals (cubes, sized in reference px at their depth)
grp = cmds.group(empty=True, name="PLATE_DOTS", parent=plate)
K1 = 2 * math.tan(math.radians(VFOV) / 2) / REF_H


def ramp_mats(prefix, head, tail, n):
    out = []
    for b in range(n):
        k = 1.0 - b / float(n)
        m = cmds.shadingNode("aiFlat", asShader=True, name="%s_%d_MTL" % (prefix, b))
        cmds.setAttr(m + ".color", *L3([tail[c] + (head[c] - tail[c]) * k * k for c in range(3)]), type="double3")
        out.append(sg_for(m, []))
    return out


def comets(pts, cum, P, mats, prefix, gate, phase=lambda i: 0.0):
    L = cum[-1]
    n = max(1, int(math.ceil((L + P["length"]) / P["spacing"])))
    for i in range(n):
        for b in range(P["beads"]):
            k = 1.0 - b / float(P["beads"])
            c = cmds.parent(cmds.polyCube(name="%s_%02d_%d" % (prefix, i, b), w=1, h=1, d=1, ch=False)[0], grp)[0]
            cmds.sets(cmds.listRelatives(c, shapes=True, fullPath=True)[0], edit=True, forceElement=mats[b])
            X, Y, Z, S = [], [], [], []
            for f in range(NFR):
                d = (T[f] * P["speed"] + i * P["spacing"] + phase(i)) % (n * P["spacing"]) - b * P["length"] / P["beads"]
                g = gate(f, d) if 0 <= d <= L else 0.0
                g *= 1 - math.exp(-((T[f] - HOME_T) / 0.55) ** 2)          # nothing moves on the reference frame
                p = at(pts, cum, d)
                X.append(p[0]); Y.append(p[1] + 0.03); Z.append(p[2])
                S.append(g * P["head"] * (0.35 + 0.65 * k) * K1 * math.dist(p, CP[f]))
            bake(c, "tx", X, TL); bake(c, "ty", Y, TL); bake(c, "tz", Z, TL)
            for a_ in ("sx", "sy", "sz"):
                bake(c, a_, S, TU)


comets(ROUTE, CUM, SIG, ramp_mats("PLATE_sig", SIG_HEAD, SIG_TAIL, SIG["beads"]), "PLATE_sig",
       lambda f, d: LIT[f] if d <= PROG[f] * RT else 0.0)
nm = ramp_mats("PLATE_nsig", NSIG_HEAD, NSIG_TAIL, NSIG["beads"])
for j, n in enumerate(x for x in NET_JSON["net"] if x["kind"] == "path"):
    pts = [tuple(p) for p in n["pts"]]
    cum = [0.0]
    for a, b in zip(pts, pts[1:]):
        cum.append(cum[-1] + math.dist(a, b))
    P = dict(NSIG, speed=NSIG["speed"] * (0.6 + 0.8 * hsh(j, 0.0)), spacing=NSIG["spacing"] * (0.8 + 0.6 * hsh(j, 99.0)))
    comets(pts, cum, P, nm, "PLATE_nsig%02d" % j, lambda f, d: 1.0, lambda i, j=j, P=P: hsh(j, i + 1.0) * P["spacing"])

# =========================================================================== paper backdrop + render settings
bd = cmds.parent(cmds.polyPlane(name="PLATE_paper", width=6000, height=6000, sx=1, sy=1, ch=False)[0], cam, relative=True)[0]
cmds.setAttr(bd + ".translateZ", -1200)
cmds.setAttr(bd + ".rotateX", 90)
sg_for(const_shader("PLATE_paper", PAPER, 1.0), [cmds.listRelatives(bd, shapes=True, fullPath=True)[0]])
try:
    from mtoa.core import createOptions
    createOptions()
except Exception:
    pass
cmds.setAttr("defaultRenderGlobals.currentRenderer", "arnold", type="string")
try:
    if VIEW == "sRGB" and cmds.colorManagementPrefs(q=True, cmEnabled=True):
        views = cmds.colorManagementPrefs(q=True, viewTransformNames=True) or []
        pick = next((v for v in views if v.lower().startswith("srgb") or "un-tone-mapped" in v.lower()), None)
        if pick:
            cmds.colorManagementPrefs(e=True, outputTransformEnabled=True, outputTarget="renderer")
            cmds.colorManagementPrefs(e=True, outputTransformName=pick, outputTarget="renderer")
except Exception as e:
    print("plate: colour management not changed (%s)" % e)
_, pv = latest(r"pf_plate_v(\d{3})\.json$", WEB_DATA)
PV = pv + 1 if pv >= 0 else 1
W, H = (1280, 720) if PREVIEW else (1920, 1080)
for a_, v in (("defaultResolution.width", W), ("defaultResolution.height", H), ("defaultResolution.deviceAspectRatio", 16.0 / 9.0),
              ("defaultRenderGlobals.animation", 1), ("defaultRenderGlobals.startFrame", 1), ("defaultRenderGlobals.endFrame", NFR),
              ("defaultRenderGlobals.extensionPadding", 4), ("defaultRenderGlobals.putFrameBeforeExt", 1),
              ("defaultRenderGlobals.outFormatControl", 0), ("defaultRenderGlobals.periodInExt", 1),
              ("defaultArnoldDriver.quality", 95), ("defaultArnoldRenderOptions.AASamples", 6 if PREVIEW else 9),
              ("defaultArnoldRenderOptions.GIDiffuseSamples", 0), ("defaultArnoldRenderOptions.GISpecularSamples", 0)):
    try_set(a_, v)
try_set("defaultRenderGlobals.imageFilePrefix", "plate/pf_plate_v%03d/pf_plate" % PV, type="string")
try_set("defaultArnoldDriver.aiTranslator", "jpeg", type="string")
if MOTION_BLUR:
    for a_, v in (("motion_blur_enable", 1), ("mb_en", 1), ("motion_frames", 0.5), ("mb_len", 0.5)):
        if cmds.attributeQuery(a_, node="defaultArnoldRenderOptions", exists=True):
            try_set("defaultArnoldRenderOptions." + a_, v)
for c in cmds.ls(type="camera"):
    cmds.setAttr(c + ".renderable", c == cs)

plate_json = dict(v=PV, network=av, layout="route", fps=FPS, frames=NFR, width=W, height=H, aspect=round(16.0 / 9.0, 6),
                  cam=dict(orbit=ORBIT, tilt=TILT, dolly=DOLLY, shake=SHAKE),
                  timing=dict(loop=LOOP_T, home=HOME_T, route=list(ROUTE_RUN), lit_in=list(LIT_IN), lit_out=list(LIT_OUT),
                              scan=list(SCAN), pulse=[6.2, 7.6]),
                  signals=dict(route=SIG, net=NSIG), video="pf_plate_v%03d.mp4" % PV)
with open("%s/pf_plate_v%03d.json" % (WEB_DATA, PV), "w") as fh:
    json.dump(plate_json, fh, separators=(",", ":"))
man_path = WEB_DATA + "/manifest.json"
man = json.load(open(man_path)) if os.path.exists(man_path) else {}
man.setdefault("plates", []).append(dict(v=PV, file="pf_plate_v%03d.json" % PV, video="pf_plate_v%03d.mp4" % PV, network=av,
                                         layout="route", frames=NFR, preview=PREVIEW, date=datetime.date.today().isoformat()))
with open(man_path, "w") as fh:
    json.dump(man, fh, indent=2)

cmds.playbackOptions(minTime=1, maxTime=NFR)
cmds.currentTime(int(FPS * HOME_T) + 1, update=True)
cmds.select(clear=True)
print("\nPlate v%03d ready: %d frames, %dx%d%s. Frame %d is the reference frame (look through PF_PLATE_CAM)."
      % (PV, NFR, W, H, " PREVIEW" if PREVIEW else "", int(FPS * HOME_T) + 1))
print("Then Render > Batch Render.")
