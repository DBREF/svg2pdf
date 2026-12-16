"""Tests für svg2pdf.py (pytest, Abdeckung über pytest-cov)."""

import concurrent.futures
import importlib.util
import os
import runpy
import sys
import types
from collections.abc import Callable
from concurrent.futures import BrokenExecutor, Future
from datetime import datetime
from pathlib import Path
from typing import ClassVar

import pytest

import svg2pdf

SCRIPT = Path(svg2pdf.__file__)

SVG_RECT = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="50">'
    '<rect width="100" height="50" fill="#36c"/></svg>'
)
# Ohne width/height und viewBox hat die Zeichnung die Größe 0
SVG_NO_SIZE = (
    '<svg xmlns="http://www.w3.org/2000/svg"><rect width="10" height="10"/></svg>'
)


def write_svg(path: Path, content: str = SVG_RECT) -> Path:
    """Legt eine SVG-Datei samt Elternordnern an."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")
    return path


def run_main(monkeypatch: pytest.MonkeyPatch, *argv: str) -> int:
    """Startet main() mit den Argumenten und liefert den Exit-Code (0 ohne sys.exit)."""
    monkeypatch.setattr(sys, "argv", ["svg2pdf.py", *argv])
    try:
        svg2pdf.main()
    except SystemExit as e:
        return int(e.code or 0)
    return 0


class FakeExecutor:
    """Ersatz für ProcessPoolExecutor: führt Aufgaben sofort im eigenen Prozess aus.

    Mit `outcome` lässt sich je Aufgabe statt des Ergebnisses eine Ausnahme setzen.
    """

    outcome: ClassVar[Callable[[tuple[str, str, str]], BaseException | None]] = (
        staticmethod(lambda _arg: None)
    )
    instances: ClassVar[list["FakeExecutor"]] = []

    def __init__(self, max_workers: int) -> None:
        self.max_workers = max_workers
        self.shutdown_calls: list[dict[str, bool]] = []
        FakeExecutor.instances.append(self)

    def submit(
        self, fn: Callable[[tuple[str, str, str]], object], arg: tuple[str, str, str]
    ) -> Future[object]:
        future: Future[object] = Future()
        error = type(self).outcome(arg)
        if error is None:
            future.set_result(fn(arg))
        else:
            future.set_exception(error)
        return future

    def shutdown(self, wait: bool = True, *, cancel_futures: bool = False) -> None:
        self.shutdown_calls.append({"wait": wait, "cancel_futures": cancel_futures})


@pytest.fixture
def fake_executor(monkeypatch: pytest.MonkeyPatch) -> type[FakeExecutor]:
    """Ersetzt den Prozesspool durch FakeExecutor (schnell, ohne Unterprozesse)."""
    FakeExecutor.instances = []
    FakeExecutor.outcome = staticmethod(lambda _arg: None)
    monkeypatch.setattr(svg2pdf, "ProcessPoolExecutor", FakeExecutor)
    return FakeExecutor


# --- Import-Guard ---------------------------------------------------------------------


def test_import_guard_without_libraries(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # None in sys.modules lässt den Import mit ImportError scheitern
    monkeypatch.setitem(sys.modules, "svglib.svglib", None)
    spec = importlib.util.spec_from_file_location("svg2pdf_without_libs", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert module.LIBRARIES_AVAILABLE is False
    assert module.MARGIN_MM == svg2pdf.MARGIN_MM
    assert module.PAGE_SIZE == pytest.approx(svg2pdf.PAGE_SIZE, abs=0.01)
    assert "Erforderliche Bibliotheken nicht gefunden" in capsys.readouterr().out


def test_libraries_available() -> None:
    assert svg2pdf.LIBRARIES_AVAILABLE is True
    assert svg2pdf.MAX_WORKERS == (61 if sys.platform == "win32" else 1024)


# --- convert_single_svg_to_pdf --------------------------------------------------------


def test_convert_creates_pdf_and_folders(tmp_path: Path) -> None:
    svg = write_svg(tmp_path / "in" / "a.svg")
    pdf = tmp_path / "out" / "x" / "y" / "a.pdf"

    assert svg2pdf.convert_single_svg_to_pdf(str(svg), str(pdf)) == (
        True,
        "a.svg",
        None,
    )
    data = pdf.read_bytes()
    assert data.startswith(b"%PDF")
    assert b"/Count 1" in data  # genau eine Seite


def test_convert_without_libraries(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(svg2pdf, "LIBRARIES_AVAILABLE", False)
    success, name, error = svg2pdf.convert_single_svg_to_pdf(
        str(tmp_path / "a.svg"), str(tmp_path / "a.pdf")
    )
    assert (success, name) == (False, "a.svg")
    assert error == "Erforderliche Bibliotheken nicht verfügbar"


def test_convert_drawing_none(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(svg2pdf, "svg2rlg", lambda _path: None)
    result = svg2pdf.convert_single_svg_to_pdf(
        str(tmp_path / "a.svg"), str(tmp_path / "a.pdf")
    )
    assert result == (False, "a.svg", "SVG konnte nicht geladen werden")


def test_convert_without_size(tmp_path: Path) -> None:
    svg = write_svg(tmp_path / "leer.svg", SVG_NO_SIZE)
    pdf = tmp_path / "leer.pdf"
    result = svg2pdf.convert_single_svg_to_pdf(str(svg), str(pdf))
    assert result == (False, "leer.svg", "SVG hat keine gültige Breite/Höhe")
    assert not pdf.exists()


def test_convert_exception_becomes_result(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def broken(_path: str) -> None:
        raise RuntimeError("kaputt")

    monkeypatch.setattr(svg2pdf, "svg2rlg", broken)
    result = svg2pdf.convert_single_svg_to_pdf(
        str(tmp_path / "a.svg"), str(tmp_path / "a.pdf")
    )
    assert result == (False, "a.svg", "kaputt")


def test_convert_missing_file(tmp_path: Path) -> None:
    success, name, error = svg2pdf.convert_single_svg_to_pdf(
        str(tmp_path / "fehlt.svg"), str(tmp_path / "fehlt.pdf")
    )
    assert (success, name) == (False, "fehlt.svg")
    # Je nach svglib-Version None-Zeichnung oder Ausnahme – beides ist ein Fehler mit Meldung
    assert error


# --- find_svg_files -------------------------------------------------------------------


def test_find_missing_dir(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="existiert nicht"):
        svg2pdf.find_svg_files(str(tmp_path / "fehlt"))


def test_find_structure_without_filter(tmp_path: Path) -> None:
    write_svg(tmp_path / "oben.svg")
    write_svg(tmp_path / "a" / "b" / "c" / "tief.svg")
    write_svg(tmp_path / "anders.txt")
    # Ordner mit .svg-Endung wird übergangen
    (tmp_path / "ordner.svg").mkdir()

    found = sorted(svg2pdf.find_svg_files(str(tmp_path)))
    expected = sorted(
        (str(tmp_path / rel), rel)
        for rel in ("oben.svg", os.path.join("a", "b", "c", "tief.svg"))
    )
    assert found == expected


def test_find_date_filter_excludes_old(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_svg(tmp_path / "a.svg")
    write_svg(tmp_path / "sub" / "b.svg")

    assert svg2pdf.find_svg_files(str(tmp_path), datetime(9999, 1, 1)) == []
    assert (
        "2 von 2 SVG-Dateien wegen Datumsfilter übersprungen" in capsys.readouterr().out
    )


def test_find_date_filter_includes_new(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_svg(tmp_path / "a.svg")

    assert svg2pdf.find_svg_files(str(tmp_path), datetime(2000, 1, 1)) == [
        (str(tmp_path / "a.svg"), "a.svg")
    ]
    assert "übersprungen" not in capsys.readouterr().out


@pytest.mark.parametrize("error", [AttributeError, OSError, OverflowError, ValueError])
def test_find_date_unreadable_includes_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, error: type[Exception]
) -> None:
    class FailingDatetime(datetime):
        @classmethod
        def fromtimestamp(cls, *_args: object, **_kwargs: object) -> "FailingDatetime":
            raise error("nicht ermittelbar")

    monkeypatch.setattr(svg2pdf, "datetime", FailingDatetime)
    write_svg(tmp_path / "a.svg")

    assert svg2pdf.find_svg_files(str(tmp_path), datetime(9999, 1, 1)) == [
        (str(tmp_path / "a.svg"), "a.svg")
    ]


# --- create_output_path / process_svg_file --------------------------------------------


def test_create_output_path() -> None:
    rel = os.path.join("ordner", "unter", "datei.svg")
    assert svg2pdf.create_output_path("ignoriert", rel, "aus") == os.path.join(
        "aus", "ordner", "unter", "datei.pdf"
    )


def test_create_output_path_keeps_dots() -> None:
    assert svg2pdf.create_output_path("", "plan.v2.svg", "aus") == os.path.join(
        "aus", "plan.v2.pdf"
    )


def test_process_svg_file(tmp_path: Path) -> None:
    svg = write_svg(tmp_path / "in" / "sub" / "a.svg")
    out = tmp_path / "out"

    result = svg2pdf.process_svg_file(
        (str(svg), os.path.join("sub", "a.svg"), str(out))
    )
    assert result == (True, "a.svg", None)
    assert (out / "sub" / "a.pdf").is_file()


# --- main: Validierung ----------------------------------------------------------------


def test_main_without_libraries(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(svg2pdf, "LIBRARIES_AVAILABLE", False)
    assert run_main(monkeypatch, str(tmp_path), str(tmp_path / "out")) == 1


def test_main_missing_input(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_main(monkeypatch, str(tmp_path / "fehlt"), str(tmp_path / "out")) == 1
    assert "Eingabeverzeichnis existiert nicht" in capsys.readouterr().out


def test_main_input_is_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    svg = write_svg(tmp_path / "a.svg")
    assert run_main(monkeypatch, str(svg), str(tmp_path / "out")) == 1
    assert "kein Verzeichnis" in capsys.readouterr().out


@pytest.mark.parametrize("workers", ["0", "-1", str(svg2pdf.MAX_WORKERS + 1)])
def test_main_invalid_workers(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    workers: str,
) -> None:
    assert (
        run_main(monkeypatch, str(tmp_path), str(tmp_path / "out"), "-w", workers) == 1
    )
    assert "Ungültige Worker-Anzahl" in capsys.readouterr().out


def test_main_invalid_date(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = run_main(
        monkeypatch, str(tmp_path), str(tmp_path / "out"), "--min-date", "2024-01-01"
    )
    assert code == 1
    assert "Ungültiges Datumsformat" in capsys.readouterr().out


def test_main_search_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def failing(_dir: str, _min_date: datetime | None) -> list[tuple[str, str]]:
        raise PermissionError("Zugriff verweigert")

    monkeypatch.setattr(svg2pdf, "find_svg_files", failing)
    assert run_main(monkeypatch, str(tmp_path), str(tmp_path / "out")) == 1
    assert "Fehler beim Durchsuchen des Verzeichnisses: Zugriff verweigert" in (
        capsys.readouterr().out
    )


def test_main_no_svgs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_main(monkeypatch, str(tmp_path), str(tmp_path / "out")) == 1
    out = capsys.readouterr().out
    assert "Datumsfilter: Alle SVG-Dateien" in out
    assert "Keine SVG-Dateien gefunden" in out


# --- main: Dry-Run --------------------------------------------------------------------


def test_main_dry_run_verbose(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    src = tmp_path / "in"
    for i in range(12):
        write_svg(src / f"d{i}" / f"f{i:02}.svg")
    out_dir = tmp_path / "out"

    code = run_main(
        monkeypatch,
        str(src),
        str(out_dir),
        "--dry-run",
        "-v",
        "--min-date",
        "01.01.2000",
    )

    assert code == 0
    assert not out_dir.exists()
    out = capsys.readouterr().out
    assert "Datumsfilter: Nur SVG-Dateien ab 01.01.2000" in out
    assert "✅ 12 SVG-Dateien gefunden" in out
    assert "... und 2 weitere" in out
    assert "Würde 12 Dateien konvertieren" in out
    assert "Datumsfilter aktiv: ab 01.01.2000" in out
    assert "Beispiel Ordnerstruktur-Erhaltung" in out
    assert "... und 9 weitere" in out
    assert ".pdf" in out


def test_main_dry_run_few_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_svg(tmp_path / "in" / "a.svg")

    assert (
        run_main(monkeypatch, str(tmp_path / "in"), str(tmp_path / "out"), "--dry-run")
        == 0
    )
    out = capsys.readouterr().out
    assert "Würde 1 Dateien konvertieren" in out
    assert "Datumsfilter aktiv" not in out
    assert "Beispiel Ordnerstruktur-Erhaltung" not in out
    assert "weitere" not in out


def test_main_dry_run_verbose_few_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_svg(tmp_path / "in" / "a.svg")
    write_svg(tmp_path / "in" / "b.svg")

    code = run_main(
        monkeypatch, str(tmp_path / "in"), str(tmp_path / "out"), "--dry-run", "-v"
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "Beispiel Ordnerstruktur-Erhaltung" in out
    assert "weitere" not in out


# --- main: Konvertierung (Prozesspool ersetzt) ----------------------------------------


def test_main_converts_all(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    fake_executor: type[FakeExecutor],
) -> None:
    src = tmp_path / "in"
    for i in range(11):
        write_svg(src / "sub" / f"f{i:02}.svg")
    out_dir = tmp_path / "out"

    assert run_main(monkeypatch, str(src), str(out_dir), "-w", "3", "-v") == 0

    assert sorted(p.name for p in (out_dir / "sub").iterdir()) == [
        f"f{i:02}.pdf" for i in range(11)
    ]
    out = capsys.readouterr().out
    assert "Starte Konvertierung mit 3 Worker-Prozessen" in out
    assert out.count("📊 Fortschritt:") == 2  # nach 10 Dateien und am Ende
    assert "Fortschritt: 11/11 (100.0%)" in out
    assert "Erfolgreich: 11/11 (100.0%)" in out
    assert "Fehlgeschlagen: 0/11 (0.0%)" in out
    assert "konnten nicht konvertiert werden" not in out
    (executor,) = fake_executor.instances
    assert executor.max_workers == 3
    assert executor.shutdown_calls == [{"wait": True, "cancel_futures": False}]


def test_main_reports_failures(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    fake_executor: type[FakeExecutor],
) -> None:
    src = tmp_path / "in"
    write_svg(src / "gut.svg")
    write_svg(src / "leer.svg", SVG_NO_SIZE)
    write_svg(src / "absturz.svg")
    fake_executor.outcome = staticmethod(
        lambda arg: (
            BrokenExecutor("Prozess beendet") if arg[1] == "absturz.svg" else None
        )
    )

    assert run_main(monkeypatch, str(src), str(tmp_path / "out")) == 1

    out = capsys.readouterr().out
    assert "❌ leer.svg: SVG hat keine gültige Breite/Höhe" in out
    assert "❌ absturz.svg: Worker-Prozess abgebrochen: Prozess beendet" in out
    assert "✅ gut.svg" not in out  # nur mit --verbose
    assert "Erfolgreich: 1/3" in out
    assert "Fehlgeschlagen: 2/3" in out
    assert "2 Dateien konnten nicht konvertiert werden" in out


def test_main_keyboard_interrupt(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    fake_executor: type[FakeExecutor],
) -> None:
    write_svg(tmp_path / "in" / "a.svg")
    fake_executor.outcome = staticmethod(lambda _arg: KeyboardInterrupt())

    assert run_main(monkeypatch, str(tmp_path / "in"), str(tmp_path / "out")) == 1

    out = capsys.readouterr().out
    assert "Konvertierung durch Benutzer abgebrochen" in out
    assert "Status: 0 erfolgreich, 0 fehlgeschlagen" in out
    (executor,) = fake_executor.instances
    assert executor.shutdown_calls == [
        {"wait": False, "cancel_futures": True},
        {"wait": True, "cancel_futures": False},
    ]


def test_main_zero_duration(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    fake_executor: type[FakeExecutor],
) -> None:
    # Gleiche Zeit für Start und Ende: keine Division durch null
    del fake_executor
    write_svg(tmp_path / "in" / "a.svg")
    monkeypatch.setattr(svg2pdf, "time", types.SimpleNamespace(time=lambda: 100.0))

    assert run_main(monkeypatch, str(tmp_path / "in"), str(tmp_path / "out")) == 0
    out = capsys.readouterr().out
    assert "0.0 Dateien/s" in out
    assert "Dauer: 0.0 Sekunden (0.0 PDF/s)" in out


# --- Ende-zu-Ende mit echtem Prozesspool ----------------------------------------------


def test_main_real_process_pool(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    src = tmp_path / "in"
    write_svg(src / "unter" / "tief" / "test.svg")
    write_svg(src / "oben.svg")
    out_dir = tmp_path / "out"

    assert run_main(monkeypatch, str(src), str(out_dir), "--workers", "2") == 0

    assert (out_dir / "unter" / "tief" / "test.pdf").read_bytes().startswith(b"%PDF")
    assert (out_dir / "oben.pdf").read_bytes().startswith(b"%PDF")
    assert "Erfolgreich: 2/2" in capsys.readouterr().out
    assert svg2pdf.ProcessPoolExecutor is concurrent.futures.ProcessPoolExecutor


def test_script_entry_point(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_svg(tmp_path / "in" / "a.svg")
    monkeypatch.setattr(
        sys,
        "argv",
        [str(SCRIPT), str(tmp_path / "in"), str(tmp_path / "out"), "--dry-run"],
    )

    runpy.run_path(str(SCRIPT), run_name="__main__")

    assert "Dry-Run Modus" in capsys.readouterr().out
