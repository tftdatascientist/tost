"""TOST Recap — film podsumowujący pracę z Claude Code.

Pipeline:
    collect  → recap_data.json   (JSONL ~/.claude + Notion + git + komputer)
    shots    → shots/*.jpg       (zrzuty ekranu projektów z URL / index.html)
    render   → recap.html        (samodzielna animacja, odtwarzana w przeglądarce)
    video    → recap.mp4         (klatka po klatce przez Playwright + ffmpeg)

Wszystko lokalnie. Bez ANTHROPIC_API_KEY.
"""

from pathlib import Path

DEFAULT_OUT_DIR = Path.home() / "TOST_Recap"
