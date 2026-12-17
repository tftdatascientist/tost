# TOST Recap — film „Rok z Claude Code”

Generuje ~1,5-minutowy film (MP4 1920×1080) i interaktywną animację HTML pokazującą:

- **upływ czasu miesiąc po miesiącu**: wyścig słupków „tokeny w miesiącu wg projektu”
  (kolor = klient: Własne / Creto / Automatyczni / inni),
- **liczniki**: sesje i godziny narastająco, średni czas pracy na aktywny dzień, sesje na dzień,
- **rytm doby**: w jakich godzinach pracujesz (zmienia się z miesiąca na miesiąc),
- **narzędzia i aplikacje**: udział % programów w miesiącu (ActivityWatch albo narzędzia/MCP
  używane przez Claude: Notion, n8n, ClickUp, WordPress, Git, Python…),
- **nowe projekty**: karta ze zrzutem ekranu w miesiącu, w którym projekt powstał,
- **czas przy komputerze** (Windows): godziny włączonego komputera vs praca z Claude + top aplikacje,
- **galerię „Co powstało”**: przewijane zrzuty stron/aplikacji z liczbami per projekt,
- **podsumowanie**: top projekty, podział na klientów, ciekawostki (najlepszy miesiąc, seria dni…).

Wszystko liczone lokalnie. Bez `ANTHROPIC_API_KEY`.

## Szybki start (Windows, PowerShell, w katalogu projektu)

```powershell
pip install -e ".[recap]"
python -m playwright install chromium   # opcjonalnie: bez tego użyje Edge z systemu
tost recap demo                          # podgląd na zmyślonych danych → ~/TOST_Recap/demo/recap.html
```

Prawdziwy film:

```powershell
tost recap collect --owner "Twoje imię · Automatyczni"
notepad $HOME\TOST_Recap\projekty.toml   # klient, opis, URL strony dla każdego projektu
tost recap all
```

Wynik w `~/TOST_Recap/`: `recap.mp4`, `recap.html` (otwórz w przeglądarce, `F` = pełny ekran,
spacja = pauza, strzałki = przewijanie), `recap_data.json`, `shots/*.jpg`, `projekty.toml`.

## Skąd są dane

| Dane | Źródło | Uwagi |
|------|--------|-------|
| Sesje, tokeny, projekty, godziny | `~/.claude/projects/**/*.jsonl` | Claude Code kasuje transkrypty po 30 dniach (`cleanupPeriodDays`). Odpowiedzi zapisane w kilku liniach liczone raz. |
| Starsza historia sesji | baza Notion `NOTION_DATABASE_ID` (`tost sync`) | Wymaga `NOTION_TOKEN` w `.env`. Sesja z JSONL ma pierwszeństwo przed wierszem Notion. Czas aktywny dla sesji z Notion jest szacowany (start/koniec, max 4 h). |
| Czas aktywny | odstępy między wiadomościami ≤ 15 min | Równoległe sesje nie liczą się podwójnie. |
| Narzędzia/aplikacje w miesiącu | wywołania narzędzi w JSONL (MCP → nazwa usługi, Bash → program) | Jeśli działa **ActivityWatch** (localhost:5600) — prawdziwy czas aplikacji na komputerze. |
| Czas przy komputerze | Dziennik zdarzeń Windows (start/uśpienie/wybudzenie/logowanie) | Historia tak długa, jak trzyma log System. Bez admina. |
| Udział aplikacji (cały okres) | rejestr UserAssist (czas na pierwszym planie) | Bez podziału na miesiące. |
| Commity | `git log` w katalogach projektów (Twój e-mail) | |
| Zrzuty ekranu | `url` z `projekty.toml` albo lokalny `index.html` / `dist/index.html` | Własny obrazek: pole `screenshot`. |

Chcesz miesięczny podział aplikacji na komputerze od teraz? Zainstaluj
[ActivityWatch](https://activitywatch.net) — po kilku miesiącach film pokaże go automatycznie.

## Opcje

```
tost recap [all|collect|shots|render|video|demo]
  --since 2025-12-01 --until 2026-12-17   okres (domyślnie ostatnie 12 mies.)
  --title "Rok z Claude Code" --owner "…"  napisy
  --no-notion / --no-pc                    pomiń źródła
  --refresh-shots                          zrzuty ekranu od nowa
  --fps 30                                 klatki filmu
  --out C:\ścieżka                         katalog wyników
```

Po edycji `projekty.toml` wystarczy `tost recap render` (HTML) albo `tost recap video` (MP4):
logów nie trzeba skanować od nowa. Brak ffmpeg → `imageio-ffmpeg` z extras; brak obu → nagranie
w czasie rzeczywistym do `.webm`.
