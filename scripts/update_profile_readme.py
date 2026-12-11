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
    repos = []
    page = 1
    while True:
        batch = api_json(f"{API}/users/{OWNER}/repos?per_page=100&sort=updated&type=owner&page={page}")
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1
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



TREE_CACHE = {}
LANGUAGE_CACHE = {}
ICON_FALLBACK = f"https://raw.githubusercontent.com/{OWNER}/{OWNER}/main/assets/nx-pixel.svg"

def repository_tree(repo):
    """Read a repository's tracked file list once per refresh."""
    name = repo.get("name") or ""
    if name in TREE_CACHE:
        return TREE_CACHE[name]
    branch = repo.get("default_branch") or "main"
    try:
        from urllib.parse import quote
        result = api_json(
            f"{API}/repos/{OWNER}/{quote(name, safe='')}/git/trees/{quote(branch, safe='')}?recursive=1"
        )
        paths = [item["path"] for item in result.get("tree", []) if item.get("type") == "blob"]
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, KeyError, ValueError):
        paths = []
    TREE_CACHE[name] = paths
    return paths


README_CACHE = {}

def read_repo_readme(repo):
    from urllib.parse import quote
    name = repo.get("name", "")
    if name not in README_CACHE:
        try:
            import base64
            data = api_json(f"{API}/repos/{OWNER}/{quote(name, safe='')}/readme")
            README_CACHE[name] = (base64.b64decode(data["content"]).decode("utf-8", errors="replace"), data.get("path", "README.md"))
        except (OSError, ValueError, KeyError):
            README_CACHE[name] = ("", "README.md")
    return README_CACHE[name]


def repo_icon(repo):
    """Use a verified logo inside the repository; otherwise use the NX pixel logo."""
    name = repo.get("name") or ""
    branch = repo.get("default_branch") or "main"
    paths = repository_tree(repo)
    from urllib.parse import quote, unquote, urlsplit
    import posixpath
    content, readme_path = read_repo_readme(repo)
    candidates = re.findall(r'<img\b[^>]*\bsrc=["\']([^"\']+)["\']', content, re.I)
    candidates += re.findall(r'!\[[^\]]*\]\(([^\s)]+)\)', content)
    for candidate in candidates:
        parsed = urlsplit(html.unescape(candidate))
        if parsed.scheme or parsed.netloc:
            prefix = f"/{OWNER}/{name}/{branch}/"
            if parsed.netloc != "raw.githubusercontent.com" or not parsed.path.startswith(prefix):
                continue
            path = unquote(parsed.path[len(prefix):])
        else:
            path = posixpath.normpath(posixpath.join(posixpath.dirname(readme_path), unquote(parsed.path)))
        if path in paths and path.lower().endswith((".png", ".svg", ".webp", ".jpg", ".jpeg")) and any(k in path.lower().rsplit("/", 1)[-1] for k in ("logo", "brand", "icon", "pixel")):
            return f"https://raw.githubusercontent.com/{OWNER}/{quote(name, safe='')}/{quote(branch, safe='')}/{quote(path, safe='/')}"
    picks = []
    for path in paths:
        low = path.lower()
        if not low.endswith((".svg", ".png", ".webp", ".jpg", ".jpeg")):
            continue
        if any(t in low for t in (
            "node_modules/", ".github/", "reports/", "test/", "tests/",
            "screenshots/", "examples/", "dist/", "build/", "coverage/",
            "vendor/", "generated/", "sample/", "backup/"
        )):
            continue
        leaf = low.rsplit("/", 1)[-1]
        if low != "assets/nx-pixel.svg" and not any(key in leaf for key in ("logo", "favicon", "fevicon", "app-icon", "app_icon", "brand", "icon")):
            continue
        score = 0
        if low == "assets/nx-pixel.svg": score -= 100
        if low == "assets/logo.png": score += 130
        if low in ("logo.svg", "logo.png", "favicon.svg", "favicon.png"): score += 120
        if leaf.startswith("logo"): score += 70
        if "favicon" in leaf or "fevicon" in leaf: score += 100
        if "logo-light" in leaf: score += 32
        if "logo-dark" in leaf: score += 20
        if path.count("/") <= 2: score += 25
        if low.startswith(("assets/", "public/", "images/", "static/")): score += 15
        if low.endswith(".svg"): score += 7
        if low.endswith(".png"): score += 6
        if low.endswith(".webp"): score += 4
        picks.append((score, path))
    if not picks:
        return ICON_FALLBACK
    from urllib.parse import quote
    path = sorted(picks, key=lambda item: (-item[0], len(item[1]), item[1]))[0][1]
    return f"https://raw.githubusercontent.com/{OWNER}/{quote(name, safe='')}/{quote(branch, safe='')}/{quote(path, safe='/')}"


def recent_repositories(repos):
    """Compact vertical list of five recently pushed public repositories."""
    selected = sorted(repos, key=repo_activity_date, reverse=True)[:5]
    if not selected:
        return '<p align="center">No eligible repositories found.</p>'
    rows = []
    for repo in selected:
        name = str(repo.get("name") or "Repository")
        url = repo.get("html_url") or f"https://github.com/{OWNER}/{name}"
        summary, _ = repo_readme_details(repo)
        description = re.sub(
            r"\s+", " ",
            str(summary or repo.get("description") or "Explore source code and project documentation.")
        ).strip()[:155]
        language = str(repo.get("language") or "Code")
        updated = parsed_date(repo_activity_date(repo))
        icon = repo_icon(repo)
        rows.append(
            '<tr>'
            '<td width="100" align="center" valign="middle">'
            f'<a href="{html.escape(url, quote=True)}">'
            f'<img src="{html.escape(icon, quote=True)}" width="64" alt="{html.escape(name, quote=True)} logo"/></a>'
            '</td>'
            '<td valign="middle" align="center">'
            f'<strong><a href="{html.escape(url, quote=True)}">{html.escape(name)}</a></strong><br/>'
            f'{html.escape(description)}<br/>'
            f'<sub>{html.escape(language)} &nbsp;·&nbsp; Updated {updated}</sub>'
            '</td>'
            '</tr>'
        )
    return '<table align="center" width="92%">\n' + "\n".join(rows) + '\n</table>'


def repo_readme_details(repo):
    """Extract a short summary and feature bullets from the repository's README."""
    content, _ = read_repo_readme(repo)
    if not content:
        return "", []

    # Prefer a Markdown tagline, then HTML tagline or prose.
    markdown_tagline = re.search(r"(?m)^\*\*([^*\n]{12,180})\*\*\s*$", content)
    if markdown_tagline:
        return markdown_tagline.group(1).strip(), []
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
    """Centered project promotion sourced from the newest pushed public repository."""
    eligible = sorted(repos, key=repo_activity_date, reverse=True)
    if not eligible:
        return '<p align="center">No eligible public repositories found.</p>'
    latest = eligible[0]
    name = str(latest.get("name") or "Repository")
    url = latest.get("html_url") or f"https://github.com/{OWNER}/{name}"
    summary, _features = repo_readme_details(latest)
    description = re.sub(
        r"\s+", " ",
        str(summary or latest.get("description") or "Explore the project's source code and updates.")
    ).strip()[:220]
    language = str(latest.get("language") or "Code")
    updated = parsed_date(repo_activity_date(latest))
    logo = repo_icon(latest)
    commit_html = ""
    try:
        commits = api_json(f"{API}/repos/{OWNER}/{name}/commits?per_page=1")
        if commits:
            subject = str((commits[0].get("commit", {}).get("message") or "").splitlines()[0])[:90]
            commit_url = commits[0].get("html_url") or url
            commit_html = (
                f'<p><sub>Latest commit: <a href="{html.escape(commit_url, quote=True)}">'
                f'{html.escape(subject)}</a></sub></p>'
            )
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, KeyError, IndexError):
        pass
    return "\n".join([
        '<div align="center">',
        '<p><sub>✦ NX MATRIX · LATEST PUBLIC BUILD</sub></p>',
        f'<a href="{html.escape(url, quote=True)}">'
        f'<img src="{html.escape(logo, quote=True)}" width="128" alt="{html.escape(name, quote=True)} logo"/></a>',
        f'<h3><a href="{html.escape(url, quote=True)}">{html.escape(name)}</a></h3>',
        f'<p>{html.escape(description)}</p>',
        f'<p><sub>{html.escape(language)} &nbsp;·&nbsp; Last push {updated}</sub></p>',
        commit_html,
        f'<p><a href="{html.escape(url, quote=True)}"><strong>Explore project →</strong></a></p>',
        '</div>',
    ])


def make_pie_chart_svg(ranked, total_bytes):
    """Generate an SVG pie chart from live GitHub language-byte totals."""
    width, height = 760, max(430, 115 + len(ranked) * 31)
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
        + f'<text x="32" y="{height-25}" fill="#9CB7A4" font-family="Segoe UI,Arial,sans-serif" font-size="12">Repository language-byte totals · auto-generated by GitHub Actions</text>'
        + '</svg>'
    )
    return svg.encode("utf-8")



DEFAULT_TOOLKIT = [
    ("Python", "python"), ("JavaScript", "javascript"), ("TypeScript", "typescript"),
    ("Java", "openjdk"), ("React", "react"), ("Node.js", "nodedotjs"),
    ("FastAPI", "fastapi"), ("PostgreSQL", "postgresql"), ("Git", "git"),
    ("Docker", "docker"), ("Ollama", "ollama"), ("Scikit-learn", "scikitlearn"),
]
LANGUAGE_TECH = {
    "Python": ("Python", "python"), "JavaScript": ("JavaScript", "javascript"),
    "TypeScript": ("TypeScript", "typescript"), "Java": ("Java", "openjdk"),
    "C#": ("C#", "dotnet"), "C++": ("C++", "cplusplus"), "C": ("C", "c"),
    "Go": ("Go", "go"), "Rust": ("Rust", "rust"), "Kotlin": ("Kotlin", "kotlin"),
    "Swift": ("Swift", "swift"), "Dart": ("Dart", "dart"),
    "PHP": ("PHP", "php"), "Ruby": ("Ruby", "ruby"),
    "HTML": ("HTML", "html5"), "CSS": ("CSS", "css3"), "Shell": ("Shell", "gnubash"),
    "Jupyter Notebook": ("Jupyter", "jupyter"),
}
PACKAGE_TECH = {
    "react": ("React", "react"), "next": ("Next.js", "nextdotjs"),
    "vite": ("Vite", "vite"), "vue": ("Vue", "vuedotjs"),
    "@angular/core": ("Angular", "angular"), "express": ("Express", "express"),
    "playwright": ("Playwright", "playwright"), "playwright-core": ("Playwright", "playwright"),
    "fastapi": ("FastAPI", "fastapi"), "flask": ("Flask", "flask"),
    "django": ("Django", "django"), "streamlit": ("Streamlit", "streamlit"),
    "pandas": ("Pandas", "pandas"), "numpy": ("NumPy", "numpy"),
    "scikit-learn": ("Scikit-learn", "scikitlearn"),
    "torch": ("PyTorch", "pytorch"), "tensorflow": ("TensorFlow", "tensorflow"),
    "qdrant-client": ("Qdrant", "qdrant"), "@supabase/supabase-js": ("Supabase", "supabase"),
    "supabase": ("Supabase", "supabase"), "prisma": ("Prisma", "prisma"),
    "postgres": ("PostgreSQL", "postgresql"), "psycopg2": ("PostgreSQL", "postgresql"),
    "ollama": ("Ollama", "ollama"),
}


def manifest_packages(repo, path):
    """Read dependency names from tracked public manifests, never arbitrary README claims."""
    import base64
    from urllib.parse import quote
    name = repo.get("name", "")
    branch = repo.get("default_branch") or "main"
    try:
        result = api_json(
            f"{API}/repos/{OWNER}/{quote(name, safe='')}/contents/"
            f"{quote(path, safe='/')}?ref={quote(branch, safe='')}"
        )
        if result.get("encoding") != "base64":
            return set()
        raw = base64.b64decode(result["content"]).decode("utf-8", errors="replace")
        if path.lower().endswith("package.json"):
            obj = json.loads(raw)
            return set(obj.get("dependencies", {})) | set(obj.get("devDependencies", {}))
        if path.lower().endswith("pyproject.toml"):
            return {
                name for name in PACKAGE_TECH
                if re.search(r"(?im)(?<![\w.-])" + re.escape(name) + r"(?=\s*[=<>~;\"'\]])", raw)
            }
        return {
            line.split(";", 1)[0].split("[", 1)[0].split("=", 1)[0].split("<", 1)[0].split(">", 1)[0].strip().lower().replace("_", "-")
            for line in raw.splitlines() if line.strip() and not line.lstrip().startswith(("#", "-", "git+"))
        }
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, ValueError, KeyError, TypeError):
        return set()


def engineering_toolkit(repos):
    """Keep curated core badges and add newly detected repo languages/dependencies."""
    known = {name: logo for name, logo in DEFAULT_TOOLKIT}
    detected = {}
    for repo in repos:
        for language in LANGUAGE_CACHE.get(repo.get("name", ""), {}):
            if language in LANGUAGE_TECH:
                label, logo = LANGUAGE_TECH[language]
                detected[label] = logo
    # Inspect the most active public repositories for additional frameworks.
    for repo in sorted(repos, key=repo_activity_date, reverse=True)[:15]:
        paths = repository_tree(repo)
        manifest_names = [
            path for path in paths
            if path.rsplit("/", 1)[-1].lower() in ("package.json", "requirements.txt", "pyproject.toml")
            and path.count("/") <= 2
            and not any(part in path.lower() for part in ("node_modules/", "dist/", "test/", "examples/"))
        ][:3]
        if any(path.lower().split("/")[-1] in ("dockerfile", "docker-compose.yml", "compose.yml") for path in paths):
            detected["Docker"] = "docker"
        for path in manifest_names:
            for package in manifest_packages(repo, path):
                item = PACKAGE_TECH.get(package.lower().replace("_", "-"))
                if item:
                    label, logo = item
                    detected[label] = logo
    def badge(label, logo):
        from urllib.parse import quote
        return (
            f'<img src="https://img.shields.io/badge/{quote(label, safe="")}-182534?'
            f'style=flat-square&amp;logo={quote(logo, safe="")}&amp;logoColor=A9D9EC" '
            f'alt="{html.escape(label, quote=True)}" />'
        )
    base = " ".join(badge(k, v) for k, v in DEFAULT_TOOLKIT)
    new = {k: v for k, v in detected.items() if k not in known}
    extra = (
        '<p align="center"><sub>Also detected in public repositories</sub></p>\n'
        '<p align="center">' + " ".join(badge(k, v) for k, v in sorted(new.items())) + '</p>'
    ) if new else ""
    return (
        '<p align="center"><sub>Core toolkit · curated baseline</sub></p>\n'
        '<p align="center">' + base + '</p>\n' + extra
        + '<p align="center"><sub>Automatically refreshed every six hours. '
        'Language detection is based on GitHub metadata; additional tools are '
        'inferred from tracked dependency manifests, not proficiency.</sub></p>'
    )


def tech_hub(repos):
    totals = {}
    language_repos = {}
    for repo in repos:
        try:
            languages = api_json(repo["languages_url"])
            LANGUAGE_CACHE[repo.get("name", "")] = languages
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError) as exc:
            raise RuntimeError(f"Language refresh failed for {repo.get('name')}; preserving previous profile") from exc
        for language, byte_count in languages.items():
            totals[language] = totals.get(language, 0) + int(byte_count)
            language_repos[language] = language_repos.get(language, 0) + 1

    total_bytes = sum(totals.values())
    if not total_bytes:
        return "_GitHub language statistics are unavailable at the moment._"

    ranked = sorted(totals.items(), key=lambda item: (-item[1], item[0]))
    if len(ranked) > 10:
        ranked = ranked[:9] + [("Other", sum(count for _, count in ranked[9:]))]
    # Generate a committed SVG asset; the workflow stages it with the README.
    svg_bytes = make_pie_chart_svg(ranked, total_bytes)
    os.makedirs("assets", exist_ok=True)
    with open("assets/tech-hub-pie.svg", "wb") as file:
        file.write(svg_bytes)

    return "\n".join([
        '<div align="center">',
        '<img src="assets/tech-hub-pie.svg" width="100%" alt="Auto-generated pie chart of GitHub language-byte distribution" />',
        f'<p><strong>{len(repos)} repositories scanned &nbsp;·&nbsp; {len(totals)} languages detected &nbsp;·&nbsp; {total_bytes / 1024 / 1024:.2f} MiB of language bytes</strong></p>',
        '<p><sub>Automatically refreshed every six hours · Public, non-fork, non-archived repositories · GitHub Linguist statistics</sub></p>',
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
    readme = replace_section(readme, "ENGINEERING_TOOLKIT", engineering_toolkit(repos))

    with open(README, "w", encoding="utf-8", newline="\n") as file:
        file.write(readme)
    print(f"Updated README from {len(repos)} public non-fork, non-archived repositories.")


if __name__ == "__main__":
    main()
