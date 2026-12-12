"""House geometry for Bigg Toss Marathi (Season 6: 800 Khidkya, 900 Daara).

Distinct Season 6 floorplan inspired by Omung Kumar's "800 Khidkya, 900 Daara /
Swarg & Narak / Power Chamber" house tour:
  - Top row (left-to-center): Power Chamber (r2x) with Power Key pods &
    Shortcut/Mehnat buzzers, 900 Daara Ulta-Pulta Wall of Fame (r20), and
    BB Darbar Confession Room (conf), leaving top-right open for the Season 6
    title roof.
  - Middle row (L->R): Misal & Ration Kitchen (kitchen), Sabhamandap Living
    Hall (living) with Royal Power Throne, Jhula swing & 12-seat dining table,
    Swarg & Narak Bedroom (bed) with bunk beds & mystery telephone, and 5-star
    Royal Snangruh (bath).
  - Bottom row: Aangan Garden (garden) with left-side Lotus Resort Pool,
    900 Daara Golden Gateway + Giant Power Key at center-left, Pimpal tree,
    Chaupar chess lawn, Winged-Key sculpture, and Bhau Cha Dhakka outdoor gym.
"""

from world import LayoutBuilder, World


def _build_marathi():
    rooms = [
        {"id": "garden", "name": "Aangan · 900 Daara Garden", "r": [80, 1090, 2480, 650]},
        {"id": "kitchen", "name": "Misal & Ration Kitchen", "r": [80, 430, 520, 570]},
        {"id": "living", "name": "Sabhamandap · Living Hall", "r": [620, 430, 880, 570]},
        {"id": "bed", "name": "Swarg & Narak Bedroom", "r": [1520, 430, 620, 570]},
        {"id": "bath", "name": "Royal Snangruh", "r": [2160, 540, 400, 460]},
        {"id": "r2x", "name": "Power Chamber · Shortcut", "r": [100, 110, 480, 210]},
        {"id": "r20", "name": "900 Daara · Ulta-Pulta Fame", "r": [660, 110, 280, 210]},
        {"id": "conf", "name": "BB Darbar · Confession Room", "r": [1160, 110, 260, 210]},
    ]
    doors = [
        {"id": "r2x", "r": [200, 320, 60, 110], "d": "n", "label": "POWER"},
        {"id": "mini", "r": [444, 320, 44, 110], "d": "n", "label": "", "mini": 1},
        {"id": "r20", "r": [770, 320, 60, 110], "d": "n", "label": "BBM6"},
        {"id": "conf", "r": [1260, 320, 60, 110], "d": "n", "label": "DARBAR"},
        {"id": "livkitchen", "r": [600, 520, 20, 240], "d": "v"},
        {"id": "bedliving", "r": [1500, 560, 20, 140], "d": "v"},
        {"id": "bathbed", "r": [2140, 740, 20, 100], "d": "v"},
        {"id": "kitgarden", "r": [260, 1000, 80, 90], "d": "s"},
        {"id": "main", "r": [1020, 1000, 80, 90], "d": "s"},
        {"id": "bathgarden", "r": [2320, 1000, 80, 90], "d": "s"},
    ]
    water = [160, 1260, 480, 300]
    spawn_gate = (1060, 1620)
    spawn_2x = (320, 268)

    b = LayoutBuilder()
    _p, _s, _stool = b.prop, b.seat, b.stool

    # ---- Sabhamandap (Living Hall: x=620..1500, y=430..1000) ----
    _p("tvunit", 960, 430, 200, 24)
    r = [890, 580, 50, 140]
    _p("sofaside", *r, f=1, v="living")
    for sy in (618, 660, 702):
        _s(918, sy, t=r, f=1)
    r = [1180, 580, 50, 140]
    _p("sofaside", *r, f=-1, v="living")
    for sy in (618, 660, 702):
        _s(1202, sy, t=r, f=-1)
    r = [970, 732, 180, 34]
    _p("ottoman", *r)
    for sx in (1005, 1060, 1115):
        _s(sx, 756, t=r)
    _p("ctable", 1005, 622, 110, 56)

    # Royal Power Throne (Rajgad / Power Key Seat) on east side of Sabhamandap
    r = [1330, 650, 92, 46]
    _p("choc", *r, v="power_throne")
    _s(1376, 682, k="throne", t=r)

    # Jhula / Swing Seat in south-east corner
    r = [1360, 895, 90, 60]
    _p("basket", *r, v="jhula")
    _s(1405, 943, k="basket", t=r, f=-1)

    # 12-seat Dining Table near Kitchen arch
    _p("dining", 690, 850, 280, 50)
    for i in range(5):
        _stool(718 + 56 * i, 836)
        _stool(718 + 56 * i, 928)
    _stool(666, 878)
    _stool(994, 878)

    _p("plant", 632, 440, 30, 24, v=1)
    _p("plant", 1458, 440, 30, 24, v=2)
    _p("plant", 632, 952, 36, 30, v=0)

    # ---- Misal & Ration Kitchen (x=80..600, y=430..1000) ----
    _p("counter", 80, 500, 64, 420, v="stove")
    _p("counter", 240, 660, 220, 64, v="island")
    for sx in (276, 350, 424):
        _stool(sx, 756, "bar")
    _p("store", 504, 830, 80, 140)

    # ---- Power Chamber (r2x: x=100..580, y=110..320) ----
    for px in (420, 500):
        r = [px, 180, 56, 44]
        _p("pod", *r)
        _s(px + 28, 220, k="pod", t=r)
    _p("buzzer", 140, 170, 34, 26, v="M")
    _p("buzzer", 200, 170, 34, 26, v="S")

    # ---- 900 Daara · Ulta-Pulta Wall of Fame (r20: x=660..940, y=110..320) ----
    _p("p20", 765, 170, 70, 36)
    _p("ulta", 680, 168, 44, 30, v="chair")
    _p("ulta", 876, 168, 44, 30, v="lamp")

    # ---- BB Darbar · Confession Room (conf: x=1160..1420, y=110..320) ----
    r = [1258, 190, 64, 44]
    _p("cchair", *r)
    _s(1290, 228, k="conf", t=r)

    # ---- Swarg & Narak Bedroom (x=1520..2140, y=430..1000; split at x=1830) ----
    n = 0
    # North row: 3 Swarg + 3 Narak (with Season 6 bunk beds)
    for i, bx in enumerate((1540, 1630, 1720, 1850, 1940, 2030)):
        r = [bx, 440, 70, 100]
        realm = "swarg" if i < 3 else "narak"
        _p("bed", *r, c=n, v=realm, bunk=1 if i in (0, 2, 3, 5) else 0)
        _s(r[0] + 35, r[1] + 44, k="bed", t=r, a=0)
        n += 1
    # South row: 7 beds across Swarg & Narak
    for i in range(7):
        bx = 1538 + 86 * i
        r = [bx, 886, 70, 100]
        realm = "swarg" if i < 3 else ("narak" if i > 3 else "swarg")
        _p("bed", *r, c=n, v=realm, bunk=1 if i in (1, 5) else 0)
        _s(r[0] + 35, r[1] + 44, k="bed", t=r, a=0)
        n += 1
    # West Swarg bedside beds (below bedliving door at y=560..700)
    for by in (716, 798):
        r = [1530, by, 100, 64]
        _p("bedside", *r, c=n, f=1, v="swarg")
        _s(r[0] + 26, r[1] + 46, k="bed", t=r, a=-90)
        n += 1
    # East Narak bedside beds (above bathbed door at y=740..840)
    for by in (566, 650):
        r = [2030, by, 100, 64]
        _p("bedside", *r, c=n, f=-1, v="narak")
        _s(r[0] + 74, r[1] + 46, k="bed", t=r, a=90)
        n += 1
    # Center bedroom lounge sofa & Season 6 Mystery Telephone
    r = [1750, 690, 160, 46]
    _p("sofafront", *r, v="bed")
    for sx in (1790, 1830, 1870):
        _s(sx, 730, t=r)
    _p("telephone", 1808, 594, 44, 34)

    # ---- Royal Snangruh · 5-Star Bathroom (x=2160..2560, y=540..1000) ----
    _p("sinks", 2320, 540, 200, 30)
    r = [2280, 745, 120, 42]
    _p("sofafront", *r, v="bath")
    for sx in (2315, 2365):
        _s(sx, 781, t=r)
    r = [2500, 610, 50, 120]
    _p("sofaside", *r, f=-1, v="bath")
    for sy in (646, 692):
        _s(2522, sy, t=r, f=-1)
    _p("plant", 2176, 946, 32, 26, v=1)

    # ---- Aangan · 900 Daara Garden (x=80..2560, y=1090..1740) ----
    # 900 Daara Golden Gateway + Giant Power Key Monument at main entrance (x=1060)
    _p("leg", 992, 1092, 26, 34)
    _p("leg", 1102, 1092, 26, 34)
    _p("ringmaster", 930, 850, 260, 280, solid=False)

    # Poolside Lotus Centerpiece, Key Fountain & Loungers (left side around water)
    _p("shark", 200, 1370, 96, 80)
    _p("key_fountain", 674, 1210, 56, 34)
    for ly in (1310, 1420):
        r = [670, ly, 48, 86]
        _p("lounger", *r)
        _s(694, ly + 42, t=r, f=-1)

    # Pimpal / Courtyard Tree + seating (center-right)
    r = [1480, 1440, 60, 40]
    _p("tree", *r)
    for sx, sy in ((1458, 1498), (1510, 1508), (1562, 1498)):
        _s(sx, sy, t=[1450, 1440, 120, 76])

    # Outdoor Gym & Bhau Cha Dhakka Punching Bag (east-center)
    _p("bag", 1840, 1290, 40, 24)
    r = [1980, 1260, 110, 42]
    _p("gym", *r)
    _s(2035, 1294, t=r)

    # Winged Lock & Key Sculpture + Dhol Toran Stand
    _p("keystatue", 2240, 1340, 76, 44)
    _p("gorilla", 1772, 930, 116, 100, solid=False)

    # Chaupar / Chess Lawn (east-south)
    _p("chess", 1770, 1560, 40, 28, v="king")
    _p("chess", 1850, 1612, 34, 24, v="pawn")
    _p("chess", 1690, 1620, 34, 24, v="knight")

    # Garden Lounge Sofas & Patio Stools
    for gx in (140, 2280):
        r = [gx, 1650, 180, 46]
        _p("sofafront", *r, v="garden")
        for i in range(3):
            _s(gx + 40 + 50 * i, 1690, t=r)
    _stool(840, 1210, "patio")
    _stool(892, 1180, "patio")
    _stool(1320, 1690, "patio")
    _stool(2120, 1690, "patio")

    return World(rooms, doors, b.props, b.seats, b.stools, water, spawn_gate, spawn_2x)


marathi_world = _build_marathi()
