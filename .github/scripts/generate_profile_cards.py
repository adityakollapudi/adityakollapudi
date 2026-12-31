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
             "accent": "#22D3EE", "palette": ["#161b22", "#0e4429", "#006d32", "#26a641", "#39d353"]},
    "light": {"bg": "#FFFFFF", "fg": "#0F172A", "muted": "#475569", "border": "#d0d7de",
              "accent": "#067A92", "palette": ["#ebedf0", "#9be9a8", "#40c463", "#30a14e", "#216e39"]},
}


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
    longest = running = 0
    for _, count, _ in days:
        running = running + 1 if count else 0
        longest = max(longest, running)
    # An empty latest day does not break yesterday's streak until that day ends.
    current = 0
    for _, count, _ in reversed(days[:-1] if days[-1][1] == 0 else days):
        if not count:
            break
        current += 1
    return current, longest


def label(x, y, value, color, size=14, anchor="start", weight="400"):
    return (f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" '
            f'font-weight="{weight}" text-anchor="{anchor}">{escape(str(value))}</text>')


def rect(x, y, w, h, color, radius=3):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{color}"/>'


def svg(parts, theme, height, description):
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1060 '
            f'{height}" width="1060" height="{height}" role="img" '
            f'aria-label="{escape(description, quote=True)}">'
            f'<title>{escape(description)}</title>'
            f'<rect x="1" y="1" width="1058" height="{height-2}" rx="12" '
            f'fill="{theme["bg"]}" stroke="{theme["border"]}"/>'
            '<g font-family="Segoe UI, Arial, sans-serif">' + "".join(parts) + '</g></svg>\n')


def draw_calendar(calendar, days, theme):
    current, longest = streaks(days)
    total = calendar["totalContributions"]
    first, last = days[0][0], days[-1][0]
    period = f"{first:%b %d, %Y} – {last:%b %d, %Y}"
    p = []
    for x, value, caption in [(180, total, "Contributions"), (530, current, "Current streak (days)"),
                              (880, longest, "Longest streak (days)")]:
        p += [label(x, 43, f"{value:,}", theme["fg"], 29, "middle", "700"),
              label(x, 65, caption, theme["accent"], 13, "middle", "600")]
    p.append(label(530, 91, period + " · GitHub contribution calendar", theme["muted"], 12, "middle"))
    start = first - timedelta(days=(first.weekday() + 1) % 7)
    cols = (last - start).days // 7 + 1
    step = min(18, 954 // cols)
    cell = step - 3
    x0, y0 = 75, 129
    for row, name in [(1, "Mon"), (3, "Wed"), (5, "Fri")]:
        p.append(label(26, y0 + row * step + cell - 2, name, theme["muted"], 12))
    last_month = None
    last_month_col = -3
    for day, count, level in days:
        offset = (day - start).days
        col, row = divmod(offset, 7)
        month = (day.year, day.month)
        if month != last_month and col - last_month_col >= 3:
            p.append(label(x0 + col * step, y0 - 9, day.strftime("%b"), theme["muted"], 12))
            last_month, last_month_col = month, col
        cell_svg = rect(x0 + col * step, y0 + row * step, cell, cell, theme["palette"][level])
        title = f"{day.isoformat()}: {count} contribution{'s' if count != 1 else ''}"
        p.append(cell_svg.replace("/>", f"><title>{title}</title></rect>"))
    legend_y = y0 + 7 * step + 15
    p.append(label(850, legend_y + 11, "Less", theme["muted"], 12, "end"))
    for i, color in enumerate(theme["palette"]):
        p.append(rect(860 + i * 18, legend_y, 14, 14, color))
    p.append(label(955, legend_y + 11, "More", theme["muted"], 12))
    return svg(p, theme, legend_y + 31, f"{total} contributions, {period}; current streak {current} days; longest streak {longest} days")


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
        (args.out / f"contribution-calendar-{name}.svg").write_text(draw_calendar(calendar, days, theme), encoding="utf-8")
        (args.out / f"profile-stats-{name}.svg").write_text(draw_public_stats(stats, theme), encoding="utf-8")
    print(f"Verified {calendar['totalContributions']} contributions across {len(days)} calendar days ({days[0][0]} to {days[-1][0]})")


if __name__ == "__main__":
    main()
