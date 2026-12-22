"""Prüft das exportierte STEP: Geometriequalität und Fräser-Erreichbarkeit (5 Achsen).
Benötigt: pip install cadquery numpy scipy trimesh"""
import collections, math
from pathlib import Path
import cadquery as cq, numpy as np, trimesh
from OCP.BRepAdaptor import BRepAdaptor_Curve2d
from OCP.BRepGProp import BRepGProp_Face
from OCP.gp import gp_Pnt, gp_Vec
from OCP.TopExp import TopExp
from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
from OCP.TopoDS import TopoDS
from scipy.spatial import cKDTree

HERE = Path(__file__).resolve().parent
imp = cq.importers.importStep(str(HERE / "bierkrug_0p5l_5achs.step"))
s = imp.val()
print("Körper:", len(imp.solids().vals()), "gültig:", s.isValid(), "Flächen:", len(s.Faces()),
      dict(collections.Counter(f.geomType() for f in s.Faces())))
print("kürzeste Kanten:", [round(x, 2) for x in sorted(e.Length() for e in s.Edges())[:6]],
      "kleinste Flächen mm²:", [round(x, 2) for x in sorted(f.Area() for f in s.Faces())[:6]])

# Knickwinkel an jeder Kante
m = TopTools_IndexedDataMapOfShapeListOfShape()
TopExp.MapShapesAndAncestors_s(s.wrapped, TopAbs_EDGE, TopAbs_FACE, m)


def normal(edge, face, t):
    c = BRepAdaptor_Curve2d(edge, face)
    u = c.FirstParameter() + t * (c.LastParameter() - c.FirstParameter())
    p2 = c.Value(u)
    p, n = gp_Pnt(), gp_Vec()
    BRepGProp_Face(face).Normal(p2.X(), p2.Y(), p, n)
    return p, np.array([n.X(), n.Y(), n.Z()]) / max(n.Magnitude(), 1e-12)


sharp = []
for i in range(1, m.Extent() + 1):
    fs = list(m.FindFromIndex(i))
    e = TopoDS.Edge_s(m.FindKey(i))
    if len(fs) != 2 or fs[0].IsSame(fs[1]):
        continue
    f1, f2 = (TopoDS.Face_s(f) for f in fs)
    worst = 0
    for t in (.1, .35, .6, .9):
        p, n1 = normal(e, f1, t)
        n2 = min((normal(e, f2, q)[1] for q in (t, 1 - t)
                  if normal(e, f2, q)[0].Distance(p) < 0.01), key=lambda n: -n @ n1, default=n1)
        worst = max(worst, math.degrees(math.acos(max(-1, min(1, n1 @ n2)))))
    if worst > 1:
        c = cq.Edge(e).positionAt(0.5)
        sharp.append((round(worst, 1), [round(v, 1) for v in c.toTuple()]))
print("Kanten mit Knick > 1°:", len(sharp), sorted(sharp, reverse=True)[:10])

# Erreichbarkeit
mesh = trimesh.load(HERE / "bierkrug_0p5l_5achs.stl")
print("STL dicht:", mesh.is_watertight)
rng = np.random.default_rng(1)
dense, _ = trimesh.sample.sample_surface(mesh, 1_000_000, seed=1)
tree = cKDTree(dense)
pts, fi = trimesh.sample.sample_surface_even(mesh, 9000, seed=2)
nrm = mesh.face_normals[fi]
# Wandstärke
rr = np.hypot(pts[:, 0], pts[:, 1])
w = (rr > 40) & (pts[:, 0] > -30) & (pts[:, 2] > 20) & (pts[:, 2] < 118)
print(f"dünnste Wand in den Mulden: {rr[w].min() - 38:.2f} mm")

# Werkzeugrichtungen, nur Halbraum Z >= 0 (Krug steht auf dem Spannzapfen)
k = np.arange(700) + .5
z = k / 700
az = np.pi * (1 + 5**.5) * k
D = np.c_[np.sqrt(1 - z**2) * np.cos(az), np.sqrt(1 - z**2) * np.sin(az), z]
D = np.vstack([D, [[math.cos(a), math.sin(a), 0] for a in np.radians(np.arange(0, 360, 6))]])
TOL = 0.08


def reach(P, N, r, stick, rh, name):
    """Kugelfräser Radius r, Ausspannlänge stick, Halterradius rh"""
    C = P + N * r
    fit = tree.query(C, workers=-1)[0] >= r - TOL
    ok = np.zeros(len(P), bool)
    ts = np.r_[np.arange(r * .8, stick, r * .8)]
    th = np.arange(stick + rh * .5, stick + rh * .5 + 60, rh * .5)
    order = np.argsort(-(N @ D.T), axis=1)
    for j in range(0, len(D)):
        a = np.where(fit & ~ok)[0]
        if not len(a) or j > 640:
            break
        d = D[order[a, j]]
        g = (d * N[a]).sum(1) > -0.02
        a, d = a[g], d[g]
        if not len(a):
            break
        for tt, rad in ((ts[::4], r), (ts, r), (th, rh)):
            if not len(a):
                break
            q = C[a][:, None] + d[:, None] * tt[None, :, None]
            dist = tree.query(q.reshape(-1, 3), workers=-1, distance_upper_bound=rad)[0].reshape(len(a), -1)
            good = (dist >= rad - TOL).all(1)
            a, d = a[good], d[good]
        ok[a] = True
    print(f"{name}: Kugel passt {fit.mean():.2%}, erreichbar {ok.mean():.2%} von {len(P)} Punkten")
    bad = P[~ok]
    if len(bad):
        print("   nicht erreichbar z.B.", np.round(bad[:12], 1).tolist())


inside = (rr < 38.4) & (pts[:, 2] > 9.9) & (pts[:, 0] > -39)
under = pts[:, 2] < 2.05
o = ~inside & ~under
reach(pts[o], nrm[o], 3, 45, 12, "Außen + Henkel, Kugel Ø6, 45 mm frei")
line = np.abs(pts[:, 2] - 121.28) < 1.2
reach(pts[inside & ~line], nrm[inside & ~line], 8, 135, 20, "Bohrung, Kugel Ø16, 135 mm frei")
