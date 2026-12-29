# Kannada (Season 13) & Telugu (Season 10) Editions

*   **Author:** ambuj93
*   **Status:** Draft
*   **Date:** 2026-12-29

--------------------------------------------------------------------------------

## Overview

Bigg Toss currently hosts two playable editions: **Bigg Toss Hindi (Season 20)** at `/hindi` and **Bigg Toss Marathi (Season 6)** at `/marathi`. Both share the same core arcade mechanics (18 playable housemates, 1 unplayable host, 8-room house with a throne, pods, confession room, punching bag, and pool, plus isolated WebSocket rooms and play logs).

This design adds two new playable editions from the 2026 broadcast slate:
1.  **Bigg Toss Kannada (Season 13)** at `/kannada` — themed around **"The Whole World is One"** (*Idhi Jagattu Ondu*), hosted by **Kichcha Sudeep**, featuring 18 playable Season 13 housemates and their viral/trending dialogues.
2.  **Bigg Toss Telugu (Season 10)** at `/telugu` — themed around **"Dasavatharam"** (royal palace at Annapurna Studios), hosted by **Akkineni Nagarjuna**, featuring 18 playable Season 10 housemates and their trending dialogues.

## The Problem

Adding new editions currently requires touching multiple hardcoded two-edition assumptions across the backend and frontend:
*   `public/js/main.js` resolves `EDITION_ID` with a binary check (`=== 'marathi' ? 'marathi' : 'hindi'`).
*   `public/js/house.js` branches on `const mar = theme === 'marathi'` inside rendering helpers rather than looking up a theme palette/renderer table.
*   `public/js/portal.js` and `public/index.html` hardcode two edition cards (`#chooseHindi`, `#chooseMarathi`).
*   `server.py`, `playlog.py`, `stats_store.py`, and `release_state.py` register editions explicitly and maintain per-edition session logs and stats routes.

Without a clean, additive plan, adding Kannada and Telugu risks breaking existing Hindi/Marathi routing, leaking room codes or stats across editions, or introducing regressions in shared rendering and scoring code.

## Goals

*   Launch **Bigg Toss Kannada (Season 13)** at `/kannada` (WebSocket `/kannada-ws`) and **Bigg Toss Telugu (Season 10)** at `/telugu` (WebSocket `/telugu-ws`) with full parity to Hindi and Marathi gameplay rules.
*   Build genuinely distinct 8-room house layouts in `world_kannada.py` and `world_telugu.py` inspired by the real 2026 Season 13 and Season 10 house tours, with all 6 seat kinds (`throne`, `pod`, `conf`, `bed`, `sit`, `basket`) and full BFS/grid reachability from `SPAWN_GATE`.
*   Author `public/data/kannada_cast.json` and `public/data/telugu_cast.json` with 18 playable housemates + 1 host each, incorporating each character's researched Season 13 / Season 10 identity and trending dialogues.
*   Preserve strict runtime and data isolation: separate house dictionaries, separate play logs (`kannada_sessions.jsonl`, `telugu_sessions.jsonl`), and zero changes to Hindi or Marathi gameplay, scoring, or existing routes.

## Non-Goals

*   Adding Tamil, Malayalam, or Bangla 2026 editions in this milestone (explicitly deferred).
*   Changing core TRP scoring, slap cooldowns, Jeevandaan/heart rules, or WebSocket protocol messages.
*   Modifying `world.py` (Hindi) or `world_marathi.py` (Marathi) layouts or cast files (`cast.json`, `marathi_cast.json`).
*   Adding new server-side gameplay mechanics unique to one edition (all editions share identical rules).

## Open Questions

*   **Production environment variables**: Should `BIGTOSS_KANNADA_LAUNCHED_AT` and `BIGTOSS_TELUGU_LAUNCHED_AT` (plus `KANNADA_SESSION_LOG` and `TELUGU_SESSION_LOG`) be optional until production cutover so local development and existing Hindi/Marathi deployments continue booting cleanly when unset? (Proposed: yes, follow the same fallback pattern in `playlog.py` and guard `release_state.py` checks behind configured paths.)

## Critical User Journeys (CUJs)

### CUJ 1: Selecting and Entering Kannada or Telugu from the Portal

*   **Given**: A player visits `/` (the Bigg Toss portal).
*   **When**: They view the edition cards, see live player/room counts from `/api/editions` and animated host previews (Kichcha Sudeep and Nagarjuna), and click **Play Kannada** (`/kannada`) or **Play Telugu** (`/telugu`).
*   **Then**: The browser loads `/kannada` or `/telugu` (preserving `?mobile=1` if present), fetches the edition's world JSON and cast JSON, connects to `/kannada-ws` or `/telugu-ws`, and lets the player pick any of the 18 housemates to enter a public or private house.

### CUJ 2: Exploring the House & Triggering Trending Dialogues

*   **Given**: A player has joined a Kannada Season 13 or Telugu Season 10 house.
*   **When**: They walk across all 8 rooms, sit on the edition's throne, enter a revival pod, visit the confession room, hit the punching bag, or press `1`–`4` / `BOL` (or get slapped).
*   **Then**: All rooms, doors, and props are reachable without collision deadlocks; the player's character speaks their season-specific trending dialogues; and the host (Kichcha Sudeep or Nagarjuna) roams the house, blocks slaps, and delivers weekend-style quips.

### CUJ 3: Edition Isolation & Regression Safety

*   **Given**: Players are active in Hindi (`/hindi`), Marathi (`/marathi`), Kannada (`/kannada`), and Telugu (`/telugu`) simultaneously.
*   **When**: A player creates a private room code `ABCD` in Kannada, or checks `/api/editions` and `/stats`.
*   **Then**: Room `ABCD` in Kannada is completely separate from `ABCD` in Hindi, Marathi, or Telugu; play events are written to `kannada_sessions.jsonl` and `telugu_sessions.jsonl` with matching `game_id`; and all existing Hindi and Marathi tests and routes behave identically.

## Technical Plan (Architecture)

Each edition in Bigg Toss is modeled as an `Edition` instance in `server.py` backed by:
1.  **World module** (`world_kannada.py`, `world_telugu.py`) using `LayoutBuilder` and `World` from `world.py`.
2.  **Cast & dialogue JSON** (`public/data/kannada_cast.json`, `public/data/telugu_cast.json`) matching the schema of `cast.json` and `marathi_cast.json`.
3.  **Playlog writer** in `playlog.py` bound to `KANNADA_SESSION_LOG` / `TELUGU_SESSION_LOG`.
4.  **HTML entrypoint & client config** (`public/kannada.html`, `public/telugu.html`, `public/js/main.js`, `public/js/house.js`).

```text
Browser (/kannada or /telugu)
   │
   ├── GET /data/{edition}_world.json  ──▶ server.py (Edition.world_json)
   ├── GET /data/{edition}_cast.json   ──▶ public/data/{edition}_cast.json
   └── WS  /{edition}-ws               ──▶ server.py (EDITION_SOCKETS[path])
                                              ├── Edition.houses (isolated dict)
                                              ├── Edition.world  (World instance)
                                              └── Edition.playlog (playlog.{edition}_playlog)
```

### House Designs (Reference-Grounded)

#### 1. Bigg Toss Kannada — Season 13 ("The Whole World is One")
*   **Top row**: `r2x` (**Agniparikshe Pod Chamber**, top-left, 2 revival pods + shortcut door), `r20` (**One World Wall of Fame**, top-center), `conf` (**Kathege Thakk Kathe · Confession Room**, top-center-right).
*   **Middle row**: `kitchen` (**Theater Kitchen & Ship Dining**, west, with stage-framed counter and ship-shaped 12-seat dining table), `living` (**One World Living Hall**, center, with Giant Suspended World Globe, London Bridge TV backdrop, Eiffel Tower & Statue of Liberty props, and the **Red Dragon Throne**), `bed` (**Emperor & Global Bedroom**, east, with Emperor Captain's area and bunk/regular beds), `bath` (**Royal Washroom**, far-east).
*   **Bottom row**: `garden` (**Global Travel Garden**, full-width south, with Airport-inspired Main Gate sit-out, swimming pool on the east/west, Statue of Liberty / Dragon lawn props, and punching bag).

#### 2. Bigg Toss Telugu — Season 10 ("Dasavatharam" Royal Palace)
*   **Top row**: `r2x` (**Danger Zone · Pod Chamber**, top-left, 2 revival pods + shortcut door), `r20` (**Dasavatharam Hall of Fame**, top-center), `conf` (**Sunday Class · Confession Room**, top-center-right).
*   **Middle row**: `kitchen` (**Palace Kitchen & Royal Dining**, west/east), `living` (**Dasavatharam Palace Hall**, center, pink/purple/gold palette, floral & bird motif panels, **Dasavatharam Royal Throne**, and **Royal Swing / Jhula**), `bed` (**Floral Palace Bedroom**, colorful beds with floral backdrops), `bath` (**Palace Bath Suite**).
*   **Bottom row**: `garden` (**Annapurna Palace Garden**, full-width south, featuring the iconic swimming pool, statement palace sculptures, outdoor lounge seating, and punching bag).

### Cast & Trending Dialogues (Reference-Grounded)

Both `kannada_cast.json` and `telugu_cast.json` follow the exact schema of `marathi_cast.json` (`generic`, `ouch`, `host`, `cast` with 18 playable characters). Every character uses existing `avatar.js` traits (`skin`, `h`, `w`, `fem`, `hair`, `beard`, `face`, `outfit`, `acc`) and carries 3+ season-authentic trending dialogues in `quips`:

*   **Kannada Season 13 Host**: **Kichcha Sudeep** (`sudeep`) — Pilot/suit look; quips include *"Hello everybody, welcome to Bigg Boss weekend episode!"*, *"Tumba chennagi adtidiri..."*, *"Kathege thakk kathe aagbeku!"*, *"Catch you later over the weekend, take care!"*.
*   **Kannada Season 13 Playable Cast (18)**:
    1. **Dhanush Manjunath** (`dhanush`, Winner) — *"Common man bandiddu trophy hidiyakke!"*, *"Agniparikshe pass aagi illige bandirodu!"*, *"Record break maadodu nanna style!"*
    2. **Asiya Firdose** (`asiya`, Runner-up) — *"Nanna game nanna rules!"*, *"Stage mele heliddu, house olage maadiddu onde!"*, *"Top 2 alliddini andre summane alla!"*
    3. **Thandav Ram** (`thandav`, 2nd Runner-up) — *"Nan tantege barbeda!"*, *"Branded shirt illa andre enu, manassu big idhe!"*, *"Power task bandre nanna mundhe yaaru nillalla!"*
    4. **Ganavi Gowda** (`ganavi`, Finalist) — *"Ghaati Ganavi aata shuru!"*, *"Matadbekadre yochne maadi matadi!"*, *"Task andre prana kodtini!"*
    5. **Yashas Krishna** (`yashas`, Finalist) — *"Calculation illade yaav task-u aadalla!"*, *"Engineer brain idhu, full planning!"*, *"Weekend panchayat-alli ellar mask biddogutte!"*
    6. **Gagan Chinnappa** (`gagan`) — *"Direct aagi face mele helthini!"*, *"Task-alli compromise maadakke naanu ready illa!"*, *"Camera ellide anta nodi aata aadalla!"*
    7. **Soundarya Shetty** (`soundarya`) — *"Style-u beku, substance-u beku!"*, *"Content kodoke bandirodu, sumne koothkolokke alla!"*, *"Reel alla idhu, real game!"*
    8. **Jagadeesh M.B.** (`jagadeesh`) — *"Entertainment full guarantee!"*, *"Nanna dialogue-ge TRP meter blast!"*, *"Bigg Boss house-alli naane hero!"*
    9. **Kavya Gowda** (`kavya`) — *"Silent aagi iddini anta weak ankobedi!"*, *"Kitchen-alli duty, living-alli beauty!"*, *"Nanna stand nannadu!"*
    10. **Sangeetha Bhat** (`sangeetha`) — *"Genuine aagi irthini, fake drama beda!"*, *"Emotional aadru strong aagi nillthini!"*, *"Housemates-ge nanna patience artha aagalla!"*
    11. **Om Prakash Rao** (`omprakash`) — *"Director cut helovargu action nillalla!"*, *"Ee house-alli naane senior!"*, *"Scene create maadodu nange neeru kudidashte easy!"*
    12. **Avinash Shatamarshan** (`avinash`) — *"Theatre artist naanu, prathi emotion real!"*, *"Shabdagalu sharp aagirbeku!"*, *"Nominations-ge bhaya illa!"*
    13. **Prathama Prasad** (`prathama`) — *"Anchor mic hididre ellaru silent!"*, *"Point-to-point matadthini!"*, *"TRP boost maadode nanna kelasa!"*
    14. **Vaishnavi Koundinya** (`vaishnavi`) — *"Sweet aagi iddini, aadre task-alli tough!"*, *"Friendship-ge belleyidhe, aadre game-u mukhya!"*, *"Yaaru nanna target maadidru parvagilla!"*
    15. **Kiran Shastri** (`kiran`) — *"Sher-e-Uttara Karnataka bandha!"*, *"Satya helakke yaarigu hedaralla!"*, *"Agniparikshe-inda straight finale-ge!"*
    16. **Likith Gondi** (`likith`) — *"Prank maadidre full house-u shock!"*, *"Vlog-alli iddaddu illi live-alli nodi!"*, *"Manja jothe iddre full entertainment!"*
    17. **Modern Mahakavi Manja** (`manja`) — *"Mahakavi rhyme bandre ellaru rhyme-alli!"*, *"Paper-pen illa andre enu, manassalli kavite!"*, *"Commoner power enu anta toristhini!"*
    18. **Lakshmi Gowda** (`lakshmi`) — *"Trending queen bandidini!"*, *"Reels-alli maatra alla, task-allu first!"*, *"Nanna energy match maadakke aagalla!"*

*   **Telugu Season 10 Host**: **Akkineni Nagarjuna** (`nagarjuna`) — Sharp bandhgala/suit look; quips include *"Idhi Mega Season... Dasavatharam game!"*, *"Enti gola idi house lo?"*, *"Mask lu teeseyyandi!"*, *"Okari jathakam marabotundi!"*, *"Nannu chudu... let's break it down!"*.
*   **Telugu Season 10 Playable Cast (18)**:
    1. **Mukesh Gowda** (`mukesh`, Winner) — *"Slang konchem sharp ga untundi, kani manasu clean!"*, *"Serial hero nundi Bigg Boss Winner varaku!"*, *"Trophy intiki teesukelthunna!"*
    2. **Thrigun** (`thrigun`, 1st Runner-up) — *"Trigunana Dootha vachesadu!"*, *"35 films ante 35 sarlu kalalu kanna manasu!"*, *"Gelisthe trophy, lekapothe janalu manasu!"*
    3. **Ramakrishna Koyya** (`rk`, 2nd Runner-up) — *"Navarasalu Mava ready!"*, *"Sikkolu Simham adugu pedithe task finish!"*, *"Commoner nundi Ticket to Finale varaku!"*
    4. **Debjani Modak** (`debjani`, 3rd Runner-up) — *"Nannu edipinchina vallu bayataki vellipoyaru!"*, *"Coffee enti sir, meekosam naa jaan kooda isthaa!"*, *"Kitchen lo kooda captaincy chupisthaa!"*
    5. **Jabardasth Naresh** (`naresh`, 4th Runner-up) — *"Comedy timing tho TRP penchuthaa!"*, *"Punch padithe house motham navvalsinde!"*, *"Top 5 lo comedy king!"*
    6. **Auto Ramprasad** (`ramprasad`) — *"Auto meter laaga naa punch meter fast!"*, *"Panchulu veyadam lo nenu master!"*, *"Fun tho paatu game kooda serious!"*
    7. **Varshini Sounderajan** (`varshini`) — *"Anchor stage nundi Dasavatharam house lo!"*, *"Glamour tho paatu grit kooda undi!"*, *"Naa voice vinipinchakapothe ela?"*
    8. **Shalini Damera** (`shalini`) — *"Task lo diguthe back step undadu!"*, *"Straightforward ga matladatam naa habit!"*, *"House lo politics nadavavu!"*
    9. **Temper Vamsi** (`vamsi`) — *"Peru lo ne Temper undi, jagratha!"*, *"Physical task ante nene mundu!"*, *"Aavesham ekkuva, kani game neat!"*
    10. **Krishnudu** (`krishnudu`) — *"Cool ga untaa, kani point matram miss avvanu!"*, *"Andarini navvinchadam naa style!"*, *"Food & fun rendu balance chesthaa!"*
    11. **Chaitra Rai** (`chaitra`) — *"Serial drama ikkada kooda chupisthaa!"*, *"Emotional ayina strong ga nilabadathaa!"*, *"Captaincy kosam entha dooram aina velthaa!"*
    12. **Gundeboina Jhansi** (`jhansi`) — *"Folk paata tho house motham dance!"*, *"Gunde dhairyam tho aadataa!"*, *"Telangana/Andhra style lo punch!"*
    13. **Sudheer Kumar Reddy** (`sudheer`) — *"Podcast mike petti andarini interview chesthaa!"*, *"Logic tho matladithe evaru aapaleru!"*, *"Strategy ante idhe!"*
    14. **Charan Teja (RJ Charan)** (`charan`) — *"Good morning Bigg Boss house, RJ Charan speaking!"*, *"Non-stop matalu, non-stop entertainment!"*, *"Mic unte chalu, show naadhe!"*
    15. **Rohit Naidu** (`rohit`) — *"Digital creator power chupisthaa!"*, *"Viral reel laaga game kooda viral!"*, *"Youth vote bank motham naadhe!"*
    16. **Shiva Kumar Marihal** (`shiva`) — *"Wildcard entry tho game change!"*, *"Late ga vachina latest ga vachaa!"*, *"Nominations nundi tappinchukovadam naaku telusu!"*
    17. **Dakshi Guthikonda** (`dakshi`) — *"Wildcard storm vachesindi!"*, *"Safe game aadanu, direct attack!"*, *"Dasavatharam lo kotha avatar!"*
    18. **Neethu Nataraj** (`neethu`) — *"Master step vesthe house shake!"*, *"Discipline lekapothe task win avvalem!"*, *"Dance floor nundi Bigg Boss throne varaku!"*

## Alternatives Considered

### Alternative A: Parameterize a Single `world_variants.py` Data File
*   **Pros**: Fewer top-level Python files.
*   **Cons**: Mixing 4 distinct 200-line house layouts into one file makes room coordinate diffs harder to read and breaks symmetry with `world.py` and `world_marathi.py`.
*   **Reason for Rejection**: Rejected by author: keeping `world_kannada.py` and `world_telugu.py` mirrors `world_marathi.py`, keeps diffs isolated, and avoids touching `world.py` or `world_marathi.py`.

### Alternative B: Translate Existing Maps Without Edition-Specific Props
*   **Pros**: Faster initial implementation.
*   **Cons**: Fails the requirement to build the world from Season 13 / Season 10 house references (globe, London Bridge, Eiffel Tower, Red Dragon sofa in Kannada; Dasavatharam floral palace and pool in Telugu).
*   **Reason for Rejection**: Rejected by author: distinct house geometry and themed props are core to Bigg Toss editions.

## Non-Functional Requirements

*   **Isolation & Regression Safety**: Hindi (`/hindi`) and Marathi (`/marathi`) room codes, play logs, cast JSONs, and world JSONs remain untouched.
*   **Performance & Latency**: Each edition's `world_json` is pre-serialized once at startup in `Edition.__init__`; `house.js` renders props using canvas primitives with zero external image network requests.
*   **Rollout & Rollback**: New editions are additive entries in `EDITIONS` and `public/index.html`; disabling or rolling back requires only removing their `EDITIONS` registration or hiding their portal cards.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

### Target Files to Create/Modify

#### 1. `world_kannada.py` (Create)
*   **Type / Scope**: Python World Module
*   **Proposed Changes**: Define `_build_kannada()` using `LayoutBuilder` and `World` from `world.py`, exporting `kannada_world`. Include 8 rooms (`garden`, `kitchen`, `living`, `bed`, `bath`, `r2x`, `r20`, `conf`), all 6 seat kinds (`throne`, `pod`, `conf`, `bed`, `sit`, `basket`), `WATER`, `SPAWN_GATE`, `SPAWN_2X`, `BAG`, and themed props (`globe`, `london_bridge`, `eiffel`, `liberty`, `dragon_throne`, `ship_table`, `theater_kitchen`, `airplane_sit`) distinct from Hindi and Marathi layouts.

#### 2. `world_telugu.py` (Create)
*   **Type / Scope**: Python World Module
*   **Proposed Changes**: Define `_build_telugu()` using `LayoutBuilder` and `World` from `world.py`, exporting `telugu_world`. Include 8 rooms, all 6 seat kinds, `WATER` (Annapurna pool), `SPAWN_GATE`, `SPAWN_2X`, `BAG`, and themed props (`dasavatharam_throne`, `floral_panel`, `bird_motif`, `palace_arch`, `jhula`) distinct from Hindi, Marathi, and Kannada layouts.

#### 3. `public/data/kannada_cast.json` (Create)
*   **Type / Scope**: JSON Cast & Dialogue Data
*   **Proposed Changes**: Define `generic`, `ouch`, `host` (Kichcha Sudeep), and 18 `cast` entries with researched Season 13 trending dialogues in `quips` and valid `avatar.js` visual traits.

#### 4. `public/data/telugu_cast.json` (Create)
*   **Type / Scope**: JSON Cast & Dialogue Data
*   **Proposed Changes**: Define `generic`, `ouch`, `host` (Akkineni Nagarjuna), and 18 `cast` entries with researched Season 10 trending dialogues in `quips` and valid `avatar.js` visual traits.

#### 5. `playlog.py` (Modify)
*   **Type / Scope**: Python Play History Logger
*   **Proposed Changes**: Add `"kannada": "Bigg Toss Kannada"` and `"telugu": "Bigg Toss Telugu"` to `GAME_NAMES`, add `("KANNADA_SESSION_LOG", "kannada_sessions.jsonl")` and `("TELUGU_SESSION_LOG", "telugu_sessions.jsonl")` to `_LOG_BINDINGS`, and export `kannada_playlog` and `telugu_playlog`.

#### 6. `server.py` (Modify)
*   **Type / Scope**: Python HTTP/WebSocket Server
*   **Proposed Changes**: Import `world_kannada` and `world_telugu`; create `KANNADA_HOUSES`, `TELUGU_HOUSES`, `_kannada_stats_cache`, `_telugu_stats_cache`, `KANNADA_EDITION`, and `TELUGU_EDITION`; register both in `EDITIONS`; add `/data/kannada_world.json`, `/data/telugu_world.json`, `/api/kannada/stats`, `/api/telugu/stats`, `/kannada-stats`, `/telugu-stats` route handling; include `KANNADA_STATS_DB` and `TELUGU_STATS_DB` in legacy DB checks when set.

#### 7. `stats_store.py` and `release_state.py` (Modify)
*   **Type / Scope**: Python Stats & Release Helpers
*   **Proposed Changes**: Add `/kannada-stats`, `/telugu-stats`, `/api/kannada/stats`, `/api/telugu/stats` to `_STATS_SKIP` in `stats_store.py`. In `release_state.py`, support optional `KANNADA_SESSION_LOG` / `TELUGU_SESSION_LOG` in `managed_paths`, `legacy_indexes`, `require_no_stray_play_history`, and `require_play_sources` without breaking existing Hindi/Marathi-only test fixtures.

#### 8. `public/js/house.js` (Modify)
*   **Type / Scope**: Frontend Canvas House Renderer
*   **Proposed Changes**: Add `STYLE_KANNADA` and `STYLE_TELUGU` color/room palettes, `PALETTES` lookup map (`hindi`, `marathi`, `kannada`, `telugu`), roof sign labels (`KANNADA` / `TELUGU`), TRP ticker labels (`BBK13 TRP · LIVE` / `BBT10 TRP · LIVE`), and canvas prop renderers for Kannada (`globe`, `london_bridge`, `eiffel`, `liberty`, `dragon_throne`, `ship_table`) and Telugu (`dasavatharam_throne`, `floral_panel`, `palace_arch`).

#### 9. `public/js/main.js` (Modify)
*   **Type / Scope**: Frontend Game Client
*   **Proposed Changes**: Replace the binary `EDITION_ID` check with `EDITIONS[rawId] ? rawId : 'hindi'`, and add `kannada` and `telugu` configuration objects to `EDITIONS` (WebSocket paths, URLs, localized slap/block words, ambient lines, confess lines, toasts, and share card titles).

#### 10. `public/kannada.html` and `public/telugu.html` (Create)
*   **Type / Scope**: HTML Edition Entrypoints
*   **Proposed Changes**: Create edition HTML pages modeled on `public/marathi.html` with `data-edition="kannada"` and `data-edition="telugu"`, edition-specific meta tags, JSON-LD `VideoGame` schema, and identical lobby DOM IDs so `main.js` binds cleanly.

#### 11. `public/index.html`, `public/js/portal.js`, `public/portal.css` (Modify)
*   **Type / Scope**: Portal Landing Page
*   **Proposed Changes**: Add Kannada Season 13 (`#chooseKannada`, `#previewKannada`, `#liveKannada`) and Telugu Season 10 (`#chooseTelugu`, `#previewTelugu`, `#liveTelugu`) edition cards in `public/index.html`, fetch `kannada_cast.json` and `telugu_cast.json` in `portal.js`, and update `portal.css` grid to support 4 edition cards cleanly on desktop and mobile.

#### 12. `public/housemates.html`, `public/rooms.html`, `public/sitemap.xml`, `public/llms.txt` (Modify)
*   **Type / Scope**: SEO & Guide Pages
*   **Proposed Changes**: Add `/kannada` and `/telugu` entries to `sitemap.xml` and `llms.txt`, and document Kannada Season 13 and Telugu Season 10 cast/house guides in `housemates.html` and `rooms.html`.

#### 13. `tests/test_kannada_telugu_editions.py` (Create)
*   **Type / Scope**: Automated Unit & Integration Tests
*   **Proposed Changes**: Test `kannada_world` and `telugu_world` room counts (8), distinctness from Hindi & Marathi, presence of all 6 seat kinds, BFS reachability from `SPAWN_GATE` to every room, punching bag, and mini door; validate `kannada_cast.json` and `telugu_cast.json` (18 cast + 1 host, unique IDs, >= 3 quips each); and test edition routing and house isolation when `server` is importable.

### Verification Plan

*   **Unit Tests**: Run `python -m unittest` on `tests/test_kannada_telugu_editions.py`, `tests/test_marathi_edition.py`, `tests/test_guide_maps.py`, `tests/test_site_navigation.py`, and `tests/test_content_journeys.py` (noting that tests importing `server.py`/`backup_logs.py` require Unix `fcntl` or a Linux/WSL environment, while world/cast/HTML/JS validation tests run directly on Windows).
*   **Local Browser & Server Smoke Test**: Verify `kannada_world` and `telugu_world` pathfinding, JSON validity, and UI rendering without JS console errors.

--------------------------------------------------------------------------------

*Drafted with EGM*
