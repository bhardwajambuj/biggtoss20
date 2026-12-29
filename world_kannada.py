"""House geometry for Bigg Toss Kannada (Season 13: The Whole World is One).

Distinct Season 13 floorplan inspired by the "Idhi Jagattu Ondu / The Whole
World is One" house tour:
  - Top row: Agniparikshe Pod Chamber (r2x) with 2 revival pods, One World Wall
    of Fame (r20), and Kathege Thakk Kathe Confession Room (conf).
  - Middle row (L->R): Theater Kitchen & Ship Dining (kitchen), One World
    Living Hall (living) with Red Dragon Throne, Eiffel Tower & Statue of
    Liberty accents, Emperor & Global Bedroom (bed) with bunk beds, and Royal
    Washroom (bath).
  - Bottom row: Global Travel Garden (garden) with east-side Pool, Airport
    Gateway + Airplane Sit-Out, Giant World Globe monument, and punching bag.
"""

from world import LayoutBuilder, World


def _build_kannada():
    rooms = [
        {"id": "garden", "name": "Global Travel Garden", "r": [80, 1080, 2480, 660]},
        {"id": "kitchen", "name": "Theater Kitchen & Ship Dining", "r": [80, 430, 560, 560]},
        {"id": "living", "name": "One World · Living Hall", "r": [660, 430, 860, 560]},
        {"id": "bed", "name": "Emperor & Global Bedroom", "r": [1540, 430, 600, 560]},
        {"id": "bath", "name": "Royal Washroom", "r": [2160, 520, 400, 470]},
        {"id": "r2x", "name": "Agniparikshe · Pod Chamber", "r": [120, 110, 460, 210]},
        {"id": "r20", "name": "One World · Wall of Fame", "r": [700, 110, 280, 210]},
        {"id": "conf", "name": "Kathege Thakk Kathe · Confess", "r": [1180, 110, 280, 210]},
    ]
    doors = [
        {"id": "r2x", "r": [220, 320, 60, 110], "d": "n", "label": "AGNI"},
        {"id": "mini", "r": [460, 320, 44, 110], "d": "n", "label": "", "mini": 1},
        {"id": "r20", "r": [810, 320, 60, 110], "d": "n", "label": "BBK13"},
        {"id": "conf", "r": [1290, 320, 60, 110], "d": "n", "label": "KATHE"},
        {"id": "livkitchen", "r": [640, 530, 20, 220], "d": "v"},
        {"id": "bedliving", "r": [1520, 560, 20, 140], "d": "v"},
        {"id": "bathbed", "r": [2140, 720, 20, 110], "d": "v"},
        {"id": "kitgarden", "r": [280, 990, 80, 90], "d": "s"},
        {"id": "main", "r": [1050, 990, 80, 90], "d": "s"},
        {"id": "bathgarden", "r": [2320, 990, 80, 90], "d": "s"},
    ]
    water = [1940, 1240, 480, 300]
    spawn_gate = (1090, 1620)
    spawn_2x = (340, 268)

    b = LayoutBuilder()
    _p, _s, _stool = b.prop, b.seat, b.stool

    # ---- One World Living Hall (x=660..1520, y=430..990) ----
    _p("tvunit", 990, 430, 200, 24)
    r = [910, 575, 50, 140]
    _p("sofaside", *r, f=1, v="living")
    for sy in (613, 655, 697):
        _s(938, sy, t=r, f=1)
    r = [1200, 575, 50, 140]
    _p("sofaside", *r, f=-1, v="living")
    for sy in (613, 655, 697):
        _s(1222, sy, t=r, f=-1)
    r = [990, 727, 180, 34]
    _p("ottoman", *r)
    for sx in (1025, 1080, 1135):
        _s(sx, 751, t=r)
    _p("ctable", 1025, 618, 110, 56)

    # Red Dragon Throne on east side of Living Hall
    r = [1360, 640, 92, 46]
    _p("choc", *r, v="dragon_throne")
    _s(1406, 672, k="throne", t=r)

    # Global Sky Basket / Hangout Swing in south-east corner
    r = [1390, 885, 90, 60]
    _p("basket", *r, v="globe_swing")
    _s(1435, 933, k="basket", t=r, f=-1)

    # Ship-Shaped Dining Table near Kitchen arch
    _p("dining", 710, 845, 280, 50, v="ship_table")
    for i in range(5):
        _stool(738 + 56 * i, 831)
        _stool(738 + 56 * i, 923)
    _stool(686, 873)
    _stool(1014, 873)

    # Eiffel Tower & Statue of Liberty decorative pillars
    _p("plant", 676, 444, 34, 28, v=1)
    _p("plant", 1472, 444, 34, 28, v=2)

    # ---- Theater Kitchen (x=80..640, y=430..990) ----
    _p("counter", 80, 495, 64, 410, v="theater_stove")
    _p("counter", 250, 650, 220, 64, v="island")
    for sx in (286, 360, 434):
        _stool(sx, 746, "bar")
    _p("store", 530, 825, 84, 136)

    # ---- Agniparikshe Pod Chamber (r2x: x=120..580, y=110..320) ----
    for px in (420, 500):
        r = [px, 180, 56, 44]
        _p("pod", *r)
        _s(px + 28, 220, k="pod", t=r)
    _p("buzzer", 150, 170, 34, 26, v="M")
    _p("buzzer", 210, 170, 34, 26, v="S")

    # ---- One World Wall of Fame (r20: x=700..980, y=110..320) ----
    _p("p20", 805, 170, 70, 36)
    _p("ulta", 720, 168, 44, 30, v="chair")
    _p("ulta", 916, 168, 44, 30, v="lamp")

    # ---- Kathege Thakk Kathe Confession Room (conf: x=1180..1460, y=110..320) ----
    r = [1288, 190, 64, 44]
    _p("cchair", *r)
    _s(1320, 228, k="conf", t=r)

    # ---- Emperor & Global Bedroom (x=1540..2140, y=430..990) ----
    n = 0
    for i, bx in enumerate((1556, 1646, 1736, 1856, 1946, 2036)):
        r = [bx, 440, 70, 100]
        _p("bed", *r, c=n, bunk=1 if i in (0, 3) else 0)
        _s(r[0] + 35, r[1] + 44, k="bed", t=r, a=0)
        n += 1
    for i in range(7):
        bx = 1554 + 84 * i
        r = [bx, 876, 70, 100]
        _p("bed", *r, c=n, bunk=1 if i in (2, 5) else 0)
        _s(r[0] + 35, r[1] + 44, k="bed", t=r, a=0)
        n += 1
    for by in (710, 792):
        r = [1550, by, 100, 64]
        _p("bedside", *r, c=n, f=1)
        _s(r[0] + 26, r[1] + 46, k="bed", t=r, a=-90)
        n += 1
    for by in (560, 644):
        r = [2030, by, 100, 64]
        _p("bedside", *r, c=n, f=-1)
        _s(r[0] + 74, r[1] + 46, k="bed", t=r, a=90)
        n += 1
    r = [1760, 680, 160, 46]
    _p("sofafront", *r, v="bed")
    for sx in (1800, 1840, 1880):
        _s(sx, 720, t=r)

    # ---- Royal Washroom (x=2160..2560, y=520..990) ----
    _p("sinks", 2320, 520, 200, 30)
    r = [2280, 735, 120, 42]
    _p("sofafront", *r, v="bath")
    for sx in (2315, 2365):
        _s(sx, 771, t=r)
    r = [2500, 600, 50, 120]
    _p("sofaside", *r, f=-1, v="bath")
    for sy in (636, 682):
        _s(2522, sy, t=r, f=-1)

    # ---- Global Travel Garden (x=80..2560, y=1080..1740) ----
    _p("leg", 1022, 1082, 26, 34)
    _p("leg", 1132, 1082, 26, 34)
    _p("ringmaster", 960, 840, 260, 280, solid=False)

    # Punching bag & Airplane Sit-Out (west garden)
    _p("bag", 560, 1280, 40, 24)
    r = [360, 1250, 110, 42]
    _p("gym", *r)
    _s(415, 1284, t=r)

    r = [200, 1460, 180, 46]
    _p("sofafront", *r, v="airplane")
    for i in range(3):
        _s(240 + 50 * i, 1500, t=r)

    # Giant World Globe centerpiece + Courtyard Tree (center-west)
    _p("keystatue", 780, 1360, 76, 44, v="globe")
    r = [1380, 1430, 60, 40]
    _p("tree", *r)
    for sx, sy in ((1358, 1488), (1410, 1498), (1462, 1488)):
        _s(sx, sy, t=[1350, 1430, 120, 76])

    # Poolside Loungers & Fountain (east garden around water)
    _p("shark", 2320, 1350, 96, 80)
    _p("key_fountain", 1840, 1210, 56, 34)
    for ly in (1300, 1410):
        r = [1840, ly, 48, 86]
        _p("lounger", *r)
        _s(1864, ly + 42, t=r, f=1)

    for gx in (140, 2240):
        r = [gx, 1645, 180, 46]
        _p("sofafront", *r, v="garden")
        for i in range(3):
            _s(gx + 40 + 50 * i, 1685, t=r)
    _stool(860, 1210, "patio")
    _stool(1300, 1685, "patio")

    return World(rooms, doors, b.props, b.seats, b.stools, water, spawn_gate, spawn_2x)


kannada_world = _build_kannada()
