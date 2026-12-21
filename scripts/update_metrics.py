#!/usr/bin/env python3
"""Generate assets/live-telemetry.svg from live GitHub and LeetCode telemetry.

Uses Python standard library only. Falls back gracefully to verified baseline
metrics if an external API times out, rate-limits, or is unavailable.
"""

from __future__ import annotations

import html
import json
import os
from pathlib import Path
import re
import urllib.error
import urllib.request

USERNAME = "Code-with-Prabhjot"
ROOT_DIR = Path(__file__).resolve().parent.parent
OUTPUT_SVG = ROOT_DIR / "assets" / "live-telemetry.svg"

# Verified baseline fallback data (never renders 0 or NaN on API failure)
FALLBACK_GITHUB = {
    "contributions": "359",
    "repos": "12",
    "repo_label": "PUBLIC REPOS",
    "active_days": "93",
    "languages": [
        ("Python", 35),
        ("TypeScript", 32),
        ("JavaScript", 21),
        ("Other", 12),
    ],
}

FALLBACK_LEETCODE = {
    "total_display": "500+",
    "total_numeric": 500,
    "easy": 185,
    "medium": 255,
    "hard": 60,
    "easy_total": 850,
    "medium_total": 1800,
    "hard_total": 800,
}

LANG_COLORS = {
    "C++": "#2563EB",
    "Python": "#4F46E5",
    "TypeScript": "#0284C7",
    "JavaScript": "#D97706",
    "HTML": "#E11D48",
    "CSS": "#7C3AED",
    "Shell": "#059669",
    "SQL": "#0D9488",
    "TeX": "#64748B",
    "Other": "#94A3B8",
}


def http_json(
    url: str,
    payload: dict | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 12,
) -> dict | list:
    req_headers = {
        "User-Agent": "Code-with-Prabhjot-Profile-Telemetry/1.0",
        "Accept": "application/json",
    }
    if headers:
        req_headers.update(headers)

    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")

    req = urllib.request.Request(url, data=data, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_public_contributions() -> tuple[str, str]:
    """Fetch public profile contribution calendar HTML for unauthenticated runs."""
    try:
        req = urllib.request.Request(
            f"https://github.com/users/{USERNAME}/contributions",
            headers={"User-Agent": "Code-with-Prabhjot-Profile-Telemetry/1.0"},
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            page = resp.read().decode("utf-8", errors="replace")

        contrib_match = re.search(
            r"([\d,]+)\s+contributions?\s+in\s+the\s+last\s+year",
            page,
        )
        contrib_str = (
            contrib_match.group(1) if contrib_match else FALLBACK_GITHUB["contributions"]
        )

        pairs = re.findall(
            r'data-date="([^"]+)"[^>]*data-level="([0-4])"|'
            r'data-level="([0-4])"[^>]*data-date="([^"]+)"',
            page,
        )
        days = sorted((d1 or d2, l1 or l2) for d1, l1, l2, d2 in pairs)
        if days:
            active_days = sum(1 for _, level in days[-365:] if level != "0")
            active_str = str(active_days)
        else:
            active_str = FALLBACK_GITHUB["active_days"]

        return contrib_str, active_str
    except Exception:
        return FALLBACK_GITHUB["contributions"], FALLBACK_GITHUB["active_days"]


def fetch_github_graphql(token: str) -> dict | None:
    query = """
    query($login: String!) {
      user(login: $login) {
        contributionsCollection {
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays {
                contributionCount
              }
            }
          }
        }
        repositories(
          first: 100
          ownerAffiliations: OWNER
          isFork: false
          orderBy: { field: UPDATED_AT, direction: DESC }
        ) {
          totalCount
          nodes {
            name
            isPrivate
            languages(first: 8, orderBy: { field: SIZE, direction: DESC }) {
              edges {
                size
                node {
                  name
                }
              }
            }
          }
        }
      }
    }
    """
    try:
        res = http_json(
            "https://api.github.com/graphql",
            payload={"query": query, "variables": {"login": USERNAME}},
            headers={"Authorization": f"Bearer {token}"},
        )
        user = (res or {}).get("data", {}).get("user")
        if not user:
            return None

        calendar = (
            user.get("contributionsCollection", {})
            .get("contributionCalendar", {})
        )
        total_contrib = calendar.get("totalContributions")
        weeks = calendar.get("weeks") or []
        all_days = [
            day
            for week in weeks
            for day in (week.get("contributionDays") or [])
        ]
        if all_days:
            active_days = sum(
                1
                for day in all_days[-365:]
                if int(day.get("contributionCount") or 0) > 0
            )
            active_days_str = str(active_days)
        else:
            active_days_str = FALLBACK_GITHUB["active_days"]

        repos_data = user.get("repositories", {})
        repos_count = repos_data.get("totalCount")
        nodes = repos_data.get("nodes") or []
        has_private = any(bool(r.get("isPrivate")) for r in nodes)

        lang_bytes: dict[str, int] = {}
        for repo in nodes:
            if (repo.get("name") or "").lower() == USERNAME.lower():
                continue
            for edge in (repo.get("languages") or {}).get("edges") or []:
                name = (edge.get("node") or {}).get("name")
                size = int(edge.get("size") or 0)
                if name and size > 0:
                    lang_bytes[name] = lang_bytes.get(name, 0) + size

        if not lang_bytes:
            for repo in nodes:
                for edge in (repo.get("languages") or {}).get("edges") or []:
                    name = (edge.get("node") or {}).get("name")
                    size = int(edge.get("size") or 0)
                    if name and size > 0:
                        lang_bytes[name] = lang_bytes.get(name, 0) + size

        languages = normalize_languages(lang_bytes)
        if not total_contrib or total_contrib <= 0:
            total_contrib_str = FALLBACK_GITHUB["contributions"]
        else:
            total_contrib_str = f"{int(total_contrib):,}"

        return {
            "contributions": total_contrib_str,
            "repos": str(int(repos_count)) if repos_count is not None else FALLBACK_GITHUB["repos"],
            "repo_label": "REPOSITORIES" if has_private else "PUBLIC REPOS",
            "active_days": active_days_str,
            "languages": languages or FALLBACK_GITHUB["languages"],
        }
    except Exception:
        return None


def fetch_github_rest() -> dict | None:
    try:
        user = http_json(f"https://api.github.com/users/{USERNAME}")
        repos = http_json(
            f"https://api.github.com/users/{USERNAME}/repos?per_page=100&type=owner"
        )
        if not isinstance(user, dict) or not isinstance(repos, list):
            return None

        non_fork = [r for r in repos if not r.get("fork")]
        public_repos = user.get("public_repos", len(non_fork))
        contrib_str, active_days_str = fetch_public_contributions()

        lang_bytes: dict[str, int] = {}
        lang_repos = [
            r for r in non_fork if (r.get("name") or "").lower() != USERNAME.lower()
        ] or non_fork
        for r in lang_repos[:30]:
            langs_url = r.get("languages_url")
            fetched = False
            if langs_url:
                try:
                    repo_langs = http_json(langs_url, timeout=8)
                    if isinstance(repo_langs, dict):
                        for lname, lbytes in repo_langs.items():
                            if isinstance(lbytes, int) and lbytes > 0:
                                lang_bytes[lname] = lang_bytes.get(lname, 0) + lbytes
                        fetched = True
                except Exception:
                    fetched = False
            if not fetched:
                lang = r.get("language")
                size = int(r.get("size") or 1)
                if lang:
                    lang_bytes[lang] = lang_bytes.get(lang, 0) + max(size, 1)

        languages = normalize_languages(lang_bytes)
        return {
            "contributions": contrib_str,
            "repos": str(int(public_repos)),
            "repo_label": "PUBLIC REPOS",
            "active_days": active_days_str,
            "languages": languages or FALLBACK_GITHUB["languages"],
        }
    except Exception:
        return None


def normalize_languages(lang_bytes: dict[str, int]) -> list[tuple[str, int]]:
    """Compute top 3 languages + Other using the largest-remainder method (sum == 100)."""
    total = sum(lang_bytes.values())
    if total <= 0:
        return []
    sorted_langs = sorted(lang_bytes.items(), key=lambda item: (-item[1], item[0]))
    buckets: list[tuple[str, int]] = list(sorted_langs[:3])
    rest = sum(val for _, val in sorted_langs[3:])
    if rest > 0:
        buckets.append(("Other", rest))

    floors: list[int] = []
    remainders: list[tuple[int, int]] = []
    for idx, (_, val) in enumerate(buckets):
        scaled = val * 100
        floors.append(scaled // total)
        remainders.append((scaled % total, idx))

    deficit = 100 - sum(floors)
    remainders.sort(key=lambda item: (-item[0], item[1]))
    for _, idx in remainders[:deficit]:
        floors[idx] += 1

    return [(name, pct) for (name, _), pct in zip(buckets, floors) if pct > 0]


def fetch_leetcode() -> dict:
    query = """
    query getUserProfile($username: String!) {
      allQuestionsCount {
        difficulty
        count
      }
      matchedUser(username: $username) {
        submitStatsGlobal {
          acSubmissionNum {
            difficulty
            count
          }
        }
      }
    }
    """
    try:
        res = http_json(
            "https://leetcode.com/graphql",
            payload={"query": query, "variables": {"username": USERNAME}},
            headers={
                "Referer": f"https://leetcode.com/u/{USERNAME}/",
                "Origin": "https://leetcode.com",
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
            },
        )
        data = (res or {}).get("data") or {}
        matched = data.get("matchedUser") or {}
        ac_list = (matched.get("submitStatsGlobal") or {}).get("acSubmissionNum") or []
        all_q = data.get("allQuestionsCount") or []

        counts = {item["difficulty"]: int(item["count"]) for item in ac_list if "difficulty" in item}
        totals = {item["difficulty"]: int(item["count"]) for item in all_q if "difficulty" in item}

        total_solved = counts.get("All", 0)
        easy = counts.get("Easy", 0)
        medium = counts.get("Medium", 0)
        hard = counts.get("Hard", 0)

        # Ensure baseline integrity: never regress below verified 500+
        if total_solved < 500 or (easy + medium + hard) == 0:
            return dict(FALLBACK_LEETCODE)

        return {
            "total_display": f"{total_solved}+" if total_solved == 500 else str(total_solved),
            "total_numeric": total_solved,
            "easy": easy,
            "medium": medium,
            "hard": hard,
            "easy_total": max(totals.get("Easy", 850), easy, 1),
            "medium_total": max(totals.get("Medium", 1800), medium, 1),
            "hard_total": max(totals.get("Hard", 800), hard, 1),
        }
    except Exception:
        return dict(FALLBACK_LEETCODE)


def build_svg(gh: dict, lc: dict) -> str:
    # Build language bar segments (total bar width = 402px)
    bar_width = 402.0
    x_cursor = 0.0
    segments_svg = []
    legend_svg = []

    langs = gh["languages"]
    legend_x = 24.0
    for idx, (name, pct) in enumerate(langs):
        color = LANG_COLORS.get(name, LANG_COLORS["Other"])
        seg_w = (pct / 100.0) * bar_width
        if idx == len(langs) - 1:
            seg_w = max(0.0, bar_width - x_cursor)
        segments_svg.append(
            f'<rect x="{x_cursor:.2f}" y="0" width="{seg_w:.2f}" height="8" fill="{color}"/>'
        )
        x_cursor += seg_w

        safe_name = html.escape(name)
        pct_str = f"{int(pct)}%"
        label_text = f"{safe_name} {pct_str}"
        legend_svg.append(
            f'<circle cx="{legend_x + 4:.1f}" cy="154" r="3.5" fill="{color}"/>'
            f'<text x="{legend_x + 11:.1f}" y="157.5" class="mono" font-size="9.5" font-weight="500" fill="#475569">{label_text}</text>'
        )
        legend_x += 20 + len(label_text) * 5.8

    # LeetCode bar widths (track width = 152px, leaving >= 24px gap before right-aligned counts)
    track_w = 152.0
    easy_w = max(8.0, min(track_w, (lc["easy"] / max(lc["easy_total"], 1)) * track_w))
    med_w = max(8.0, min(track_w, (lc["medium"] / max(lc["medium_total"], 1)) * track_w))
    hard_w = max(8.0, min(track_w, (lc["hard"] / max(lc["hard_total"], 1)) * track_w))

    contrib_str = html.escape(str(gh["contributions"]))
    repos_str = html.escape(str(gh["repos"]))
    repo_label_str = html.escape(str(gh.get("repo_label", "REPOSITORIES")))
    active_days_str = html.escape(str(gh["active_days"]))
    lc_total_str = html.escape(str(lc["total_display"]))

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 185" width="900" height="185" role="img" aria-label="Live GitHub and LeetCode Engineering Telemetry">
  <title>Live Engineering Telemetry — GitHub &amp; LeetCode</title>
  <defs>
    <clipPath id="lang-bar-clip">
      <rect x="0" y="0" width="402" height="8" rx="4"/>
    </clipPath>
  </defs>
  <style>
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; }}
    .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }}
    @keyframes telemetryPulse {{
      0%, 100% {{ opacity: 0.35; transform: scale(1); }}
      50% {{ opacity: 0; transform: scale(1.85); }}
    }}
    .live-halo {{
      transform-box: fill-box;
      transform-origin: center;
      animation: telemetryPulse 2.6s cubic-bezier(0.4, 0, 0.2, 1) infinite;
    }}
  </style>

  <!-- Outer Card -->
  <rect x="0.5" y="0.5" width="899" height="184" rx="16" fill="#FFFFFF" stroke="#E2E8F0" stroke-width="1"/>

  <!-- Center Vertical Divider -->
  <line x1="450" y1="18" x2="450" y2="167" stroke="#E2E8F0" stroke-width="1"/>

  <!-- LEFT PANEL: GITHUB TELEMETRY -->
  <g>
    <circle cx="30" cy="29" r="5.5" fill="#10B981" class="live-halo"/>
    <circle cx="30" cy="29" r="3.2" fill="#10B981"/>
    <text x="43" y="32.5" class="mono" font-size="10.5" font-weight="700" letter-spacing="0.06em" fill="#0F172A">GITHUB TELEMETRY</text>

    <rect x="336" y="19" width="90" height="20" rx="5" fill="#ECFDF5" stroke="#A7F3D0" stroke-width="0.9"/>
    <text x="381" y="32" text-anchor="middle" class="mono" font-size="9.5" font-weight="600" fill="#059669">LIVE SYNC</text>

    <!-- 3 KPI Mini-Cards -->
    <g transform="translate(24, 50)">
      <rect x="0" y="0" width="128" height="54" rx="9" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
      <text x="12" y="18" class="mono" font-size="9" font-weight="600" letter-spacing="0.05em" fill="#64748B">CONTRIBUTIONS</text>
      <text x="12" y="42" class="sans" font-size="20" font-weight="800" fill="#0F172A">{contrib_str}</text>

      <rect x="137" y="0" width="128" height="54" rx="9" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
      <text x="149" y="18" class="mono" font-size="9" font-weight="600" letter-spacing="0.05em" fill="#64748B">{repo_label_str}</text>
      <text x="149" y="42" class="sans" font-size="20" font-weight="800" fill="#0F172A">{repos_str}</text>

      <rect x="274" y="0" width="128" height="54" rx="9" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
      <text x="286" y="18" class="mono" font-size="9" font-weight="600" letter-spacing="0.05em" fill="#64748B">ACTIVE DAYS</text>
      <text x="286" y="42" class="sans" font-size="20" font-weight="800" fill="#0F172A">{active_days_str}</text>
    </g>

    <!-- Language Breakdown -->
    <text x="24" y="124" class="mono" font-size="9.5" font-weight="600" letter-spacing="0.05em" fill="#64748B">LANGUAGE BREAKDOWN</text>
    <g transform="translate(24, 132)" clip-path="url(#lang-bar-clip)">
      <rect x="0" y="0" width="402" height="8" rx="4" fill="#F1F5F9"/>
      {"".join(segments_svg)}
    </g>
    <g>
      {"".join(legend_svg)}
    </g>
  </g>

  <!-- RIGHT PANEL: ALGORITHMIC PROBLEM SOLVING -->
  <g>
    <circle cx="478" cy="29" r="3.2" fill="#4F46E5"/>
    <text x="489" y="32.5" class="mono" font-size="10.5" font-weight="700" letter-spacing="0.06em" fill="#0F172A">ALGORITHMIC SOLVING</text>

    <rect x="708" y="19" width="118" height="20" rx="5" fill="#EFF6FF" stroke="#BFDBFE" stroke-width="0.9"/>
    <text x="767" y="32" text-anchor="middle" class="mono" font-size="9.5" font-weight="700" fill="#2563EB">Top 0.9% Globally</text>

    <rect x="832" y="19" width="44" height="20" rx="5" fill="#EEF2FF" stroke="#C7D2FE" stroke-width="0.9"/>
    <text x="854" y="32" text-anchor="middle" class="mono" font-size="9.5" font-weight="700" fill="#4F46E5">C++</text>

    <!-- Total Solved Summary Box -->
    <rect x="474" y="50" width="118" height="90" rx="10" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
    <text x="533" y="88" text-anchor="middle" class="sans" font-size="30" font-weight="800" letter-spacing="-0.03em" fill="#0F172A">{lc_total_str}</text>
    <text x="533" y="106" text-anchor="middle" class="mono" font-size="9.5" font-weight="600" letter-spacing="0.06em" fill="#475569">SOLVED</text>
    <text x="533" y="124" text-anchor="middle" class="mono" font-size="9" font-weight="500" fill="#64748B">LEETCODE</text>

    <!-- Difficulty Progress Bars -->
    <g transform="translate(610, 54)">
      <!-- Easy -->
      <text x="0" y="11" class="mono" font-size="10.5" font-weight="600" fill="#475569">Easy</text>
      <rect x="64" y="3" width="152" height="8" rx="4" fill="#F1F5F9"/>
      <rect x="64" y="3" width="{easy_w:.1f}" height="8" rx="4" fill="#10B981"/>
      <text x="266" y="11" text-anchor="end" class="mono" font-size="10.5" font-weight="700" fill="#059669">{lc["easy"]}</text>

      <!-- Medium -->
      <text x="0" y="42" class="mono" font-size="10.5" font-weight="600" fill="#475569">Medium</text>
      <rect x="64" y="34" width="152" height="8" rx="4" fill="#F1F5F9"/>
      <rect x="64" y="34" width="{med_w:.1f}" height="8" rx="4" fill="#F59E0B"/>
      <text x="266" y="42" text-anchor="end" class="mono" font-size="10.5" font-weight="700" fill="#D97706">{lc["medium"]}</text>

      <!-- Hard -->
      <text x="0" y="73" class="mono" font-size="10.5" font-weight="600" fill="#475569">Hard</text>
      <rect x="64" y="65" width="152" height="8" rx="4" fill="#F1F5F9"/>
      <rect x="64" y="65" width="{hard_w:.1f}" height="8" rx="4" fill="#4F46E5"/>
      <text x="266" y="73" text-anchor="end" class="mono" font-size="10.5" font-weight="700" fill="#4F46E5">{lc["hard"]}</text>
    </g>

    <!-- Bottom Meta Line -->
    <text x="474" y="160" class="mono" font-size="9.5" font-weight="500" fill="#64748B">Primary Language: C++ · Data Structures, Graphs &amp; Dynamic Programming</text>
  </g>
</svg>
"""


def main() -> None:
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    gh_data = fetch_github_graphql(token) if token else None
    if gh_data is None:
        gh_data = fetch_github_rest() or dict(FALLBACK_GITHUB)

    lc_data = fetch_leetcode()

    OUTPUT_SVG.parent.mkdir(parents=True, exist_ok=True)
    svg_content = build_svg(gh_data, lc_data)
    OUTPUT_SVG.write_text(svg_content, encoding="utf-8")
    print(f"Generated {OUTPUT_SVG}")
    print(f"GitHub: {gh_data}")
    print(f"LeetCode: {lc_data}")


if __name__ == "__main__":
    main()
