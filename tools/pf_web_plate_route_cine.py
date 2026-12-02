# Pathfynder WEB PLATE, ROUTE, CINE (Maya + Arnold): the v10 light hero shot like a real camera.
# Run in Maya's Script Editor (Python tab) in a NEW scene saved in the Pathfynder project
# (e.g. scenes/pathfynder-route-cine-01.ma), after Export to Web on /obj/pf_web_route in Houdini. 16:9 plate.
# The plain version (pf_web_plate_route.py) is untouched; this one adds the camera, light and surface work.
#
# What stays exact: the survey lines, sub-paths and paper keep the reference's traced tones (flat shaders), and those
# tones are pre-compensated through YOUR view transform (ACES): each flat colour is solved so it DISPLAYS as the
# reference (paper #f2f3ee, the lines' ink), while lit things (cubes, dust, lens) still get ACES' film roll-off. The
# lights are raised by the same number of stops, so the cubes keep their place against the paper. The comp
# (pf_plate_comp.py) then only polishes the last few percent at the home frame.
# Everything that is a real object gets real treatment:
#
# LENS + CAMERA
#   lensGeo     squashed sphere in front of the lens: glass, IOR 1.01, Abbe (transmission dispersion) 12, a faint
#               thin film (the coated-lens sheen)
#   lens dirt   a card just past the sphere, fingerprint/smudge map driving its roughness: shows only where light is bright
#   sensor      full frame, 16:9 extraction: 36 x 20.25 mm (1.417 x 0.797 in), 35 mm lens, f/2.8, lens shift keeps the
#               land anchored right. Camera 24 m up and 38 m out: a drone over the land (1 unit = 1 m)
#   bokeh       7 blades, curvature 0.6, aspect 0.5: oval out-of-focus highlights (the dust near the lens shows it)
#   focus       pulls with the drawing head of the attack path, a spring with a little overshoot, and the focal length
#               breathes (+0.4 % at most) during the rack. Zero at home (8 s); the website mirrors the breathing
#   moves       yaw / tilt / dolly sines + handheld noise on rotation, all zero at home; 180 degree shutter (0.5)
# LIGHT + ATMOSPHERE (they light the real objects: node cubes, signals, dust, the lens)
#   ink         survey lines arrive from Houdini as 8 objects by ink level, one flat colour each (Arnold ignores the
#               Alembic Cd, so per-vertex ink never rendered). The scan sweep is web-only for the same reason.
#   window      a spot high to the left with a window-and-blinds gobo (aiGobo) and barn doors (aiBarndoor): the motivated
#               source, its broken light falls across the land's nodes and through the haze
#   key         a softbox (textured quad light) up right: its grid shows in the cube reflections
#   sky         a dim paper-tone dome for ambient; black negative-fill cards off camera right deepen the cubes' right faces
#   haze        aiAtmosphereVolume, density 0.0008: far lines lose a little contrast, the window throws faint shafts
#   dust        a few dozen specks drifting in the window beam near the lens, blurred into oval bokeh
# SURFACES (node cubes: DC-03, path nodes, hosts, signals)
#   aiRoundCorners bevel at render time, roughness broken up by a noise smudge, edge wear by aiCurvature
# OUTPUT
#   ACES (Maya's colour management, left as it is); subtle bloom (lens-effects imager, only true highlights);
#   beauty as PNG with the view transform; light-group AOVs (window / key / sky) + Z as EXR for rebalancing in comp
#   then tools/pf_plate_comp.py: tone lock to the reference, halation, luminance grain, vignette, edge softness, mp4
#
# Textures: sourceimages/pf_route/pf_lens_smudge.png, pf_softbox.png, pf_window_gobo.png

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
TEX = PROJECT + "/sourceimages/pf_route"
PREVIEW = True            # True: 1280x720, lighter sampling. False: 1920x1080 final
FPS = 24

# ---- the loop: identical maths on the website (v10) ----
LOOP_T, HOME_T = 16.0, 8.0
ROUTE_RUN = (1.0, 6.2)
LIT_IN, LIT_OUT = (0.0, 0.6), (14.6, 15.8)
SCAN = (0.6, 6.6)
ORBIT, TILT, DOLLY, SHAKE = 1.5, 0.5, 0.01, 0.05     # very slight: the land's cut edge stays >70 px off frame
BREATH = (1.0, 7.0, 0.004)          # focal breathing window and amount (same on the website)

# ---- camera / lens ----
SENSOR_IN = (36.0 / 25.4, 20.25 / 25.4)   # full frame, 16:9 extraction (36 x 20.25 mm)
F_STOP = 2.8
BOKEH = dict(blades=7, curvature=0.6, aspect=0.5)
FOCUS_SPRING = dict(omega=5.0, zeta=0.55)       # under-damped: the pull overshoots a touch, then settles
LENS_IOR, LENS_ABBE, LENS_THIN_FILM = 1.01, 12.0, 180.0     # Abbe 12: 1.24 split every thin line into R/G/B copies
DIRT = 0.35                         # lens dirt roughness at full smudge

# ---- look (sRGB 0-255) ----
PAPER = (242, 243, 238)
INK = (30, 30, 30)
LINE_GAIN = 1.3                    # 0.8 on the web. Earlier renders never got the ink at all (see GRID_LEVELS); this
                                   # aims a little past the reference with the thicker Houdini tubes
# survey lines come from Houdini as 8 objects by ink (grid_l0..grid_l7): the median ink of each level, from the trace
GRID_LEVELS = (0.065, 0.095, 0.125, 0.155, 0.19, 0.235, 0.29, 0.38)
NET = (110, 111, 108)
PATH_LIT, PATH_DIM = (78, 78, 77), (200, 201, 197)
HAZE = 0.0008                       # was 0.0025: it greyed the whole frame
BLOOM = dict(strength=0.04, radius=6, threshold=2.0)

SIG = dict(spacing=5.0, speed=3.2, length=1.2, beads=7, head=6.5)
NSIG = dict(spacing=7.0, speed=1.4, length=0.8, beads=4, head=3.2)


def ss(e0, e1, x):
    t = min(max((x - e0) / max(e1 - e0, 1e-9), 0.0), 1.0)
    return t * t * (3 - 2 * t)


def lit_at(t):
    return ss(*LIT_IN, t) * (1 - ss(*LIT_OUT, t))


def breath_at(t):
    a, b, k = BREATH
    u = (t - a) / (b - a)
    return k * math.sin(math.pi * u) ** 2 if 0 < u < 1 else 0.0


def lin(c):
    c = c / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def L3(rgb):
    return tuple(lin(c) for c in rgb)


def hsh(a, b):
    x = math.sin(a * 12.9898 + b * 78.233) * 43758.5453
    return x - math.floor(x)


# ---- display compensation: solve the rendering-space value that DISPLAYS as a given sRGB colour under the current view
def _cm_on():
    try:
        return bool(cmds.colorManagementPrefs(q=True, cmEnabled=True))
    except Exception:
        return False


def to_display(rgb):
    return cmds.colorManagementConvert(toDisplaySpace=[float(c) for c in rgb])


_SC = {}


def scene_for(srgb):
    """rendering-space rgb whose display value is srgb (0-255) under the view transform in use (ACES by default)"""
    key = tuple(int(round(c)) for c in srgb)
    if key in _SC:
        return _SC[key]
    if not _cm_on():
        _SC[key] = L3(srgb)
        return _SC[key]
    out = []
    for c in range(3):
        tgt = srgb[c] / 255.0
        lo, hi = -14.0, 7.0                     # log2 of the value
        for _ in range(34):
            mid = 0.5 * (lo + hi)
            v = 2.0 ** mid
            if to_display((v, v, v))[c] < tgt:
                lo = mid
            else:
                hi = mid
        out.append(2.0 ** (0.5 * (lo + hi)))
    _SC[key] = tuple(out)
    return _SC[key]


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
        print("cine: could not set %s (%s)" % (attr, e))
    return False


def set_any(node, names, *val, **kw):
    for n in names:
        if cmds.attributeQuery(n, node=node, exists=True):
            return try_set(node + "." + n, *val, **kw)
    print("cine: none of %s on %s" % (names, node))
    return False


def connect_any(src, dst_node, names):
    for n in names:
        if cmds.attributeQuery(n.split("[")[0], node=dst_node, exists=True):
            try:
                cmds.connectAttr(src, dst_node + "." + n, force=True)
                return True
            except Exception:
                pass
    print("cine: could not connect %s to %s.%s" % (src, dst_node, names))
    return False


def out_plug(node, names):
    for n in names:
        if cmds.attributeQuery(n, node=node, exists=True):
            return node + "." + n
    raise RuntimeError("no output %s on %s" % (names, node))


def sg_for(mtl, shapes):
    sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=mtl.replace("_MTL", "_SG"))
    cmds.connectAttr(mtl + ".outColor", sg + ".surfaceShader")
    for s in shapes:
        cmds.sets(s, edit=True, forceElement=sg)
    return sg


def file_tex(name, path, raw=True):
    f = cmds.shadingNode("file", asTexture=True, isColorManaged=True, name=name)
    cmds.setAttr(f + ".fileTextureName", path, type="string")
    if raw:
        try_set(f + ".colorSpace", "Raw", type="string")
        try_set(f + ".ignoreColorSpaceFileRules", 1)
    return f


for t_ in ("pf_lens_smudge.png", "pf_softbox.png", "pf_window_gobo.png"):
    if not os.path.exists(TEX + "/" + t_):
        raise RuntimeError("Missing texture %s/%s" % (TEX, t_))

# =========================================================================== source (Houdini export)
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
FOCAL = SENSOR_IN[1] * 25.4 / 2 / math.tan(math.radians(VFOV) / 2)     # 35 mm for the v002+ networks
print("cine: network v%03d, focal %.2f mm on %.1f x %.1f mm" % (av, FOCAL, SENSOR_IN[0] * 25.4, SENSOR_IN[1] * 25.4))
PAPER_SCENE = scene_for(PAPER)
LIFT = math.log(max(sum(PAPER_SCENE) / 3.0, 1e-6) / (sum(L3(PAPER)) / 3.0), 2)      # stops: the view's cost on paper
print("cine: paper solved to %s in rendering space (view: %s); lights raised %.2f stops"
      % (tuple(round(c, 4) for c in PAPER_SCENE), cmds.colorManagementPrefs(q=True, viewTransformName=True) if _cm_on() else "off", LIFT))

def suffix_inside(group, tag):
    """rename every node inside a retired group with its suffix, so no new node shares a name with an old one"""
    for ch in sorted(cmds.listRelatives(group, allDescendents=True, fullPath=True) or [], key=len, reverse=True):
        short = ch.split("|")[-1]
        if not short.endswith(tag):
            try:
                cmds.rename(ch, short + tag)
            except Exception:
                pass


BASES = ("PLATE_GEO", "PF_PLATE_CAM", "PLATE_LIGHTS")
for g in cmds.ls(assemblies=True) or []:           # groups retired by an earlier run: make sure their insides are renamed
    m = re.match(r"^(%s)(_prev\d+)$" % "|".join(BASES), g)
    if m:
        suffix_inside(g, m.group(2))
for base in BASES:
    if cmds.objExists(base):
        n = 1
        while cmds.objExists("%s_prev%d" % (base, n)):
            n += 1
        tag = "_prev%d" % n
        old = cmds.rename(base, base + tag)
        suffix_inside(old, tag)
        try_set(old + ".visibility", 0)
        for c in cmds.listRelatives(old, allDescendents=True, type="camera", fullPath=True) or []:
            cmds.setAttr(c + ".renderable", 0)
        for c in cmds.listRelatives(old, allDescendents=True, fullPath=True) or []:
            if cmds.objectType(c) in ("spotLight", "aiAreaLight", "aiSkyDomeLight", "pointLight", "directionalLight", "areaLight"):
                try_set(c + ".visibility", 0)
                try_set(c + ".aiExposure", -30)            # hidden lights still render in Arnold: switch them off
                try_set(c + ".intensity", 0)
        print("cine: earlier %s kept as %s (hidden, lights off)" % (base, old))
leftover = [n for n in ("PLATE_window", "PLATE_key", "PLATE_sky", "PLATE_DUST", "PLATE_DOTS") if len(cmds.ls(n) or []) > 0]
if leftover:
    print("cine: note, nodes from an earlier run still in the scene: %s (a fresh scene is cleanest)" % leftover)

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
T = [f / float(FPS) for f in range(NFR)]

# =========================================================================== PLATE_GEO
cmds.setAttr(SRC + ".visibility", 0)
plate = cmds.group(empty=True, name="PLATE_GEO")
KINDS = ("grid", "net", "link", "route", "host", "netnode", "rnode")
KIND = {}
for m in cmds.listRelatives(SRC, allDescendents=True, type="mesh", fullPath=True) or []:
    if cmds.getAttr(m + ".intermediateObject"):
        continue
    names = m.split("|")
    kind = next((k for k in KINDS if any(n == k or n == k + "Shape" for n in names[-2:])), None)
    lv = next((re.match(r"^grid_l(\d)(Shape)?$", n) for n in names[-2:] if re.match(r"^grid_l(\d)(Shape)?$", n)), None)
    if lv:
        kind = "grid_l" + lv.group(1)
    if not kind:
        continue
    tr = cmds.duplicate(cmds.listRelatives(m, parent=True, fullPath=True)[0], name="PLATE_" + kind)[0]
    tr = cmds.parent(tr, plate)[0]
    KIND.setdefault(kind, []).append(cmds.listRelatives(tr, shapes=True, fullPath=True, type="mesh")[0])
print("cine: " + ", ".join("%s x%d" % (k, len(v)) for k, v in sorted(KIND.items())))
if not any(k.startswith("grid_l") for k in KIND):
    raise RuntimeError("No grid_l* meshes under %s: re-run the Houdini script (ink levels) and Export to Web." % SRC)
if "route" not in KIND:
    raise RuntimeError("No route mesh found under %s." % SRC)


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


FLAT_KINDS = ("grid", "net", "link", "route")
for k, shapes in KIND.items():
    for s in shapes:
        if k.split("_l")[0] in FLAT_KINDS:              # traced lines: no shadows, not in reflections of the cubes' glossy faces
            for a_ in ("castsShadows", "receiveShadows", "aiVisibleInSpecularReflection", "aiVisibleInDiffuseReflection"):
                try_set(s + "." + a_, 0)

ctrl = cmds.parent(cmds.spaceLocator(name="PLATE_CTRL")[0], plate)[0]
for a_ in ("progress", "lit", "scanR", "scanK"):
    cmds.addAttr(ctrl, longName=a_, attributeType="double", keyable=True, defaultValue=0)


# =========================================================================== flat shaders: the traced tones
def ud(name, attr, default=0.0):
    n = cmds.shadingNode("aiUserDataColor", asUtility=True, name=name)
    cmds.setAttr(n + ".attribute", attr, type="string")
    try_set(n + ".default", default, default, default, type="double3")
    return n


def display_ramp(name, c0, c1, k_plug, n=11):
    """colour that DISPLAYS as the sRGB blend c0 -> c1 by k (0..1): a remapColor whose curves are the solved values"""
    rc = cmds.shadingNode("remapColor", asUtility=True, name=name + "_display")
    pts = []
    for i in range(n):
        k = i / float(n - 1)
        pts.append((k, scene_for([c0[c] + (c1[c] - c0[c]) * k for c in range(3)])))
    top = max(max(v) for _, v in pts) * 1.0001
    cmds.setAttr(rc + ".inputMin", 0)
    cmds.setAttr(rc + ".inputMax", 1)
    cmds.setAttr(rc + ".outputMin", 0)
    cmds.setAttr(rc + ".outputMax", top)
    for c, ch in enumerate(("red", "green", "blue")):
        cmds.connectAttr(k_plug, rc + ".color" + "RGB"[c])
        for i, (k, v) in enumerate(pts):
            cmds.setAttr("%s.%s[%d].%s_Position" % (rc, ch, i, ch), k)
            cmds.setAttr("%s.%s[%d].%s_FloatValue" % (rc, ch, i, ch), v[c] / top)
            cmds.setAttr("%s.%s[%d].%s_Interp" % (rc, ch, i, ch), 1)
    return rc + ".outColor"


def mix_paper(name, col, k_plug):
    m = cmds.shadingNode("aiFlat", asShader=True, name=name + "_MTL")
    cmds.connectAttr(display_ramp(name, PAPER, col, k_plug), m + ".color")
    return m


def const_flat(name, col, k):
    m = cmds.shadingNode("aiFlat", asShader=True, name=name + "_MTL")
    cmds.setAttr(m + ".color", *scene_for([PAPER[i] + (col[i] - PAPER[i]) * k for i in range(3)]), type="double3")
    return m


def grid_shader():
    cd = ud("PLATE_grid_Cd", "Cd")
    d = cmds.shadingNode("plusMinusAverage", asUtility=True, name="PLATE_scan_d")
    cmds.setAttr(d + ".operation", 2)
    cmds.connectAttr(cd + ".outColorG", d + ".input1D[0]")
    cmds.connectAttr(ctrl + ".scanR", d + ".input1D[1]")
    sq = cmds.shadingNode("multiplyDivide", asUtility=True, name="PLATE_scan_sq")
    cmds.connectAttr(d + ".output1D", sq + ".input1X")
    cmds.connectAttr(d + ".output1D", sq + ".input2X")
    band = cmds.shadingNode("setRange", asUtility=True, name="PLATE_scan_band")
    cmds.connectAttr(sq + ".outputX", band + ".valueX")
    for a_, v in (("oldMinX", 0), ("oldMaxX", 0.0036), ("minX", 1.6), ("maxX", 0)):
        cmds.setAttr(band + "." + a_, v)
    kb = cmds.shadingNode("multiplyDivide", asUtility=True, name="PLATE_scan_k")
    cmds.connectAttr(band + ".outValueX", kb + ".input1X")
    cmds.connectAttr(ctrl + ".scanK", kb + ".input2X")
    one = cmds.shadingNode("plusMinusAverage", asUtility=True, name="PLATE_scan_1")
    cmds.setAttr(one + ".input1D[0]", 1.0)
    cmds.connectAttr(kb + ".outputX", one + ".input1D[1]")
    k = cmds.shadingNode("multiplyDivide", asUtility=True, name="PLATE_grid_gain")
    cmds.connectAttr(cd + ".outColorR", k + ".input1X")
    cmds.setAttr(k + ".input2X", LINE_GAIN)
    k2 = cmds.shadingNode("multiplyDivide", asUtility=True, name="PLATE_grid_scanned")
    cmds.connectAttr(k + ".outputX", k2 + ".input1X")
    cmds.connectAttr(one + ".output1D", k2 + ".input2X")
    cl = cmds.shadingNode("clamp", asUtility=True, name="PLATE_grid_clamp")
    cmds.setAttr(cl + ".maxR", 1)
    cmds.connectAttr(k2 + ".outputX", cl + ".inputR")
    return mix_paper("PLATE_grid", INK, cl + ".outputR")


def path_mask(name):
    """1 where the path is drawn (arc <= progress) times lit"""
    arc = ud(name + "_arc", "arc", 2.0)
    edge = cmds.shadingNode("plusMinusAverage", asUtility=True, name=name + "_edge")
    cmds.connectAttr(ctrl + ".progress", edge + ".input1D[0]")
    cmds.setAttr(edge + ".input1D[1]", 0.004)
    rng = cmds.shadingNode("setRange", asUtility=True, name=name + "_mask")
    cmds.connectAttr(arc + ".outColorR", rng + ".valueX")
    cmds.connectAttr(ctrl + ".progress", rng + ".oldMinX")
    cmds.connectAttr(edge + ".output1D", rng + ".oldMaxX")
    cmds.setAttr(rng + ".minX", 1)
    cmds.setAttr(rng + ".maxX", 0)
    md = cmds.shadingNode("multiplyDivide", asUtility=True, name=name + "_lit")
    cmds.connectAttr(rng + ".outValueX", md + ".input1X")
    cmds.connectAttr(ctrl + ".lit", md + ".input2X")
    return md + ".outputX"


def path_flat(name):
    m = cmds.shadingNode("aiFlat", asShader=True, name=name + "_MTL")
    cmds.connectAttr(display_ramp(name, PATH_DIM, PATH_LIT, path_mask(name)), m + ".color")
    return m


for i, ink in enumerate(GRID_LEVELS):           # one flat colour per ink level: no per-vertex data needed
    sg_for(const_flat("PLATE_grid_l%d" % i, INK, min(1.0, ink * LINE_GAIN)), KIND.get("grid_l%d" % i, []))
sg_for(const_flat("PLATE_net", (70, 71, 69), 0.9), KIND.get("net", []))
sg_for(const_flat("PLATE_link", INK, 0.07), KIND.get("link", []))
sg_for(const_flat("PLATE_route_trace", PATH_DIM, 1.0), KIND.get("route", []))     # the faint trace; the drawn path is built below


# =========================================================================== real surfaces: the node cubes
def cube_shader(name, base_srgb, rough=(0.28, 0.5), wear=0.25, size=0.05, base_plug=None):
    """aiStandardSurface: render-time bevel, smudged roughness, worn edges"""
    m = cmds.shadingNode("aiStandardSurface", asShader=True, name=name + "_MTL")
    cmds.setAttr(m + ".base", 1)
    cmds.setAttr(m + ".specular", 0.6)
    # roughness broken up: a smudge noise between rough[0] and rough[1]
    nz = cmds.shadingNode("aiNoise", asTexture=True, name=name + "_smudge")
    set_any(nz, ["octaves"], 4)
    set_any(nz, ["scale"], 18.0 / size, 18.0 / size, 18.0 / size, type="double3")
    rr = cmds.shadingNode("aiRange", asUtility=True, name=name + "_rough")
    cmds.connectAttr(nz + ".outColor", rr + ".input")
    set_any(rr, ["outputMin"], rough[0])
    set_any(rr, ["outputMax"], rough[1])
    connect_any(rr + ".outColorR", m, ["specularRoughness"])
    # edge wear: convex curvature lightens the base colour a touch
    base = L3(base_srgb)
    worn = tuple(min(1.0, c * 2.2 + 0.03) for c in base)
    bl = cmds.shadingNode("blendColors", asUtility=True, name=name + "_wear")
    cmds.setAttr(bl + ".color1", *worn, type="double3")
    if base_plug:
        cmds.connectAttr(base_plug, bl + ".color2")
    else:
        cmds.setAttr(bl + ".color2", *base, type="double3")
    try:
        cv = cmds.shadingNode("aiCurvature", asTexture=True, name=name + "_curv")
        set_any(cv, ["radius"], size * 0.08)
        set_any(cv, ["output"], 0)                       # convex
        wm = cmds.shadingNode("multiplyDivide", asUtility=True, name=name + "_wearAmt")
        cmds.connectAttr(out_plug(cv, ["outColorR", "outValue", "outAlpha"]), wm + ".input1X")
        cmds.setAttr(wm + ".input2X", wear)
        cmds.connectAttr(wm + ".outputX", bl + ".blender")
    except Exception as e:
        print("cine: aiCurvature skipped (%s)" % e)
        cmds.setAttr(bl + ".blender", 0)
    cmds.connectAttr(bl + ".output", m + ".baseColor")
    # bevel at render time
    try:
        rc = cmds.shadingNode("aiRoundCorners", asUtility=True, name=name + "_bevel")
        set_any(rc, ["radius"], size * 0.12)
        connect_any(out_plug(rc, ["outValue", "outColor", "outNormal"]), m, ["normalCamera"])
    except Exception as e:
        print("cine: aiRoundCorners skipped (%s)" % e)
    return m


# path nodes from Houdini: the faint (undrawn) state; the drawn cubes are built below with the drawn path
sg_for(cube_shader("PLATE_rnode", PATH_DIM, size=0.12), KIND.get("rnode", []))
sg_for(cube_shader("PLATE_host", (168, 169, 165), size=0.05), KIND.get("host", []))
sg_for(cube_shader("PLATE_netnode", (186, 187, 183), size=0.06), KIND.get("netnode", []))
for k in ("rnode", "host", "netnode"):
    for s in KIND.get(k, []):
        try_set(s + ".aiSubdivType", 0)

# =========================================================================== camera: real sensor, real lens (16:9)
cam = cmds.rename(cmds.camera(name="PF_PLATE_CAM")[0], "PF_PLATE_CAM")
cs = cmds.listRelatives(cam, shapes=True)[0]
PW = REF_H * SENSOR_IN[0] / SENSOR_IN[1]        # the 16:9 plate in reference px; anchored right
cmds.setAttr(cs + ".horizontalFilmAperture", SENSOR_IN[0])
cmds.setAttr(cs + ".verticalFilmAperture", SENSOR_IN[1])
cmds.setAttr(cs + ".filmFit", 2)
cmds.setAttr(cs + ".focalLength", FOCAL)
cmds.setAttr(cs + ".horizontalFilmOffset", -((REF_W / 2.0) - (REF_W - PW / 2.0)) * SENSOR_IN[1] / REF_H)   # lens shift
cmds.setAttr(cs + ".nearClipPlane", 0.01)
cmds.setAttr(cs + ".farClipPlane", 2000)
aim = cmds.parent(cmds.spaceLocator(name="PF_PLATE_CAM_target")[0], plate)[0]
cmds.xform(aim, worldSpace=True, translation=TGT)
AIMC = cmds.aimConstraint(aim, cam, aimVector=(0, 0, -1), upVector=(0, 1, 0), worldUpType="scene")[0]
for a_, v in (("aiEnableDOF", 1), ("aiApertureSize", FOCAL / 1000.0 / F_STOP / 2.0),       # lens radius in m
              ("aiApertureBlades", BOKEH["blades"]), ("aiApertureBladeCurvature", BOKEH["curvature"]),
              ("aiApertureAspectRatio", BOKEH["aspect"]), ("aiApertureRotation", 0.0)):
    try_set(cs + "." + a_, v)

# lensGeo: squashed glass sphere in front of the lens, thin-film coated
lens = cmds.parent(cmds.polySphere(name="PF_PLATE_CAM_lensGeo", radius=1, sx=64, sy=32, ch=False)[0], cam, relative=True)[0]
cmds.setAttr(lens + ".translateZ", -1.1144381981565417)
cmds.setAttr(lens + ".scaleZ", 0.14514581474551755)
lm = cmds.shadingNode("aiStandardSurface", asShader=True, name="PF_PLATE_lens_MTL")
for a_, v in ((".base", 0), (".specular", 1), (".specularRoughness", 0), (".specularIOR", LENS_IOR),
              (".transmission", 1), (".transmissionDispersion", LENS_ABBE)):
    cmds.setAttr(lm + a_, v)
try_set(lm + ".thinFilmThickness", LENS_THIN_FILM)
try_set(lm + ".thinFilmIOR", 1.4)
lsh = cmds.listRelatives(lens, shapes=True, fullPath=True)[0]
sg_for(lm, [lsh])
for a_, v in (("castsShadows", 0), ("receiveShadows", 0), ("aiOpaque", 0)):
    try_set(lsh + "." + a_, v)

# lens dirt: a clear card past the sphere; the smudge map makes it rough where the fingerprints are
dirt = cmds.parent(cmds.polyPlane(name="PF_PLATE_CAM_lensDirt", width=2.6, height=2.6, sx=1, sy=1, ch=False)[0], cam, relative=True)[0]
cmds.setAttr(dirt + ".translateZ", -1.32)
cmds.setAttr(dirt + ".rotateX", 90)
dm = cmds.shadingNode("aiStandardSurface", asShader=True, name="PF_PLATE_lensDirt_MTL")
for a_, v in ((".base", 0), (".specular", 0.15), (".specularIOR", 1.0), (".transmission", 1)):
    cmds.setAttr(dm + a_, v)
sm = file_tex("PF_PLATE_lensSmudge", TEX + "/pf_lens_smudge.png")
dr = cmds.shadingNode("multiplyDivide", asUtility=True, name="PF_PLATE_lensDirt_amt")
cmds.connectAttr(sm + ".outAlpha" if cmds.getAttr(sm + ".fileHasAlpha") else sm + ".outColorR", dr + ".input1X")
cmds.setAttr(dr + ".input2X", DIRT)
cmds.connectAttr(dr + ".outputX", dm + ".specularRoughness")
connect_any(dr + ".outputX", dm, ["transmissionExtraRoughness"])
dsh = cmds.listRelatives(dirt, shapes=True, fullPath=True)[0]
sg_for(dm, [dsh])
for a_, v in (("castsShadows", 0), ("receiveShadows", 0), ("aiOpaque", 0)):
    try_set(dsh + "." + a_, v)


# =========================================================================== camera motion: drift, handheld, rack focus, breathing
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


LIT = [lit_at(t) for t in T]
PROG = [ss(*ROUTE_RUN, t) for t in T]
CP = [cam_at(t) for t in T]


def focus_target(f):
    """the eye follows the drawing head up the path, holds DC-03, then drifts back to the entry before the loop wraps"""
    t = T[f]
    head = at(ROUTE, CUM, PROG[f] * RT)
    back = ss(14.6, 15.9, t)
    p = tuple(head[i] + (ROUTE[0][i] - head[i]) * back for i in range(3))
    return math.dist(CP[f], p)


# spring follow (two passes so frame 1 continues frame NFR: seamless), a touch of overshoot
w, z = FOCUS_SPRING["omega"], FOCUS_SPRING["zeta"]
fd, fv = focus_target(0), 0.0
FOC = []
dt = 1.0 / FPS
for pass_ in range(2):
    FOC = []
    for f in range(NFR):
        for _ in range(4):
            acc = w * w * (focus_target(f) - fd) - 2 * z * w * fv
            fv += acc * dt / 4
            fd += fv * dt / 4
        FOC.append(fd)
times = om.MTimeArray([om.MTime(f + 1, om.MTime.uiUnit()) for f in range(NFR)])
TL, TU = oma.MFnAnimCurve.kAnimCurveTL, oma.MFnAnimCurve.kAnimCurveTU


def bake(node, attr, vals, kind):
    sel = om.MSelectionList()
    sel.add(node + "." + attr)
    fn = oma.MFnAnimCurve()
    fn.create(sel.getPlug(0), kind)
    fn.addKeys(times, vals, oma.MFnAnimCurve.kTangentLinear, oma.MFnAnimCurve.kTangentLinear)


for i, ax in enumerate("xyz"):
    bake(cam, "t" + ax, [p[i] for p in CP], TL)
bake(cs, "focalLength", [FOCAL * (1 + breath_at(t)) for t in T], TU)
bake(cs, "aiFocusDistance", FOC, TU)
bake(ctrl, "progress", PROG, TU)
bake(ctrl, "lit", LIT, TU)
bake(ctrl, "scanK", [ss(SCAN[0], SCAN[0] + 0.5, t) * (1 - ss(SCAN[1] - 1, SCAN[1], t)) for t in T], TU)
bake(ctrl, "scanR", [ss(*SCAN, t) * 1.1 for t in T], TU)
for f, s_ in enumerate(shake_at(t) for t in T):
    cmds.setKeyframe(AIMC, attribute="offsetX", time=f + 1, value=s_[0])
    cmds.setKeyframe(AIMC, attribute="offsetY", time=f + 1, value=s_[1])

# =========================================================================== the drawn attack path: real geometry, keyed visibility
# (no per-vertex user data: short tubes along the path appear as the head passes; colour fades with ctrl.lit)
K1 = 2 * math.tan(math.radians(VFOV) / 2) / REF_H         # world size of one reference px per unit of distance
drawn = cmds.group(empty=True, name="PLATE_DRAWN", parent=plate)


def step_keys(node, attr, vals):
    sel = om.MSelectionList()
    sel.add(node + "." + attr)
    fn = oma.MFnAnimCurve()
    fn.create(sel.getPlug(0), TU)
    fn.addKeys(times, vals, oma.MFnAnimCurve.kTangentStep, oma.MFnAnimCurve.kTangentStep)


lit_m = cmds.shadingNode("aiFlat", asShader=True, name="PLATE_route_drawn_MTL")
cmds.connectAttr(display_ramp("PLATE_route_drawn", PATH_DIM, PATH_LIT, ctrl + ".lit"), lit_m + ".color")
lit_sg = sg_for(lit_m, [])
PIECES = 160
for i in range(PIECES):
    a0, a1 = RT * i / PIECES, RT * (i + 1) / PIECES
    p0, p1 = at(ROUTE, CUM, a0), at(ROUTE, CUM, a1)
    mid = tuple((p0[k] + p1[k]) / 2 for k in range(3))
    L = math.dist(p0, p1)
    rad = 0.5 * 2.4 * 1.15 * K1 * math.dist(HOME, mid)    # 2.4 reference px wide (the trace's width), a touch over it
    cyl = cmds.polyCylinder(name="PLATE_drawn%03d" % i, radius=rad, height=L * 1.04, sx=8, sy=1, sz=0, ax=(0, 1, 0), ch=False)[0]
    cyl = cmds.parent(cyl, drawn)[0]
    cmds.xform(cyl, worldSpace=True, translation=mid)
    d = [p1[k] - p0[k] for k in range(3)]
    ry = math.degrees(math.atan2(d[0], d[2]))
    rx = math.degrees(math.atan2(math.hypot(d[0], d[2]), d[1]))
    cmds.xform(cyl, worldSpace=True, rotation=(rx, ry, 0), rotateOrder="xyz")   # X tilts the tube off +Y, then Y turns it
    sh = cmds.listRelatives(cyl, shapes=True, fullPath=True)[0]
    cmds.sets(sh, edit=True, forceElement=lit_sg)
    for a_ in ("castsShadows", "receiveShadows", "aiVisibleInSpecularReflection", "aiVisibleInDiffuseReflection"):
        try_set(sh + "." + a_, 0)
    arc = (a0 + a1) / 2 / RT
    step_keys(cyl, "visibility", [1.0 if (PROG[f] * RT >= (a0 + a1) / 2 and LIT[f] > 0.002) else 0.0 for f in range(NFR)])

# drawn node cubes: dark, lit faces, appear when the head reaches them; base colour fades with ctrl.lit
nb = cmds.shadingNode("blendColors", asUtility=True, name="PLATE_rnode_drawn_state")
cmds.setAttr(nb + ".color1", *L3((22, 22, 22)), type="double3")
cmds.setAttr(nb + ".color2", *L3(PATH_DIM), type="double3")
cmds.connectAttr(ctrl + ".lit", nb + ".blender")
node_sg = sg_for(cube_shader("PLATE_rnode_drawn", (22, 22, 22), size=0.12, base_plug=nb + ".output"), [])
for k, p in enumerate(ROUTE):
    big = k in (0, len(ROUTE) - 1)
    size = (12.5 if big else 7.4) * 1.06 * K1 * math.dist(HOME, p)
    c = cmds.polyCube(name="PLATE_drawnNode%02d" % k, w=size, h=size, d=size, ch=False)[0]
    c = cmds.parent(c, drawn)[0]
    cmds.xform(c, worldSpace=True, translation=p)
    cmds.sets(cmds.listRelatives(c, shapes=True, fullPath=True)[0], edit=True, forceElement=node_sg)
    step_keys(c, "visibility", [1.0 if (PROG[f] * RT >= CUM[k] - 1e-6 and LIT[f] > 0.002) else 0.0 for f in range(NFR)])
print("cine: drawn path built (%d pieces, %d node cubes)" % (PIECES, len(ROUTE)))

# =========================================================================== signals (rounded cubes)
grp = cmds.group(empty=True, name="PLATE_DOTS", parent=plate)
sig_sg = sg_for(cube_shader("PLATE_sig", (14, 14, 14), size=0.08), [])
nsig_sg = sg_for(cube_shader("PLATE_nsig", (70, 71, 68), size=0.04), [])


def comets(pts, cum, P, sg, prefix, gate, phase=lambda i: 0.0):
    L = cum[-1]
    n = max(1, int(math.ceil((L + P["length"]) / P["spacing"])))
    for i in range(n):
        for b in range(P["beads"]):
            k = 1.0 - b / float(P["beads"])
            c = cmds.parent(cmds.polyCube(name="%s_%02d_%d" % (prefix, i, b), w=1, h=1, d=1, ch=False)[0], grp)[0]
            cmds.sets(cmds.listRelatives(c, shapes=True, fullPath=True)[0], edit=True, forceElement=sg)
            X, Y, Z, S = [], [], [], []
            for f in range(NFR):
                d = (T[f] * P["speed"] + i * P["spacing"] + phase(i)) % (n * P["spacing"]) - b * P["length"] / P["beads"]
                g = gate(f, d) if 0 <= d <= L else 0.0
                g *= 1 - math.exp(-((T[f] - HOME_T) / 0.55) ** 2)
                p = at(pts, cum, d)
                X.append(p[0]); Y.append(p[1] + 0.03); Z.append(p[2])
                S.append(g * P["head"] * (0.35 + 0.65 * k) * K1 * math.dist(p, CP[f]))
            bake(c, "tx", X, TL); bake(c, "ty", Y, TL); bake(c, "tz", Z, TL)
            for a_ in ("sx", "sy", "sz"):
                bake(c, a_, S, TU)


comets(ROUTE, CUM, SIG, sig_sg, "PLATE_sig", lambda f, d: LIT[f] if d <= PROG[f] * RT else 0.0)
for j, n in enumerate(x for x in NET_JSON["net"] if x["kind"] == "path"):
    pts = [tuple(p) for p in n["pts"]]
    cum = [0.0]
    for a, b in zip(pts, pts[1:]):
        cum.append(cum[-1] + math.dist(a, b))
    P = dict(NSIG, speed=NSIG["speed"] * (0.6 + 0.8 * hsh(j, 0.0)), spacing=NSIG["spacing"] * (0.8 + 0.6 * hsh(j, 99.0)))
    comets(pts, cum, P, nsig_sg, "PLATE_nsig%02d" % j, lambda f, d: 1.0, lambda i, j=j, P=P: hsh(j, i + 1.0) * P["spacing"])

# =========================================================================== light: motivated, broken up, grouped
lights = cmds.group(empty=True, name="PLATE_LIGHTS")
land_c = tuple(sum(p[i] for p in ROUTE) / len(ROUTE) for i in range(3))


def aim_at(node, target):
    loc = cmds.spaceLocator(name=node.split("|")[-1] + "_aim")[0]
    cmds.xform(loc, worldSpace=True, translation=target)
    loc = cmds.parent(loc, lights)[0]
    cmds.delete(cmds.aimConstraint(loc, node, aimVector=(0, 0, -1), upVector=(0, 1, 0), worldUpType="scene"))


# the window: a spot high to the left, its light cut by a window-and-blinds gobo and barn doors
def light_node(kind, name):
    n = cmds.shadingNode(kind, asLight=True, name=name)
    t = cmds.listRelatives(n, parent=True, fullPath=True)[0] if cmds.objectType(n) == kind else n
    t = cmds.parent(t, lights)[0]
    t = cmds.ls(t, long=True)[0]
    return t, cmds.listRelatives(t, shapes=True, fullPath=True)[0]


win_t, win_s = light_node("spotLight", "PLATE_window")
cmds.xform(win_t, worldSpace=True, translation=(land_c[0] - 30, land_c[1] + 34, land_c[2] - 8))
aim_at(win_t, land_c)
for a_, v in (("intensity", 1.0), ("coneAngle", 38), ("penumbraAngle", 4), ("aiExposure", 11.5 + LIFT), ("aiRadius", 0.25),
              ("aiAov", "window"), ("aiVolume", 1.0), ("aiSamples", 2)):
    try_set(win_s + "." + a_, v, **({"type": "string"} if isinstance(v, str) else {}))
cmds.setAttr(win_s + ".color", *L3((255, 236, 212)), type="double3")       # late-day window
gobo = cmds.createNode("aiGobo", name="PLATE_window_gobo")
gt = file_tex("PLATE_window_goboTex", TEX + "/pf_window_gobo.png")
connect_any(gt + ".outColor", gobo, ["slidemap"])
set_any(gobo, ["density"], 0.0)
set_any(gobo, ["filterMode"], 0)
door = cmds.createNode("aiBarndoor", name="PLATE_window_barndoor")
for a_, v in (("barndoorTopLeft", 0.05), ("barndoorTopRight", 0.05), ("barndoorTopEdge", 0.1),
              ("barndoorBottomLeft", 0.95), ("barndoorBottomRight", 0.95), ("barndoorBottomEdge", 0.1)):
    try_set(door + "." + a_, v)
for i, flt in enumerate((gobo, door)):
    try:
        cmds.connectAttr(flt + ".message", win_s + ".aiFilters[%d]" % i, force=True)
    except Exception as e:
        print("cine: light filter %s not connected (%s)" % (flt, e))

# the key: a softbox up right, textured so its grid shows in the cubes
key_t, key_s = light_node("aiAreaLight", "PLATE_key")
cmds.xform(key_t, worldSpace=True, translation=(land_c[0] + 18, land_c[1] + 22, land_c[2] + 14), scale=(4, 4, 4))
aim_at(key_t, land_c)
for a_, v in (("intensity", 1.0), ("exposure", 6.5 + LIFT), ("aiExposure", 6.5 + LIFT), ("aiSamples", 2), ("aiVolume", 0.3), ("aiResolution", 1024)):
    try_set(key_s + "." + a_, v)
try_set(key_s + ".aiAov", "key", type="string")
sbt = file_tex("PLATE_softboxTex", TEX + "/pf_softbox.png", raw=False)
connect_any(sbt + ".outColor", key_s, ["color"])

# sky: dim paper-tone ambient so the negative fill has something to block
sky_t, sky_s = light_node("aiSkyDomeLight", "PLATE_sky")
for a_, v in (("intensity", 0.35 * 2 ** LIFT), ("camera", 0), ("aiVolume", 0.0)):
    try_set(sky_s + "." + a_, v)
cmds.setAttr(sky_s + ".color", *L3(PAPER), type="double3")
try_set(sky_s + ".aiAov", "sky", type="string")

# negative fill: black cards off camera right
neg_m = cmds.shadingNode("aiStandardSurface", asShader=True, name="PLATE_negFill_MTL")
cmds.setAttr(neg_m + ".base", 0)
cmds.setAttr(neg_m + ".specular", 0)
neg_sg = sg_for(neg_m, [])
for i, (dx, dz) in enumerate(((22, -2), (20, -14))):
    card = cmds.polyPlane(name="PLATE_negFill%d" % i, width=14, height=10, sx=1, sy=1, ch=False)[0]
    cmds.parent(card, lights)
    cmds.xform(card, worldSpace=True, translation=(land_c[0] + dx, land_c[1] + 4, land_c[2] + dz), rotation=(0, 0, 90))
    sh = cmds.listRelatives(card, shapes=True, fullPath=True)[0]
    cmds.sets(sh, edit=True, forceElement=neg_sg)
    for a_ in ("primaryVisibility", "castsShadows"):
        try_set(sh + "." + a_, 0)

# dust drifting in the window beam near the lens (small closed loops: seamless), blurred into oval bokeh
dust_m = cmds.shadingNode("aiStandardSurface", asShader=True, name="PLATE_dust_MTL")
cmds.setAttr(dust_m + ".baseColor", 0.9, 0.88, 0.85, type="double3")      # lit: rides the light lift
cmds.setAttr(dust_m + ".specular", 0.3)
try_set(dust_m + ".sheen", 0.6)
dust_sg = sg_for(dust_m, [])
dgrp = cmds.group(empty=True, name="PLATE_DUST", parent=lights)
fwd = [TGT[i] - HOME[i] for i in range(3)]
Lf = math.sqrt(sum(c * c for c in fwd))
fwd = [c / Lf for c in fwd]
right = [-fwd[2], 0.0, fwd[0]]
Lr = math.hypot(right[0], right[2])
right = [c / Lr for c in right]
up = [right[1] * fwd[2] - right[2] * fwd[1], right[2] * fwd[0] - right[0] * fwd[2], right[0] * fwd[1] - right[1] * fwd[0]]
tv = math.tan(math.radians(VFOV) / 2)
for i in range(48):
    dd = 1.2 + 5.0 * hsh(i, 1.0) ** 1.5
    sx = (-1.3 + 2.1 * hsh(i, 2.0)) * tv * dd * 16 / 9.0  # across the 16:9 frame (lens shift: more to the left)
    sy = (-0.9 + 1.8 * hsh(i, 3.0)) * tv * dd
    base = [HOME[k] + fwd[k] * dd + right[k] * sx + up[k] * sy for k in range(3)]
    r = 0.002 + 0.003 * hsh(i, 4.0)
    sp = cmds.polySphere(name="PLATE_dust%02d" % i, radius=r, sx=8, sy=6, ch=False)[0]
    cmds.parent(sp, dgrp)
    cmds.sets(cmds.listRelatives(sp, shapes=True, fullPath=True)[0], edit=True, forceElement=dust_sg)
    amp, k1_ = 0.05 + 0.08 * hsh(i, 5.0), 1 + int(2 * hsh(i, 6.0))
    p0 = 6.2832 * hsh(i, 7.0)
    X, Y, Z = [], [], []
    for t in T:
        a = 2 * math.pi * k1_ * t / LOOP_T + p0
        o = [right[k] * amp * math.cos(a) + up[k] * amp * 0.6 * math.sin(a) - up[k] * 0.02 * math.sin(2 * a) for k in range(3)]
        X.append(base[0] + o[0]); Y.append(base[1] + o[1]); Z.append(base[2] + o[2])
    bake(sp, "tx", X, TL); bake(sp, "ty", Y, TL); bake(sp, "tz", Z, TL)

# =========================================================================== paper, haze
bd = cmds.parent(cmds.polyPlane(name="PLATE_paper", width=400, height=400, sx=1, sy=1, ch=False)[0], cam, relative=True)[0]
cmds.setAttr(bd + ".translateZ", -120)        # behind the land, close enough that the haze stays gentle on it
cmds.setAttr(bd + ".rotateX", 90)
pp = cmds.listRelatives(bd, shapes=True, fullPath=True)[0]
sg_for(const_flat("PLATE_paper", PAPER, 1.0), [pp])
for a_ in ("castsShadows", "receiveShadows", "aiVisibleInSpecularReflection"):
    try_set(pp + "." + a_, 0)
try:
    from mtoa.core import createOptions
    createOptions()
except Exception:
    pass
atm = cmds.createNode("aiAtmosphereVolume", name="PLATE_haze")
set_any(atm, ["density"], HAZE)
try:
    cmds.connectAttr(atm + ".message", "defaultArnoldRenderOptions.atmosphere", force=True)
except Exception as e:
    print("cine: haze not connected (%s)" % e)

# =========================================================================== output: ACES, bloom, AOVs
cmds.setAttr("defaultRenderGlobals.currentRenderer", "arnold", type="string")
try:
    if cmds.colorManagementPrefs(q=True, cmEnabled=True):
        cmds.colorManagementPrefs(e=True, outputTransformEnabled=True, outputTarget="renderer")   # keep Maya's ACES view
        print("cine: view transform", cmds.colorManagementPrefs(q=True, viewTransformName=True))
except Exception as e:
    print("cine: colour management left as is (%s)" % e)
try:
    im = cmds.createNode("aiImagerLensEffects", name="PLATE_bloom")
    set_any(im, ["bloomStrength", "bloom_strength"], BLOOM["strength"])
    set_any(im, ["bloomRadius", "bloom_radius"], BLOOM["radius"])
    set_any(im, ["bloomThreshold", "bloom_threshold"], BLOOM["threshold"] * max(PAPER_SCENE))      # never the paper
    set_any(im, ["vignetting", "vignetteStrength"], 0.0)          # vignette is done in comp
    cmds.connectAttr(im + ".message", "defaultArnoldRenderOptions.imagers[0]", force=True)
except Exception as e:
    print("cine: bloom imager skipped (%s)" % e)
try:
    import mtoa.aovs as aovs
    ai = aovs.AOVInterface()
    exr = cmds.createNode("aiAOVDriver", name="PLATE_exr_driver")
    cmds.setAttr(exr + ".aiTranslator", "exr", type="string")
    try_set(exr + ".halfPrecision", 1)
    for name, typ in (("RGBA_window", "rgba"), ("RGBA_key", "rgba"), ("RGBA_sky", "rgba"), ("Z", "float")):
        aov = ai.addAOV(name, aovType=typ)
        node = aov.node if hasattr(aov, "node") else aov
        cmds.connectAttr(exr + ".message", node + ".outputs[0].driver", force=True)
except Exception as e:
    print("cine: AOVs skipped (%s)" % e)

_, pv = latest(r"pf_plate_v(\d{3})\.json$", WEB_DATA)
PV = pv + 1 if pv >= 0 else 1
W, H = (1280, 720) if PREVIEW else (1920, 1080)
for a_, v in (("defaultResolution.width", W), ("defaultResolution.height", H), ("defaultResolution.deviceAspectRatio", 16.0 / 9.0),
              ("defaultRenderGlobals.animation", 1), ("defaultRenderGlobals.startFrame", 1), ("defaultRenderGlobals.endFrame", NFR),
              ("defaultRenderGlobals.extensionPadding", 4), ("defaultRenderGlobals.putFrameBeforeExt", 1),
              ("defaultRenderGlobals.outFormatControl", 0), ("defaultRenderGlobals.periodInExt", 1),
              ("defaultArnoldRenderOptions.AASamples", 6 if PREVIEW else 9),
              ("defaultArnoldRenderOptions.GIDiffuseSamples", 1), ("defaultArnoldRenderOptions.GIDiffuseDepth", 1),
              ("defaultArnoldRenderOptions.GISpecularSamples", 2), ("defaultArnoldRenderOptions.GITransmissionSamples", 3),
              ("defaultArnoldRenderOptions.GITransmissionDepth", 8), ("defaultArnoldRenderOptions.GITotalDepth", 10),
              ("defaultArnoldRenderOptions.GIVolumeSamples", 2)):
    try_set(a_, v)
try_set("defaultRenderGlobals.imageFilePrefix", "plate/pf_plate_v%03d/pf_plate" % PV, type="string")
try_set("defaultArnoldDriver.aiTranslator", "png", type="string")
for a_, v in (("motion_blur_enable", 1), ("mb_en", 1), ("motion_frames", 0.5), ("mb_len", 0.5)):     # 180 degree shutter
    if cmds.attributeQuery(a_, node="defaultArnoldRenderOptions", exists=True):
        try_set("defaultArnoldRenderOptions." + a_, v)
for c in cmds.ls(type="camera"):
    cmds.setAttr(c + ".renderable", c == cs)

plate_json = dict(v=PV, network=av, layout="route", fps=FPS, frames=NFR, width=W, height=H, aspect=round(16.0 / 9.0, 6), cine=True,
                  cam=dict(orbit=ORBIT, tilt=TILT, dolly=DOLLY, shake=SHAKE),
                  timing=dict(loop=LOOP_T, home=HOME_T, route=list(ROUTE_RUN), lit_in=list(LIT_IN), lit_out=list(LIT_OUT),
                              scan=list(SCAN), pulse=[6.2, 7.6], breath=list(BREATH)),
                  lens=dict(ior=LENS_IOR, abbe=LENS_ABBE, k=None), signals=dict(route=SIG, net=NSIG),
                  video="pf_plate_v%03d.mp4" % PV)
with open("%s/pf_plate_v%03d.json" % (WEB_DATA, PV), "w") as fh:
    json.dump(plate_json, fh, separators=(",", ":"))
man_path = WEB_DATA + "/manifest.json"
man = json.load(open(man_path)) if os.path.exists(man_path) else {}
man.setdefault("plates", []).append(dict(v=PV, file="pf_plate_v%03d.json" % PV, video="pf_plate_v%03d.mp4" % PV, network=av,
                                         layout="route", cine=True, frames=NFR, preview=PREVIEW, date=datetime.date.today().isoformat()))
with open(man_path, "w") as fh:
    json.dump(man, fh, indent=2)

cmds.playbackOptions(minTime=1, maxTime=NFR)
cmds.currentTime(int(FPS * HOME_T) + 1, update=True)
cmds.select(clear=True)
print("\nCine plate v%03d ready: %d frames, %dx%d%s. Frame %d is the reference frame (look through PF_PLATE_CAM)."
      % (PV, NFR, W, H, " PREVIEW" if PREVIEW else "", int(FPS * HOME_T) + 1))
print("Render a test of frames 60, 120, 193 first (light exposures are a starting point), then Render > Batch Render.")
