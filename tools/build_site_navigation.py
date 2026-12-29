#!/usr/bin/env python3
"""Refresh the static drawers in public/*.html after editing MENU_LINKS here."""

import argparse
import re
from pathlib import Path

PUBLIC = Path(__file__).resolve().parents[1] / "public"
MENU_LINKS = (
    ("/", "Home"),
    ("/hindi", "Hindi S20"),
    ("/marathi", "Marathi S6"),
    ("/kannada", "Kannada S13"),
    ("/telugu", "Telugu S10"),
    ("/how-to-play", "How to Play"),
    ("/housemates", "Housemates"),
    ("/rooms", "House Rooms"),
    ("/strategy", "Strategy"),
    ("/faq", "FAQ"),
    ("/updates", "Updates"),
    ("/about", "About"),
    ("/contact", "Contact"),
    ("/privacy", "Privacy"),
    ("/terms", "Terms"),
)
EDITION_PAGES = {"/hindi", "/marathi", "/kannada", "/telugu"}
MENU_BLOCK = re.compile(r'^([ ]*)<details class="nav-menu(?: [^"]*)?">.*?^\1</details>', re.M | re.S)


def refresh_menu(html: str, page: Path) -> str:
    route = "/" if page.stem == "index" else f"/{page.stem}"

    def render(match: re.Match[str]) -> str:
        modifier = " portal-menu" if route == "/" else " lobby-menu" if route in EDITION_PAGES else ""
        lines = [
            f'<details class="nav-menu{modifier}">',
            '  <summary class="nav-icon" aria-label="Menu" title="Menu">',
            '    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">'
            '<path class="menu-bars" d="M4 6h16M4 12h16M4 18h16"/>'
            '<path class="menu-close" d="m6 6 12 12M18 6 6 18"/></svg>',
            '  </summary>',
            '  <div class="nav-drawer">',
        ]
        for href, label in MENU_LINKS:
            current = ' aria-current="page"' if href == route else ""
            touch = " data-keep-touch" if (
                route in EDITION_PAGES and (href == "/" or href in EDITION_PAGES)
                or route == "/" and href in EDITION_PAGES
            ) else ""
            lines.append(f'    <a href="{href}"{current}{touch}>{label}</a>')
        lines.extend(["  </div>", "</details>"])
        return "\n".join(match[1] + line for line in lines)

    updated, count = MENU_BLOCK.subn(render, html)
    if count != 1:
        raise ValueError(f"{page.name}: expected one static nav-menu drawer, found {count}")
    return updated


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if any drawer needs regeneration")
    args = parser.parse_args()
    stale = []
    for page in sorted(PUBLIC.glob("*.html")):
        html = page.read_text(encoding="utf-8")
        try:
            updated = refresh_menu(html, page)
        except ValueError as exc:
            parser.exit(1, f"{exc}\n")
        if html != updated:
            if args.check:
                stale.append(page.name)
            else:
                page.write_text(updated, encoding="utf-8")
    if stale:
        parser.exit(1, f"Run tools/build_site_navigation.py to refresh: {', '.join(stale)}\n")


if __name__ == "__main__":
    main()
