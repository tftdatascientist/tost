"""Czas przy komputerze i aplikacje (Windows). Wszystko bez uprawnień admina.

Źródła (od najlepszego):
1. ActivityWatch (http://localhost:5600) — jeśli jest zainstalowany, daje
   dokładny czas aktywnego okna per aplikacja per miesiąc (bez AFK).
2. Dziennik zdarzeń Windows (System): start/wyłączenie/uśpienie/wybudzenie →
   ile godzin komputer był włączony i odblokowany per dzień. Historia zależy od
   rozmiaru logu (zwykle kilka–kilkanaście miesięcy).
3. Rejestr UserAssist: łączny czas "na pierwszym planie" per program, od
   początku profilu — daje udział procentowy aplikacji (bez podziału na miesiące).

Na macOS/Linux zwraca None (reszta filmu działa).
"""

from __future__ import annotations

import codecs
import json
import logging
import struct
import subprocess
import sys
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

log = logging.getLogger("tost.recap.pc")

APP_NAMES = {
    "code": "VS Code", "chrome": "Chrome", "msedge": "Edge", "firefox": "Firefox",
    "brave": "Brave", "opera": "Opera", "obsidian": "Obsidian", "notion": "Notion",
    "clickup": "ClickUp", "explorer": "Eksplorator", "windowsterminal": "Terminal",
    "wt": "Terminal", "powershell": "PowerShell", "pwsh": "PowerShell", "cmd": "Terminal",
    "claude": "Claude (desktop)", "slack": "Slack", "teams": "Teams", "ms-teams": "Teams",
    "outlook": "Outlook", "olk": "Outlook", "winword": "Word", "excel": "Excel",
    "powerpnt": "PowerPoint", "figma": "Figma", "spotify": "Spotify", "discord": "Discord",
    "telegram": "Telegram", "whatsapp": "WhatsApp", "zoom": "Zoom", "photoshop": "Photoshop",
    "cursor": "Cursor", "windsurf": "Windsurf", "pycharm64": "PyCharm", "idea64": "IntelliJ",
    "postman": "Postman", "docker desktop": "Docker", "githubdesktop": "GitHub Desktop",
    "mintty": "Git Bash", "n8n": "n8n", "vlc": "VLC", "acrobat": "Acrobat",
    "acrord32": "Acrobat", "notepad++": "Notepad++", "notepad": "Notatnik",
    "applicationframehost": None, "searchhost": None, "shellexperiencehost": None,
    "lockapp": None, "startmenuexperiencehost": None, "textinputhost": None,
}


def _friendly(app: str) -> str | None:
    base = app.replace("\\", "/").rsplit("/", 1)[-1]
    low = base.lower().removesuffix(".exe")
    if low in APP_NAMES:
        return APP_NAMES[low]
    if "!" in base:  # AppUserModelID, np. Microsoft.WindowsTerminal_8wekyb3d8bbwe!App
        low2 = base.split("!")[0].split("_")[0].rsplit(".", 1)[-1].lower()
        return APP_NAMES.get(low2, low2.capitalize())
    return base.removesuffix(".exe").removesuffix(".EXE") or None


# ── 1. ActivityWatch ────────────────────────────────────────────────────────


def _aw(path: str, body: dict | None = None):
    url = "http://localhost:5600/api/0/" + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if body else "GET",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode())


def activitywatch(months: list[str], tz: ZoneInfo) -> dict | None:
    try:
        buckets = _aw("buckets/")
    except (urllib.error.URLError, OSError, ValueError):
        return None
    win = [b for b in buckets if b.startswith("aw-watcher-window")]
    afk = [b for b in buckets if b.startswith("aw-watcher-afk")]
    if not win:
        return None
    log.info("ActivityWatch: znaleziono %s", ", ".join(win))
    periods = []
    for m in months:
        y, mo = int(m[:4]), int(m[5:])
        start = datetime(y, mo, 1, tzinfo=tz)
        end = datetime(y + (mo == 12), mo % 12 + 1, 1, tzinfo=tz)
        periods.append(f"{start.isoformat()}/{end.isoformat()}")
    q = []
    q.append("events = [];")
    for i, w in enumerate(win):
        q.append(f'w{i} = flood(query_bucket("{w}"));')
        if afk:
            q.append(f'a{i} = filter_keyvals(flood(query_bucket("{afk[min(i, len(afk) - 1)]}")), '
                     f'"status", ["not-afk"]);')
            q.append(f"w{i} = filter_period_intersect(w{i}, a{i});")
        q.append(f"events = concat(events, w{i});")
    q.append('RETURN = sort_by_duration(merge_events_by_keys(events, ["app"]));')
    try:
        res = _aw("query/", {"timeperiods": periods, "query": q})
    except (urllib.error.URLError, OSError, ValueError) as e:
        log.warning("ActivityWatch query nie powiodło się: %s", e)
        return None
    apps_months: dict[str, dict[str, float]] = {}
    months_min: dict[str, float] = {}
    for m, evs in zip(months, res):
        acc: dict[str, float] = defaultdict(float)
        for ev in evs or []:
            name = _friendly(str(ev.get("data", {}).get("app", "")))
            if name:
                acc[name] += float(ev.get("duration", 0)) / 60
        apps_months[m] = {k: round(v, 1) for k, v in sorted(acc.items(), key=lambda kv: -kv[1])[:15]}
        months_min[m] = round(sum(acc.values()), 1)
    total: dict[str, float] = defaultdict(float)
    for d in apps_months.values():
        for k, v in d.items():
            total[k] += v
    covered = [m for m in months if months_min.get(m)]
    return {
        "apps_source": "ActivityWatch",
        "apps_months": apps_months,
        "apps_total": sorted(([k, round(v, 1)] for k, v in total.items()), key=lambda x: -x[1])[:15],
        "aw_months_min": months_min,
        "aw_coverage": [covered[0], covered[-1]] if covered else None,
    }


# ── 2. Dziennik zdarzeń Windows ─────────────────────────────────────────────

# (provider zawiera, id) → "on" / "off"
ON_EVENTS = {("Kernel-General", 12), ("Power-Troubleshooter", 1), ("Kernel-Power", 107),
             ("Kernel-Power", 507), ("Winlogon", 7001), ("EventLog", 6005)}
OFF_EVENTS = {("Kernel-General", 13), ("Kernel-Power", 42), ("Kernel-Power", 506),
              ("Winlogon", 7002), ("EventLog", 6006), ("User32", 1074)}

PS_EVENTS = r"""
$ErrorActionPreference = 'SilentlyContinue'
$ids = 1,12,13,41,42,107,506,507,1074,6005,6006,7001,7002
$ev = Get-WinEvent -FilterHashtable @{LogName='System'; Id=$ids; StartTime=[datetime]'%s'} -ErrorAction SilentlyContinue
$ev | ForEach-Object { '{0}|{1}|{2}' -f $_.TimeCreated.ToUniversalTime().ToString('o'), $_.ProviderName, $_.Id }
"""


def windows_power_log(since: date, tz: ZoneInfo) -> dict | None:
    if sys.platform != "win32":
        return None
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
             PS_EVENTS % since.isoformat()],
            capture_output=True, text=True, timeout=600, encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("Get-WinEvent nie zadziałał: %s", e)
        return None
    evs: list[tuple[datetime, str]] = []
    for line in res.stdout.splitlines():
        parts = line.strip().split("|")
        if len(parts) != 3:
            continue
        try:
            t = datetime.fromisoformat(parts[0].replace("Z", "+00:00"))
            if t.tzinfo is None:
                t = t.replace(tzinfo=timezone.utc)
            t = t.astimezone(tz)
            eid = int(parts[2])
        except ValueError:
            continue
        prov = parts[1]
        kind = None
        for p, i in ON_EVENTS:
            if i == eid and p.lower() in prov.lower():
                kind = "on"
        for p, i in OFF_EVENTS:
            if i == eid and p.lower() in prov.lower():
                kind = "off"
        if kind:
            evs.append((t, kind))
    if not evs:
        log.info("Dziennik zdarzeń: brak danych")
        return None
    evs.sort()
    day_min: dict[str, float] = defaultdict(float)
    on_at: datetime | None = None
    max_span = timedelta(hours=18)

    def add(a: datetime, b: datetime) -> None:
        if b <= a:
            return
        b = min(b, a + max_span)
        cur = a
        while cur < b:
            nxt = min(b, datetime.combine(cur.date() + timedelta(days=1), datetime.min.time(), tz))
            day_min[cur.strftime("%Y-%m-%d")] += (nxt - cur).total_seconds() / 60
            cur = nxt

    for t, kind in evs:
        if kind == "on":
            if on_at is None:
                on_at = t
        else:
            if on_at is not None:
                add(on_at, t)
                on_at = None
    if on_at is not None:
        add(on_at, datetime.now(tz))
    months: dict[str, float] = defaultdict(float)
    days: dict[str, int] = defaultdict(int)
    for d, v in day_min.items():
        months[d[:7]] += v
        if v >= 15:
            days[d[:7]] += 1
    first = evs[0][0].strftime("%Y-%m-%d")
    log.info("Dziennik zdarzeń: %d zdarzeń od %s", len(evs), first)
    return {
        "power_source": "Dziennik zdarzeń Windows (włączony/odblokowany)",
        "power_from": first,
        "pc_months_min": {k: round(v, 1) for k, v in months.items()},
        "pc_months_days": dict(days),
    }


# ── 3. UserAssist ───────────────────────────────────────────────────────────

USERASSIST = r"Software\Microsoft\Windows\CurrentVersion\Explorer\UserAssist"
EXE_GUID = "{CEBFF5CD-ACE2-4F4F-9178-9926F41749EA}"


def userassist() -> dict | None:
    if sys.platform != "win32":
        return None
    try:
        import winreg  # type: ignore[import-not-found]
    except ImportError:
        return None
    acc: dict[str, float] = defaultdict(float)
    runs: dict[str, int] = defaultdict(int)
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, USERASSIST + "\\" + EXE_GUID + "\\Count") as k:
            i = 0
            while True:
                try:
                    name, data, _ = winreg.EnumValue(k, i)
                except OSError:
                    break
                i += 1
                if not isinstance(data, bytes) or len(data) < 16:
                    continue
                path = codecs.decode(name, "rot_13")
                app = _friendly(path)
                if not app or app.startswith(("UEME_", "{")):
                    continue
                run_count, _focus_count, focus_ms = struct.unpack_from("<III", data, 4)
                acc[app] += focus_ms / 60000
                runs[app] += run_count
    except OSError as e:
        log.info("UserAssist niedostępny: %s", e)
        return None
    if not acc:
        return None
    top = sorted(acc.items(), key=lambda kv: -kv[1])[:15]
    return {
        "ua_source": "Rejestr Windows (UserAssist) — łączny czas na pierwszym planie",
        "ua_total": [[k, round(v, 1)] for k, v in top if v > 1],
    }


def collect_pc(months: list[str], since: date, tz: ZoneInfo) -> dict | None:
    out: dict = {}
    aw = activitywatch(months, tz)
    if aw:
        out.update(aw)
    pw = windows_power_log(since, tz)
    if pw:
        out.update(pw)
    ua = userassist()
    if ua:
        out.update(ua)
        if "apps_total" not in out:
            out["apps_total"] = ua["ua_total"]
            out["apps_source"] = ua["ua_source"]
    if not out:
        log.info("Brak danych o komputerze (to nie Windows albo brak uprawnień) — pomijam")
        return None
    return out
