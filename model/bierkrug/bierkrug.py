"""Billet-Bierkrug 0,5 l aus Aluminium, Fertigteilmodell für 5-Achs-Simultanfräsen.

Nullpunkt: Mitte Standfläche, Z = Krugachse nach oben, Henkel in -X. Einheit mm.
Erzeugt STEP und STL. Benötigt: pip install cadquery
"""
import math
from pathlib import Path

import cadquery as cq

OUT = Path(__file__).resolve().parent
V = cq.Vector

# ---------------------------------------------------------------- Parameter
TARGET_ML = 500.0
R_IN, R_FLOOR = 38.0, 10.0      # Bohrung Ø76, Bodenradius
T_BOTTOM = 10.0                 # Bodenstärke
FREEBOARD = 20.0                # Eichstrich -> Rand
R_LIP = 1.8                     # Rundung Trinkrand innen/außen
R_FOOT = 2.0                    # Rundung Standfläche

R_END, R_MID = 44.0, 46.0       # Außenradius Enden / Bauchung
GROOVE_R, GROOVE_DEPTH = 4.0, 1.2   # Zierrillen (Kugelfräser)
R_GROOVE_EDGE = 1.0

ROWS, PER_ROW = 4, 9
ISLAND_R, ISLAND_DEPTH = 5.4, 1.0   # Planfläche in Muldenmitte
RING_R, RING_TUBE, RING_DEPTH = 8.2, 4.0, 2.8   # Ringkehle R4
R_ISLAND, R_DIMPLE = 1.0, 1.0       # Rundungen Planfläche / Muldenrand

HANDLE_D, HANDLE_BEND = 15.0, 22.0
HANDLE_X = 81.5                 # Achsabstand Griffstück
R_HANDLE = 4.0                  # Übergang Henkel -> Korpus

# ------------------------------------------------------- Füllhöhe (exakt)
# Zylinder minus Volumen, das der Bodenradius wegnimmt
c, r = R_IN - R_FLOOR, R_FLOOR
v_floor = math.pi * (c**2 * r + 2 * c * math.pi * r**2 / 4 + 2 * r**3 / 3)
H_FILL = r + (TARGET_ML * 1000 - v_floor) / (math.pi * R_IN**2)
H = T_BOTTOM + H_FILL + FREEBOARD
Z_FILL = T_BOTTOM + H_FILL
Z_G1, Z_G2 = 7.0, H - 20.0      # Zierrillen Fuß / Rand
Z_H1, Z_H2 = 23.0, Z_G2 - 16.0  # Henkelanbindung

# ------------------------------------------- Korpus: ein Rotationsprofil
SAG = R_MID - R_END
CH = Z_G2 - Z_G1
R_ARC = (CH**2 / 4 + SAG**2) / (2 * SAG)     # Bauchung: ein Kreisbogen
Z_MID = (Z_G1 + Z_G2) / 2


def r_outer(z):
    return R_MID - R_ARC + math.sqrt(R_ARC**2 - (z - Z_MID)**2)


GX = R_END + GROOVE_R - GROOVE_DEPTH         # Mittelpunkt Rillenkehle
dz = math.sqrt(GROOVE_R**2 - (GX - R_END)**2)


def groove_barrel(zg, sign):
    """Schnittpunkt Rillenkehle / Bauchung (Bisektion)"""
    lo, hi = 0.0, GROOVE_R
    for _ in range(80):
        m = (lo + hi) / 2
        if math.hypot(r_outer(zg + sign * m) - GX, m) < GROOVE_R:
            lo = m
        else:
            hi = m
    return r_outer(zg + sign * lo), zg + sign * lo


p1, p2 = groove_barrel(Z_G1, 1), groove_barrel(Z_G2, -1)
outer = (cq.Workplane("XZ").lineTo(R_END, 0).lineTo(R_END, Z_G1 - dz)
         .threePointArc((R_END - GROOVE_DEPTH, Z_G1), p1)
         .threePointArc((R_MID, Z_MID), p2)
         .threePointArc((R_END - GROOVE_DEPTH, Z_G2), (R_END, Z_G2 + dz))
         .lineTo(R_END, H).lineTo(0, H).close().revolve(360, (0, 0), (0, 1)))
# Naht der Rotationsflächen in den freien Streifen neben dem Henkel legen
outer = outer.rotate((0, 0, 0), (0, 0, 1), 199)


def edges_at(shape, test):
    return [e for e in shape.Edges() if test(e)]


def horizontal(z0, z1, rmin=0.0):
    def t(e):
        b = e.BoundingBox()
        return b.zmax - b.zmin < 1e-3 and z0 < b.zmin < z1 and e.geomType() == "CIRCLE" and e.radius() > rmin
    return t


s = outer.val()
s = s.fillet(R_GROOVE_EDGE, edges_at(s, horizontal(Z_G1 - 4, Z_G1 + 4)) + edges_at(s, horizontal(Z_G2 - 4, Z_G2 + 4)))
s = s.fillet(R_FOOT, edges_at(s, horizontal(-1, 0.1)))

# ---------------------------------------------------------------- Henkel
xi, xo, b = -41.0, -HANDLE_X, HANDLE_BEND
q = b * (1 - math.sqrt(0.5))
path = (cq.Workplane("XZ").moveTo(xi, Z_H2).lineTo(xo + b, Z_H2)
        .threePointArc((xo + q, Z_H2 - q), (xo, Z_H2 - b))
        .lineTo(xo, Z_H1 + b)
        .threePointArc((xo + q, Z_H1 + q), (xo + b, Z_H1)).lineTo(xi, Z_H1))
handle = (cq.Workplane(cq.Plane((xi, 0, Z_H2), (0, 1, 0), (-1, 0, 0)))
          .circle(HANDLE_D / 2).sweep(path)).val()
s = s.fuse(handle)
if s.ShapeType() != "Solid":
    s = s.Solids()[0]


def joint(e):
    """Durchdringungskurve Henkel/Korpus"""
    b = e.BoundingBox()
    return (b.xmax < -R_END + 3 and b.xmin > -R_MID - 0.5 and abs(b.ymax) < 8 and abs(b.ymin) < 8
            and b.zmax - b.zmin > 5)


je = edges_at(s, joint)
print("Henkelkanten:", len(je))
s = s.fillet(R_HANDLE, je)

# ---------------------------------------------------------------- Mulden
def cutter(ang, z):
    """Rotationskörper um die Flächennormale: Planfläche, Rundung, Kehle R4"""
    w0 = RING_TUBE - RING_DEPTH                       # Mittelpunkt der Kehle
    top = 6.0
    # Schnitt Kehle / Planfläche
    ui = RING_R - math.sqrt(RING_TUBE**2 - (w0 + ISLAND_DEPTH)**2)
    prof = (cq.Workplane("XZ").moveTo(0, -ISLAND_DEPTH).lineTo(ui, -ISLAND_DEPTH)
            .threePointArc((RING_R, -RING_DEPTH), (RING_R + RING_TUBE, w0))
            .lineTo(RING_R + RING_TUBE, top).lineTo(0, top).close())
    k = prof.revolve(360, (0, 0), (0, 1)).val()
    k = k.fillet(R_ISLAND, [e for e in k.Edges() if e.geomType() == "CIRCLE"
                            and abs(e.Center().z + ISLAND_DEPTH) < 1e-6 and e.radius() < RING_R])
    # Normale der Bauchung (leicht geneigt)
    ro = r_outer(z)
    tilt = math.degrees(math.asin((z - Z_MID) / R_ARC))
    k = k.rotate(V(0, 0, 0), V(0, 1, 0), 90 - tilt)
    return k.translate(V(ro, 0, z)).rotate(V(0, 0, 0), V(0, 0, 1), ang)


pitch = (Z_G2 - Z_G1 - 8.0) / ROWS
cutters = []
for row in range(ROWS):
    z = Z_G1 + 4.0 + pitch * (row + 0.5)
    for k in range(PER_ROW):
        ang = (180 + (k + (row % 2) / 2) * 360 / PER_ROW) % 360
        if abs(ang - 180) < 30:                       # Henkelseite bleibt frei
            continue
        cutters.append(cutter(ang, z))
before = s
s = s.cut(*cutters)
if s.ShapeType() != "Solid":
    s = s.Solids()[0]


def rim(e):
    """Muldenrand: Kante zwischen Kehle und Bauchung"""
    b = e.BoundingBox()
    m = e.positionAt(0.37)
    rr = math.hypot(m.x, m.y)
    return abs(rr - r_outer(m.z)) < 1e-3 and Z_G1 + 3 < b.zmin and b.zmax < Z_G2 - 3 and e.Length() > 20


rims = [e for e in edges_at(s, rim)
        if not any(e.isSame(o) for o in before.Edges())]
rims = [e for e in rims if math.degrees(abs(math.atan2(e.Center().y, -e.Center().x))) > 25]
print("Mulden:", len(cutters), "Randkanten:", len(rims))
s = s.fillet(R_DIMPLE, rims)

# ---------------------------------------------------------------- Bohrung
bore = (cq.Workplane("XZ").moveTo(0, T_BOTTOM).lineTo(R_IN - R_FLOOR, T_BOTTOM)
        .radiusArc((R_IN, T_BOTTOM + R_FLOOR), -R_FLOOR).lineTo(R_IN, H + 5).lineTo(0, H + 5).close()
        .revolve(360, (0, 0), (0, 1)).rotate((0, 0, 0), (0, 0, 1), 199)).val()
s = s.cut(bore)
if s.ShapeType() != "Solid":
    s = s.Solids()[0]
s = s.fillet(R_LIP, edges_at(s, horizontal(H - 0.01, H + 0.01)))
# Eichstrich: flache Kehle R1, 0,3 tief
s = s.cut(cq.Solid.makeTorus(R_IN - 0.7, 1.0, V(0, 0, Z_FILL), V(0, 0, 1)))
if s.ShapeType() != "Solid":
    s = s.Solids()[0]

print(f"H={H:.2f} Füllhöhe={H_FILL:.2f} Eichstrich z={Z_FILL:.2f} Reihen={pitch:.2f} Henkel z={Z_H1:.1f}/{Z_H2:.1f}")
inner = cq.Workplane(obj=bore).intersect(cq.Workplane().box(200, 200, Z_FILL, centered=(True, True, False)))
print(f"Volumen bis Eichstrich {inner.val().Volume()/1000:.2f} ml, gültig {s.isValid()}, "
      f"Material {s.Volume()/1000:.1f} cm³ = {s.Volume()/1000*2.7:.0f} g")
full = bore.intersect(cq.Workplane().box(200, 200, H, centered=(True, True, False)).val())
print(f"Randvoll ca. {full.Volume()/1000:.0f} ml")
cq.exporters.export(cq.Workplane(obj=s), str(OUT / "bierkrug_0p5l_5achs.step"))
s.exportStl(str(OUT / "bierkrug_0p5l_5achs.stl"), 0.03, 0.15)
b = s.BoundingBox()
print(f"Bauraum {b.xlen:.1f} x {b.ylen:.1f} x {b.zlen:.1f}, x {b.xmin:.1f}..{b.xmax:.1f}")
