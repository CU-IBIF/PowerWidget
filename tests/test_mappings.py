"""Mapping loading, strict validation, and the key-value layout (IMP-03, IMP-04, AUT-04)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from conftest import EXAMPLES
from powerwidget.errors import ConfigError, FileRejected
from powerwidget.io import detect_mapping, read_file
from powerwidget.mappings import load_mapping, load_mappings, parse_mapping

EXAMPLE_MAPPING = EXAMPLES / "mappings" / "example_vendor_v1.yaml"
EXAMPLE_CSV = EXAMPLES / "input" / "example_session.csv"


def minimal(**over) -> dict:
    d = {
        "version": 1,
        "id": "t",
        "signature": {"columns": ["Laser", "Power"]},
        "table": {
            "fields": {
                "laser": {"column": "Laser"},
                "power": {"column": "Power", "type": "number"},
            }
        },
    }
    d.update(over)
    return d


@pytest.mark.req("IMP-03")
def test_builtin_mapping_loads() -> None:
    m = load_mappings(None)
    assert set(m) == {"thorlabs_pm400_opm"}
    assert len(m["thorlabs_pm400_opm"].sha256) == 64


@pytest.mark.req("AUT-04")
@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"colour": "red"}, "unknown key"),
        ({"table": {"fields": {"laser": {"column": "Laser"}}}}, "'power' must be mapped"),
        (
            {
                "table": {
                    "fields": {
                        "power": {"column": "P"},
                        "laser": {"column": "L"},
                        "volts": {"column": "V"},
                    }
                }
            },
            "unknown field",
        ),
        (
            {
                "table": {
                    "fields": {"power": {"column": "P", "index": 1}, "laser": {"column": "L"}}
                }
            },
            "exactly one of",
        ),
        (
            {
                "table": {
                    "fields": {
                        "power": {"column": "P", "type": "complex"},
                        "laser": {"column": "L"},
                    }
                }
            },
            "is not one of",
        ),
        ({"signature": {}}, "recognise files"),
        ({"signature": {"lines": {1: "("}}}, "invalid regular expression"),
        ({"decimal": ";"}, "decimal"),
        ({"delimiter": "|"}, "delimiter"),
        ({"encodings": ["klingon"]}, "unknown encoding"),
        ({"id": "has space"}, "id"),
        ({"version": "one"}, "version"),
        ({"laser_from": "nothing"}, "not a header field"),
        (
            {
                "table": {
                    "header_row": False,
                    "fields": {"power": {"column": "P"}, "laser": {"column": "L"}},
                }
            },
            "needs header_row",
        ),
    ],
)
def test_invalid_mappings_name_the_key(change: dict, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        parse_mapping(minimal(**change), source="m.yaml", sha256="0")


@pytest.mark.req("AUT-04")
def test_laser_must_come_from_somewhere() -> None:
    d = minimal(table={"fields": {"power": {"column": "Power"}}})
    with pytest.raises(ConfigError, match="laser"):
        parse_mapping(d, source="m.yaml", sha256="0")


@pytest.mark.req("IMP-03")
def test_duplicate_mapping_id_is_refused(tmp_path: Path) -> None:
    (tmp_path / "mappings").mkdir()
    src = load_mappings(None)["thorlabs_pm400_opm"].source
    assert src.startswith("builtin:")
    data = yaml.safe_load(EXAMPLE_MAPPING.read_text(encoding="utf-8"))
    data["id"] = "thorlabs_pm400_opm"
    (tmp_path / "mappings" / "dup.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ConfigError, match="defined twice"):
        load_mappings(tmp_path)


@pytest.mark.req("IMP-03", "IMP-04", "IMP-05", "IMP-10")
def test_example_key_value_layout() -> None:
    m = load_mapping(EXAMPLE_MAPPING)
    cap = read_file(EXAMPLE_CSV, m)
    assert cap.metadata["microscope"] == "Example Confocal 1"
    assert cap.metadata["meter_calibration_date"] == "2026-03-02"
    assert cap.lasers == ("405", "488", "561", "640")
    r640 = next(r for r in cap.readings if r.laser == "640" and r.set_point == 100)
    assert r640.original_unit == "uW" and r640.power_mw == pytest.approx(8.72)
    assert r640.meter_wavelength_nm == 640
    # Times on the table are time-only; they go on the header's date and zone.
    assert r640.timestamp is not None and r640.timestamp.isoformat().startswith(
        "2026-12-01T09:21:41"
    )


@pytest.mark.req("IMP-04")
def test_decimal_comma_and_semicolons(tmp_path: Path) -> None:
    m = load_mapping(EXAMPLE_MAPPING)
    data = yaml.safe_load(EXAMPLE_MAPPING.read_text(encoding="utf-8"))
    data["decimal"] = ","
    text = EXAMPLE_CSV.read_text(encoding="utf-8")
    head, table = text.split("\n\n", 1)
    rows = [
        ";".join(c.replace(".", ",") for c in line.split(","))
        for line in table.strip().split("\n")
    ]
    p = tmp_path / "eu.csv"
    p.write_text(head + "\n\n" + "\n".join(rows) + "\n", encoding="utf-8")
    eu = parse_mapping(data, source="eu.yaml", sha256="0")
    a, b = read_file(EXAMPLE_CSV, m), read_file(p, eu)
    assert [r.power_mw for r in a.readings] == pytest.approx(
        [r.power_mw for r in b.readings], rel=1e-12
    )


@pytest.mark.req("IMP-08")
def test_missing_required_column(tmp_path: Path) -> None:
    m = load_mapping(EXAMPLE_MAPPING)
    p = tmp_path / "x.csv"
    p.write_text(
        EXAMPLE_CSV.read_text(encoding="utf-8").replace("Set Point (%)", "Setting"),
        encoding="utf-8",
    )
    with pytest.raises(FileRejected):
        read_file(p, m)


@pytest.mark.req("IMP-03")
def test_detection_with_config_mappings(tmp_path: Path) -> None:
    (tmp_path / "mappings").mkdir()
    (tmp_path / "mappings" / "ex.yaml").write_bytes(EXAMPLE_MAPPING.read_bytes())
    ms = load_mappings(tmp_path)
    assert detect_mapping(EXAMPLE_CSV, ms).id == "example_vendor_v1"


@pytest.mark.req("AUT-04")
def test_invalid_yaml(tmp_path: Path) -> None:
    p = tmp_path / "bad.yaml"
    p.write_text("id: [unclosed\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="not valid YAML"):
        load_mapping(p)
