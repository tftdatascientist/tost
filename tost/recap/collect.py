"""Zbieranie danych do filmu: JSONL Claude Code + baza sesji Notion + git.

Wynik: słownik zapisywany jako recap_data.json (format opisany w build_dataset()).

Uwagi o źródłach:
- Claude Code domyślnie kasuje transkrypty starsze niż 30 dni
  (`cleanupPeriodDays` w settings.json), więc pełną historię roku daje
  dopiero połączenie JSONL + baza Notion (którą `tost sync` zasilał na bieżąco).
- Sesje z JSONL mają pierwszeństwo nad wierszami z Notion (ten sam Session ID).
- Czas aktywny = suma odstępów między kolejnymi wiadomościami (wszystkie sesje
  łącznie, więc równoległe sesje nie liczą się podwójnie), przerwy > 15 min
  traktowane jako bezczynność.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import time
import tomllib
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

log = logging.getLogger("tost.recap")

CLAUDE_DIR = Path.home() / ".claude"
IDLE_GAP = timedelta(minutes=15)
MAX_FILE_BYTES = 300 * 1024 * 1024

CONTAINER_DIRS = {
    "projekty", "projects", "project", "desktop", "pulpit", "documents", "dokumenty",
    "repos", "repo", "dev", "code", "github", "git", "src", "work", "praca", "onedrive",
}

# ── Mapowanie narzędzi Claude → "aplikacja/program" ─────────────────────────

MCP_LABELS = [
    ("notion", "Notion"), ("clickup", "ClickUp"), ("n8n", "n8n"),
    ("wordpress", "WordPress"), ("wp", "WordPress"), ("figma", "Figma"),
    ("gmail", "Gmail"), ("calendar", "Google Calendar"), ("drive", "Google Drive"),
    ("sheets", "Google Sheets"), ("github", "GitHub"), ("playwright", "Przeglądarka"),
    ("chrome", "Przeglądarka"), ("browser", "Przeglądarka"), ("puppeteer", "Przeglądarka"),
    ("supabase", "Supabase"), ("slack", "Slack"), ("obsidian", "Obsidian"),
    ("canva", "Canva"), ("hubspot", "HubSpot"), ("airtable", "Airtable"),
    ("desktop-commander", "Desktop Commander"), ("desktop_commander", "Desktop Commander"),
    ("context7", "Dokumentacja (Context7)"), ("vercel", "Vercel"), ("stripe", "Stripe"),
]

BASH_LABELS = {
    "git": "Git", "gh": "GitHub",
    "npm": "Node.js", "npx": "Node.js", "node": "Node.js", "pnpm": "Node.js", "yarn": "Node.js",
    "bun": "Node.js", "python": "Python", "python3": "Python", "py": "Python", "pip": "Python",
    "uv": "Python", "pytest": "Python", "docker": "Docker", "docker-compose": "Docker",
    "powershell": "PowerShell", "pwsh": "PowerShell", "wp": "WordPress", "curl": "HTTP / API",
    "wget": "HTTP / API", "ssh": "Serwery (SSH)", "scp": "Serwery (SSH)", "rsync": "Serwery (SSH)",
    "code": "VS Code", "ffmpeg": "Multimedia", "php": "PHP", "composer": "PHP",
}

TOOL_LABELS = {
    "Edit": "Edycja kodu", "MultiEdit": "Edycja kodu", "Write": "Edycja kodu",
    "NotebookEdit": "Edycja kodu", "Read": "Analiza kodu", "Grep": "Analiza kodu",
    "Glob": "Analiza kodu", "LS": "Analiza kodu", "WebFetch": "Web research",
    "WebSearch": "Web research", "Task": "Subagenci", "Agent": "Subagenci",
}

EXT_LANG = {
    ".py": "Python", ".ts": "TypeScript", ".tsx": "TypeScript", ".js": "JavaScript",
    ".jsx": "JavaScript", ".mjs": "JavaScript", ".html": "HTML/CSS", ".css": "HTML/CSS",
    ".scss": "HTML/CSS", ".vue": "Vue", ".svelte": "Svelte", ".astro": "Astro",
    ".php": "PHP", ".md": "Markdown", ".mdx": "Markdown", ".json": "JSON/konfig",
    ".toml": "JSON/konfig", ".yaml": "JSON/konfig", ".yml": "JSON/konfig",
    ".ps1": "PowerShell", ".sh": "Shell", ".bat": "Shell", ".sql": "SQL",
    ".go": "Go", ".rs": "Rust", ".java": "Java", ".kt": "Kotlin", ".swift": "Swift",
    ".cs": "C#", ".rb": "Ruby",
}


def tool_label(name: str, inp: dict | None) -> str | None:
    if name.startswith("mcp__"):
        server = name.split("__")[1].lower() if name.count("__") >= 2 else name.lower()
        for kw, label in MCP_LABELS:
            if kw in server:
                return label
        server = re.sub(r"^(plugin_|claude_ai_)", "", server)
        return server.split("_")[-1].capitalize() or "MCP"
    if name in ("Bash", "PowerShell"):
        cmd = str((inp or {}).get("command", "")).strip()
        first = re.split(r"[\s;&|]+", cmd, maxsplit=1)[0] if cmd else ""
        first = first.rsplit("/", 1)[-1].rsplit("\\", 1)[-1].lower().removesuffix(".exe")
        return BASH_LABELS.get(first, "Terminal")
    return TOOL_LABELS.get(name)


def file_lang(inp: dict | None) -> str | None:
    fp = str((inp or {}).get("file_path") or (inp or {}).get("notebook_path") or "")
    if not fp:
        return None
    ext = os.path.splitext(fp)[1].lower()
    return EXT_LANG.get(ext)


# ── Projekty ────────────────────────────────────────────────────────────────


def slug(s: str) -> str:
    s = s.strip().lower()
    s = re.sub(r"[^\w.-]+", "-", s, flags=re.UNICODE).strip("-")
    return s or "projekt"


def encode_path(p: str) -> str:
    """Kodowanie ścieżek jak w ~/.claude/projects (każdy znak nie-alnum → '-')."""
    return re.sub(r"[^A-Za-z0-9]", "-", p)


_GIT_ROOT_CACHE: dict[str, str] = {}


def project_root(cwd: str) -> str:
    """Najbliższy katalog nadrzędny z .git (nie wyżej niż katalog domowy)."""
    if cwd in _GIT_ROOT_CACHE:
        return _GIT_ROOT_CACHE[cwd]
    root = cwd
    try:
        p = Path(cwd)
        home = Path.home()
        cur = p
        for _ in range(8):
            if cur == home or cur.parent == cur:
                break
            if (cur / ".git").exists():
                root = str(cur)
                break
            cur = cur.parent
    except OSError:
        pass
    _GIT_ROOT_CACHE[cwd] = root
    return root


def key_for_root(root: str) -> str:
    try:
        if Path(root) == Path.home():
            return "home"
    except OSError:
        pass
    base = re.split(r"[\\/]", root.rstrip("\\/"))[-1]
    return slug(base)


def key_for_encoded(encoded: str) -> str:
    """Heurystyka dla sesji z Notion, których projektu nie ma już w JSONL."""
    home_enc = encode_path(str(Path.home()))
    rest = encoded
    if rest.lower().startswith(home_enc.lower()):
        rest = rest[len(home_enc):]
    else:
        # inna maszyna / inny użytkownik: utnij "X--Users-<nazwa>-"
        m = re.match(r"^-?[A-Za-z]?-*(Users|home)-[^-]+(?:-[^-]+)?-(.*)$", rest)
        if m:
            rest = m.group(2)
    rest = rest.strip("-")
    if not rest:
        return "home"
    parts = rest.split("-")
    while len(parts) > 1 and parts[0].lower() in CONTAINER_DIRS:
        parts = parts[1:]
    return slug("-".join(parts))


def guess_client(path: str) -> str:
    low = path.lower()
    if "creto" in low:
        return "Creto"
    if "automatyczni" in low:
        return "Automatyczni"
    return "Własne"


def guess_description(root: str) -> str:
    for name in ("CLAUDE.md", "README.md", "readme.md", "README.MD"):
        f = Path(root) / name
        try:
            if not f.is_file():
                continue
            text = f.read_text(encoding="utf-8", errors="replace")[:6000]
        except OSError:
            continue
        lines = [l.strip() for l in text.splitlines()]
        for l in lines:
            if not l or l.startswith(("#", "!", "[", "<", "|", "```", "---", ">")):
                continue
            l = re.sub(r"[*_`]", "", l)
            if len(l) > 25:
                return (l[:157] + "…") if len(l) > 160 else l
    return ""


def guess_url(root: str) -> str:
    r = Path(root)
    try:
        cname = r / "CNAME"
        if cname.is_file():
            host = cname.read_text(encoding="utf-8").strip().splitlines()[0]
            if host:
                return "https://" + host
        pkg = r / "package.json"
        if pkg.is_file():
            hp = json.loads(pkg.read_text(encoding="utf-8")).get("homepage", "")
            if isinstance(hp, str) and hp.startswith("http"):
                return hp
    except (OSError, ValueError, IndexError):
        pass
    return ""


def local_index_html(root: str) -> str:
    for rel in ("index.html", "dist/index.html", "build/index.html", "public/index.html",
                "out/index.html", "site/index.html", "docs/index.html"):
        f = Path(root) / rel
        if f.is_file():
            return str(f)
    return ""


# ── Konfiguracja projektów (projekty.toml) ──────────────────────────────────

TOML_HEADER = """\
# TOST Recap — opis projektów do filmu.
# Edytuj ręcznie, potem: tost recap render  (albo tost recap all)
#
#   name        — nazwa wyświetlana w filmie
#   client      — "Własne" | "Creto" | "Automatyczni" | dowolna nazwa klienta
#   description — 1 zdanie: co to robi (pokazywane, gdy nazwa nie mówi wszystkiego)
#   url         — adres strony/aplikacji → zrzut ekranu trafi do filmu
#   screenshot  — albo ścieżka do własnego obrazka PNG/JPG (ma pierwszeństwo)
#   aliases     — inne klucze projektu do scalenia w ten (np. stare nazwy folderów)
#   hidden      — true = pomiń projekt w filmie (np. katalog domowy, testy)
#
# Projekty posortowane malejąco wg tokenów. Nowe projekty dopisują się na końcu
# przy kolejnym `tost recap collect`, Twoje zmiany zostają.
"""


def _toml_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def load_projects_toml(path: Path) -> dict[str, dict]:
    if not path.is_file():
        return {}
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as e:
        log.warning("Nie mogę wczytać %s: %s", path, e)
        return {}
    return dict(data.get("projekty", {}))


def write_projects_toml(path: Path, projects: dict[str, dict], order: list[str]) -> None:
    out = [TOML_HEADER]
    for key in order:
        p = projects[key]
        out.append(f"\n[projekty.{_toml_str(key)}]")
        out.append(f"name = {_toml_str(p.get('name', key))}")
        out.append(f"client = {_toml_str(p.get('client', 'Własne'))}")
        out.append(f"description = {_toml_str(p.get('description', ''))}")
        out.append(f"url = {_toml_str(p.get('url', ''))}")
        out.append(f"screenshot = {_toml_str(p.get('screenshot', ''))}")
        aliases = ", ".join(_toml_str(a) for a in p.get("aliases", []))
        out.append(f"aliases = [{aliases}]")
        out.append(f"hidden = {'true' if p.get('hidden') else 'false'}")
        if p.get("_info"):
            out.append(f"# {p['_info']}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


# ── Sesje ───────────────────────────────────────────────────────────────────


@dataclass
class Session:
    sid: str
    source: str                     # "jsonl" | "notion"
    key: str = "home"
    root: str = ""
    encoded: str = ""
    start: datetime | None = None
    end: datetime | None = None
    messages: int = 0
    prompts: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cache_read: int = 0
    cache_create: int = 0
    model: str = ""
    events: list[datetime] = field(default_factory=list)  # znaczniki czasu aktywności

    @property
    def tokens(self) -> int:
        return self.tokens_in + self.tokens_out + self.cache_read + self.cache_create


def _parse_ts(s: str, tz: ZoneInfo) -> datetime | None:
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(tz)


def _is_real_prompt(rec: dict) -> bool:
    msg = rec.get("message")
    if not isinstance(msg, dict) or rec.get("isMeta") or rec.get("isSidechain"):
        return False
    c = msg.get("content")
    if isinstance(c, str):
        return not c.startswith("<") or c.startswith("<command-name>")
    if isinstance(c, list):
        return any(isinstance(b, dict) and b.get("type") == "text" for b in c) and not any(
            isinstance(b, dict) and b.get("type") == "tool_result" for b in c)
    return False


@dataclass
class ToolStats:
    tools: dict[str, Counter] = field(default_factory=lambda: defaultdict(Counter))
    langs: dict[str, Counter] = field(default_factory=lambda: defaultdict(Counter))
    models: dict[str, Counter] = field(default_factory=lambda: defaultdict(Counter))


def scan_jsonl(projects_dir: Path, tz: ZoneInfo, since: datetime,
               tstats: ToolStats) -> list[Session]:
    sessions: dict[str, Session] = {}
    if not projects_dir.is_dir():
        log.warning("Brak katalogu %s", projects_dir)
        return []
    files = sorted(projects_dir.glob("*/*.jsonl")) + sorted(projects_dir.glob("*/*/subagents/*.jsonl"))
    files += sorted(projects_dir.glob("*/*/*.jsonl"))
    seen_files: set[Path] = set()
    for i, fp in enumerate(files):
        if fp in seen_files:
            continue
        seen_files.add(fp)
        try:
            st = fp.stat()
            if st.st_size > MAX_FILE_BYTES:
                log.warning("Pomijam ogromny plik %s", fp)
                continue
            if datetime.fromtimestamp(st.st_mtime, tz) < since:
                continue
        except OSError:
            continue
        encoded = fp.relative_to(projects_dir).parts[0]
        is_sub = "subagents" in fp.parts or fp.parent.parent != projects_dir
        seen_msg: set[str] = set()
        cwd = ""
        try:
            fh = open(fp, "r", encoding="utf-8", errors="replace")
        except OSError:
            continue
        with fh:
            for line in fh:
                if '"timestamp"' not in line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                typ = rec.get("type")
                if typ not in ("user", "assistant"):
                    continue
                ts = _parse_ts(rec.get("timestamp", ""), tz)
                if ts is None or ts < since:
                    continue
                sid = str(rec.get("sessionId") or fp.stem)
                if not cwd and rec.get("cwd"):
                    cwd = str(rec["cwd"])
                s = sessions.get(sid)
                if s is None:
                    s = sessions[sid] = Session(sid=sid, source="jsonl", encoded=encoded)
                if cwd and not s.root:
                    s.root = project_root(cwd)
                s.start = ts if s.start is None or ts < s.start else s.start
                s.end = ts if s.end is None or ts > s.end else s.end
                s.events.append(ts)
                month = ts.strftime("%Y-%m")
                if typ == "user":
                    if not is_sub and _is_real_prompt(rec):
                        s.prompts += 1
                    continue
                msg = rec.get("message") or {}
                if not isinstance(msg, dict):
                    continue
                mid = str(msg.get("id") or rec.get("requestId") or rec.get("uuid"))
                content = msg.get("content")
                if isinstance(content, list):
                    for b in content:
                        if isinstance(b, dict) and b.get("type") == "tool_use":
                            name = str(b.get("name", ""))
                            inp = b.get("input") if isinstance(b.get("input"), dict) else {}
                            lab = tool_label(name, inp)
                            if lab:
                                tstats.tools[month][lab] += 1
                            if name in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
                                lang = file_lang(inp)
                                if lang:
                                    tstats.langs[month][lang] += 1
                if mid in seen_msg:
                    continue  # ta sama odpowiedź zapisana w kilku liniach — usage liczymy raz
                seen_msg.add(mid)
                usage = msg.get("usage")
                if not isinstance(usage, dict):
                    continue
                model = str(msg.get("model", ""))
                if model.startswith("<"):
                    continue
                s.messages += 1
                s.tokens_in += int(usage.get("input_tokens") or 0)
                s.tokens_out += int(usage.get("output_tokens") or 0)
                s.cache_read += int(usage.get("cache_read_input_tokens") or 0)
                s.cache_create += int(usage.get("cache_creation_input_tokens") or 0)
                if model:
                    s.model = model
                    tstats.models[month][_model_family(model)] += int(usage.get("output_tokens") or 0)
        if (i + 1) % 200 == 0:
            log.info("JSONL: %d/%d plików", i + 1, len(files))
    return [s for s in sessions.values() if s.start is not None]


def _model_family(model: str) -> str:
    m = model.lower()
    for fam in ("fable", "opus", "sonnet", "haiku"):
        if fam in m:
            return fam.capitalize()
    return "Inny"


# ── Notion ──────────────────────────────────────────────────────────────────


def _notion_request(url: str, token: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if body is not None else "GET")
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Notion-Version", "2022-06-28")
    req.add_header("Content-Type", "application/json")
    for attempt in range(6):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < 5:
                time.sleep(float(e.headers.get("Retry-After") or 2 ** attempt))
                continue
            raise RuntimeError(f"Notion HTTP {e.code}: {e.read().decode(errors='replace')[:300]}")
        except urllib.error.URLError:
            if attempt < 5:
                time.sleep(2 ** attempt)
                continue
            raise
    return {}


def _prop_text(p: dict) -> str:
    for k in ("rich_text", "title"):
        if k in p:
            return "".join(x.get("plain_text", "") for x in p[k] or [])
    if p.get("select"):
        return p["select"].get("name", "")
    return ""


def _prop_num(p: dict) -> int:
    v = p.get("number")
    return int(v) if isinstance(v, (int, float)) else 0


def _prop_date(p: dict, tz: ZoneInfo) -> datetime | None:
    d = p.get("date") or {}
    return _parse_ts(d.get("start", ""), tz) if d else None


def fetch_notion_sessions(token: str, db_id: str, tz: ZoneInfo, since: datetime) -> list[Session]:
    out: list[Session] = []
    url = f"https://api.notion.com/v1/databases/{db_id}/query"
    body: dict = {"page_size": 100}
    pages = 0
    while True:
        res = _notion_request(url, token, body)
        for page in res.get("results", []):
            props = page.get("properties", {})
            sid = _prop_text(props.get("Session ID", {})) or page.get("id", "")
            start = _prop_date(props.get("Started", {}), tz) or _parse_ts(page.get("created_time", ""), tz)
            end = _prop_date(props.get("Last message", {}), tz) or start
            if start is None or (end or start) < since:
                continue
            proj = _prop_text(props.get("Project", {}))
            s = Session(
                sid=sid, source="notion", encoded=proj.replace("/", "-"),
                start=start, end=end or start,
                messages=_prop_num(props.get("Messages", {})),
                tokens_in=_prop_num(props.get("Input tokens", {})),
                tokens_out=_prop_num(props.get("Output tokens", {})),
                cache_read=_prop_num(props.get("Cache read", {})),
                cache_create=_prop_num(props.get("Cache create", {})),
                model=_prop_text(props.get("Model", {})),
            )
            s.events = _synth_events(s)
            out.append(s)
        pages += 1
        if pages % 5 == 0:
            log.info("Notion: %d sesji…", len(out))
        if not res.get("has_more"):
            break
        body["start_cursor"] = res.get("next_cursor")
    return out


def _synth_events(s: Session) -> list[datetime]:
    """Notion trzyma tylko start/koniec: rozkładamy wiadomości równomiernie,
    max 10 min odstępu i max 4 h aktywności na sesję."""
    assert s.start is not None and s.end is not None
    n = max(1, s.messages)
    dur = (s.end - s.start)
    dur = min(dur, timedelta(minutes=10) * n, timedelta(hours=4))
    if n == 1 or dur.total_seconds() <= 0:
        return [s.start]
    step = dur / n
    return [s.start + step * i for i in range(n + 1)]


# ── Git ─────────────────────────────────────────────────────────────────────


def git_commits_by_month(root: str, since: datetime) -> Counter:
    c: Counter = Counter()
    if not root or not (Path(root) / ".git").exists():
        return c
    try:
        email = subprocess.run(["git", "-C", root, "config", "user.email"], capture_output=True,
                               text=True, timeout=10).stdout.strip()
        cmd = ["git", "-C", root, "log", "--all", f"--since={since.date().isoformat()}",
               "--format=%aI"]
        if email:
            cmd.insert(5, f"--author={email}")
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        for line in res.stdout.split():
            c[line[:7]] += 1
    except (OSError, subprocess.SubprocessError):
        pass
    return c


# ── Agregacja ───────────────────────────────────────────────────────────────


def month_range(start: date, end: date) -> list[str]:
    out = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return out


def build_dataset(
    out_dir: Path,
    since: date,
    until: date,
    tz_name: str = "Europe/Warsaw",
    notion_token: str | None = None,
    notion_db: str | None = None,
    projects_dir: Path | None = None,
    pc: dict | None = None,
    title: str = "Rok z Claude Code",
    owner: str = "",
) -> dict:
    tz = ZoneInfo(tz_name)
    since_dt = datetime.combine(since, datetime.min.time(), tz)
    until_dt = datetime.combine(until + timedelta(days=1), datetime.min.time(), tz)
    tstats = ToolStats()

    log.info("Skanuję JSONL w %s …", projects_dir or CLAUDE_DIR / "projects")
    js = scan_jsonl(projects_dir or CLAUDE_DIR / "projects", tz, since_dt, tstats)
    log.info("JSONL: %d sesji", len(js))

    ns: list[Session] = []
    if notion_token and notion_db:
        log.info("Pobieram sesje z Notion …")
        try:
            ns = fetch_notion_sessions(notion_token, notion_db, tz, since_dt)
            log.info("Notion: %d sesji", len(ns))
        except Exception as e:  # noqa: BLE001 — Notion jest opcjonalny
            log.warning("Notion niedostępny (%s) — lecę tylko na JSONL", e)

    # JSONL > Notion
    by_sid: dict[str, Session] = {s.sid: s for s in ns}
    for s in js:
        by_sid[s.sid] = s
    sessions = [s for s in by_sid.values() if s.start and since_dt <= s.start < until_dt]

    # klucze projektów
    enc_to_key: dict[str, Counter] = defaultdict(Counter)
    for s in sessions:
        if s.source == "jsonl":
            s.key = key_for_root(s.root) if s.root else key_for_encoded(s.encoded)
            enc_to_key[s.encoded.lower()][s.key] += 1
    for s in sessions:
        if s.source == "notion":
            known = enc_to_key.get(s.encoded.lower())
            s.key = known.most_common(1)[0][0] if known else key_for_encoded(s.encoded)

    # projekty.toml — konfiguracja użytkownika
    toml_path = out_dir / "projekty.toml"
    cfg = load_projects_toml(toml_path)
    alias: dict[str, str] = {}
    for k, p in cfg.items():
        for a in p.get("aliases", []) or []:
            alias[slug(str(a))] = k
    for s in sessions:
        s.key = alias.get(s.key, s.key)

    roots: dict[str, Counter] = defaultdict(Counter)
    for s in sessions:
        if s.root:
            roots[s.key][s.root] += 1

    months = month_range(since, until)
    mset = set(months)

    # ── aktywność (unia wszystkich sesji) ──
    events: list[tuple[datetime, str]] = []
    for s in sessions:
        events.extend((t, s.key) for t in s.events)
    events.sort(key=lambda e: e[0])
    day_min: dict[str, float] = defaultdict(float)
    hour_min: dict[str, list[float]] = defaultdict(lambda: [0.0] * 24)
    wd_hour: list[list[float]] = [[0.0] * 24 for _ in range(7)]
    proj_min: dict[str, float] = defaultdict(float)
    proj_month_min: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    prev: datetime | None = None
    for t, key in events:
        gap = (t - prev) if prev else None
        if gap is not None and timedelta(0) <= gap <= IDLE_GAP:
            mins = gap.total_seconds() / 60
            anchor = prev
        elif gap is not None and gap == timedelta(0):
            mins, anchor = 0.0, t
        else:
            mins, anchor = 1.0, t  # pojedyncza wiadomość po przerwie
        if mins > 0:
            d = anchor.strftime("%Y-%m-%d")
            m = d[:7]
            day_min[d] += mins
            hour_min[m][anchor.hour] += mins
            wd_hour[anchor.weekday()][anchor.hour] += mins
            proj_min[key] += mins
            proj_month_min[key][m] += mins
        prev = t

    # ── dzienne i miesięczne ──
    day_sessions: Counter = Counter()
    day_tokens: Counter = Counter()
    for s in sessions:
        d = s.start.strftime("%Y-%m-%d")  # type: ignore[union-attr]
        day_sessions[d] += 1
        day_tokens[d] += s.tokens

    daily = []
    d = since
    while d <= until:
        k = d.isoformat()
        daily.append({"d": k, "s": day_sessions.get(k, 0), "min": round(day_min.get(k, 0.0), 1),
                      "tok": day_tokens.get(k, 0)})
        d += timedelta(days=1)

    proj_tokens: dict[str, Counter] = defaultdict(Counter)
    proj_sessions: Counter = Counter()
    proj_first: dict[str, datetime] = {}
    proj_last: dict[str, datetime] = {}
    month_prompts: Counter = Counter()
    month_sessions: Counter = Counter()
    month_tokens: Counter = Counter()
    month_out: Counter = Counter()
    for s in sessions:
        m = s.start.strftime("%Y-%m")  # type: ignore[union-attr]
        proj_tokens[s.key][m] += s.tokens
        proj_sessions[s.key] += 1
        month_sessions[m] += 1
        month_tokens[m] += s.tokens
        month_out[m] += s.tokens_out
        month_prompts[m] += s.prompts
        if s.key not in proj_first or s.start < proj_first[s.key]:  # type: ignore[operator]
            proj_first[s.key] = s.start  # type: ignore[assignment]
        if s.key not in proj_last or (s.end or s.start) > proj_last[s.key]:  # type: ignore[operator]
            proj_last[s.key] = s.end or s.start  # type: ignore[assignment]

    # ── projekty: scal z konfiguracją ──
    order = sorted(proj_tokens, key=lambda k: -sum(proj_tokens[k].values()))
    for k in order:
        root = roots[k].most_common(1)[0][0] if roots.get(k) else ""
        p = cfg.get(k)
        if p is None:
            p = cfg[k] = {
                "name": k if k != "home" else "Różne (katalog domowy)",
                "client": guess_client(root or k),
                "description": guess_description(root) if root else "",
                "url": guess_url(root) if root else "",
                "screenshot": "",
                "aliases": [],
                "hidden": k == "home",
            }
        p["_root"] = root
        p["_info"] = (f"{root or '(tylko Notion)'} · {sum(proj_tokens[k].values()):,} tok · "
                      f"{proj_sessions[k]} sesji").replace(",", " ")
    cfg_order = order + [k for k in cfg if k not in proj_tokens]
    write_projects_toml(toml_path, cfg, cfg_order)
    log.info("Zapisano %s (%d projektów) — uzupełnij klientów/opisy/URL", toml_path, len(order))

    projects = []
    for k in order:
        p = cfg[k]
        commits = git_commits_by_month(p.get("_root", ""), since_dt)
        projects.append({
            "key": k,
            "name": p.get("name") or k,
            "client": p.get("client") or "Własne",
            "description": p.get("description", ""),
            "url": p.get("url", ""),
            "screenshot": p.get("screenshot", ""),
            "local_html": local_index_html(p.get("_root", "")) if p.get("_root") else "",
            "hidden": bool(p.get("hidden")),
            "first": proj_first[k].strftime("%Y-%m-%d"),
            "last": proj_last[k].strftime("%Y-%m-%d"),
            "tokens": sum(proj_tokens[k].values()),
            "sessions": proj_sessions[k],
            "minutes": round(proj_min.get(k, 0.0), 1),
            "by_month": {m: v for m, v in proj_tokens[k].items() if m in mset},
            "min_by_month": {m: round(v, 1) for m, v in proj_month_min[k].items() if m in mset},
            "commits": {m: v for m, v in commits.items() if m in mset},
        })

    month_stats = []
    for m in months:
        active_days = sum(1 for x in daily if x["d"].startswith(m) and x["min"] > 0)
        month_stats.append({
            "m": m,
            "sessions": month_sessions.get(m, 0),
            "tokens": month_tokens.get(m, 0),
            "out_tokens": month_out.get(m, 0),
            "prompts": month_prompts.get(m, 0),
            "minutes": round(sum(x["min"] for x in daily if x["d"].startswith(m)), 1),
            "active_days": active_days,
            "hours": [round(v, 1) for v in hour_min[m]],
            "tools": dict(tstats.tools[m].most_common(12)),
            "langs": dict(tstats.langs[m].most_common(8)),
            "models": dict(tstats.models[m]),
        })

    total_min = sum(x["min"] for x in daily)
    streak = best = 0
    for x in daily:
        streak = streak + 1 if x["min"] > 0 else 0
        best = max(best, streak)
    peak_hour = max(range(24), key=lambda h: sum(ms["hours"][h] for ms in month_stats)) if sessions else 0

    return {
        "meta": {
            "title": title,
            "owner": owner,
            "generated": datetime.now(tz).isoformat(timespec="seconds"),
            "tz": tz_name,
            "from": since.isoformat(),
            "to": until.isoformat(),
            "demo": False,
            "sources": {
                "jsonl_sessions": sum(1 for s in sessions if s.source == "jsonl"),
                "notion_sessions": sum(1 for s in sessions if s.source == "notion"),
                "first_jsonl": min((s.start for s in sessions if s.source == "jsonl"),
                                   default=None) and min(
                    s.start for s in sessions if s.source == "jsonl").strftime("%Y-%m-%d"),
            },
        },
        "months": months,
        "month_stats": month_stats,
        "daily": daily,
        "weekday_hour": [[round(v, 1) for v in row] for row in wd_hour],
        "projects": projects,
        "totals": {
            "sessions": len(sessions),
            "tokens": sum(s.tokens for s in sessions),
            "out_tokens": sum(s.tokens_out for s in sessions),
            "prompts": sum(s.prompts for s in sessions),
            "minutes": round(total_min, 1),
            "active_days": sum(1 for x in daily if x["min"] > 0),
            "projects": len([p for p in projects if not p["hidden"]]),
            "best_streak": best,
            "peak_hour": peak_hour,
            "commits": sum(sum(p["commits"].values()) for p in projects),
        },
        "pc": pc,
    }
