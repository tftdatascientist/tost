"""Syntetyczne dane demo — podgląd wyglądu filmu bez prawdziwych logów.

Wszystkie liczby i projekty są zmyślone; film ma plakietkę "DANE DEMO".
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from pathlib import Path

from tost.recap.collect import month_range

DEMO_PROJECTS = [
    # key, name, client, description, start_month_idx, length, intensity, site
    ("tost", "TOST", "Własne", "Monitor zużycia tokenów Claude Code: TUI, sync do Notion, analiza anomalii.", 0, 13, 1.0, None),
    ("strona-creto", "Strona Creto", "Creto", "Nowa strona firmowa z katalogiem realizacji i formularzem wyceny.", 1, 4, 1.6, "creto"),
    ("n8n-flows", "Automatyzacje n8n", "Automatyczni", "Przepływy n8n: leady z formularzy → CRM → powiadomienia.", 0, 9, 0.9, None),
    ("voice-agent", "Voice Agent", "Automatyczni", "Agent głosowy przyjmujący zgłoszenia i zapisujący je w Notion.", 3, 4, 1.4, None),
    ("obsidian-vault", "Baza wiedzy Obsidian", "Własne", "Skrypty porządkujące notatki, MOC-i i dashboardy w Obsidianie.", 2, 6, 0.5, None),
    ("sklep-wp", "Sklep na WordPressie", "Klient: Sklep Ogrodowy", "Motyw WooCommerce, import produktów i integracja płatności.", 5, 3, 1.5, "shop"),
    ("crm-gm", "Automatyzacja GM", "Automatyczni", "Asystent operacyjny: Dropbox → klasyfikacja dokumentów → raporty.", 7, 6, 1.8, None),
    ("konfigurator", "Konfigurator Creto", "Creto", "Interaktywny konfigurator produktu z wyceną w czasie rzeczywistym.", 8, 4, 1.3, "config"),
    ("clickup-sync", "ClickUp ↔ Notion", "Własne", "Dwukierunkowa synchronizacja zadań między ClickUp i Notion.", 6, 3, 0.7, None),
    ("raporty-ai", "Raporty AI", "Automatyczni", "Generator miesięcznych raportów dla klientów z danych GA i CRM.", 9, 4, 1.1, None),
    ("landing-ai", "Landing Automatyczni", "Automatyczni", "Landing page usług automatyzacji z kalkulatorem oszczędności.", 10, 3, 1.2, "landing"),
    ("thc", "THC Console", "Własne", "Konsola godzin szczytu API w stylu Matrix.", 11, 2, 0.8, None),
]

TOOLS = ["Edycja kodu", "Analiza kodu", "Terminal", "Git", "Python", "Notion", "n8n",
         "Node.js", "WordPress", "Przeglądarka", "ClickUp", "Web research"]

SITES = {
    "creto": ("#0f172a", "#f97316", "Budujemy przestrzenie,<br>które pracują.", "Realizacje · Oferta · Kontakt"),
    "shop": ("#f4f1ea", "#2f6b3a", "Wszystko dla Twojego<br>ogrodu.", "Rośliny · Narzędzia · Promocje"),
    "config": ("#111827", "#38bdf8", "Skonfiguruj swój<br>produkt w 3 krokach.", "Model · Wykończenie · Wycena"),
    "landing": ("#0b1020", "#22c55e", "Automatyzujemy<br>powtarzalną pracę.", "Usługi · Kalkulator · Case studies"),
}


def _site_html(bg: str, accent: str, headline: str, nav: str) -> str:
    dark = bg.lower() in ("#0f172a", "#111827", "#0b1020")
    fg = "#f8fafc" if dark else "#1f2933"
    sub = "#94a3b8" if dark else "#52606d"
    cards = "".join(
        f'<div style="background:{"#ffffff10" if dark else "#fff"};border-radius:14px;height:260px;'
        f'padding:28px;border:1px solid {"#ffffff18" if dark else "#e4e0d6"}">'
        f'<div style="height:120px;border-radius:10px;background:linear-gradient(135deg,{accent},{accent}55)"></div>'
        f'<div style="margin-top:20px;font-weight:700;font-size:22px">Sekcja {i + 1}</div>'
        f'<div style="margin-top:8px;color:{sub}">Opis przykładowej treści na stronie demo.</div></div>'
        for i in range(6))
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>
body{{margin:0;font-family:Segoe UI,system-ui,sans-serif;background:{bg};color:{fg}}}
nav{{display:flex;justify-content:space-between;padding:28px 80px;font-size:18px;color:{sub}}}
nav b{{color:{fg};font-size:22px}} .hero{{padding:120px 80px 100px}}
h1{{font-size:84px;line-height:1.02;margin:0;letter-spacing:-2px}}
.btn{{display:inline-block;margin-top:40px;background:{accent};color:#fff;padding:18px 34px;border-radius:999px;font-weight:700}}
.grid{{display:grid;grid-template-columns:repeat(3,1fr);gap:28px;padding:20px 80px 120px}}
footer{{padding:60px 80px;color:{sub};border-top:1px solid {"#ffffff18" if dark else "#e4e0d6"}}}
</style></head><body><nav><b>DEMO</b><span>{nav}</span></nav>
<div class="hero"><h1>{headline}</h1><p style="font-size:24px;color:{sub};max-width:760px;margin-top:26px">
Strona przykładowa wygenerowana do podglądu filmu TOST Recap.</p><span class="btn">Sprawdź ofertę</span></div>
<div class="grid">{cards}</div><footer>© 2026 · strona demonstracyjna</footer></body></html>"""


def build_demo(out_dir: Path, until: date | None = None, seed: int = 7) -> dict:
    rnd = random.Random(seed)
    until = until or date.today()
    since = date(until.year - 1, until.month, 1)
    months = month_range(since, until)
    nm = len(months)
    sites_dir = out_dir / "demo_sites"
    sites_dir.mkdir(parents=True, exist_ok=True)

    days = []
    d = since
    while d <= until:
        days.append(d)
        d += timedelta(days=1)

    # intensywność rośnie w czasie (adopcja Claude Code)
    def ramp(i: int) -> float:
        return 0.35 + 0.65 * (i / max(1, nm - 1)) ** 0.8

    projects = []
    proj_daily: dict[str, dict[str, int]] = {}
    proj_sess: dict[str, int] = {}
    proj_min: dict[str, float] = {}
    daily = {x.isoformat(): {"d": x.isoformat(), "s": 0, "min": 0.0, "tok": 0} for x in days}
    hours = {m: [0.0] * 24 for m in months}
    wd_hour = [[0.0] * 24 for _ in range(7)]
    hour_w = [0, 0, 0, 0, 0, 0, .1, .3, .8, 1.3, 1.5, 1.4, .9, 1.1, 1.4, 1.5, 1.3, 1.0, .7, .6, .8, .9, .6, .25]
    for key, name, client, desc, s0, length, inten, site in DEMO_PROJECTS:
        if s0 >= nm:
            continue
        end = min(nm, s0 + length)
        by_m: dict[str, int] = {}
        mins_m: dict[str, float] = {}
        first = last = None
        for mi in range(s0, end):
            m = months[mi]
            # krzywa życia projektu: start → szczyt → wygaszanie
            phase = (mi - s0 + .5) / max(1, end - s0)
            life = 0.45 + 1.4 * phase * (1.15 - phase) * 2
            for x in days:
                if x.isoformat()[:7] != m or rnd.random() > 0.42 * ramp(mi) * inten:
                    continue
                if x.weekday() >= 5 and rnd.random() < 0.6:
                    continue
                n_s = 1 + int(rnd.random() * 2.2 * inten * ramp(mi))
                tok = int(n_s * rnd.uniform(2.5e6, 9e6) * life * inten * ramp(mi))
                mins = n_s * rnd.uniform(20, 70) * life
                key_d = x.isoformat()
                daily[key_d]["s"] += n_s
                daily[key_d]["min"] += mins
                daily[key_d]["tok"] += tok
                by_m[m] = by_m.get(m, 0) + tok
                mins_m[m] = mins_m.get(m, 0) + mins
                proj_sess[key] = proj_sess.get(key, 0) + n_s
                proj_min[key] = proj_min.get(key, 0) + mins
                first = first or key_d
                last = key_d
                for h in range(24):
                    hours[m][h] += mins * hour_w[h] / sum(hour_w)
                    wd_hour[x.weekday()][h] += mins * hour_w[h] / sum(hour_w)
        if not first:
            continue
        url = ""
        if site:
            bg, accent, headline, nav = SITES[site]
            f = sites_dir / f"{key}.html"
            f.write_text(_site_html(bg, accent, headline, nav), encoding="utf-8")
            url = f.resolve().as_uri()
        projects.append({
            "key": key, "name": name, "client": client, "description": desc, "url": url,
            "screenshot": "", "local_html": "", "hidden": False, "first": first, "last": last,
            "tokens": sum(by_m.values()), "sessions": proj_sess.get(key, 0),
            "minutes": round(proj_min.get(key, 0), 1), "by_month": by_m,
            "min_by_month": {k: round(v, 1) for k, v in mins_m.items()},
            "commits": {m: int(v / 4e6) for m, v in by_m.items()},
        })
    projects.sort(key=lambda p: -p["tokens"])

    month_stats = []
    for mi, m in enumerate(months):
        md = [v for k, v in daily.items() if k.startswith(m)]
        tools = {}
        for i, t in enumerate(TOOLS):
            base = 1000 / (i + 1.5)
            if t == "n8n":
                base *= 1.8 if mi < 6 else 0.6
            if t == "WordPress":
                base *= 2.4 if 5 <= mi <= 8 else 0.15
            if t == "Przeglądarka":
                base *= 0.2 + mi / nm * 1.6
            if t == "Notion":
                base *= 1.2
            tools[t] = int(base * ramp(mi) * rnd.uniform(.8, 1.2))
        month_stats.append({
            "m": m, "sessions": sum(x["s"] for x in md), "tokens": sum(x["tok"] for x in md),
            "out_tokens": int(sum(x["tok"] for x in md) * 0.012), "prompts": sum(x["s"] for x in md) * 9,
            "minutes": round(sum(x["min"] for x in md), 1),
            "active_days": sum(1 for x in md if x["min"] > 0),
            "hours": [round(v, 1) for v in hours[m]], "tools": tools, "langs": {}, "models": {},
        })
    daily_list = [daily[x.isoformat()] for x in days]
    for x in daily_list:
        x["min"] = round(x["min"], 1)
    total_min = sum(x["min"] for x in daily_list)
    streak = best = 0
    for x in daily_list:
        streak = streak + 1 if x["min"] > 0 else 0
        best = max(best, streak)
    pc_months = {m: round(ms["minutes"] * rnd.uniform(1.9, 2.6) + 2400, 1) for m, ms in zip(months, month_stats)}
    return {
        "meta": {"title": "Rok z Claude Code", "owner": "", "generated": "", "tz": "Europe/Warsaw",
                 "from": since.isoformat(), "to": until.isoformat(), "demo": True,
                 "sources": {"jsonl_sessions": 0, "notion_sessions": 0}},
        "months": months,
        "month_stats": month_stats,
        "daily": daily_list,
        "weekday_hour": [[round(v, 1) for v in r] for r in wd_hour],
        "projects": projects,
        "totals": {
            "sessions": sum(x["s"] for x in daily_list), "tokens": sum(p["tokens"] for p in projects),
            "out_tokens": 0, "prompts": 0, "minutes": round(total_min, 1),
            "active_days": sum(1 for x in daily_list if x["min"] > 0), "projects": len(projects),
            "best_streak": best, "peak_hour": max(range(24), key=lambda h: hour_w[h]),
            "commits": sum(sum(p["commits"].values()) for p in projects),
        },
        "pc": {
            "power_source": "Dziennik zdarzeń Windows (włączony/odblokowany)",
            "power_from": since.isoformat(),
            "pc_months_min": pc_months,
            "apps_source": "Rejestr Windows (UserAssist) — łączny czas na pierwszym planie",
            "apps_total": [["Chrome", 52000], ["VS Code", 41000], ["Terminal", 30500], ["Notion", 17800],
                           ["Obsidian", 9100], ["ClickUp", 6400], ["Eksplorator", 5200], ["Slack", 4100],
                           ["Figma", 2900], ["Spotify", 2200]],
        },
    }
