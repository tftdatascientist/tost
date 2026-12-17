"""recap_data.json + zrzuty ekranu → samodzielny recap.html."""

from __future__ import annotations

import base64
import json
import logging
from pathlib import Path

log = logging.getLogger("tost.recap.render")

TEMPLATE = Path(__file__).with_name("template.html")


def _img_data_uri(path: Path) -> tuple[str, float] | None:
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    mime = "image/png" if path.suffix.lower() == ".png" else (
        "image/webp" if path.suffix.lower() == ".webp" else "image/jpeg")
    ratio = _image_ratio(raw) or 1.6
    return f"data:{mime};base64,{base64.b64encode(raw).decode()}", ratio


def _image_ratio(raw: bytes) -> float | None:
    """Szerokość/wysokość z nagłówka PNG/JPEG bez zależności (PIL niepotrzebny)."""
    try:
        if raw[:8] == b"\x89PNG\r\n\x1a\n":
            w = int.from_bytes(raw[16:20], "big")
            h = int.from_bytes(raw[20:24], "big")
            return w / h if h else None
        if raw[:2] == b"\xff\xd8":
            i = 2
            while i < len(raw) - 9:
                if raw[i] != 0xFF:
                    i += 1
                    continue
                marker = raw[i + 1]
                if marker in (0xC0, 0xC1, 0xC2):
                    h = int.from_bytes(raw[i + 5:i + 7], "big")
                    w = int.from_bytes(raw[i + 7:i + 9], "big")
                    return w / h if h else None
                seg_len = int.from_bytes(raw[i + 2:i + 4], "big")
                i += 2 + seg_len
    except (IndexError, ValueError):
        return None
    return None


def render_html(data: dict, out_dir: Path, out_file: Path | None = None) -> Path:
    shots_dir = out_dir / "shots"
    data = json.loads(json.dumps(data))  # kopia
    n_shots = 0
    for p in data.get("projects", []):
        cand: list[Path] = []
        if p.get("screenshot"):
            sp = Path(p["screenshot"]).expanduser()
            cand.append(sp if sp.is_absolute() else out_dir / sp)
        cand += [shots_dir / f"{p['key']}.jpg", shots_dir / f"{p['key']}.png"]
        for c in cand:
            if c.is_file():
                res = _img_data_uri(c)
                if res:
                    p["shot"], p["shot_ratio"] = res
                    n_shots += 1
                    break
    tpl = TEMPLATE.read_text(encoding="utf-8")
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    html = tpl.replace("/*__DATA__*/null", payload, 1).replace(
        "__TITLE__", data.get("meta", {}).get("title", "TOST Recap"))
    out = out_file or out_dir / "recap.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    log.info("Zapisano %s (%d zrzutów ekranu, %.1f MB)", out, n_shots, out.stat().st_size / 1e6)
    return out
