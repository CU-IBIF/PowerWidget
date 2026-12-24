"""Editing a profile writes a new version and keeps the old one (UI-01, QA-03)."""

from __future__ import annotations

from pathlib import Path

import pytest

from powerwidget.errors import ConfigError
from powerwidget.profiles.edit import edited, update_profile


@pytest.mark.req("QA-03")
def test_update_profile(tmp_config: Path) -> None:
    path = tmp_config / "instruments" / "lsm980.yaml"
    before = path.read_bytes()
    with pytest.raises(ConfigError, match="nothing changed"):
        update_profile(path, {"name": "Zeiss LSM 980"}, "me")
    with pytest.raises(ConfigError, match="Mars/Base"):
        update_profile(path, {"timezone": "Mars/Base"}, "me")
    assert path.read_bytes() == before  # nothing written on a bad edit
    p, kept = update_profile(path, {"lasers.488.spec_min_mw": 0.5}, "me", "Q6")
    assert p.version == 2 and p.laser("488").spec_min_mw == 0.5
    assert kept.read_bytes() == before
    assert "Reason: Q6" in path.read_text(encoding="utf-8")


def test_edited_keys() -> None:
    data = {"lasers": [{"id": "488"}]}
    assert edited(data, {"power_meter.sensor_serial": "1"})["power_meter"] == {
        "sensor_serial": "1"
    }
    with pytest.raises(ConfigError, match="not in the profile"):
        edited(data, {"lasers.999.spec_min_mw": 1})
    with pytest.raises(ConfigError, match="cannot edit"):
        edited(data, {"a.b.c.d": 1})
