# CLAUDE.md

SVG2PDF: eigenständiges CLI-Tool für Windows, das SVG-Dateien stapelweise in PDF umwandelt (svglib →
ReportLab, Multiprocessing). Der gesamte Code liegt in `svg2pdf.py`: kein Package, kein Build-Schritt.
Überblick, Einrichtung und Parameter: README.md.

## Regeln

### Bezeichner und Sprache

- Englische Bezeichner für Dateinamen, Funktionen, Methoden, Klassen und Variablen (Eigennamen
  ausgenommen). Bestehende deutsche Bezeichner nicht nebenbei umbenennen, sondern ggf. separat und
  geplant.
- Projektsprache Deutsch (Kommentare, Docstrings, Doku, Ausgaben) mit korrekten Umlauten.

### Code

- Google-Style-Docstrings und moderne Type Hints.
- Benutzerausgaben mit Emoji-Präfix (✅ ❌ 📊 🗓️ 🚀), Fortschritt alle 10 Dateien.
- Pyright: Ausnahmen nur als `# pyright: ignore[<regel>]` mit Begründung im selben Kommentar, kein
  pauschales `# type: ignore`.
- Zeilenenden LF (`.gitattributes`), `*.bat` mit CRLF. Python-Skripte, die Dateien schreiben, mit
  `newline="\n"`.
- Issues und PRs dürfen in Quelltext-Kommentaren genannt werden.
- Das Repository ist öffentlich und steht unter der MIT-Lizenz (`LICENSE`).

### Tests

- Neuer Code braucht Tests in `tests/test_svg2pdf.py`, sonst scheitert die CI an der Abdeckung:
  mindestens 99 % mit Zweigabdeckung (`pytest.ini`), Stand 100 %.
- `FakeExecutor` ersetzt meist den Prozesspool. Ein Test läuft mit echtem `ProcessPoolExecutor`, einer
  lädt das Modul ohne svglib (Import-Guard), einer startet es über `runpy` als `__main__`.

### Git und GitHub

- **Branches:** `dev` ist der Entwicklungszweig (Default auf GitHub), `main` erhält nur Releases. Nach
  `dev` wird nur per PR gemergt; das Ruleset lehnt direkte
  Pushes ab.
- **Pull Requests:**
  - Anlegen mit `gh pr create --base dev`. Das Ruleset erlaubt nur Merge-Commits.
  - Liegt der Branch hinter `dev`, wird er rebased (das Ruleset verlangt aktuelle Branches):
    `git rebase origin/dev`, dann `git push --force-with-lease`, oder
    `gh pr update-branch <nr> --rebase`, auf GitHub nur „Update with rebase“.
  - Nie `dev` in den Branch mergen: Das verknotet die Historie von `dev`. Lokales `dev` nur vorspulen
    (`git pull --ff-only`).
- **Commits:** Reine Formatierungsänderungen getrennt von inhaltlichen committen.
- **Worktrees:**
  - Grundsätzlich in Worktrees arbeiten, abgelegt unter `.claude/worktrees/<name>` (ignoriert):
    `git worktree add .claude/worktrees/<name> -b <branch> origin/dev`.
  - Danach `.gitignore` hineinkopieren: Sie ist bewusst nicht versioniert und ignoriert sich selbst.
  - `EnterWorktree` scheitert an der Schreibweise des Laufwerks (`e:` vs. `E:`).
  - Nach dem Merge `git worktree remove …` und den Branch lokal und remote löschen. „Permission denied“
    heißt, dass VS Code den Ordner noch offen hat; dann den Ordner später löschen.
- `.vscode/` ist lokal und nicht versioniert.
- **Claude** wird nirgends erwähnt: nicht in Kommentaren, nicht als Co-Autor in Commits, nicht in
  PR-Texten.

## Prüfungen

Die CI (`.github/workflows/checks.yml`) prüft jede PR nach `dev` und `main` auf Windows, immer den
ganzen Bestand. Lokal vor dem Commit:

```powershell
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\python.exe -m ruff format --check .      # anwenden: ruff format .
npx @biomejs/biome@2.6.10 ci --error-on-warnings .     # anwenden: check --write .
.venv\Scripts\python.exe -m pyright
.venv\Scripts\python.exe -m pytest                     # mit Abdeckung
```

- **Versionen:** Ruff, Pyright und pytest nur in `requirements-dev.txt` ändern; Pyright gemeinsam mit
  den übrigen InfraGeo-Repositorys anheben.
- **Ruff** läuft mit seinen Defaults, ohne `ruff.toml` oder `pyproject.toml`. Die Defaults von Ruff
  0.17 enthalten u. a. BLE001 und S110.
- **Biome** prüft Markdown und JSON mit Standardregeln. Das Paket heißt `@biomejs/biome`, die Version
  steht im `$schema` von `biome.json`. Nie `npx biome` oder `npm i biome`: `biome` ist ein fremdes
  Paket.
- **Pyright** läuft in Stufe `standard` für Python 3.15 (`pyrightconfig.json`).
- **Job-Name:** Der CI-Job heißt weiter „Ruff, Biome, Pyright“, obwohl er auch pytest ausführt. Das
  Ruleset verlangt diesen Check-Namen; nur zusammen mit dem Ruleset umbenennen.

Smoke-Test von Hand, außerhalb des Repositorys (Konvertierung und Strukturerhalt):

```powershell
$t = "$env:TEMP\svg2pdf-test"; mkdir -Force "$t\in\unter\tief", "$t\out"
'<svg xmlns="http://www.w3.org/2000/svg" width="100" height="50"><rect width="100" height="50" fill="#36c"/></svg>' | Set-Content "$t\in\unter\tief\test.svg"
.venv\Scripts\python.exe svg2pdf.py "$t\in" "$t\out" --workers 2 --verbose
# erwartet: $t\out\unter\tief\test.pdf
```

## Hinweise

### Aufruf

- Immer `python svg2pdf.py` aufrufen: `svglib` installiert ein gleichnamiges
  `.venv/Scripts/svg2pdf.exe`.
- `svg2pdf_run.bat` nutzt `python` aus dem `PATH`, nicht das `.venv`, und wertet den Exit-Code nicht
  aus.
- `--workers` wird auf 1–61 geprüft (Windows-Grenze von `ProcessPoolExecutor`).
- `--dry-run` legt kein Ausgabeverzeichnis an und endet mit Exit-Code 0.
- Bestehende PDFs werden nicht übersprungen; inkrementell geht es nur über `--min-date`.
- **Exit-Code 1** bei fehlenden Bibliotheken, ungültigem Eingabepfad, Datum oder Worker-Anzahl, null
  SVGs, Strg+C (ausstehende Tasks werden verworfen) und mindestens einer fehlgeschlagenen
  Konvertierung.

### Aufbau

- **Ablauf:** `main()` → `find_svg_files()` (rglob und optionaler Datumsfilter) → `ProcessPoolExecutor`
  über `process_svg_file()` → `create_output_path()` und `convert_single_svg_to_pdf()`.
- **Import-Guard:** `reportlab` und `svglib` werden in `try/except ImportError` importiert, das
  zugleich `LIBRARIES_AVAILABLE`, `MARGIN_MM` und `PAGE_SIZE` setzt.
  - Neue Layout-Konstanten gehören in **beide** Zweige.
  - `convert_single_svg_to_pdf()` prüft das Flag erneut, weil bei `spawn` jeder Worker das Modul neu
    importiert.
  - Für Pyright sind die Namen aus dem Guard möglicherweise ungebunden. Ihre Verwendungen in
    `convert_single_svg_to_pdf()` tragen deshalb `reportPossiblyUnboundVariable`-Ausnahmen.
- **Multiprocessing (Windows, spawn):**
  - `process_svg_file()` muss auf Modulebene bleiben und ein einzelnes picklebares Tupel
    entgegennehmen; `mp.freeze_support()` steht im `__main__`-Block.
  - Worker geben `(success, filename, error)` zurück, statt Exceptions zu werfen (bewusstes
    `except Exception` mit `noqa: BLE001`). Im Hauptprozess wird je Ergebnis nur `BrokenExecutor`
    abgefangen.
  - Nach jeder Konvertierung `gc.collect()` (ReportLab-Speicher).
- **1:1-Strukturübertragung:** `find_svg_files()` macht bewusst keine Annahmen über Ordnernamen oder
  -tiefe. Keine Sonderbehandlung für bestimmte Ordner einbauen.
- **Datumsfilter:** ohne `--min-date` kein Filter. Gefiltert wird über `st_birthtime`; schlägt der
  Zugriff fehl, wird die Datei eingeschlossen.
- **Seitenlayout:** jede SVG auf genau eine A4-Hochformatseite, mit `MARGIN_MM` Rand eingepasst und
  zentriert; kleine SVGs werden hochskaliert. SVGs ohne Breite oder Höhe werden vorab als Dateifehler
  gemeldet.
- `create_output_path()` hat einen bewusst ungenutzten Parameter `input_dir`; nicht „aufräumen“.

### Release

1. Die Version im Kopf von `svg2pdf.py` (`Version: X.Y.Z`) vorher auf `dev` anheben.
2. `dev` per PR nach `main` mergen und den Merge-Commit mit `X.Y.Z` taggen (ohne `v`).
3. Release mit deutschen Notizen veröffentlichen, unter dem eigenen Konto und nicht mit `GITHUB_TOKEN`:
   Ein damit angelegtes Release löst keinen Workflow aus.

`.github/workflows/release.yml` prüft dann die Version gegen den Tag und hängt `svg2pdf-X.Y.Z.zip` an
(`git archive`: LICENSE, README, requirements.txt, Batch, Skript).
