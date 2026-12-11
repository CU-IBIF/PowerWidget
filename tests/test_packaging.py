"""Packaged program: configuration on first run and upgrade, double-click start (NFR-04, NFR-09)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from powerwidget.settings import default_config_dir

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.req("NFR-04")
def test_config_folder_lookup(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("POWERWIDGET_CONFIG", raising=False)
    assert default_config_dir("x") == Path("x")
    assert default_config_dir() == Path("config")
    monkeypatch.setenv("POWERWIDGET_CONFIG", str(tmp_path))
    assert default_config_dir() == tmp_path


@pytest.mark.req("NFR-04")
def test_packaged_program_creates_and_keeps_config(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("POWERWIDGET_CONFIG", raising=False)
    home = tmp_path / "PowerWidget"
    (home / "config.default").mkdir(parents=True)
    (home / "config.default" / "settings.yaml").write_text("version: 1\n", encoding="utf-8")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(home / "powerwidget.exe"))
    folder = default_config_dir()
    assert folder == home.resolve() / "config"
    assert (folder / "settings.yaml").read_text(encoding="utf-8") == "version: 1\n"
    (folder / "settings.yaml").write_text("version: 1\n# facility edit\n", encoding="utf-8")
    (home / "config.default" / "settings.yaml").write_text("version: 1\n# new\n", encoding="utf-8")
    default_config_dir()  # an upgrade ships a new config.default/; config/ is kept
    assert "facility edit" in (folder / "settings.yaml").read_text(encoding="utf-8")


@pytest.mark.req("NFR-04", "UI-01")
def test_double_click_opens_the_web_interface(tmp_config: Path, monkeypatch) -> None:
    from powerwidget.automation import cli

    seen = {}
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", ["powerwidget"])
    monkeypatch.setenv("POWERWIDGET_CONFIG", str(tmp_config))
    monkeypatch.setattr(
        "powerwidget.gui.launch.launch",
        lambda config, port, open_browser: seen.setdefault("p", port) and 0,
    )
    assert cli.main() == 0 and seen == {"p": 8501}


def _licences():
    spec = importlib.util.spec_from_file_location(
        "check_licenses", ROOT / "tools" / "check_licenses.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.req("NFR-09")
def test_licence_policy() -> None:
    lic = _licences()
    assert lic.is_acceptable(["MIT"]) and lic.is_acceptable(["LGPL-3.0-only", "GPL-3.0-only"])
    assert not lic.is_acceptable(["GPL-3.0-or-later"])
    assert not lic.is_acceptable(["GNU General Public License v2 (GPLv2)"])
    assert lic.main([]) == 0


@pytest.mark.req("NFR-04", "NFR-05")
def test_cp1252_console_does_not_crash(monkeypatch, capfd) -> None:
    import io

    from powerwidget.automation import cli

    raw = io.BytesIO()
    console = io.TextIOWrapper(raw, encoding="cp1252", newline="\n")
    monkeypatch.setattr(sys, "stdout", console)
    cli.safe_console()
    print("PASS mean ≤ 1e-9 · lsm980 → ok", file=sys.stdout)
    console.flush()
    assert raw.getvalue() == "PASS mean ? 1e-9 · lsm980 ? ok\n".encode("cp1252")
