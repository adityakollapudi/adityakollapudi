"""Generate the profile cards from GitHub, without external badge services."""
import argparse
import json
import os
from collections import Counter
from datetime import date, timedelta
from html import escape
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

API = "https://api.github.com"
QUERY = """
query($login: String!) {
  user(login: $login) {
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays { date contributionCount contributionLevel }
        }
      }
    }
  }
}
"""
LEVELS = ["NONE", "FIRST_QUARTILE", "SECOND_QUARTILE", "THIRD_QUARTILE", "FOURTH_QUARTILE"]
THEMES = {
    "dark": {"bg": "#0A101F", "fg": "#F8FAFC", "muted": "#94A3B8", "border": "#30363d",
             "accent": "#22D3EE", "palette": ["#ebedf0", "#9be9a8", "#40c463", "#30a14e", "#216e39"]},
    "light": {"bg": "#FFFFFF", "fg": "#0F172A", "muted": "#475569", "border": "#d0d7de",
              "accent": "#067A92", "palette": ["#ebedf0", "#9be9a8", "#40c463", "#30a14e", "#216e39"]},
}
# GitHub's selected appearance can differ from the browser/OS color scheme.
# Give both dashboard panels a fixed palette that matches the profile banner.
CARD_THEME = {**THEMES["dark"], "bg": "#0B1220", "border": "#263448",
              "fg": "#F1F5F9", "muted": "#A8B6C9", "accent": "#22D3EE"}


def request(path, token, payload=None):
    body = json.dumps(payload).encode() if payload is not None else None
    req = Request(API + path, data=body, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "User-Agent": "profile-contribution-cards",
        "Content-Type": "application/json",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    with urlopen(req, timeout=30) as response:
        return json.load(response)


def fetch_calendar(username, token):
    result = request("/graphql", token, {"query": QUERY, "variables": {"login": username}})
    if result.get("errors") or not result.get("data", {}).get("user"):
        raise RuntimeError("GitHub could not return the contribution calendar")
    return result["data"]["user"]["contributionsCollection"]["contributionCalendar"]


def normalize(calendar):
    days = sorted(
        (date.fromisoformat(d["date"]), d["contributionCount"], LEVELS.index(d["contributionLevel"]))
        for week in calendar["weeks"] for d in week["contributionDays"]
    )
    if not days or any(n < 0 or (n == 0) != (level == 0) for _, n, level in days):
        raise ValueError("Invalid contribution calendar")
    for previous, following in zip(days, days[1:]):
        if following[0] - previous[0] != timedelta(days=1):
            raise ValueError("Missing or duplicated contribution day")
    if sum(n for _, n, _ in days) != calendar["totalContributions"]:
        raise ValueError("Contribution total does not match calendar cells")
    return days


def streaks(days):
    current, _, longest, _ = streak_details(days)
    return current, longest


def streak_details(days):
    longest = running = 0
    longest_range = None
    for i, (day, count, _) in enumerate(days):
        running = running + 1 if count else 0
        if running > longest:
            longest = running
            longest_range = (days[i - running + 1][0], day)
    # An empty latest day does not break yesterday's streak until that day ends.
    current = 0
    active_days = days[:-1] if days[-1][1] == 0 else days
    for _, count, _ in reversed(active_days):
        if not count:
            break
        current += 1
    current_range = (active_days[-current][0], active_days[-1][0]) if current else None
    return current, current_range, longest, longest_range


def label(x, y, value, color, size=14, anchor="start", weight="400"):
    return (f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" '
            f'font-weight="{weight}" text-anchor="{anchor}">{escape(str(value))}</text>')


def rect(x, y, w, h, color, radius=3):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{color}"/>'


def svg(parts, theme, height, description, framed=True):
    background = (f'<rect x="1" y="1" width="1058" height="{height-2}" rx="12" '
                  f'fill="{theme["bg"]}" stroke="{theme["border"]}"/>') if framed else ''
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1060 '
            f'{height}" width="1060" height="{height}" role="img" '
            f'aria-label="{escape(description, quote=True)}">'
            f'<title>{escape(description)}</title>' + background +
            '<g font-family="Segoe UI, Arial, sans-serif">' + "".join(parts) + '</g></svg>\n')


def date_span(bounds):
    if not bounds:
        return "No active streak"
    first, last = bounds
    if first == last:
        return first.strftime("%b %d")
    return f"{first:%b %d} - {last:%b %d}"


def draw_streak_card(calendar, days, theme):
    current, current_range, longest, longest_range = streak_details(days)
    total = calendar["totalContributions"]
    first, last = days[0][0], days[-1][0]
    period = f"{first:%b %d, %Y} – {last:%b %d, %Y}"
    p = [rect(0, 0, 1060, 166, theme["bg"], 5),
         '<path d="M353 17V149 M707 17V149" stroke="#22D3EE" stroke-width="1" opacity="0.8"/>',
         label(176, 67, f"{total:,}", theme["fg"], 27, "middle", "700"),
         label(176, 101, "Total Contributions", theme["muted"], 13, "middle"),
         label(176, 127, period, theme["muted"], 11, "middle"),
         '<circle cx="530" cy="58" r="36" fill="none" stroke="#A78BFA" stroke-width="4" stroke-dasharray="208 19" transform="rotate(-80 530 58)"/>',
         '<path d="M530 12c-4 7 3 8 1 12-2 4-7 2-7-3-5 5-3 12 3 14 7 3 15-3 12-10-2 4-5 4-5 1 0-5-2-9-4-14Z" fill="#10B981" stroke="' + theme["bg"] + '" stroke-width="1.5"/>',
         label(530, 67, current, theme["fg"], 27, "middle", "700"),
         label(530, 119, "Current Streak", theme["accent"], 13, "middle", "700"),
         label(530, 141, date_span(current_range), theme["muted"], 11, "middle"),
         label(884, 67, longest, theme["fg"], 27, "middle", "700"),
         label(884, 101, "Longest Streak", theme["muted"], 13, "middle"),
         label(884, 127, date_span(longest_range), theme["muted"], 11, "middle")]
    return svg(p, theme, 166, f"{total} contributions, {period}; current streak {current} days; longest streak {longest} days", framed=False)


def snake_overlay(empty, x0, y0, step, cell):
    # Find the longest uninterrupted row of zero-contribution dates. The
    # decorative snake never covers a contribution or an out-of-range day.
    best = []
    for row in range(7):
        for col in sorted(c for c, r in empty if r == row):
            if (col - 1, row) in empty:
                continue
            run = []
            while (col, row) in empty:
                run.append((col, row))
                col += 1
            if len(run) > len(best):
                best = run
    if len(best) < 5:
        return ''
    movement = list(range(len(best) - 3))
    movement += movement[-2:0:-1]
    parts = ['<g class="decorative-snake" aria-hidden="true" pointer-events="none">',
             '<style>@media (prefers-reduced-motion: reduce){.decorative-snake{display:none}}</style>']
    for index, color in enumerate(['#C084FC', '#A855F7', '#9D25A8', '#800080']):
        positions = [best[start + index] for start in movement]
        values = ';'.join(f'{x0+c*step} {y0+r*step}' for c, r in positions)
        c, r = positions[0]
        parts.append(f'<g transform="translate({x0+c*step} {y0+r*step})">'
                     f'<animateTransform attributeName="transform" type="translate" values="{values}" '
                     f'calcMode="discrete" dur="{max(3, len(movement)*0.24):.2f}s" repeatCount="indefinite"/>'
                     + rect(0, 0, cell, cell, color, 3) + '</g>')
    parts.append('</g>')
    return ''.join(parts)


def draw_calendar(calendar, days, theme):
    total = calendar["totalContributions"]
    first, last = days[0][0], days[-1][0]
    p = []
    start = first - timedelta(days=(first.weekday() + 1) % 7)
    cols = (last - start).days // 7 + 1
    step = min(19, 1010 // cols)
    cell = step - 4
    x0, y0 = (1060 - (cols * step - 4)) // 2, 23
    last_month = None
    last_month_col = -3
    empty = set()
    for day, count, level in days:
        offset = (day - start).days
        col, row = divmod(offset, 7)
        month = (day.year, day.month)
        if month != last_month and col - last_month_col >= 3:
            p.append(label(x0 + col * step, y0 - 8, day.strftime("%b"), theme["muted"], 11))
            last_month, last_month_col = month, col
        cell_svg = rect(x0 + col * step, y0 + row * step, cell, cell, theme["palette"][level])
        title = f"{day.isoformat()}: {count} contribution{'s' if count != 1 else ''}"
        p.append(cell_svg.replace("/>", f"><title>{title}</title></rect>"))
        if count == 0:
            empty.add((col, row))
    p.append(snake_overlay(empty, x0, y0, step, cell))
    return svg(p, theme, y0 + 7 * step + 4,
               f"{total} contributions, {first.isoformat()} to {last.isoformat()}", framed=False)


def fetch_public_stats(username, token):
    repos = []
    page = 1
    while True:
        chunk = request(f"/users/{quote(username)}/repos?type=owner&per_page=100&page={page}", token)
        repos.extend(r for r in chunk if not r["fork"] and not r["private"])
        if len(chunk) < 100:
            break
        page += 1
    languages = Counter()
    for repo in repos:
        path = f'/repos/{quote(username)}/{quote(repo["name"])}/languages'
        languages.update(request(path, token))
    return len(repos), sum(r["stargazers_count"] for r in repos), languages


def draw_public_stats(stats, theme):
    repos, stars, languages = stats
    p = [label(28, 37, "GitHub Stats", theme["accent"], 20, weight="700"),
         label(28, 79, "Public original repositories", theme["muted"], 15),
         label(460, 79, repos, theme["fg"], 19, "end", "700"),
         label(28, 117, "Stars earned", theme["muted"], 15),
         label(460, 117, stars, theme["fg"], 19, "end", "700"),
         label(553, 37, "Top Languages", theme["accent"], 20, weight="700"),
         label(553, 61, "Public original repositories · code bytes", theme["muted"], 12)]
    total = sum(languages.values())
    colors = ["#22D3EE", "#A78BFA", "#10B981", "#F59E0B", "#F472B6", "#60A5FA", "#A3E635", "#94A3B8"]
    ranked = languages.most_common(7)
    other = total - sum(n for _, n in ranked)
    if other:
        ranked.append(("Other", other))
    if total:
        x = 553
        for i, (_, n) in enumerate(ranked):
            width = 473 * n / total
            p.append(rect(round(x, 2), 76, round(width, 2), 12, colors[i], 0))
            x += width
        for i, (name, n) in enumerate(ranked):
            x, y = 553 + (i % 2) * 242, 112 + (i // 2) * 22
            p += [rect(x, y - 10, 9, 9, colors[i]),
                  label(x + 15, y, name[:22], theme["fg"], 12),
                  label(x + 225, y, f"{100 * n / total:.1f}%", theme["muted"], 12, "end")]
    else:
        p.append(label(553, 99, "No language data available", theme["muted"], 14))
    return svg(p, theme, 197, "Public repository statistics and top languages")


def draw_dashboard(calendar, days, stats, theme):
    """One atomic image: streak, stats, and heatmap in the original order."""
    cards = [draw_streak_card(calendar, days, CARD_THEME),
             draw_public_stats(stats, CARD_THEME), draw_calendar(calendar, days, theme)]
    import xml.etree.ElementTree as ET
    offset = 0
    parts = []
    for card in cards:
        height = int(ET.fromstring(card).attrib['height'])
        parts.append(card.replace('<svg ', f'<svg x="0" y="{offset}" ', 1))
        offset += height + 13
    total = calendar['totalContributions']
    return svg(parts, theme, offset - 13,
               f"GitHub profile dashboard: {total} contributions in the displayed period", framed=False)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--user", required=True)
    parser.add_argument("--out", type=Path, default=Path("dist"))
    args = parser.parse_args()
    token = os.environ["GITHUB_TOKEN"]
    calendar = fetch_calendar(args.user, token)
    days = normalize(calendar)
    stats = fetch_public_stats(args.user, token)
    args.out.mkdir(parents=True, exist_ok=True)
    for name, theme in THEMES.items():
        (args.out / f"contribution-calendar-{name}.svg").write_text(draw_dashboard(calendar, days, stats, theme), encoding="utf-8")
        (args.out / f"profile-stats-{name}.svg").write_text(draw_public_stats(stats, CARD_THEME), encoding="utf-8")
    print(f"Verified {calendar['totalContributions']} contributions across {len(days)} calendar days ({days[0][0]} to {days[-1][0]})")


if __name__ == "__main__":
    main()
