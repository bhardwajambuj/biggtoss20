"""Content journey contracts for the AdSense content recovery plan (A8).

Each ``check_*`` function inspects parsed, server-delivered HTML (no scripts run)
and returns a list of human-readable problems. ``ContractFixtureTests`` proves
every check fails on a broken fixture and passes on the corrected one.
``PublicContentJourneyTests`` applies the same checks to the real routes; several
are expected to stay red until A1-A6 and I1 land their pages.

These checks verify structure only; they are not a content-quality verdict.
Not automated here (Q1 / owner): rendering, focus and contrast, 360px and
landscape layouts, touch controls, live rooms and invites, ad placement,
consent flows and account-level AdSense state.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import unittest
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable, Iterator, NamedTuple, Optional
from unittest import mock
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

ROOT = Path(__file__).resolve().parents[1]
SITE = "https://biggtoss.com"
SITE_HOSTS = {"biggtoss.com", "www.biggtoss.com"}

PUBLIC_ROUTES: tuple[str, ...] = (
    "/", "/hindi", "/marathi", "/how-to-play", "/housemates", "/rooms", "/strategy",
    "/faq", "/updates", "/about", "/contact", "/privacy", "/terms",
)
EDITIONS = ("hindi", "marathi")
LOBBIES = {"hindi": "/hindi", "marathi": "/marathi"}
EDITION_GUIDES = ("/rooms", "/housemates")
SHARED_ANCHORS: dict[str, tuple[str, ...]] = {
    "/rooms": ("hindi", "marathi"),
    "/housemates": ("hindi", "marathi"),
    "/how-to-play": ("controls", "scoring", "invites"),
    "/strategy": ("bag-vs-throne",),
    "/faq": ("connection",),
}
INTERNAL_ONLY_ROUTES = ("/stats", "/marathi-stats", "/api", "/healthz", "/readyz")

VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
             "param", "source", "track", "wbr"}
HEADINGS = {f"h{i}" for i in range(1, 7)}
BLOCK_TAGS = HEADINGS | {"address", "article", "aside", "blockquote", "br", "dd", "details", "div",
                         "dl", "dt", "figcaption", "figure", "footer", "header", "hr", "li", "main",
                         "nav", "ol", "p", "pre", "section", "summary", "table", "td", "th", "tr", "ul"}
MEDIA_ATTRS = {"img": ("src", "srcset"), "source": ("src", "srcset"), "video": ("src", "poster"),
               "audio": ("src",), "track": ("src",)}

AssetCheck = Callable[[str], bool]


# --------------------------------------------------------------------------- parsing


@dataclass(eq=False)
class Node:
    tag: str
    attrs: dict[str, Optional[str]] = field(default_factory=dict)
    parent: Optional["Node"] = None
    children: list = field(default_factory=list)

    def iter(self) -> Iterator["Node"]:
        for child in self.children:
            if isinstance(child, Node):
                yield child
                yield from child.iter()

    def ancestors(self) -> Iterator["Node"]:
        node = self.parent
        while node is not None:
            yield node
            node = node.parent

    def describe(self) -> str:
        bits = [self.tag]
        for key in ("id", "href", "src", "class"):
            if self.attrs.get(key):
                bits.append(f'{key}="{self.attrs[key]}"')
        return "<" + " ".join(bits) + ">"


class _TreeBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("#document")
        self.stack = [self.root]

    def _add(self, tag: str, attrs: list) -> Node:
        node = Node(tag, {k: v for k, v in attrs}, self.stack[-1])
        self.stack[-1].children.append(node)
        return node

    def handle_starttag(self, tag: str, attrs: list) -> None:
        node = self._add(tag, attrs)
        if tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list) -> None:
        self._add(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data: str) -> None:
        self.stack[-1].children.append(data)


class Link(NamedTuple):
    raw: str
    path: str
    route: str
    query: dict
    fragment: str


def _route_of(path: str) -> str:
    path = unquote(path) or "/"
    if path == "/index.html":
        return "/"
    if path.endswith(".html"):
        path = path[:-5]
    if len(path) > 1:
        path = path.rstrip("/")
    return path or "/"


def _canonical(route: str) -> str:
    return SITE + ("/" if route == "/" else route)


def _resolve(href: Optional[str], base_route: str) -> Optional[Link]:
    """Resolve an href against a page route; None for external or non-navigable URLs."""
    href = (href or "").strip()
    if not href or re.match(r"^(mailto|tel|sms|javascript|data|blob):", href, re.I):
        return None
    parts = urlsplit(urljoin(SITE + base_route, href))
    if parts.scheme not in ("http", "https") or parts.hostname not in SITE_HOSTS:
        return None
    return Link(href, parts.path or "/", _route_of(parts.path),
                parse_qs(parts.query, keep_blank_values=True), unquote(parts.fragment))


def _is_internal_only(route: str) -> bool:
    return any(route == p or route.startswith(p + "/") for p in INTERNAL_ONLY_ROUTES)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def _words(text: str) -> str:
    return " " + " ".join(re.findall(r"\w+", text.lower())) + " "


def _self_hidden(node: Node) -> bool:
    return "hidden" in node.attrs or node.attrs.get("aria-hidden") == "true" or node.tag == "template"


def _hidden(node: Node) -> bool:
    return any(_self_hidden(n) for n in (node, *node.ancestors()))


def _hidden_or_inert(node: Node) -> bool:
    """Hidden, or only present in one of the JS-on / JS-off renderings."""
    return _hidden(node) or any(n.tag in ("template", "noscript") for n in (node, *node.ancestors()))


def _text(nodes, *, with_alt: bool = False, skip_hidden: bool = False) -> str:
    parts: list[str] = []

    def walk(node: Node) -> None:
        for child in node.children:
            if isinstance(child, str):
                parts.append(child)
            elif child.tag in ("script", "style", "template"):
                continue
            elif skip_hidden and _self_hidden(child):
                continue
            elif child.tag == "img":
                if with_alt:
                    parts.append(" " + (child.attrs.get("alt") or "") + " ")
            else:
                spaced = child.tag in BLOCK_TAGS
                if spaced:
                    parts.append(" ")
                walk(child)
                if spaced:
                    parts.append(" ")

    for node in (nodes if isinstance(nodes, list) else [nodes]):
        parts.append(" ")
        if with_alt and node.tag == "img":
            parts.append(node.attrs.get("alt") or "")
        walk(node)
    return _norm("".join(parts))


class Page:
    def __init__(self, route: str, html: str) -> None:
        self.route = route
        builder = _TreeBuilder()
        builder.feed(html)
        builder.close()
        self.root = builder.root
        self.nodes = list(self.root.iter())
        self.ids: dict[str, list[Node]] = {}
        for node in self.nodes:
            if node.attrs.get("id"):
                self.ids.setdefault(node.attrs["id"], []).append(node)
        self.links: list[tuple[Node, Link]] = []
        for node in self.nodes:
            if node.tag in ("a", "area"):
                link = _resolve(node.attrs.get("href"), route)
                if link is not None:
                    self.links.append((node, link))

    def find(self, tag: str) -> list[Node]:
        return [n for n in self.nodes if n.tag == tag]

    def body(self) -> Node:
        bodies = self.find("body")
        return bodies[0] if bodies else self.root

    def json_ld(self) -> list[str]:
        return ["".join(c for c in n.children if isinstance(c, str))
                for n in self.find("script")
                if (n.attrs.get("type") or "").strip().lower() == "application/ld+json"]


def _scope(node: Node) -> list[Node]:
    """An anchored section: the element itself, or a heading plus its following siblings."""
    if node.tag not in HEADINGS or node.parent is None:
        return [node]
    level = int(node.tag[1])
    scope, started = [node], False
    for sib in node.parent.children:
        if sib is node:
            started = True
            continue
        if not started or not isinstance(sib, Node):
            continue
        if sib.tag in HEADINGS and int(sib.tag[1]) <= level:
            break
        scope.append(sib)
    return scope


def _within(node: Node, scope: list[Node]) -> bool:
    chain = (node, *node.ancestors())
    return any(n is s for n in chain for s in scope)


def _links_within(page: Page, scope: list[Node]) -> list[Link]:
    return [link for node, link in page.links if _within(node, scope)]


def _edition_of(link: Link) -> Optional[str]:
    for edition, lobby in LOBBIES.items():
        if link.route == lobby:
            return edition
    if link.route in EDITION_GUIDES and link.fragment in EDITIONS:
        return link.fragment
    return None


def _other(edition: str) -> str:
    return "marathi" if edition == "hindi" else "hindi"


def _walk_json(value, key: str = ""):
    if isinstance(value, dict):
        yield key, value
        for k, v in value.items():
            yield from _walk_json(v, k)
    elif isinstance(value, list):
        for item in value:
            yield from _walk_json(item, key)
    else:
        yield key, value


def _types(node: dict) -> list[str]:
    t = node.get("@type", [])
    return [t] if isinstance(t, str) else list(t)


# --------------------------------------------------------------------------- checks


def check_shared_anchors(pages: dict[str, Page], asset_ok: AssetCheck) -> list[str]:
    """The nine shared targets exist once, in server HTML, visible with and without JS."""
    problems = []
    for route, anchors in SHARED_ANCHORS.items():
        page = pages.get(route)
        if page is None:
            problems.append(f"{route}: route did not serve HTML")
            continue
        for anchor in anchors:
            target = f"{route}#{anchor}"
            nodes = page.ids.get(anchor, [])
            if not nodes:
                problems.append(f"{target}: no element with id={anchor!r} in server-delivered HTML")
                continue
            if len(nodes) > 1:
                problems.append(f"{target}: id={anchor!r} appears {len(nodes)} times")
            if _hidden_or_inert(nodes[0]):
                problems.append(f"{target}: target is hidden or only inside <template>/<noscript>")
            if not _text(_scope(nodes[0])):
                problems.append(f"{target}: target section has no text content")
    return problems


def check_edition_returns(pages: dict[str, Page], asset_ok: AssetCheck) -> list[str]:
    """Edition sections return to their own lobby; lobbies link to their own map and cast."""
    problems = []
    for route in EDITION_GUIDES:
        page = pages.get(route)
        if page is None:
            continue
        for edition in EDITIONS:
            nodes = page.ids.get(edition)
            if not nodes:
                continue
            target, other = f"{route}#{edition}", _other(edition)
            scope = _scope(nodes[0])
            links = _links_within(page, scope)
            if not any(link.route == LOBBIES[edition] for link in links):
                problems.append(f"{target}: no return link to {LOBBIES[edition]} inside the section")
            for link in links:
                if _edition_of(link) == other:
                    problems.append(f"{target}: wrong-edition link {link.raw!r}")
            other_nodes = page.ids.get(other)
            if other_nodes and _within(other_nodes[0], scope):
                problems.append(f"{target}: section also contains #{other}")
    for edition, lobby in LOBBIES.items():
        page = pages.get(lobby)
        if page is None:
            continue
        for guide in EDITION_GUIDES:
            if not any(l.route == guide and l.fragment == edition for _, l in page.links):
                problems.append(f"{lobby}: no link to {guide}#{edition}")
        for _, link in page.links:
            if link.route in EDITION_GUIDES and link.fragment == _other(edition):
                problems.append(f"{lobby}: wrong-edition link {link.raw!r}")
    return problems


def check_fragment_targets(pages: dict[str, Page], asset_ok: AssetCheck) -> list[str]:
    """Every same-site link with a fragment lands on an existing id."""
    problems = []
    for page in pages.values():
        for _, link in page.links:
            if not link.fragment or link.fragment == "top" or link.route not in pages:
                continue
            if link.fragment not in pages[link.route].ids:
                problems.append(f"{page.route}: link {link.raw!r} has no #{link.fragment} target on {link.route}")
    return problems


def check_internal_links(pages: dict[str, Page], asset_ok: AssetCheck) -> list[str]:
    """Same-site links go to a public route or a served file."""
    problems = []
    for page in pages.values():
        for _, link in page.links:
            if link.route in pages or _is_internal_only(link.route):
                continue
            if not asset_ok(link.path):
                problems.append(f"{page.route}: dead internal link {link.raw!r}")
    return problems


def check_no_analytics_links(pages: dict[str, Page], asset_ok: AssetCheck) -> list[str]:
    """Internal stats, API and health endpoints are never offered as content."""
    problems = []
    for page in pages.values():
        for _, link in page.links:
            if _is_internal_only(link.route):
                problems.append(f"{page.route}: links to internal endpoint {link.raw!r}")
        for raw in page.json_ld():
            for url in re.findall(r"https?://(?:www\.)?biggtoss\.com[^\s\"'<>]*", raw):
                link = _resolve(url, page.route)
                if link and _is_internal_only(link.route):
                    problems.append(f"{page.route}: JSON-LD references internal endpoint {url!r}")
    return problems


_MOBILE_RE = re.compile(r"""([^\s"'<>()\[\]]*)\?(?:[^\s"'<>#]*&)?mobile=1(?![\w])""")


def _mobile_target(token: str, base_route: str) -> Optional[str]:
    if not token:
        return None
    if re.match(r"^(www\.)?biggtoss\.com\b", token):
        token = "https://" + token
    link = _resolve(token, base_route)
    return link.route if link else token


def check_mobile_urls(pages: dict[str, Page], asset_ok: AssetCheck) -> list[str]:
    """Forced-touch URLs name an edition (/hindi?mobile=1, /marathi?mobile=1), never the portal."""
    problems: set[str] = set()
    allowed = set(LOBBIES.values())
    for page in pages.values():
        for _, link in page.links:
            if "mobile" in link.query and link.route not in allowed:
                problems.add(f"{page.route}: forced-mobile link {link.raw!r} does not name an edition")
        sources = [_text(page.body())] + page.json_ld()
        for source in sources:
            for match in _MOBILE_RE.finditer(source):
                target = _mobile_target(match.group(1), page.route)
                if target is not None and target not in allowed:
                    problems.add(f"{page.route}: forced-mobile URL {match.group(0)!r} does not name an edition")
    return sorted(problems)


def check_invite_links(pages: dict[str, Page], asset_ok: AssetCheck) -> list[str]:
    """Guides never link to a concrete private-house invite code."""
    problems = []
    for page in pages.values():
        for _, link in page.links:
            if "h" in link.query:
                problems.append(f"{page.route}: link carries an invite code {link.raw!r}")
    return problems


def check_media(pages: dict[str, Page], asset_ok: AssetCheck) -> list[str]:
    """Local media is served, images carry alt, and meaningful inline SVG is named."""
    problems = []
    for page in pages.values():
        for node in page.nodes:
            for attr in MEDIA_ATTRS.get(node.tag, ()):
                value = node.attrs.get(attr)
                if not value:
                    continue
                urls = ([c.strip().split()[0] for c in value.split(",") if c.strip()]
                        if attr == "srcset" else [value])
                for url in urls:
                    link = _resolve(url, page.route)
                    if link is not None and not asset_ok(link.path):
                        problems.append(f"{page.route}: {node.tag} {attr}={url!r} is not served")
            if node.tag == "img" and "alt" not in node.attrs:
                problems.append(f"{page.route}: {node.describe()} has no alt attribute")
            if node.tag == "svg" and not _hidden(node) and node.attrs.get("role") not in ("presentation", "none"):
                titled = any(c.tag == "title" and _text(c) for c in node.children if isinstance(c, Node))
                if not (titled or node.attrs.get("aria-label") or node.attrs.get("aria-labelledby")):
                    problems.append(f"{page.route}: visible {node.describe()} has no title or aria-label")
    return problems


def _accessible_name(page: Page, node: Node) -> str:
    labelledby = node.attrs.get("aria-labelledby")
    if labelledby:
        name = " ".join(_text(page.ids[i][0], with_alt=True) for i in labelledby.split() if i in page.ids)
        if _norm(name):
            return name
    for candidate in (node.attrs.get("aria-label"), _text(node, with_alt=True, skip_hidden=True),
                      node.attrs.get("title")):
        if candidate and _norm(candidate):
            return candidate
    return ""


def check_accessible_names(pages: dict[str, Page], asset_ok: AssetCheck) -> list[str]:
    """Visible links and buttons have an accessible name without running scripts."""
    problems = []
    for page in pages.values():
        for node in page.nodes:
            if node.tag == "button" or (node.tag == "a" and node.attrs.get("href") is not None):
                if not _hidden(node) and not _accessible_name(page, node):
                    problems.append(f"{page.route}: {node.describe()} has no accessible name")
    return problems


def check_navigation(pages: dict[str, Page], asset_ok: AssetCheck) -> list[str]:
    """Labelled navigation, a way to pick either house from every page, all routes reachable."""
    problems = []
    for page in pages.values():
        if not any(n.attrs.get("aria-label") or n.attrs.get("aria-labelledby") for n in page.find("nav")):
            problems.append(f"{page.route}: no labelled <nav>")
        for edition, lobby in LOBBIES.items():
            if not any(link.route == lobby for _, link in page.links):
                problems.append(f"{page.route}: no link to the {edition} house ({lobby})")
    if "/" in pages:
        seen, queue = {"/"}, ["/"]
        while queue:
            for _, link in pages[queue.pop()].links:
                if link.route in pages and link.route not in seen:
                    seen.add(link.route)
                    queue.append(link.route)
        for route in PUBLIC_ROUTES:
            if route in pages and route not in seen:
                problems.append(f"{route}: not reachable by following links from /")
    return problems


def check_canonical_and_jsonld(pages: dict[str, Page], asset_ok: AssetCheck) -> list[str]:
    """Canonical, og:url and JSON-LD agree with the route, resolve, and match visible FAQ copy."""
    problems = []
    for page in pages.values():
        expected = _canonical(page.route)
        canon = [n for n in page.find("link") if "canonical" in (n.attrs.get("rel") or "").lower().split()]
        if len(canon) != 1:
            problems.append(f"{page.route}: expected one canonical link, found {len(canon)}")
        elif canon[0].attrs.get("href") != expected:
            problems.append(f"{page.route}: canonical {canon[0].attrs.get('href')!r} != {expected!r}")
        for meta in page.find("meta"):
            if meta.attrs.get("property") == "og:url" and meta.attrs.get("content") != expected:
                problems.append(f"{page.route}: og:url {meta.attrs.get('content')!r} != {expected!r}")

        visible = _words(_text(page.body()))
        for raw in page.json_ld():
            try:
                data = json.loads(raw)
            except ValueError as exc:
                problems.append(f"{page.route}: invalid JSON-LD ({exc})")
                continue
            for key, value in _walk_json(data):
                if isinstance(value, dict):
                    if any(t.endswith("Page") for t in _types(value)) and isinstance(value.get("url"), str):
                        if value["url"].split("#")[0] != expected:
                            problems.append(f"{page.route}: {_types(value)} url {value['url']!r} != {expected!r}")
                    if "Question" in _types(value):
                        answer = value.get("acceptedAnswer") or {}
                        for label, text in (("question", value.get("name")),
                                            ("answer", answer.get("text") if isinstance(answer, dict) else None)):
                            plain = _norm(re.sub(r"<[^>]+>", " ", text or ""))
                            if not plain.strip() or _words(plain) not in visible:
                                problems.append(f"{page.route}: FAQ {label} not visible: {plain[:70]!r}")
                    continue
                if not isinstance(value, str) or "{" in value:
                    continue
                link = _resolve(value, page.route) if re.match(r"^https?://", value) else None
                if link is None:
                    continue
                if link.route in pages:
                    if key != "@id" and link.fragment and link.fragment not in pages[link.route].ids:
                        problems.append(f"{page.route}: JSON-LD {key} {value!r} has no matching id")
                elif not _is_internal_only(link.route) and not asset_ok(link.path):
                    problems.append(f"{page.route}: JSON-LD {key} {value!r} is not served")
    return problems


ALL_CHECKS = (
    check_shared_anchors, check_edition_returns, check_fragment_targets, check_internal_links,
    check_no_analytics_links, check_mobile_urls, check_invite_links, check_media,
    check_accessible_names, check_navigation, check_canonical_and_jsonld,
)


# --------------------------------------------------------------------------- fixtures

FIXTURE_ASSETS = {"/guides/a2/hindi-map.svg", "/guides/a2/marathi-map.svg"}

FIXTURE_FAQ_LD = (
    '<script type="application/ld+json">{"@context": "https://schema.org", "@type": "FAQPage",'
    ' "url": "https://biggtoss.com/faq", "mainEntity": [{"@type": "Question", "name": "Cannot connect?",'
    ' "acceptedAnswer": {"@type": "Answer", "text": "Reload the edition page."}}]}</script>'
)

FIXTURE_BODIES = {
    "/hindi": ('<p><a href="/rooms#hindi">Hindi house map</a> <a href="/housemates#hindi">Hindi housemates</a>'
               ' <a href="/hindi?mobile=1">Touch controls</a></p>'),
    "/marathi": ('<p><a href="/rooms#marathi">Marathi house map</a> <a href="/housemates#marathi">Marathi'
                 ' housemates</a> <a href="/marathi?mobile=1">Touch controls</a></p>'),
    "/rooms": ('<section id="hindi"><h2>Hindi house</h2>'
               '<img src="/guides/a2/hindi-map.svg" alt="Hindi house map"><p>Hall, right through the kitchen.</p>'
               '<a href="/hindi">Return to the Hindi house</a></section>'
               '<section id="marathi"><h2>Marathi house</h2>'
               '<img src="/guides/a2/marathi-map.svg" alt="Marathi house map"><p>Hall, left through the kitchen.</p>'
               '<a href="/marathi">Return to the Marathi house</a></section>'),
    "/housemates": ('<h2 id="hindi">Hindi choices</h2><p>Playable cast.</p><p><a href="/hindi">Play the Hindi'
                    ' house</a></p><h2 id="marathi">Marathi choices</h2><p><a href="/marathi">Play the Marathi'
                    ' house</a></p>'),
    "/how-to-play": ('<section id="controls"><h2>Controls</h2><p>Force touch with <code>/hindi?mobile=1</code>'
                     ' or <code>/marathi?mobile=1</code>.</p></section>'
                     '<section id="scoring"><h2>Scoring</h2><a href="/strategy#bag-vs-throne">Bag or'
                     ' throne</a></section>'
                     '<section id="invites"><h2>Invites</h2><a href="/faq#connection">Connection help</a></section>'),
    "/strategy": ('<section id="bag-vs-throne"><h2>Bag or throne?</h2>'
                  '<a href="/how-to-play#scoring">Scoring rules</a></section>'),
    "/faq": ('<section id="connection"><h2>Cannot connect?</h2><p>Reload the edition page.</p>'
             '<a href="/how-to-play#invites">Invite steps</a></section>'),
}


def _fixture_html(route: str) -> str:
    nav = "".join(f'<a href="{r}">{"Home" if r == "/" else r[1:].replace("-", " ").title()}</a>'
                  for r in PUBLIC_ROUTES)
    head = FIXTURE_FAQ_LD if route == "/faq" else ""
    body = FIXTURE_BODIES.get(route, "<p>Fixture page.</p>")
    return (f'<!doctype html><html lang="en"><head><title>Fixture</title>'
            f'<link rel="canonical" href="{_canonical(route)}">'
            f'<meta property="og:url" content="{_canonical(route)}">{head}</head>'
            f'<body><nav aria-label="Primary">{nav}</nav><main id="main">{body}</main></body></html>')


def _fixture_asset_ok(path: str) -> bool:
    return path in FIXTURE_ASSETS


# (case, route, old, new, check, expected text in a reported problem)
BROKEN_FIXTURES = (
    ("wrong-edition return link", "/rooms", '<a href="/hindi">Return to the Hindi',
     '<a href="/marathi">Return to the Hindi', check_edition_returns, "/rooms#hindi: wrong-edition link"),
    ("missing return link", "/housemates", '<a href="/hindi">Play the Hindi', '<a href="/">Play the Hindi',
     check_edition_returns, "/housemates#hindi: no return link to /hindi"),
    ("lobby links other edition map", "/hindi", "/rooms#hindi", "/rooms#marathi",
     check_edition_returns, "/hindi: wrong-edition link"),
    ("nested edition heading", "/housemates", '<h2 id="marathi">Marathi choices</h2>',
     '<h3 id="marathi">Marathi choices</h3>', check_edition_returns, "/housemates#hindi: section also contains"),
    ("missing shared target", "/faq", 'id="connection"', 'id="network"',
     check_shared_anchors, "/faq#connection: no element"),
    ("dangling fragment link", "/faq", 'id="connection"', 'id="network"',
     check_fragment_targets, "'/faq#connection' has no #connection target"),
    ("target hidden without JS", "/rooms", '<section id="marathi">', '<section id="marathi" hidden>',
     check_shared_anchors, "/rooms#marathi: target is hidden"),
    ("target only in noscript", "/strategy", '<section id="bag-vs-throne"><h2>Bag or throne?</h2>',
     '<noscript><section id="bag-vs-throne"><h2>Bag or throne?</h2></noscript>',
     check_shared_anchors, "/strategy#bag-vs-throne: target is hidden"),
    ("portal forced-mobile URL", "/how-to-play", "<code>/hindi?mobile=1</code>",
     "<code>biggtoss.com/?mobile=1</code>", check_mobile_urls, "does not name an edition"),
    ("analytics link as content", "/strategy", "Scoring rules</a>",
     'Scoring rules</a> <a href="/stats">Live stats</a>', check_no_analytics_links, "internal endpoint '/stats'"),
    ("image without alt", "/rooms", ' alt="Hindi house map"', "", check_media, "has no alt attribute"),
    ("missing local image", "/rooms", "hindi-map.svg", "hindi-map-v2.svg", check_media, "is not served"),
    ("unnamed icon link", "/strategy", "Scoring rules</a>", '<svg aria-hidden="true"></svg></a>',
     check_accessible_names, "has no accessible name"),
    ("invite code in guide link", "/hindi", "/hindi?mobile=1", "/hindi?h=AB12C",
     check_invite_links, "invite code '/hindi?h=AB12C'"),
    ("dead internal link", "/faq", "/how-to-play#invites", "/how-to-invite", check_internal_links, "dead internal"),
    ("page without edition choice", "/about", '<a href="/marathi">Marathi</a>', "",
     check_navigation, "/about: no link to the marathi house"),
    ("canonical mismatch", "/strategy", 'href="https://biggtoss.com/strategy"',
     'href="https://biggtoss.com/strategy?ref=nav"', check_canonical_and_jsonld, "/strategy: canonical"),
    ("FAQ schema not visible", "/faq", "<p>Reload the edition page.</p>", "<p>Try later.</p>",
     check_canonical_and_jsonld, "FAQ answer not visible"),
)


class ContractFixtureTests(unittest.TestCase):
    """Local fixtures only: each contract fails on a broken page and passes once corrected."""

    def _pages(self, route: str = "", old: str = "", new: str = "") -> dict[str, Page]:
        pages = {}
        for r in PUBLIC_ROUTES:
            html = _fixture_html(r)
            if r == route:
                self.assertIn(old, html, "fixture drifted; broken case no longer applies")
                html = html.replace(old, new, 1)
            pages[r] = Page(r, html)
        return pages

    def test_corrected_fixture_passes_every_contract(self) -> None:
        pages = self._pages()
        for check in ALL_CHECKS:
            with self.subTest(check=check.__name__):
                self.assertEqual(check(pages, _fixture_asset_ok), [])

    def test_broken_fixtures_fail_with_a_specific_problem(self) -> None:
        for case, route, old, new, check, expected in BROKEN_FIXTURES:
            with self.subTest(case=case):
                problems = check(self._pages(route, old, new), _fixture_asset_ok)
                self.assertTrue(any(expected in p for p in problems),
                                f"{case}: expected {expected!r} in {problems}")

    def test_heading_scope_stops_at_next_peer_heading(self) -> None:
        page = self._pages()["/housemates"]
        links = _links_within(page, _scope(page.ids["hindi"][0]))
        self.assertEqual([l.route for l in links], ["/hindi"])

    def test_link_resolution_normalises_site_urls(self) -> None:
        self.assertEqual(_resolve("https://www.biggtoss.com/rooms.html#hindi", "/").route, "/rooms")
        self.assertEqual(_resolve("strategy#bag-vs-throne", "/rooms").fragment, "bag-vs-throne")
        self.assertEqual(_resolve("#scoring", "/how-to-play").route, "/how-to-play")
        self.assertIsNone(_resolve("https://example.com/hindi", "/"))
        self.assertIsNone(_resolve("mailto:someone@example.com", "/"))


# --------------------------------------------------------------------------- live routes


class _Writer:
    def __init__(self) -> None:
        self.buf = bytearray()

    def write(self, data: bytes) -> None:
        self.buf.extend(data)

    def close(self) -> None:
        pass


class PublicContentJourneyTests(unittest.TestCase):
    """Same contracts against server-delivered HTML, without an AdSense publisher ID."""

    @classmethod
    def setUpClass(cls) -> None:
        import server

        cls.server = server
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        empty_log = Path(tmp.name) / "empty.jsonl"
        empty_log.write_text("", encoding="utf-8")
        for patcher in (
            mock.patch.object(server, "ACCESS_LOG", str(empty_log)),
            mock.patch.object(server, "STATS_DB", ""),
            mock.patch.dict(server._stats_cache, {}, clear=True),
            mock.patch.dict(os.environ, {"ADSENSE_PUB_ID": ""}),
        ):
            patcher.start()
            cls.addClassCleanup(patcher.stop)
        if hasattr(server, "_close_stats_store"):
            cls.addClassCleanup(server._close_stats_store)

        cls.statuses: dict[str, str] = {}
        cls.pages: dict[str, Page] = {}
        cls._assets: dict[str, bool] = {}
        for route in PUBLIC_ROUTES:
            status, body = cls._serve("GET", route)
            cls.statuses[route] = status
            if status.startswith("200"):
                cls.pages[route] = Page(route, body.decode("utf-8"))

    @classmethod
    def _serve(cls, method: str, path: str) -> tuple[str, bytes]:
        writer = _Writer()
        cls.server.serve_static(writer, method, path, {})
        head, _, body = bytes(writer.buf).partition(b"\r\n\r\n")
        return head.decode("latin1").split("\r\n")[0].partition(" ")[2], body

    @classmethod
    def asset_ok(cls, path: str) -> bool:
        if path not in cls._assets:
            cls._assets[path] = cls._serve("HEAD", path)[0].startswith("200")
        return cls._assets[path]

    def _assert_clean(self, check) -> None:
        problems = check(self.pages, self.asset_ok)
        self.assertFalse(problems, f"{check.__name__}:\n  " + "\n  ".join(problems))

    def test_public_routes_serve_html(self) -> None:
        for route in PUBLIC_ROUTES:
            self.assertEqual(self.statuses[route], "200 OK", route)

    def test_shared_anchors_exist_once_and_render_without_js(self) -> None:
        self._assert_clean(check_shared_anchors)

    def test_edition_sections_and_lobbies_keep_the_same_edition(self) -> None:
        self._assert_clean(check_edition_returns)

    def test_internal_fragment_links_resolve(self) -> None:
        self._assert_clean(check_fragment_targets)

    def test_internal_links_resolve_to_routes_or_files(self) -> None:
        self._assert_clean(check_internal_links)

    def test_no_internal_analytics_links_as_content(self) -> None:
        self._assert_clean(check_no_analytics_links)

    def test_forced_mobile_urls_name_an_edition(self) -> None:
        self._assert_clean(check_mobile_urls)

    def test_no_invite_codes_in_links(self) -> None:
        self._assert_clean(check_invite_links)

    def test_local_media_is_served_with_text_alternatives(self) -> None:
        self._assert_clean(check_media)

    def test_links_and_buttons_have_accessible_names(self) -> None:
        self._assert_clean(check_accessible_names)

    def test_every_page_offers_both_houses_and_labelled_navigation(self) -> None:
        self._assert_clean(check_navigation)

    def test_canonical_and_structured_data_agree_with_visible_page(self) -> None:
        self._assert_clean(check_canonical_and_jsonld)


if __name__ == "__main__":
    unittest.main()
