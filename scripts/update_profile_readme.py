#!/usr/bin/env python3
"""Refresh repository language analytics and the latest-activity featured project card."""
import json
import html
import math
import os
import re
import urllib.error
import urllib.request
from datetime import datetime

OWNER = "ns-matrix"
README = "README.md"
API = "https://api.github.com"
TOKEN = os.environ.get("GITHUB_TOKEN", "")
HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "ns-matrix-profile-readme-refresh",
}
if TOKEN:
    HEADERS["Authorization"] = f"Bearer {TOKEN}"


def api_json(url):
    request = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(request, timeout=25) as response:
        return json.loads(response.read().decode("utf-8"))


def get_repos():
    repos = api_json(f"{API}/users/{OWNER}/repos?per_page=100&sort=updated&type=owner")
    return [
        repo for repo in repos
        if repo.get("name") != OWNER
        and not repo.get("private", False)
        and not repo.get("fork", False)
        and not repo.get("archived", False)
    ]


def safe(value):
    return str(value or "").replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip()


def parsed_date(value):
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).strftime("%Y-%m-%d")
    except (ValueError, TypeError, AttributeError):
        return "—"


def repo_activity_date(repo):
    # GitHub pushed_at is used to avoid modified metadata distorting recent work.
    return repo.get("pushed_at") or repo.get("created_at") or repo.get("updated_at") or ""


def repo_icon(repo):
    """Prefer a project's own logo when available; otherwise use a shared pixel mark."""
    name = repo.get("name", "")
    branch = repo.get("default_branch") or "main"
    if name == "nx-tools":
        return f"https://raw.githubusercontent.com/{OWNER}/nx-tools/{branch}/assets/nx-pixel.svg"
    return f"https://raw.githubusercontent.com/{OWNER}/{OWNER}/main/assets/nx-pixel.svg"


def recent_repositories(repos):
    """The latest five distinct, eligible public repositories sorted by push activity."""
    selection = sorted(repos, key=repo_activity_date, reverse=True)[:5]
    if not selection:
        return "_No eligible public repositories were returned by GitHub._"
    entries = []
    for repo in selection:
        name = repo.get("name", "Repository")
        url = repo.get("html_url") or f"https://github.com/{OWNER}/{name}"
        desc = str(repo.get("description") or "Explore the source code and recent updates.")
        desc = re.sub(r"\s+", " ", desc).strip()[:180]
        language = repo.get("language") or "Code"
        last = parsed_date(repo_activity_date(repo))
        img = repo_icon(repo)
        entries.append(
            '<tr>'
            f'<td width="66" valign="middle"><a href="{html.escape(url, quote=True)}"><img src="{html.escape(img, quote=True)}" width="44" height="44" alt="{html.escape(name, quote=True)} icon" /></a></td>'
            '<td valign="middle">'
            f'<b><a href="{html.escape(url, quote=True)}">{html.escape(name)}</a></b><br/>'
            f'<sub>{html.escape(desc)}</sub><br/>'
            f'<sub>{html.escape(language)} &nbsp; · &nbsp; Last push {last}</sub>'
            '</td></tr>'
        )
    return '<table width="100%">' + "\n".join(entries) + '</table>'

def repo_readme_details(repo):
    """Extract a short summary and feature bullets from the repository's README."""
    branch = repo.get("default_branch") or "main"
    url = f"https://raw.githubusercontent.com/{OWNER}/{repo['name']}/{branch}/README.md"
    try:
        request = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(request, timeout=20) as response:
            content = response.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError):
        return "", []

    # Prefer a concise bold tagline or a short description paragraph.
    tagline = re.search(r"<strong>(.*?)</strong>", content, re.I | re.S)
    summary = ""
    if tagline:
        summary = re.sub(r"<[^>]+>", " ", tagline.group(1))
        summary = html.unescape(re.sub(r"\s+", " ", summary)).strip()
    if not summary:
        paragraphs = re.findall(r"<p[^>]*>(.*?)</p>", content, re.I | re.S)
        for paragraph in paragraphs:
            plain = html.unescape(re.sub(r"<[^>]+>", " ", paragraph))
            plain = re.sub(r"\s+", " ", plain).strip()
            if len(plain) > 35 and not plain.lower().startswith(("project website", "source code", "report an issue")):
                summary = plain
                break
    if not summary:
        paragraphs = re.findall(r"(?m)^(?!#|>|\[|\s*$)(.{36,})$", content)
        if paragraphs:
            summary = re.sub(r"\s+", " ", paragraphs[0]).strip()

    # Pull concise feature bullets from a conventional "What it does" section.
    features = []
    match = re.search(
        r"(?is)^##\s+what it does\s*$([\s\S]*?)(?=^##\s+|\Z)",
        content,
        re.M,
    )
    if match:
        for line in match.group(1).splitlines():
            item = re.match(r"\s*[-*]\s+(.+)", line)
            if item:
                feature = html.unescape(re.sub(r"<[^>]+>", "", item.group(1))).strip()
                if feature:
                    features.append(re.sub(r"\s+", " ", feature))
            if len(features) >= 3:
                break
    return summary, features


def get_latest_activity_project(repos):
    """Feature the public repository with the most recent pushed commit."""
    eligible = [
        repo for repo in repos
        if repo.get("name") != OWNER
        and not repo.get("private", False)
        and not repo.get("fork", False)
        and not repo.get("archived", False)
    ]
    if not eligible:
        return "_No public repositories were returned by GitHub._"

    # pushed_at tracks the latest push/commit; created_at must not determine the feature.
    latest = max(eligible, key=repo_activity_date)
    name = safe(latest.get("name"))
    readme_summary, features = repo_readme_details(latest)
    description = safe(
        latest.get("description")
        or readme_summary
        or "Open the repository to explore its current code and implementation."
    )
    url = latest.get("html_url", f"https://github.com/{OWNER}/{latest['name']}")
    language = safe(latest.get("language") or "Not detected")
    created = parsed_date(latest.get("created_at"))
    last_push = parsed_date(latest.get("pushed_at"))

    commit_subject = ""
    commit_url = url
    commit_date = last_push
    try:
        commits = api_json(
            f"{API}/repos/{OWNER}/{latest['name']}/commits?per_page=1"
        )
        if commits:
            commit = commits[0]
            commit_data = commit.get("commit", {})
            commit_subject = safe(
                (commit_data.get("message") or "").splitlines()[0]
            )
            commit_url = commit.get("html_url") or url
            commit_date = parsed_date(
                commit_data.get("committer", {}).get("date")
                or commit_data.get("author", {}).get("date")
                or latest.get("pushed_at")
            )
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, IndexError, KeyError):
        pass

    feature_html = ""
    if features:
        feature_html = (
            '<div align="center"><ul style="display:inline-block;text-align:left;">'
            + "".join(f"<li>{html.escape(feature)}</li>" for feature in features)
            + "</ul></div>"
        )

    commit_html = ""
    if commit_subject:
        commit_html = (
            f'<p><b>LATEST COMMIT</b><br/>'
            f'<a href="{commit_url}">{html.escape(commit_subject)}</a></p>'
        )

    logo_url = (
        repo_icon(latest)
    )
    return "\n".join([
        '<table width="100%" border="0" cellpadding="0" cellspacing="0" bgcolor="#101B29">',
        '<tr><td bgcolor="#78E4DF" height="4"></td></tr>',
        '<tr><td align="center" style="padding:26px 18px;">',
        f'<a href="{url}"><img src="{logo_url}" width="112" alt="NX Matrix logo" /></a>',
        '<p align="center"><sub>✦ &nbsp; NX MATRIX / FEATURED BUILD &nbsp; · &nbsp; LATEST COMMIT · PUBLIC REPOSITORY</sub></p>',
        f'<h2 align="center"><a href="{url}">🚀 {html.escape(name)}</a></h2>',
        f'<p align="center">{html.escape(description)}</p>',
        feature_html,
        '<hr/>',
        f'<p align="center"><b>LANGUAGE</b> &nbsp; {html.escape(language)}'
        f' &nbsp;&nbsp; <b>CREATED</b> &nbsp; {created}'
        f' &nbsp;&nbsp; <b>LAST COMMIT</b> &nbsp; {commit_date}</p>',
        f'<div align="center">{commit_html}</div>' if commit_html else "",
        f'<p align="center"><a href="{url}">VIEW PROJECT &nbsp; ↗</a></p>',
        '</td></tr>',
        '<tr><td bgcolor="#E65EAA" height="3"></td></tr>',
        '</table>',
    ])

def make_pie_chart_svg(ranked, total_bytes):
    """Generate an SVG pie chart from live GitHub language-byte totals."""
    width, height = 760, 430
    cx, cy, radius = 245, 215, 145
    palette = [
        "#78E4DF", "#66C8C2", "#E65EAA", "#9BB8C8", "#B6D8D5",
        "#A78BFA", "#F2A7CF", "#8CC7C3", "#D5E6E4", "#C4A7D8",
    ]
    def point(angle):
        rad = math.radians(angle - 90)
        return cx + radius * math.cos(rad), cy + radius * math.sin(rad)

    paths = []
    angle = 0.0
    for idx, (language, count) in enumerate(ranked):
        share = count / total_bytes
        sweep = share * 360
        x1, y1 = point(angle)
        x2, y2 = point(angle + sweep)
        if sweep >= 359.999:
            # SVG needs two arcs to draw a full circle.
            xm, ym = point(angle + 180)
            d = f"M {cx} {cy} L {x1:.2f} {y1:.2f} A {radius} {radius} 0 1 1 {xm:.2f} {ym:.2f} A {radius} {radius} 0 1 1 {x1:.2f} {y1:.2f} Z"
        else:
            large = 1 if sweep > 180 else 0
            d = f"M {cx} {cy} L {x1:.2f} {y1:.2f} A {radius} {radius} 0 {large} 1 {x2:.2f} {y2:.2f} Z"
        paths.append(f'<path d="{d}" fill="{palette[idx % len(palette)]}" stroke="#101B29" stroke-width="2"><title>{safe(language)}: {share*100:.1f}%</title></path>')
        angle += sweep

    legend = []
    for idx, (language, count) in enumerate(ranked):
        y = 84 + idx * 31
        pct = count / total_bytes * 100
        legend.append(
            f'<rect x="455" y="{y-13}" width="14" height="14" rx="3" fill="{palette[idx % len(palette)]}"/>'
            f'<text x="480" y="{y}" fill="#E8FFF0" font-size="17">{safe(language)}</text>'
            f'<text x="720" y="{y}" text-anchor="end" fill="#E65EAA" font-size="17" font-weight="600">{pct:.1f}%</text>'
        )
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
        '<rect width="100%" height="100%" rx="18" fill="#101B29"/>'
        '<text x="32" y="38" fill="#78E4DF" font-family="Segoe UI,Arial,sans-serif" font-size="22" font-weight="700">TECH HUB · CODE DISTRIBUTION</text>'
        '<text x="32" y="63" fill="#AFC8C8" font-family="Segoe UI,Arial,sans-serif" font-size="12">Share of detected language bytes</text>'
        + ''.join(paths) + ''.join(legend)
        + '<text x="32" y="405" fill="#9CB7A4" font-family="Segoe UI,Arial,sans-serif" font-size="12">Repository language-byte totals · auto-generated by GitHub Actions</text>'
        + '</svg>'
    )
    return svg.encode("utf-8")


def tech_hub(repos):
    totals = {}
    language_repos = {}
    for repo in repos:
        try:
            languages = api_json(repo["languages_url"])
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError):
            continue
        for language, byte_count in languages.items():
            totals[language] = totals.get(language, 0) + int(byte_count)
            language_repos[language] = language_repos.get(language, 0) + 1

    total_bytes = sum(totals.values())
    if not total_bytes:
        return "_GitHub language statistics are unavailable at the moment._"

    ranked = sorted(totals.items(), key=lambda item: item[1], reverse=True)[:10]
    # Generate a committed SVG asset; the workflow stages it with the README.
    svg_bytes = make_pie_chart_svg(ranked, total_bytes)
    os.makedirs("assets", exist_ok=True)
    with open("assets/tech-hub-pie.svg", "wb") as file:
        file.write(svg_bytes)

    return "\n".join([
        '<div align="center">',
        '<img src="https://raw.githubusercontent.com/ns-matrix/ns-matrix/main/assets/tech-hub-pie.svg" width="100%" alt="Auto-generated pie chart of GitHub language-byte distribution" />',
        '</div>',
    ])


def replace_section(readme, name, body):
    start = f"<!-- AUTO:{name}:START -->"
    end = f"<!-- AUTO:{name}:END -->"
    pattern = re.compile(re.escape(start) + r".*?" + re.escape(end), re.S)
    if not pattern.search(readme):
        raise ValueError(f"Missing README marker pair for {name}")
    return pattern.sub(lambda _: f"{start}\n{body}\n{end}", readme, count=1)


def main():
    repos = get_repos()
    with open(README, "r", encoding="utf-8") as file:
        readme = file.read()

    readme = replace_section(readme, "LATEST_PROJECT", get_latest_activity_project(repos))
    readme = replace_section(readme, "RECENT_REPOS", recent_repositories(repos))
    readme = replace_section(readme, "TECH_HUB", tech_hub(repos))

    with open(README, "w", encoding="utf-8", newline="\n") as file:
        file.write(readme)
    print(f"Updated README from {len(repos)} public non-fork, non-archived repositories.")


if __name__ == "__main__":
    main()
