#!/usr/bin/env python3
"""Generate a minimal language-ratio bar (light/dark SVG) for a GitHub profile README.

Counts bytes per language across every repository the token owner owns
(private included), skipping forks and excluded languages, then writes:
  assets/languages-light.svg
  assets/languages-dark.svg

Env:
  GH_TOKEN        Personal Access Token that can read your private repos (required)
  EXCLUDE_LANGS   comma-separated language names   (default: "HTML,Jupyter Notebook")
  EXCLUDE_REPOS   comma-separated repo names        (default: "")
  INCLUDE_ARCHIVED "true" to count archived repos   (default: "true")
  TOP_N           languages shown before "Other"    (default: 5)
  OUT_DIR         output directory                  (default: "assets")
Only the standard library is used.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from html import escape
from pathlib import Path

API = "https://api.github.com/graphql"

QUERY = """
query($cursor: String) {
  viewer {
    repositories(first: 100, after: $cursor, ownerAffiliations: OWNER, isFork: false) {
      pageInfo { hasNextPage endCursor }
      nodes {
        name
        isArchived
        languages(first: 30, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name color } }
        }
      }
    }
  }
}
"""

OTHER_COLOR = "#8b949e"

THEMES = {
    "light": {"text": "#1f2328", "sub": "#59636e"},
    "dark": {"text": "#f0f6fc", "sub": "#9198a1"},
}


def csv_env(name: str, default: str = "") -> set[str]:
    raw = os.environ.get(name, default)
    return {s.strip().lower() for s in raw.split(",") if s.strip()}


def graphql(token: str, cursor: str | None) -> dict:
    body = json.dumps({"query": QUERY, "variables": {"cursor": cursor}}).encode()
    req = urllib.request.Request(
        API,
        data=body,
        headers={"Authorization": f"bearer {token}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as res:
        data = json.load(res)
    if "errors" in data:
        sys.exit(f"GraphQL error: {data['errors']}")
    return data["data"]["viewer"]["repositories"]


def fetch_stats(token: str) -> dict[str, dict]:
    ex_langs = csv_env("EXCLUDE_LANGS", "HTML,Jupyter Notebook")
    ex_repos = csv_env("EXCLUDE_REPOS")
    include_archived = os.environ.get("INCLUDE_ARCHIVED", "true").lower() == "true"

    stats: dict[str, dict] = {}
    cursor = None
    while True:
        page = graphql(token, cursor)
        for repo in page["nodes"]:
            if repo["name"].lower() in ex_repos:
                continue
            if repo["isArchived"] and not include_archived:
                continue
            for edge in repo["languages"]["edges"]:
                lang = edge["node"]["name"]
                if lang.lower() in ex_langs:
                    continue
                s = stats.setdefault(lang, {"size": 0, "color": edge["node"]["color"] or OTHER_COLOR})
                s["size"] += edge["size"]
        if not page["pageInfo"]["hasNextPage"]:
            break
        cursor = page["pageInfo"]["endCursor"]
    return stats


def to_items(stats: dict[str, dict], top_n: int) -> list[tuple[str, float, str]]:
    total = sum(s["size"] for s in stats.values())
    if total == 0:
        return []
    ranked = sorted(stats.items(), key=lambda kv: kv[1]["size"], reverse=True)
    items = [(name, s["size"] / total * 100, s["color"]) for name, s in ranked[:top_n]]
    rest = sum(s["size"] for _, s in ranked[top_n:])
    if rest:
        items.append(("Other", rest / total * 100, OTHER_COLOR))
    return items


def fmt_pct(p: float) -> str:
    return "<0.1%" if p < 0.1 else f"{p:.1f}%"


def render(items: list[tuple[str, float, str]], theme: str) -> str:
    t = THEMES[theme]
    width, pad = 480, 1
    bar_y, bar_h, gap = 30, 8, 2
    cols, col_w, row_h = 3, (width - 2 * pad) / 3, 22
    legend_y = bar_y + bar_h + 24
    rows = (len(items) + cols - 1) // cols
    height = legend_y + (rows - 1) * row_h + 10

    inner = width - 2 * pad - gap * (len(items) - 1)
    parts = []
    x = pad
    for i, (name, pct, color) in enumerate(items):
        w = max(inner * pct / 100, 2)
        if i == len(items) - 1:
            w = width - pad - x
        parts.append(f'<rect x="{x:.2f}" y="{bar_y}" width="{w:.2f}" height="{bar_h}" fill="{color}"/>')
        x += w + gap

    legend = []
    for i, (name, pct, color) in enumerate(items):
        cx = pad + (i % cols) * col_w
        cy = legend_y + (i // cols) * row_h
        legend.append(
            f'<circle cx="{cx + 4:.2f}" cy="{cy - 4}" r="4" fill="{color}"/>'
            f'<text x="{cx + 14:.2f}" y="{cy}" class="n">{escape(name)}'
            f'<tspan class="p" dx="6">{fmt_pct(pct)}</tspan></text>'
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="Most used languages">
<style>
text {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans", Helvetica, Arial, sans-serif; }}
.t {{ font-size: 14px; font-weight: 600; fill: {t['text']}; }}
.n {{ font-size: 12px; fill: {t['text']}; }}
.p {{ fill: {t['sub']}; }}
</style>
<text x="{pad}" y="16" class="t">Languages</text>
<clipPath id="r"><rect x="{pad}" y="{bar_y}" width="{width - 2 * pad}" height="{bar_h}" rx="4"/></clipPath>
<g clip-path="url(#r)">{''.join(parts)}</g>
{''.join(legend)}
</svg>
"""


def write_svgs(items, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for theme in THEMES:
        (out_dir / f"languages-{theme}.svg").write_text(render(items, theme), encoding="utf-8")


def main() -> None:
    token = os.environ.get("GH_TOKEN")
    if not token:
        sys.exit("GH_TOKEN is not set")
    items = to_items(fetch_stats(token), int(os.environ.get("TOP_N", "5")))
    if not items:
        sys.exit("No language data found")
    write_svgs(items, Path(os.environ.get("OUT_DIR", "assets")))
    for name, pct, _ in items:
        print(f"{name:20s} {fmt_pct(pct)}")


if __name__ == "__main__":
    main()
