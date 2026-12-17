"""`tost recap …` — subkomendy filmu podsumowującego."""

from __future__ import annotations

import argparse
import json
import logging
import os
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

from tost.recap import DEFAULT_OUT_DIR

log = logging.getLogger("tost.recap")


def add_parser(subparsers) -> None:
    p = subparsers.add_parser(
        "recap", help="Film podsumowujący pracę z Claude Code (dane → HTML → MP4)",
        description="Kroki: collect → (edytuj projekty.toml) → shots → render → video. "
                    "'all' robi wszystko po kolei.")
    p.add_argument("step", nargs="?", default="all",
                   choices=["all", "collect", "shots", "render", "video", "demo"],
                   help="krok do wykonania (domyślnie: all)")
    p.add_argument("--out", type=Path, default=DEFAULT_OUT_DIR,
                   help=f"katalog wyników (domyślnie {DEFAULT_OUT_DIR})")
    p.add_argument("--since", metavar="YYYY-MM-DD", help="początek okresu (domyślnie: 12 mies. wstecz)")
    p.add_argument("--until", metavar="YYYY-MM-DD", help="koniec okresu (domyślnie: dziś)")
    p.add_argument("--tz", default="Europe/Warsaw", help="strefa czasowa (domyślnie Europe/Warsaw)")
    p.add_argument("--title", default="Rok z Claude Code", help="tytuł filmu")
    p.add_argument("--owner", default="", help="podpis, np. imię i nazwa firmy")
    p.add_argument("--projects-dir", type=Path, help="inny katalog z JSONL (domyślnie ~/.claude/projects)")
    p.add_argument("--no-notion", action="store_true", help="nie pobieraj sesji z Notion")
    p.add_argument("--no-pc", action="store_true", help="pomiń dane o komputerze (Windows)")
    p.add_argument("--refresh-shots", action="store_true", help="zrób zrzuty ekranu od nowa")
    p.add_argument("--fps", type=int, default=30, help="klatki na sekundę filmu (domyślnie 30)")
    p.add_argument("-v", "--verbose", action="store_true")


def run(args) -> None:
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    out: Path = args.out.expanduser()
    out.mkdir(parents=True, exist_ok=True)
    data_file = out / "recap_data.json"
    step = args.step

    until = date.fromisoformat(args.until) if args.until else date.today()
    since = date.fromisoformat(args.since) if args.since else date(until.year - 1, until.month, 1)

    if step == "demo":
        from tost.recap.demo import build_demo
        from tost.recap.render import render_html
        from tost.recap.video import take_screenshots
        demo_dir = out / "demo"
        data = build_demo(demo_dir, until)
        (demo_dir / "recap_data.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
        try:
            take_screenshots(data, demo_dir, refresh=args.refresh_shots)
        except SystemExit as e:
            log.warning("%s — film demo bez zrzutów ekranu", e)
        html = render_html(data, demo_dir)
        print(f"\nDemo: {html}\nOtwórz w przeglądarce (F = pełny ekran) albo: tost recap video --out {demo_dir}")
        return

    if step in ("all", "collect"):
        from dotenv import load_dotenv
        from tost.recap.collect import build_dataset, month_range
        load_dotenv()
        pc = None
        if not args.no_pc:
            from tost.recap.pc import collect_pc
            pc = collect_pc(month_range(since, until), since, ZoneInfo(args.tz))
        data = build_dataset(
            out, since, until, tz_name=args.tz,
            notion_token=None if args.no_notion else os.environ.get("NOTION_TOKEN"),
            notion_db=None if args.no_notion else os.environ.get("NOTION_DATABASE_ID"),
            projects_dir=args.projects_dir, pc=pc, title=args.title, owner=args.owner)
        data_file.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        t = data["totals"]
        print(f"\nZebrano: {t['sessions']} sesji · {t['minutes'] / 60:.0f} h · {t['tokens']:,} tokenów · "
              f"{t['projects']} projektów".replace(",", " "))
        src = data["meta"]["sources"]
        print(f"Źródła: JSONL {src['jsonl_sessions']} sesji, Notion {src['notion_sessions']} sesji")
        print(f"Opisz projekty (klient, opis, URL strony): {out / 'projekty.toml'}")
        if step == "collect":
            return
        if step == "all":
            _refresh_from_toml(out, data_file)

    if not data_file.is_file():
        raise SystemExit(f"Brak {data_file} — uruchom najpierw: tost recap collect")

    if step in ("render", "shots", "video"):
        _refresh_from_toml(out, data_file)
    data = json.loads(data_file.read_text(encoding="utf-8"))

    if step in ("all", "shots"):
        from tost.recap.video import take_screenshots
        try:
            take_screenshots(data, out, refresh=args.refresh_shots)
        except SystemExit as e:
            if step == "shots":
                raise
            log.warning("%s — film bez zrzutów ekranu", e)

    html = out / "recap.html"
    if step in ("all", "render", "shots", "video"):
        from tost.recap.render import render_html
        html = render_html(data, out)
        print(f"Animacja: {html}")

    if step in ("all", "video"):
        from tost.recap.video import export_video
        try:
            mp4 = export_video(html, out / "recap.mp4", fps=args.fps)
            print(f"Film: {mp4}")
        except SystemExit as e:
            print(f"\n{e}\nAnimacja działa i bez tego: otwórz {html} i nagraj ekran (Win+Alt+R).")


def _refresh_from_toml(out: Path, data_file: Path) -> None:
    """Nazwy/klienci/opisy/URL z projekty.toml bez ponownego skanowania logów."""
    if not data_file.is_file():
        return
    from tost.recap.collect import load_projects_toml
    cfg = load_projects_toml(out / "projekty.toml")
    if not cfg:
        return
    data = json.loads(data_file.read_text(encoding="utf-8"))
    for p in data.get("projects", []):
        c = cfg.get(p["key"])
        if not c:
            continue
        for k in ("name", "client", "description", "url", "screenshot"):
            if k in c:
                p[k] = c[k]
        p["hidden"] = bool(c.get("hidden", p.get("hidden")))
    data["totals"]["projects"] = len([p for p in data["projects"] if not p["hidden"]])
    data_file.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
