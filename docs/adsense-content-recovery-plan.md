# Bigg Toss: AdSense content recovery and third-review plan

**Planning baseline:** 18 December 2026 · `main` at `d48281b` · integration branch `feature/adsense-content-recovery`

**Decision: HOLD submission.** This is a work order for a future execution phase, not authorization to implement, push, deploy, change an account or request review.

## Strategy and success criteria

Give visitors a reason to use Bigg Toss even before they enter a game. A first-time player should be able to choose a house, find a revival route, compare two scoring choices and resolve a failed join. A returning player should find a useful change or tested tactic, not another introduction. Keep immediate Play available.

The strongest working hypothesis is that expanding page count did not sufficiently expand what a visitor could **do or learn**. This is not a finding from Google's internal review. The December 8 build already had four long guides with little verbatim overlap. The live audit found 13/13 sitemap pages accessible and self-canonical, yet the “House Map” had no diagram, scoring copy was ambiguous and the guides repeated several mechanics. The Marathi launch marker is 18 December, 19:41 IST; it cannot explain an earlier decision. Treat the new edition mismatch as a current defect.

**Prioritize two demonstrable improvements:** a usable two-house map and an independently reproducible strategy comparison. Give all other pages distinct jobs supporting these. Do not add keyword articles, cloned editions, fabricated playtests, inflated bios, artificial traffic or arbitrary word, age, traffic or page quotas. Don't hide weak content from reviewers, use crawler-specific markup or temporarily remove ads just to pass. The whole site matters.

**Out of scope:** changes to gameplay rules, new game modes, rewarded ads, public analytics, new tracking, backend rewrites and infrastructure. A calculator or engineering article is optional only after the core journey works. Never change or clear Caddy logs, archives, backups, telemetry history, derived databases, logging configuration or retention. Use local fixtures, not production records.

## Dispatch and ownership

The manager coordinates; a separate integrator makes shared edits. The technical manager and AdSense specialist are independent, read-only reviewers of the same integrated candidate. Neither approves their own work. The publisher controls evidence, rights, accounts, deployment consent and submission.

1. **Start together:** P1 (publisher liaison), P2 (manager), P3 (playtest researcher). P1 can run while work proceeds; it gates final integration, not drafting.
2. **After P2:** dispatch A1–A8 concurrently in isolated worktrees from the same recorded base. P3 observations feed A1–A6 before handoff. A7 needs P1 for final claims. If capacity is limited, start A2, A3, A4 and A8 first, then A1, A5, A6 and A7. No agent waits on another agent's unmerged HTML.
3. **Integrate:** I1 is the only cross-page writer. Q1 validates the integrated candidate. R1 and R2 review it independently in parallel. R3 reconciles findings. No majority vote: either reviewer can hold.
4. **Release only with explicit authorization:** D1 isolated staging, D2 production verification, D3 owner decision. A successful review does not authorize a push. `dev` and `main` pushes run deployments.

### Dispatch contract

- Before splitting, make the approved plan available to every worktree (a shared planning commit if authorized, otherwise supply the plan as input). Pin the execution base SHA. Do not assume uncommitted files follow a new worktree. Use one local task branch per agent, e.g. `work/adsense-a2-maps`. Never share an active checkout or push a worker branch to `dev`/`main`.
- Each task owns only its listed files. Other files are read-only. Use dedicated `public/guides/<task>/` assets and scoped styles; no shared CSS, navigation, ad header, sitemap or suite edits by page authors. Report requested shared changes to I1. No dependencies, framework migration or route proliferation required.
- Keep the 13 canonical routes unless the manager documents a user need for consolidation and its redirects. Use server-delivered HTML with progressive enhancement. Agreements below are for linking, not new canonical pages.
- Shared targets: `/rooms#hindi`, `/rooms#marathi`, `/housemates#hindi`, `/housemates#marathi`, `/how-to-play#controls`, `/how-to-play#scoring`, `/how-to-play#invites`, `/strategy#bag-vs-throne`, `/faq#connection`. Both edition sections remain accessible with JS disabled. A1 owns lobby links; I1 owns shared nav/footer text and links.
- Use one source for each fact: `server.py` for scoring, `public/js/main.js` and `public/style.css` for input/UI, `world.py` and `world_marathi.py` for geometry, `public/data/{cast,marathi_cast}.json` for choices. Distinguish observed behavior from calculations and editorial advice. Record disagreements; do not change game logic to make a claim true.
- Each agent returns a private handoff, not public test notes. Never commit account screenshots, visitor data, room codes, identifiers or private links. Return only sanitized publication assets. A task marked blocked must identify its missing evidence, owner and safe work remaining.

**Copy into each worker assignment:**

> Execute **[ID] only** against **[base SHA]** using this plan and the approved evidence. State your target player question, read dependencies and file boundary. Implement the listed subtasks, check the acceptance examples, and return: ID, changed paths, patch/commit reference, before/after user outcome, sources or reproduction steps, test command/results, visual evidence, known gaps and requests to I1. Do not self-approve, deploy, modify accounts or touch production data. If a claim cannot be verified, remove or qualify it; do not invent evidence.

## Preparation

### P1 · Reconstruct both decisions — publisher liaison + owner

- Obtain the redacted AdSense Sites notices, dates, exact labels, sample URLs if any, resubmission availability, verification method, crawler errors and other policy findings. Record unknowns rather than guessing. Compare with `af16c3a`, `3918fcb` and `d48281b` and actual deployment dates where known.
- Request Search Console live and indexed page evidence for `/`, both lobbies, `/rooms`, `/strategy` and any flagged URL. Note last crawl, selected canonical, rendered HTML, resource failures and exclusions. Search Console is a Search diagnostic, not the AdSense reviewer.
- Ask the owner to confirm actual Auto ads configuration, exclusions, consent regions, licensed or self-created assets and attribution. No credentials or raw exports. Keep private evidence outside the repo.
- **Exit:** issue ledger with `fact / hypothesis / unknown`, owner and next check. If older notices are unavailable, document that limitation. Confirm the current issue and verification route before changing the loader. Additional issues get separate blockers, not a “low value” catch-all.

### P2 · Freeze interfaces and baseline — technical manager

- Record starting SHA, route inventory, working tree, baseline suite result and defects already present. Inspect `tests/test_seo_aeo.py`, `tests/test_marathi_edition.py`, `.github/workflows/`, and `docs/dev-deployment.md`. Use local sandbox paths only.
- Publish the dispatch contract above, evidence location and a ledger with `ID / assignee / dependencies / state / revision / evidence / reviewer / blockers`. Register each of the 13 pages once with its owner, purpose and intended ad status. Set the default ad status to off pending review.
- **Exit:** each worker acknowledges its exclusive write set, target anchors and baseline. Test failures are triaged, not silently accepted. No production access required.

### P3 · Gather first-hand evidence — playtest researcher + publisher

- Use an isolated local build of both editions. Capture a rights-cleared mobile controls view, desktop controls view and landmarks for each house; use authored static diagrams where rights or capture are uncertain. No new celebrity likenesses, external show stills or copied branding. Record source, build, device, date and permission.
- In each edition attempt a continuous ten-hit bag combo, an interrupted chain and five credited throne seconds. Record starting/ending TRP, elapsed time, other scoring events, interruption, outcome and limitations. Trace a hall-to-pod route on one remaining life. Check the actual on-screen labels. Do not pass off a formula as a playtest.
- **Exit:** sanitized observations and assets for A1–A6, including failures. If actual play cannot be verified, calculations may be drafted but Q1 remains blocked until a tester confirms the journeys. No analytics data is needed.

## Parallel worker tickets

### A1 · Portal and lobbies — frontend agent

**Writes:** `public/{index,hindi,marathi}.html`, `public/js/portal.js`, `public/guides/a1/`. Owns page bodies and page-specific metadata, not shared nav/ad includes.

- Keep both Play buttons immediately discoverable. Replace the second pair of Play teasers and repetitive copy with a concrete first-minute goal, annotated house comparison and links by task. Identify the unofficial parody before the choice; avoid “hosted by” or implied endorsement in social descriptions.
- In each lobby show the relevant first objective, correct direction to revival, house-specific map/cast anchors and controls before a player needs to connect. Keep the picker, private house, switch, loading and no-JS states usable. Coordinate any boot error changes with I1.
- Keep `/?h=CODE` legacy Hindi behavior. Preserve forced touch mode on edition choice without forwarding arbitrary query parameters. Do not copy invite codes into guides, canonical links or other editions. If removing homepage FAQ, remove its matching schema and notify I1.
- **Accept:** visitors can state a meaningful difference and reach either game in one click. Both lobby → map → same edition paths work. Nothing delays or covers Play. Report mobile and desktop evidence with and without JS.

### A2 · Two-house map — map and accessibility agent

**Writes:** `public/rooms.html`, `public/guides/a2/`, optional `tools/build_guide_maps.py`, `tests/test_guide_maps.py`.

- Derive static, labeled diagrams from `world.hindi_world` and `world_marathi.marathi_world` or their `as_json()` output. Make regeneration deterministic without a live server. Show eight rooms, doors, shortcut, bag, throne and pods per house. Include a legend, plain directions and accessible controls; don't depend on color, hover or the in-game minimap.
- Mark a tested route per edition: Hindi hall → right through kitchen → north via 2X; Marathi hall → left through kitchen → north via POWER. Distinguish shortcuts and obstacles. Link back to the correct lobby. Keep the written route and landmark names readable without scripts.
- **Accept:** generated landmarks match world data including opposite bag sides, labels are legible on a narrow screen, a tester follows both routes without guesses. Tests detect moved doors or reversed landmarks. Attach regeneration instructions and P3 evidence.

### A3 · Strategy that answers a decision — gameplay analyst

**Writes:** `public/strategy.html`, `public/guides/a3/`, `tests/test_guide_scoring.py`.

- Lead with “When should I leave the throne for the bag?” Compare 9 × 1 + 6 = 15 with five credited throne seconds × 3 = 15. A gap **over** 1.5 seconds after hit nine resets the chain: ten hits give 10, assuming no other events. Show why equal points do not imply equal time or risk.
- Demonstrate target priority and interruption using the P3 observations for each edition. Show actual elapsed time and score deltas, conditions and limitations. Include a mobile tactic independent of the hidden minimap. Link to the authoritative rules instead of repeating them.
- **Accept:** a reader can reproduce the comparison, tell measured and calculated results apart and choose a tactic. Exercise real scoring behavior with isolated fixtures at the combo boundary and on interruption. No invented rankings, “best” claims or fabricated timings.

### A4 · First match and troubleshooting — instructional editor

**Writes:** `public/how-to-play.html`, `public/faq.html`, `public/guides/a4/`.

- Make How to Play the single rules reference for both games. Add an annotated phone/desktop walkthrough from selection to the first score, injury, pod recovery and invite. Distinguish HP regeneration from restoring a life. Explain that hit ten is worth six **total**.
- Replace `/?mobile=1` advice with `/hindi?mobile=1` and `/marathi?mobile=1`. Explain how to share the correct edition URL, keyboard vs touch differences and what to do if the room, sound or controls fail. Do not promise the minimap on phones.
- Give FAQ a troubleshooting job: symptom → check → action → contact. Remove repeated mini-guides, keep accurate JSON-LD paired with visible answers and link to map/rules anchors.
- **Accept:** a novice can force touch controls, create a private house, invite a second player and explain a lost combo without outside help. Verify FAQ markup and visible text together.

### A5 · Useful cast selection — directory editor

**Writes:** `public/housemates.html`, `public/guides/a5/`, `tests/test_guide_cast.py`.

- Group actual playable choices by edition; distinguish host, availability, shared stats, visual differences and switching. Match both JSON files. Use approved existing assets or text and neutral identifiers, not unlicensed material.
- Replace generic “Playstyle Vibe” bios with recognition cues and concrete answers: do choices affect reach, what changes when switching, what if a character is taken? Identify in-game lines as fictional. Remove unsourced real-world claims and do not manufacture distinct abilities.
- **Accept:** accurate choices for both editions, reachable anchors, no host presented as playable, same-edition return links, useful without scripts. Tests compare the represented IDs and host exclusions with both cast files.

### A6 · Creator evidence and release history — technical writer

**Writes:** `public/about.html`, `public/updates.html`, `public/guides/a6/`.

- Replace generic engineering claims with one traceable design note: how an unclaimed character chooses a destination and reacts to a hit. Verify `server.py` bot behavior. Remove unsupported deterministic-AI and low-health retreat claims.
- Document the Marathi release and a meaningful before/after comparison, e.g. how a player’s route changed. Separate launch dates from code authoring dates. Correct historical scoring wording. Link releases to the relevant task rather than listing every guide.
- **Accept:** every material claim has a source in the handoff. Use verified creator identity and real dates; no invented interviews, usage numbers, editorial credentials or fake freshness.

### A7 · Trust, consent and permissions — publisher operations editor

**Writes:** `public/{privacy,terms,contact}.html`. Private rights/consent register goes to the owner, not the repository.

- Compare promises with P1 and actual use of ads, external resources, local storage, telemetry, logs and backups. Do not state that ads run or a particular CMP flow appears without evidence. Identify where consent choices can actually be changed. Avoid soliciting active invite codes or private data in bug reports.
- Check Google-certified CMP requirements for personalized ads in the EEA, UK and Switzerland. Verify affected journeys with the owner, including withdrawal. Account-configured behavior cannot be inferred from HTML alone. Do not change account settings.
- Review the site-wide rights inventory with the owner: names, likenesses, dialogue, art, branding and implied affiliation. Flag items to the relevant author for replacement or qualified review. A parody notice alone is not clearance.
- **Accept:** policy language matches verified operation; unresolved material claims, rights or consent issues block sign-off. No changes to data handling, logging or retention.

### A8 · Independent test design — QA engineer

**Writes:** `tests/test_content_journeys.py` only. Does not edit product files or weaken existing assertions.

- From P2, build HTML and route checks for the shared anchors, edition-return links, valid local media, mobile URLs, accessible labels/text alternatives and public navigation. Check canonical/structured-data consistency and prevent links to internal analytics as content. Use local fixtures only.
- Prepare Q1 scenarios and baseline screenshots with a human tester. Record which checks require a browser or owner access. Do not equate keyword matches or test coverage with a quality verdict.
- **Accept:** show a failing example for a wrong-edition link or missing target and a passing corrected fixture. New tests may be red against the old checkout; record expected failures. I1 must make all tests green on integration.

## Integration and verification

### I1 · Single integration pass — integration engineer

**Requires:** P1–P3 and A1–A8 handoffs. **Writes:** integrated public HTML headers, nav, footer, shared `public/{style,pages}.css`, `public/js/main.js` only for lobby recovery if needed, `public/{sitemap.xml,llms.txt}`, `tests/test_seo_aeo.py`. Read `server.py` ad metadata injection; raise a separate task if backend changes appear necessary.

1. Apply page work in small reviewable groups: maps + scoring + instructions; cast + creator + trust; lobbies + navigation; ad rules + test changes. Preserve ownership during rework. Resolve semantic conflicts, not just textual ones. Run the full suite before any merge and again on the combined tree. Apply A8 checks with their corresponding implementation, not as a separately deployed failing revision.
2. Give every page a clear way to select either house. Confirm anchors, return paths, mobile navigation, visible focus, media sizing and asset versions. Keep real content accessible during loading or failure. Preserve private links, selector control IDs, WebSocket behavior and stats exclusions.
3. Align metadata with visible content. `test_index_html_seo_and_jsonld` currently expects a homepage FAQ with four questions. If retired, require WebSite and VideoGame and verify any remaining FAQ against visible copy; don't keep filler to pass a test. Keep the 13-route sitemap checks and update lastmod only for meaningful changes.
4. Verify ownership method with P1 before loader changes. Keep the correct publisher metadata and `ads.txt`. **Default no display ads** on `/`, game and invite screens, error/loading states, statistics, policy, contact and other non-approved pages. Only `/rooms` and `/strategy` are initial candidates, not automatically approved. No overlays or ad placements beside controls. This is our conservative product decision, not a blanket Google ban on those URLs.
5. Replace the universal script assertion in `test_adsense_pub_id_activation_and_exclusions` with separate ownership, approved-loader and exclusion checks. Check server responses with and without configured publisher ID, no duplicates, no ad markup on existing utility/error exclusions. Verify alternatives if the current ownership method relies on the script. Coordinate account-level Auto ads exclusions and consent verification with the owner; don't assume loader presence proves served ads.
6. Record the immutable candidate SHA, grouped diff, asset provenance, exceptions, test output and route list. No release on unresolved new failures. No changes to Caddy, workflows or production data. Pass the same candidate to QA and both reviewers.

### Q1 · Test real journeys — QA engineer + first-time tester

**Requires:** I1. Use an isolated build. Return `case / edition / device / observed result / evidence / severity / owner`. Record actual devices vs emulation; never mark unrun checks passed.

- **Discover:** visit all 13 routes directly and from navigation. Test 360px mobile, landscape touch and desktop keyboard. Check layout, contrast, focus, zoom, readable labels, no hidden exits, missing assets or obstructed play controls. Compare before/after load and usability under a slow connection.
- **Learn:** without joining, identify the house, locate the bag and pods, explain the scoring example and return to the correct edition. Repeat with JS disabled for guide text and blocked game data for graceful recovery. JS is expected for gameplay.
- **Play:** for each edition, enter a public room, create a private room, join via a second client, switch characters, test sound and touch controls, reconnect and verify scoring/revival. Test legacy Hindi invites and both forced-mobile URLs. Confirm edition isolation and no room identifiers in evidence.
- **Challenge the writing:** give a new tester three tasks without hints: find the Marathi pods from the hall, explain ten interrupted vs continuous hits, and bring a friend into the same edition. Record where they hesitate or fail. Fix and rerun failed tasks. If no tester is available, record the gap.
- **Advertising and privacy:** inspect script/network behavior and placement previews without clicking ads or generating live ad traffic. Check loader exclusions and controls during switching/loading. If account previews or regional tests are unavailable, explicitly assign those checks to the owner before D3.
- **Exit:** reproducible results for both games and the guide-only experience, no unresolved core failures, and `python3 -m unittest discover -s tests -v` passing. Attach the candidate SHA. Send the same evidence package independently to R1 and R2.

## Independent review briefs

### R1 · Manager agent — technical acceptance

> Review only; do not modify files. Compare the entire candidate against the frozen base, not just individual agent summaries. Inspect all changed paths, route responses, shared HTML/CSS and client boot, navigation, mobile and invite regressions, source-of-truth consistency, JSON-LD, accessible fallbacks, ad exclusions, tests and asset sizes. Re-run `python3 -m unittest discover -s tests -v` independently. Check the diff for weakened tests, unintended deployment triggers, analytics exposure, or changes affecting protected data. Sample actual routes and reproduce both primary journeys. Report `PASS` or `HOLD` for this exact SHA with evidence, untested areas, severity, file or URL, reproduction, owner and retest condition. A green suite alone is insufficient.

**Reject** broken journeys, cross-edition mistakes, incorrect scoring, unapproved ad surfaces, regressions, missing required evidence, new suite failures or any risk to historical data. Escalate any proposed logging change for separate explicit approval; it is out of scope here.

### R2 · Google AdSense specialist agent — low-value-content acceptance

> Act as an independent publisher-policy reviewer, not a Google representative. Start with the candidate as a first-time visitor, then inspect sources and P1. Review all 13 URLs, including pages without ads, and game states at entry, selection, play, switching, failure and exit. Look for the strongest remaining reason to reject. Compare against dated official Google guidance below. Separate confirmed policy conflicts, editorial weaknesses, conservative recommendations and unknowns. Never promise approval or infer what Google saw from Search Console alone.

For each URL record `visitor intent / distinct result / original evidence / accuracy check / mobile and fallback experience / ad eligibility and risk / verdict / precise remedy`. For legal and support pages judge genuine usefulness and accuracy, not article depth.

- **Original value:** what useful fact, demonstration, tool or decision would disappear if this page were removed? If the answer is only a reworded feature list, consolidate or rewrite. Can the visitor use the map and independently check the strategy?
- **First-hand evidence:** are directions, inputs and results demonstrably from this build? Are examples clearly marked? Can the reviewer trace creative assets, observations and creator claims? Reject generic filler, copied material without value, false precision or invented measurements.
- **Experience:** can visitors complete their chosen task on mobile without misleading navigation, forced ad interaction, a working game connection just to read instructions, or an unrelated Hindi detour? Do not penalize a functional game merely for using canvas.
- **Inventory and trust:** distinguish ownership tags, ad loader and actual placement. Inspect interaction risk, low-content states, disclosures, regional consent evidence, rights and endorsement. A legitimate game is publisher content; not every transient screen is suitable for ads.
- **Exit:** `PASS` or `HOLD` for this SHA, per-page findings, strongest counterargument to resubmission, policy URL for each policy claim, specific fixes and retests. Missing account-only evidence remains a declared D3 blocker even if the content review passes. No aggregate score can offset a blocker.

### R3 · Reconcile and retest — manager

**Requires:** R1 and R2 reports. Classify findings: **blocker** (policy, rights, data, access, broken core journey), **major** (weak or misleading primary content, missing proof, material UX or technical defect), **minor** (non-blocking polish). Assign each blocker/major to its original owner. Mark factual disagreements for a reproducible test or publisher decision; do not resolve by vote.

For any change, I1 generates a new candidate, Q1 reruns affected journeys and the full suite, and both reviewers renew their verdicts on the same final SHA. Reviewers cannot silently inherit an earlier pass. Stop when both pass, no blocker/major remains, and all exceptions have explicit owners. Record residual risks and any external prerequisites before requesting release permission.

## Owner-controlled release gates

### D1 · Staging — release owner + QA

- Only after R3 and explicit approval, use the existing isolated dev process described in `docs/dev-deployment.md` or an approved isolated preview. A push to `dev` deploys. Confirm the exact tested tree, dependencies and workflow results. Do not assume public dev HTTPS exists.
- Re-run the full suite before merge/deploy. Compare staged pages/assets to the candidate, run the Q1 smoke journeys for both editions, verify no production ads on staging, and check ownership and consent plans with the owner. If staging differs, return to I1. Require explicit authorization before production.

### D2 · Production verification — release owner + both reviewers

- A push to `main` deploys. Use the existing release process only after authorization, passing full tests and reviewed tree parity. Record deployed SHA and time. If the merge changes content, require renewed reviews. No log, state, retention, backup or VM changes.
- Inspect all live canonical pages and assets, tested journeys, ad exclusions and consent behavior. Validate `/robots.txt`, `/sitemap.xml`, `/ads.txt`, error states and verification. Compare with the candidate. If a regression occurs, stop submission and use an approved code-only revert through the existing release process, never restore old analytics over new history.
- Owner checks AdSense Sites, crawler errors, verification, Auto ads and regional controls. Compare live and indexed Search Console snapshots and crawl dates on changed URLs; request appropriate recrawls if stale. Investigate meaningful discrepancies. Search indexing is not a formal approval threshold. No fixed wait period.

### D3 · Submit or hold — publisher only

Submit once through AdSense Sites only when the owner has reviewed the current notice, the account permits review, R1 and R2 have current passes, D2 confirms the live changes, and material account, consent, rights and crawl issues are resolved. Store a private decision record: `date / release / original notice / substantive changes / tested URLs / evidence / two verdicts / unresolved risks / owner decision`. No agent submits automatically.

If rejected again, freeze repeat attempts. Preserve the exact notice, sample URLs, review window, release and rendered evidence. Compare against the previous submission, distinguish content from access or policy issues, and seek case-specific support where available. Reopen only the relevant tickets with new evidence. No automatic article-generation or resubmission loop.

## Primary sources for the specialist

Recheck the current wording and record the access date at R2. These guide the review; the project’s test cases and ad allowlist are internal safeguards, not Google requirements.

- [Site readiness and navigation](https://support.google.com/adsense/answer/7299563?hl=en) · [Insufficient content and quality](https://support.google.com/adsense/answer/81904?hl=en) · [Site not ready](https://support.google.com/adsense/answer/12176698?hl=en)
- [Screens without publisher content](https://support.google.com/publisherpolicies/answer/11112688?hl=en) · [Replicated content](https://support.google.com/publisherpolicies/answer/11190248?hl=en)
- [Gaming page ad placement](https://support.google.com/adsense/answer/2768340?hl=en) · [Ads interfering with interactions](https://support.google.com/publisherpolicies/answer/11035030?hl=en)
- [Site verification](https://support.google.com/adsense/answer/7584263?hl=en) · [Regional consent requirements](https://support.google.com/adsense/answer/13554116?hl=en)
- [Misleading representation](https://support.google.com/publisherpolicies/answer/11185754?hl=en) · [Intellectual property](https://support.google.com/publisherpolicies/answer/10402772?hl=en)
