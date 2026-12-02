# Pathfynder WEB (Houdini), ROUTE layout (v10): the light hero rebuilt 1:1 ("See The Route. Stop The Attack.")
# Paste into Windows > Python Source Editor and click Apply.
#
# NON-DESTRUCTIVE: creates /obj/pf_web_route. An existing /obj/pf_web_route is renamed pf_web_route_prevN and hidden.
# Your other builds (pf_web, pf_web_sphere, pf_web_terrain, ...) are only hidden, never deleted.
#
# Needs, in the project:
#   scripts/pf_generator_route.py        the generator (same code the website data was made with)
#   web/data/pf_ref_trace_v001.json      the 2D trace of the reference frame (from pf_trace_reference.py)
#
# What you get:
#   /obj/pf_web_route      controls as parameters (dome, dome footprint, ridge, swell, lifts)
#   GENERATE (Python SOP)  the landform with every traced survey line lifted onto it through the render camera,
#                          Cd = the reference's ink per vertex (R) and the scan radius (G); grey sub-paths, hosts,
#                          strays, specks, the attack path. Look through /obj/pf_web_route/PF_ROUTE_CAM: it is the
#                          reference frame.
#   OUT_MAYA               polywire lines (radius per depth band, so every line renders about 1 px wide) + cubes
#   "Export to Web"        writes, never overwriting:
#       <project>/web/data/pf_route_vNNN.json   (read by the website)
#       <project>/web/data/manifest.json        ("routes" entry appended)
#       <project>/data/web/pf_route_vNNN.abc    (for pf_web_plate_route.py in Maya)

import os
import math
import hou

PROJECT = "E:/Studio Freight/Pathfynder"
WEB_DATA = PROJECT + "/web/data"
ABC_DIR = PROJECT + "/data/web"
GEN_FILE = PROJECT + "/scripts/pf_generator_route.py"
TRACE_FILE = WEB_DATA + "/pf_ref_trace_v001.json"
PLATE_H = 1080.0           # plate height in px: polywire radius is set so lines render ~1 px at this height
for d in (WEB_DATA, ABC_DIR):
    try:
        os.makedirs(d)
    except OSError:
        pass
for f in (GEN_FILE, TRACE_FILE):
    if not os.path.exists(f):
        raise RuntimeError("Missing %s" % f)

SOP_CODE = r'''
import json, math, hou
node = hou.pwd()
geo = node.geometry()
par = node.parent()
ns = {}
exec(open("__GEN__").read(), ns)
trace = json.load(open("__TRACE__"))
P = {k: par.evalParm(k) for k in ns["DEFAULTS"]}
data = ns["make_network"](trace, P)
geo.addAttrib(hou.attribType.Global, "pfjson", "")
geo.setGlobalAttribValue("pfjson", json.dumps(data, separators=(",", ":")))
geo.addAttrib(hou.attribType.Prim, "kind", "")
geo.addAttrib(hou.attribType.Prim, "band", 0)
geo.addAttrib(hou.attribType.Point, "pkind", "")
geo.addAttrib(hou.attribType.Point, "Cd", (1.0, 1.0, 1.0))
geo.addAttrib(hou.attribType.Point, "pscale", 0.1)
geo.addAttrib(hou.attribType.Point, "lvl", 0)
# ink levels: Arnold never sees the Alembic Cd, so each survey line goes into one of 8 objects by its ink
INK_EDGES = (0.08, 0.11, 0.14, 0.17, 0.21, 0.26, 0.33)
def level_of(inks):
    m = sorted(inks)[len(inks) // 2]
    return sum(1 for e in INK_EDGES if m >= e)
C = data["camera"]["pos"]
O = data["route"][0]
reach = 1e-6
for fl in data["lines"]:
    for k in range(0, len(fl), 4):
        reach = max(reach, math.hypot(fl[k] - O[0], fl[k + 2] - O[2]))
BANDS = (34.0, 40.0, 46.0, 1e9)
def band_of(pts):
    d = sum(math.dist(p, C) for p in pts) / len(pts)
    return next(i for i, b in enumerate(BANDS) if d < b)
def polyline(pts, k, inks, lvl=0):
    try:
        poly = geo.createPolygon(is_closed=False)
    except TypeError:
        poly = geo.createPolygon()
        poly.setIsClosed(False)
    for p, ink in zip(pts, inks):
        pt = geo.createPoint()
        pt.setPosition((p[0], p[1], p[2]))
        pt.setAttribValue("Cd", (ink, math.hypot(p[0] - O[0], p[2] - O[2]) / reach, 0.0))
        pt.setAttribValue("lvl", lvl)
        poly.addVertex(pt)
    poly.setAttribValue("kind", k)
    poly.setAttribValue("band", band_of(pts))
def point(p, k, ink, size):
    pt = geo.createPoint()
    pt.setPosition((p[0], p[1], p[2]))
    pt.setAttribValue("pkind", k)
    pt.setAttribValue("Cd", (ink, 0.0, 0.0))
    pt.setAttribValue("pscale", size)
for fl in data["lines"]:
    pts = [fl[k:k + 3] for k in range(0, len(fl), 4)]
    inks = [fl[k + 3] for k in range(0, len(fl), 4)]
    polyline(pts, "grid", inks, level_of(inks))
for n in data["net"]:
    polyline(n["pts"], "net" if n["kind"] == "path" else "link", [0.34 if n["kind"] == "path" else 0.07] * len(n["pts"]))
polyline(data["route"], "route", [1.0] * len(data["route"]))
# cube sizes: ~ref px at their depth (1 ref px = dist * 2 tan(vfov/2) / 791)
k1 = 2 * math.tan(math.radians(data["camera"]["vfov"]) / 2) / data["camera"]["ref"][1]
for h in data["hosts"]:
    point(h[:3], "host", min(0.8, h[3] * 1.5), 4.0 * k1 * math.dist(h[:3], C))
for p in data["netnodes"] + data["strays"]:
    point(p, "netnode", 0.8, 5.2 * k1 * math.dist(p, C))
for i, p in enumerate(data["route"]):
    big = i in (0, len(data["route"]) - 1)
    point(p, "rnode", 1.0, (12.5 if big else 7.4) * k1 * math.dist(p, C))
'''.replace("__GEN__", GEN_FILE).replace("__TRACE__", TRACE_FILE)

EXPORT_CODE = r'''
import json, os, re, datetime, hou
WEB_DATA = "__WEB_DATA__"
ABC_DIR = "__ABC_DIR__"
node = hou.node("/obj/pf_web_route")
data = json.loads(node.node("GENERATE").geometry().attribValue("pfjson"))
man_path = WEB_DATA + "/manifest.json"
man = json.load(open(man_path)) if os.path.exists(man_path) else {}
vs = [r["v"] for r in man.get("routes", [])]
for f in os.listdir(WEB_DATA):
    m = re.match(r"pf_route_v(\d{3})\.json$", f)
    if m:
        vs.append(int(m.group(1)))
v = max(vs) + 1 if vs else 1
fname = "pf_route_v%03d.json" % v
with open(WEB_DATA + "/" + fname, "w") as f:
    json.dump(data, f, separators=(",", ":"))
man.setdefault("routes", []).append({"v": v, "file": fname, "layout": "route", "source": "Houdini /obj/pf_web_route",
                                     "date": datetime.date.today().isoformat(), "params": data["params"]})
with open(man_path, "w") as f:
    json.dump(man, f, indent=2)
abc = "%s/pf_route_v%03d.abc" % (ABC_DIR, v)
rop = node.node("export_maya")
rop.parm("filename").set(abc)
rop.render()
print("Pathfynder route: exported v%03d -> %s/%s and %s" % (v, WEB_DATA, fname, abc))
'''.replace("__WEB_DATA__", WEB_DATA).replace("__ABC_DIR__", ABC_DIR)

# ---------------------------------------------------------------- retire an existing build (never delete)
NAME = "pf_web_route"
obj = hou.node("/obj")
old = obj.node(NAME)
if old:
    i = 1
    while obj.node("%s_prev%d" % (NAME, i)):
        i += 1
    old.setName("%s_prev%d" % (NAME, i))
    old.setDisplayFlag(False)
    print("Pathfynder route: kept previous build as " + old.name())
for n in obj.children():
    if n.name().startswith("pf_web") and n.name() != NAME:
        try:
            n.setDisplayFlag(False)
        except Exception:
            pass

geo = obj.createNode("geo", NAME)
for c in geo.children():
    c.destroy()

ns = {}
exec(open(GEN_FILE).read(), ns)
LABELS = dict(dome="Summit Height", dome_w="Summit Footprint", ridge="Fold Height", swell="Swell",
              lift_path="Path Lift", lift_net="Sub-path Lift", lift_stray="Stray Lift", overscan="Overscan (px past the frame)")
ptg = geo.parmTemplateGroup()
f = hou.FolderParmTemplate("pfroute", "Pathfynder Route", folder_type=hou.folderType.Tabs)
for k, dv in ns["DEFAULTS"].items():
    f.addParmTemplate(hou.FloatParmTemplate(k, LABELS[k], 1, default_value=(float(dv),), min=0.0, max=max(12.0, float(dv) * 2)))
f.addParmTemplate(hou.ButtonParmTemplate("export_web", "Export to Web",
                  script_callback='exec(hou.node("/obj/%s").userData("export_code"))' % NAME,
                  script_callback_language=hou.scriptLanguage.Python))
ptg.append(f)
geo.setParmTemplateGroup(ptg)
geo.setUserData("export_code", EXPORT_CODE)


def setp(node, names, value):
    for nm in names:
        p = node.parm(nm)
        if p is not None:
            p.set(value)
            return True
    print("Pathfynder route: could not find parm %s on %s" % (names, node.path()))
    return False


gen = geo.createNode("python", "GENERATE")
gen.parm("python").set(SOP_CODE)
gen.setDisplayFlag(True)
gen.setRenderFlag(True)


def wrangle(name, code, run_over, inp):
    n = geo.createNode("attribwrangle", name)
    n.parm("class").set(run_over)
    n.parm("snippet").set(code)
    n.setInput(0, inp)
    return n


# lines: one polywire per kind and depth band, radius = half a plate pixel at that band's depth
VF = ns["VFOV"]
PX = 2 * math.tan(math.radians(VF) / 2) / PLATE_H          # world size of one plate pixel per unit of distance
BAND_D = (31.0, 37.0, 43.0, 50.0)
WIDTH = dict(grid=1.5, net=2.3, link=0.9, route=2.4)       # in reference px (web: 1.0 / 1.6 / 0.9 / 1.9); thicker for the plate
parts = []
for k, w in WIDTH.items():
    for lv in (range(8) if k == "grid" else (None,)):         # survey lines: one object per ink level (grid_l0..7)
        name = k if lv is None else "grid_l%d" % lv
        for b, d in enumerate(BAND_D):
            test = 's@kind != "%s" || i@band != %d' % (k, b)
            if lv is not None:
                test += ' || point(0, "lvl", primpoint(0, @primnum, 0)) != %d' % lv
            keep = wrangle("keep_%s_%d" % (name, b), "if (%s) removeprim(0, @primnum, 1);" % test, 1, gen)
            pw = geo.createNode("polywire", "wire_%s_%d" % (name, b))
            pw.setInput(0, keep)
            setp(pw, ["radius", "wireradius", "rad"], 0.5 * w * (PLATE_H / 791.0) * PX * d)
            setp(pw, ["div", "divs"], 4)
            parts.append(wrangle("path_%s_%d" % (name, b), 's@path = "/pf_route/%s";' % name, 1, pw))
for k in ("host", "netnode", "rnode"):
    pts = wrangle("keep_" + k, 'if (s@pkind != "%s") removepoint(0, @ptnum);' % k, 2, gen)
    noprim = wrangle("noprims_" + k, "removeprim(0, @primnum, 0);", 1, pts)
    box = geo.createNode("box", "shape_" + k)
    cp = geo.createNode("copytopoints", "copy_" + k)      # unit cube scaled by @pscale
    cp.setInput(0, box)
    cp.setInput(1, noprim)
    parts.append(wrangle("path_" + k, 's@path = "/pf_route/%s";' % k, 1, cp))
merge = geo.createNode("merge", "merge_maya")
for i, p in enumerate(parts):
    merge.setInput(i, p)
clean = geo.createNode("attribdelete", "clean_for_maya")   # Maya-safe Alembic: only path + Cd
clean.setInput(0, merge)
setp(clean, ["dtldel"], "*")
setp(clean, ["primdel"], "* ^path")
setp(clean, ["ptdel"], "* ^P ^Cd")
setp(clean, ["vtxdel"], "*")
out = geo.createNode("null", "OUT_MAYA")
out.setInput(0, clean)
rop = geo.createNode("rop_alembic", "export_maya")
rop.setInput(0, out)
setp(rop, ["build_from_path"], 1)
setp(rop, ["path_attrib"], "path")
setp(rop, ["trange"], 0)
setp(rop, ["filename"], ABC_DIR + "/pf_route_unset.abc")
geo.layoutChildren()

# the render camera at home: look through it and the viewport is the reference frame (its full frame is 1134 x 791)
cam = obj.node("PF_ROUTE_CAM") or obj.createNode("cam", "PF_ROUTE_CAM")
C, T = ns["CAM_POS"], ns["CAM_TGT"]
f_ = [T[i] - C[i] for i in range(3)]
ry = math.degrees(math.atan2(-f_[0], -f_[2]))
rx = math.degrees(math.atan2(f_[1], math.hypot(f_[0], f_[2])))
cam.parmTuple("t").set(C)
cam.parmTuple("r").set((rx, ry, 0))
cam.parm("resx").set(1134)
cam.parm("resy").set(791)
cam.parm("aperture").set(36.0)
cam.parm("focal").set(36.0 / (1134.0 / 791.0) / 2 / math.tan(math.radians(VF) / 2))   # vertical fov VFOV
print("Pathfynder route built at /obj/pf_web_route (lifting ~9,400 traced points takes a few seconds). "
      "Look through /obj/PF_ROUTE_CAM, tweak, then press 'Export to Web'.")
