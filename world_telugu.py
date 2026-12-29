"""House geometry for Bigg Toss Telugu (Season 10: Dasavatharam Royal Palace).

Distinct Season 10 floorplan inspired by the Annapurna Studios "Dasavatharam"
palace house tour:
  - Top row: Danger Zone Pod Chamber (r2x) with 2 revival pods, Dasavatharam
    Wall of Fame (r20), and Sunday Class Confession Room (conf).
  - Middle row (L->R): Palace Kitchen (kitchen), Dasavatharam Palace Hall
    (living) with Royal Throne, Royal Jhula & 12-seat dining table, Floral
    Palace Bedroom (bed), and Palace Bath Suite (bath).
  - Bottom row: Annapurna Palace Garden (garden) with central-west Pool,
    Palace Archway, Outdoor Lounge, and punching bag.
"""

from world import LayoutBuilder, World


def _build_telugu():
    rooms = [
        {"id": "garden", "name": "Annapurna Palace Garden", "r": [80, 1100, 2480, 640]},
        {"id": "kitchen", "name": "Palace Kitchen", "r": [80, 430, 500, 580]},
        {"id": "living", "name": "Dasavatharam · Palace Hall", "r": [600, 430, 920, 580]},
        {"id": "bed", "name": "Floral Palace Bedroom", "r": [1540, 430, 600, 580]},
        {"id": "bath", "name": "Palace Bath Suite", "r": [2160, 550, 400, 460]},
        {"id": "r2x", "name": "Danger Zone · Pod Chamber", "r": [100, 110, 460, 210]},
        {"id": "r20", "name": "Dasavatharam · Hall of Fame", "r": [680, 110, 280, 210]},
        {"id": "conf", "name": "Sunday Class · Confession", "r": [1160, 110, 280, 210]},
    ]
    doors = [
        {"id": "r2x", "r": [200, 320, 60, 110], "d": "n", "label": "DANGER"},
        {"id": "mini", "r": [440, 320, 44, 110], "d": "n", "label": "", "mini": 1},
        {"id": "r20", "r": [790, 320, 60, 110], "d": "n", "label": "BBT10"},
        {"id": "conf", "r": [1270, 320, 60, 110], "d": "n", "label": "SUNDAY"},
        {"id": "livkitchen", "r": [580, 540, 20, 230], "d": "v"},
        {"id": "bedliving", "r": [1520, 570, 20, 140], "d": "v"},
        {"id": "bathbed", "r": [2140, 740, 20, 100], "d": "v"},
        {"id": "kitgarden", "r": [250, 1010, 80, 90], "d": "s"},
        {"id": "main", "r": [1030, 1010, 80, 90], "d": "s"},
        {"id": "bathgarden", "r": [2320, 1010, 80, 90], "d": "s"},
    ]
    water = [260, 1280, 480, 280]
    spawn_gate = (1070, 1620)
    spawn_2x = (320, 268)

    b = LayoutBuilder()
    _p, _s, _stool = b.prop, b.seat, b.stool

    # ---- Dasavatharam Palace Hall (x=600..1520, y=430..1010) ----
    _p("tvunit", 970, 430, 200, 24)
    r = [890, 585, 50, 140]
    _p("sofaside", *r, f=1, v="living")
    for sy in (623, 665, 707):
        _s(918, sy, t=r, f=1)
    r = [1180, 585, 50, 140]
    _p("sofaside", *r, f=-1, v="living")
    for sy in (623, 665, 707):
        _s(1202, sy, t=r, f=-1)
    r = [970, 737, 180, 34]
    _p("ottoman", *r)
    for sx in (1005, 1060, 1115):
        _s(sx, 761, t=r)
    _p("ctable", 1005, 627, 110, 56)

    # Dasavatharam Royal Throne
    r = [1350, 650, 92, 46]
    _p("choc", *r, v="dasavatharam_throne")
    _s(1396, 682, k="throne", t=r)

    # Royal Palace Swing (Jhula)
    r = [1370, 895, 90, 60]
    _p("basket", *r, v="jhula")
    _s(1415, 943, k="basket", t=r, f=-1)

    # 12-seat Royal Dining Table
    _p("dining", 680, 860, 280, 50)
    for i in range(5):
        _stool(708 + 56 * i, 846)
        _stool(708 + 56 * i, 938)
    _stool(656, 888)
    _stool(984, 888)

    _p("plant", 616, 444, 32, 26, v=1)
    _p("plant", 1472, 444, 32, 26, v=2)

    # ---- Palace Kitchen (x=80..580, y=430..1010) ----
    _p("counter", 80, 505, 64, 420, v="stove")
    _p("counter", 230, 665, 210, 64, v="island")
    for sx in (266, 336, 406):
        _stool(sx, 760, "bar")
    _p("store", 484, 840, 80, 140)

    # ---- Danger Zone Pod Chamber (r2x: x=100..560, y=110..320) ----
    for px in (400, 480):
        r = [px, 180, 56, 44]
        _p("pod", *r)
        _s(px + 28, 220, k="pod", t=r)
    _p("buzzer", 140, 170, 34, 26, v="M")
    _p("buzzer", 200, 170, 34, 26, v="S")

    # ---- Dasavatharam Hall of Fame (r20: x=680..960, y=110..320) ----
    _p("p20", 785, 170, 70, 36)
    _p("ulta", 700, 168, 44, 30, v="chair")
    _p("ulta", 896, 168, 44, 30, v="lamp")

    # ---- Sunday Class Confession Room (conf: x=1160..1440, y=110..320) ----
    r = [1268, 190, 64, 44]
    _p("cchair", *r)
    _s(1300, 228, k="conf", t=r)

    # ---- Floral Palace Bedroom (x=1540..2140, y=430..1010) ----
    n = 0
    for i, bx in enumerate((1556, 1646, 1736, 1856, 1946, 2036)):
        r = [bx, 440, 70, 100]
        _p("bed", *r, c=n)
        _s(r[0] + 35, r[1] + 44, k="bed", t=r, a=0)
        n += 1
    for i in range(7):
        bx = 1554 + 84 * i
        r = [bx, 896, 70, 100]
        _p("bed", *r, c=n)
        _s(r[0] + 35, r[1] + 44, k="bed", t=r, a=0)
        n += 1
    for by in (718, 800):
        r = [1550, by, 100, 64]
        _p("bedside", *r, c=n, f=1)
        _s(r[0] + 26, r[1] + 46, k="bed", t=r, a=-90)
        n += 1
    for by in (568, 652):
        r = [2030, by, 100, 64]
        _p("bedside", *r, c=n, f=-1)
        _s(r[0] + 74, r[1] + 46, k="bed", t=r, a=90)
        n += 1
    r = [1760, 690, 160, 46]
    _p("sofafront", *r, v="bed")
    for sx in (1800, 1840, 1880):
        _s(sx, 730, t=r)

    # ---- Palace Bath Suite (x=2160..2560, y=550..1010) ----
    _p("sinks", 2320, 550, 200, 30)
    r = [2280, 755, 120, 42]
    _p("sofafront", *r, v="bath")
    for sx in (2315, 2365):
        _s(sx, 791, t=r)
    r = [2500, 620, 50, 120]
    _p("sofaside", *r, f=-1, v="bath")
    for sy in (656, 702):
        _s(2522, sy, t=r, f=-1)

    # ---- Annapurna Palace Garden (x=80..2560, y=1100..1740) ----
    _p("leg", 1002, 1102, 26, 34)
    _p("leg", 1112, 1102, 26, 34)
    _p("ringmaster", 940, 860, 260, 280, solid=False)

    # Poolside Lotus & Loungers
    _p("shark", 290, 1370, 96, 80)
    _p("key_fountain", 780, 1220, 56, 34)
    for ly in (1310, 1420):
        r = [776, ly, 48, 86]
        _p("lounger", *r)
        _s(800, ly + 42, t=r, f=-1)

    # Palace Courtyard Tree & Seating
    r = [1500, 1450, 60, 40]
    _p("tree", *r)
    for sx, sy in ((1478, 1508), (1530, 1518), (1582, 1508)):
        _s(sx, sy, t=[1470, 1450, 120, 76])

    # Outdoor Gym & Punching Bag (east)
    _p("bag", 1880, 1290, 40, 24)
    r = [2020, 1260, 110, 42]
    _p("gym", *r)
    _s(2075, 1294, t=r)

    _p("keystatue", 2260, 1360, 76, 44, v="palace")

    for gx in (140, 2260):
        r = [gx, 1650, 180, 46]
        _p("sofafront", *r, v="garden")
        for i in range(3):
            _s(gx + 40 + 50 * i, 1690, t=r)
    _stool(900, 1220, "patio")
    _stool(1340, 1690, "patio")

    return World(rooms, doors, b.props, b.seats, b.stools, water, spawn_gate, spawn_2x)


telugu_world = _build_telugu()
