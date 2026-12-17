"""Zrzuty ekranu projektów i eksport filmu (Playwright + ffmpeg).

Instalacja (raz):
    pip install -e ".[recap]"
    python -m playwright install chromium      # albo użyje Edge/Chrome z systemu

Bez ffmpeg w PATH używamy binarki z pakietu imageio-ffmpeg. Bez żadnego
ffmpeg — nagrywamy w czasie rzeczywistym do .webm (Playwright record_video).
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import time
from pathlib import Path

log = logging.getLogger("tost.recap.video")


def _launch(p):
    exe = os.environ.get("TOST_CHROMIUM")
    attempts = []
    if exe:
        attempts.append({"executable_path": exe})
    attempts += [{}, {"channel": "msedge"}, {"channel": "chrome"}]
    last: Exception | None = None
    for kw in attempts:
        try:
            return p.chromium.launch(**kw)
        except Exception as e:  # noqa: BLE001
            last = e
    raise RuntimeError(
        "Nie mogę uruchomić przeglądarki. Zainstaluj: python -m playwright install chromium "
        f"(albo ustaw TOST_CHROMIUM=ścieżka do chrome.exe). Ostatni błąd: {last}")


def _playwright():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        raise SystemExit(
            "Brak pakietu playwright. Zainstaluj: pip install -e \".[recap]\" "
            "&& python -m playwright install chromium") from e
    return sync_playwright


def find_ffmpeg() -> str | None:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg  # type: ignore[import-not-found]
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001
        return None


# ── zrzuty ekranu ───────────────────────────────────────────────────────────


def take_screenshots(data: dict, out_dir: Path, refresh: bool = False, max_height: int = 3600) -> int:
    shots = out_dir / "shots"
    shots.mkdir(parents=True, exist_ok=True)
    targets = []
    for p in data.get("projects", []):
        if p.get("hidden") or p.get("screenshot"):
            continue
        dest = shots / f"{p['key']}.jpg"
        if dest.exists() and not refresh:
            continue
        url = p.get("url") or ""
        if not url and p.get("local_html"):
            url = Path(p["local_html"]).resolve().as_uri()
        if url:
            targets.append((p, url, dest))
    if not targets:
        log.info("Zrzuty: nic do zrobienia (dodaj url w projekty.toml)")
        return 0
    n = 0
    with _playwright()() as pw:
        browser = _launch(pw)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        for p, url, dest in targets:
            page = ctx.new_page()
            try:
                log.info("Zrzut: %s ← %s", p["key"], url)
                page.goto(url, wait_until="networkidle", timeout=30000)
            except Exception as e:  # noqa: BLE001 — strona mogła się częściowo załadować
                log.info("  (ładowanie niepełne: %s)", str(e).splitlines()[0][:120])
            try:
                page.wait_for_timeout(1500)
                # zamknij typowe banery cookies, żeby nie zasłaniały strony
                for sel in ("text=Akceptuj", "text=Zaakceptuj", "text=Accept all", "text=Zgadzam się",
                            "#onetrust-accept-btn-handler", "[aria-label*=ccept]"):
                    try:
                        page.locator(sel).first.click(timeout=600)
                        break
                    except Exception:  # noqa: BLE001
                        pass
                h = page.evaluate("Math.min(document.documentElement.scrollHeight, %d)" % max_height)
                page.screenshot(path=str(dest), type="jpeg", quality=74,
                                clip={"x": 0, "y": 0, "width": 1440, "height": max(900, int(h))},
                                full_page=True)
                n += 1
            except Exception as e:  # noqa: BLE001
                log.warning("  zrzut nieudany: %s", str(e).splitlines()[0][:160])
            finally:
                page.close()
        browser.close()
    log.info("Zrzuty: %d nowych w %s", n, shots)
    return n


# ── film ────────────────────────────────────────────────────────────────────


def export_video(html: Path, out: Path, fps: int = 30, width: int = 1920, height: int = 1080,
                 crf: int = 18) -> Path:
    ffmpeg = find_ffmpeg()
    url = html.resolve().as_uri() + "?capture=1"
    with _playwright()() as pw:
        browser = _launch(pw)
        if not ffmpeg:
            log.warning("Brak ffmpeg — nagrywam w czasie rzeczywistym do .webm")
            return _record_realtime(browser, html, out, width, height)
        page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
        page.goto(url)
        page.wait_for_function("window.RECAP && window.RECAP.duration > 0")
        duration = float(page.evaluate("window.RECAP.duration"))
        frames = int(duration * fps) + 1
        out = out.with_suffix(".mp4")
        cmd = [ffmpeg, "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(fps),
               "-c:v", "mjpeg", "-i", "-", "-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
               "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        log.info("Renderuję %d klatek (%.0f s filmu @ %d fps)…", frames, duration, fps)
        t_start = time.time()
        try:
            for i in range(frames):
                page.evaluate(f"window.RECAP.seek({i / fps})")
                assert proc.stdin is not None
                proc.stdin.write(page.screenshot(type="jpeg", quality=93))
                if i and i % (fps * 5) == 0:
                    el = time.time() - t_start
                    log.info("  %d/%d klatek · pozostało ~%.0f s", i, frames, el / i * (frames - i))
        finally:
            if proc.stdin:
                proc.stdin.close()
            proc.wait()
            browser.close()
        if proc.returncode != 0:
            raise RuntimeError("ffmpeg zakończył się błędem")
    log.info("Gotowe: %s", out)
    return out


def _record_realtime(browser, html: Path, out: Path, width: int, height: int) -> Path:
    tmp = out.parent / "_rec"
    tmp.mkdir(parents=True, exist_ok=True)
    ctx = browser.new_context(viewport={"width": width, "height": height},
                              record_video_dir=str(tmp), record_video_size={"width": width, "height": height})
    page = ctx.new_page()
    page.goto(html.resolve().as_uri())
    page.wait_for_function("window.RECAP && window.RECAP.duration > 0")
    duration = float(page.evaluate("window.RECAP.duration"))
    page.evaluate("document.body.classList.add('capture')")
    page.wait_for_timeout(int(duration * 1000) + 800)
    video = page.video
    ctx.close()
    browser.close()
    src = Path(video.path()) if video else None
    final = out.with_suffix(".webm")
    if src and src.exists():
        shutil.move(str(src), final)
    shutil.rmtree(tmp, ignore_errors=True)
    log.info("Gotowe: %s", final)
    return final
