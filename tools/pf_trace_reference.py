# Pathfynder: trace the reference frame into 2D vector data (pf_ref_trace_v001.json).
# Runs outside Houdini: python pf_trace_reference.py <reference.png>  (needs numpy, scipy, opencv-python, scikit-image, skan)
import sys
import numpy as np, cv2
from PIL import Image
REF=sys.argv[1] if len(sys.argv)>1 else "reference.png"
I=np.asarray(Image.open(REF).convert('L')).astype(np.float32)
H,W=I.shape
D=np.clip((242-I)/242,0,1)
ROUTE_PX=[(970,788),(926,731),(874,672),(852,631),(824,590),(803,561),(775,481),(789,445),(797,404),(762,339),(717,294),(653,256)]
def ui_mask():
    m=np.zeros_like(D,bool)
    m[:,:6]=m[:,1138:]=True; m[:6,:]=m[795:,:]=True
    m[:72,:]=True                      # header
    m[130:400,:370]=True               # hero copy
    m[254:259,:]=True                  # horizontal hairline
    m[:706,651:656]=True               # vertical hairline
    # main route band + labels
    for (a,b) in zip(ROUTE_PX[:-1],ROUTE_PX[1:]):
        cv2.line(mu:=m.view(np.uint8),a,b,1,9)
    for (x,y) in ROUTE_PX: m[y-7:y+8,x-7:x+8]=True
    for (x0,y0,x1,y1) in [(660,250,690,262),(766,333,812,345),(780,475,828,487),(857,625,906,637),(976,781,1023,795),(536,631,582,642)]:
        m[y0-1:y1+1,x0-1:x1+1]=True
    return m
# Reference frame -> 2D vector scene (lines with per-vertex ink, nodes, dust). Pixel coords of the reference image.
from scipy import ndimage as ndi
from scipy.spatial import cKDTree
from skimage.filters import apply_hysteresis_threshold
from skimage.morphology import skeletonize, remove_small_objects
from skan import Skeleton
import json, pickle
M=ui_mask(); Dz=D.copy(); Dz[M]=0
# ---- nodes
L=-ndi.gaussian_laplace(Dz,2.0)*4
pk=(L==ndi.maximum_filter(L,7))&(L>0.06)
box=ndi.uniform_filter((Dz>0.06).astype(float),5); box3=ndi.uniform_filter(Dz,3)
gs=ndi.gaussian_filter(Dz,1.6)
hxx=ndi.sobel(ndi.sobel(gs,1),1)/64; hyy=ndi.sobel(ndi.sobel(gs,0),0)/64; hxy=ndi.sobel(ndi.sobel(gs,0),1)/64
tr=(hxx+hyy)/2; dt=np.sqrt(((hxx-hyy)/2)**2+hxy**2); l1=tr-dt; l2=tr+dt   # l1 most negative
iso=np.where(l1<0,np.clip(l2/np.minimum(l1,-1e-9),-1,1),0)               # ~1 blob, ~0 line
cand=sorted([(float(L[y,x]),int(x),int(y)) for y,x in zip(*np.nonzero(pk)) if box[y,x]>=0.62 and iso[y,x]>0.45],reverse=True)
nodes=[]
for l,x,y in cand:
    if all((x-n[0])**2+(y-n[1])**2>36 for n in nodes): nodes.append((x,y,float(box3[y,x]),l))
print(len(nodes),'nodes')
# ---- lines
S=2
U=cv2.resize(Dz,None,fx=S,fy=S,interpolation=cv2.INTER_CUBIC).clip(0,1)
b=apply_hysteresis_threshold(U,0.045,0.10)
nm=np.zeros(b.shape,np.uint8)
for x,y,_,_ in nodes: cv2.rectangle(nm,((x-3)*S,(y-3)*S),((x+3)*S+1,(y+3)*S+1),1,-1)
b&=~nm.astype(bool)
b=remove_small_objects(b,max_size=3)
sk=skeletonize(b); G=Skeleton(sk)
paths=[G.path_coordinates(i)[:,::-1].astype(np.float64)/S for i in range(G.n_paths)]
paths=[p for p in paths if len(p)>=2]
print(len(paths),'skeleton paths')
NM=np.zeros_like(M)
for x,y,_,_ in nodes: NM[y-4:y+5,x-4:x+5]=True
GAPM=M|NM
def tang(P,end):
    Q=P if end==1 else P[::-1]; k=min(len(Q)-1,6); v=Q[-1]-Q[-1-k]; n=np.linalg.norm(v); return v/n if n>0 else v
def gap_masked(a,b):
    n=max(2,int(np.linalg.norm(b-a)))
    return all(GAPM[int(p[1]),int(p[0])] for p in (a+(b-a)*t for t in np.linspace(0,1,n+1)[1:-1]))
def merge(paths):
    for it in range(5):
        E=[]
        for ci,P in enumerate(paths):
            for end in (0,1): E.append((ci,end,P[-1] if end else P[0],tang(P,end)))
        tree=cKDTree(np.array([e[2] for e in E])); cand=[]
        for a,(ci,ea,pa,ta) in enumerate(E):
            for bj in tree.query_ball_point(pa,20.0):
                if bj<=a: continue
                cj,eb,pb,tb=E[bj]
                if cj==ci: continue
                d=pb-pa; dist=np.linalg.norm(d); align=-(ta@tb)
                fwd=min(ta@(d/dist),-(tb@(d/dist))) if dist>1e-3 else 1.0
                if dist<=2.5: ok=align>0.55
                elif dist<=6: ok=align>0.85 and fwd>0.85
                elif dist<=11: ok=align>0.92 and fwd>0.92
                else: ok=align>0.93 and fwd>0.95 and gap_masked(pa,pb)
                if ok: cand.append((dist*0.15+(1-align)*4+(1-fwd)*2,a,bj))
        cand.sort(); used=set(); par=list(range(len(paths))); nb={}
        def f(x):
            while par[x]!=x: par[x]=par[par[x]]; x=par[x]
            return x
        for s,a,bj in cand:
            if a in used or bj in used: continue
            ca,cb=E[a][0],E[bj][0]
            if f(ca)==f(cb): continue
            par[f(ca)]=f(cb); used|={a,bj}
            nb.setdefault(ca,{})[E[a][1]]=(cb,E[bj][1]); nb.setdefault(cb,{})[E[bj][1]]=(ca,E[a][1])
        if not used: break
        seen=set(); out=[]
        for c in range(len(paths)):
            if c in seen: continue
            cur,side=c,0; vis={c}
            while True:
                l=nb.get(cur,{}).get(side)
                if not l or l[0] in vis: break
                cur,side=l[0],1-l[1]; vis.add(cur)
            seq=[]; free=side
            while cur is not None and cur not in seen:
                seen.add(cur); P=paths[cur] if free==0 else paths[cur][::-1]
                seq.append(P if not seq or np.linalg.norm(P[0]-seq[-1][-1])>1e-6 else P[1:])
                l=nb.get(cur,{}).get(1-free)
                cur,free=(l[0],l[1]) if l else (None,None)
            out.append(np.concatenate(seq))
        paths=out; print(' merge',it,len(paths))
    return paths
lines=merge(paths)
def length(P): return float(np.hypot(*np.diff(P,axis=0).T).sum())
# carry line ends across the attack-path band (the path is drawn over them, the reference's lines run underneath)
RB=np.zeros((H,W),np.uint8)
for (a,b2) in zip(ROUTE_PX[:-1],ROUTE_PX[1:]): cv2.line(RB,a,b2,1,9)
for (x,y) in ROUTE_PX: RB[y-7:y+8,x-7:x+8]=1
RBn=cv2.dilate(RB,np.ones((5,5),np.uint8))
def extend(P,end):
    Q=P if end==1 else P[::-1]; p=Q[-1]
    if not RBn[int(p[1]),int(p[0])]: return P
    t=tang(P,end); add=[]
    for k in range(1,26):
        q=p+t*k
        if not (0<=q[0]<W-1 and 0<=q[1]<H-1): break
        add.append(q)
        if k>3 and not RB[int(q[1]),int(q[0])]: break
    if not add or RB[int(add[-1][1]),int(add[-1][0])]: return P
    Q=np.vstack([Q,np.array(add)]); return Q if end==1 else Q[::-1]
lines=[extend(extend(P,0),1) for P in lines]
lines=[P for P in lines if length(P)>=6]
# ---- ink per vertex: peak darkness near the vertex (UI-masked spans interpolated)
Dpk=ndi.maximum_filter(D,3)
def rdp(P,eps):
    if len(P)<3: return P
    a,b=P[0],P[-1]; ab=b-a; n=np.linalg.norm(ab)
    d=np.abs(ab[0]*(P[:,1]-a[1])-ab[1]*(P[:,0]-a[0]))/n if n>1e-9 else np.linalg.norm(P-a,axis=1)
    i=int(d.argmax())
    if d[i]>eps: return np.vstack([rdp(P[:i+1],eps)[:-1],rdp(P[i:],eps)])
    return np.vstack([a,b])
out=[]
for P in lines:
    # light smoothing (keep ends)
    Q=P.copy()
    if len(Q)>4:
        for _ in range(2): Q[1:-1]=0.25*Q[:-2]+0.5*Q[1:-1]+0.25*Q[2:]
    Q=rdp(Q,0.3)
    xs=np.clip(np.round(Q[:,0]).astype(int),0,W-1); ys=np.clip(np.round(Q[:,1]).astype(int),0,H-1)
    ink=Dpk[ys,xs].astype(float); bad=M[ys,xs]|NM[ys,xs]
    if bad.all(): continue
    if bad.any():
        ok=np.nonzero(~bad)[0]; ink[bad]=np.interp(np.nonzero(bad)[0],ok,ink[ok])
    out.append(dict(p=Q,ink=ink))
lines=out
inks=np.array([np.median(l['ink']) for l in lines]); print(len(lines),'lines; ink median pct',np.percentile(inks,[10,50,90,99]))
# ---- dust: isolated specks not on a line/node
lr=np.zeros((H,W),np.uint8)
for l in lines: cv2.polylines(lr,[np.round(l['p']*8).astype(np.int32)],False,1,2,shift=3)
near=ndi.binary_dilation(lr.astype(bool),iterations=2)|NM|M
sp=(Dz==ndi.maximum_filter(Dz,3))&(Dz>0.12)&~near
dust=[(int(x),int(y),float(Dz[y,x])) for y,x in zip(*np.nonzero(sp))]
print(len(dust),'dust')
s=dict(lines=lines,nodes=nodes,dust=dust)
# 2D trace of the reference -> pf_ref_trace_v001.json (content pixels: the page area of the reference, 1134 x 791)
import pickle, json
OX,OY=5,5
NET=[  # grey paths read off the reference (image px)
 dict(kind='path',pts=[(780,583),(791,580),(822,570),(853,565),(893,565),(911,583),(935,587),(967,581),(993,583),(1048,610),(1121,613),(1139,615)]),
 dict(kind='path',pts=[(893,565),(903,597),(917,648),(935,656),(973,662),(1025,656),(1052,658),(1139,683)]),
 dict(kind='path',pts=[(836,633),(885,635),(917,648)]),
 dict(kind='path',pts=[(779,487),(835,545),(903,600),(1014,724),(1105,781),(1139,797)]),
 dict(kind='path',pts=[(508,797),(508,741),(503,690),(536,647),(566,602),(611,581),(629,536),(710,520),(770,514)]),
 dict(kind='link',pts=[(437,650),(531,636)]), dict(kind='link',pts=[(437,650),(485,650)]), dict(kind='link',pts=[(437,650),(470,690)]),
 dict(kind='link',pts=[(437,650),(505,570)]), dict(kind='link',pts=[(502,389),(640,360)]), dict(kind='link',pts=[(502,389),(650,382)]),
 dict(kind='link',pts=[(502,389),(572,462)]), dict(kind='link',pts=[(502,389),(437,650)]),
]
STRAYS=[(437,650),(502,389)]
netpts=[p for n in NET if n['kind']=='path' for p in n['pts'][1:-1]]
nodes=[]
for x,y,d,l in s['nodes']:
    if any(abs(x-a)<6 and abs(y-b)<6 for a,b in netpts+[(531,636)]+STRAYS): continue
    if any(abs(x-a)<9 and abs(y-b)<9 for a,b in ROUTE_PX): continue
    if (x-OX<12 or x-OX>1122) and y-OY>775: continue      # the screenshot's rounded corners
    nodes.append([x-OX,y-OY,round(min(1,d),3)])
lines=[]
for l in s['lines']:
    P=l['p']; ink=l['ink']
    flat=[]
    for (x,y),k in zip(P,ink): flat+= [round(float(x)-OX,1),round(float(y)-OY,1),round(float(k),3)]
    lines.append(flat)
out=dict(schema=1, source='reference frame (1145x803 screenshot), page area at (5,5)', w=1134, h=791,
  lines=lines,
  net=[dict(kind=n['kind'],pts=[[x-OX,y-OY] for x,y in n['pts']]) for n in NET],
  netnodes=[[x-OX,y-OY] for x,y in netpts],
  strays=[[x-OX,y-OY] for x,y in STRAYS],
  nodes=nodes,
  dust=[[x-OX,y-OY,round(d,3)] for x,y,d in s['dust'] if x-OX>400 and y-OY<785],
  route=[[x-OX,y-OY] for x,y in ROUTE_PX[::-1]][::-1],
  labels=[dict(at=11,text='DC-03',kind='host'),dict(at=9,text='10.15.137.134',kind='ip'),dict(at=6,text='10.27.212.194',kind='ip'),
          dict(at=3,text='10.60.182.194',kind='ip'),dict(at=0,text='10.7.205.251',kind='host')],
  ctx=[dict(p=[531-OX,636-OY],text='10.35.219.64')])
json.dump(out,open('pf_ref_trace_v001.json','w'),separators=(',',':'))
import os; print(os.path.getsize('pf_ref_trace_v001.json'), len(lines), sum(len(l)//3 for l in lines),'verts', len(nodes),'nodes')
