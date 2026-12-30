"""Tests for conversion software version provenance recording (#110)."""

from datetime import datetime
from importlib import metadata
import json
import logging
import platform
from types import SimpleNamespace

import pytest

from sovabids.convert import convert_them
from sovabids.provenance import (
    CORE_PACKAGES,
    PROVENANCE_FILENAME,
    collect_provenance,
    format_versions_summary,
    get_installed_packages,
    get_software_versions,
    write_provenance,
)
from sovabids.rules import apply_rules


def test_get_software_versions_contains_core_packages():
    versions = get_software_versions()
    assert versions["python"] == platform.python_version()
    for pkg in CORE_PACKAGES:
        assert pkg in versions
        assert isinstance(versions[pkg], str)
        assert versions[pkg] != ""
        assert versions[pkg] != "unknown"


def test_get_software_versions_handles_missing_package():
    versions = get_software_versions(packages=("sovabids", "nonexistent-pkg-xyz-123"))
    assert versions["nonexistent-pkg-xyz-123"] == "unknown"


def test_get_installed_packages_sorted_and_deduplicated(monkeypatch):
    fake_dists = [
        SimpleNamespace(metadata={"Name": "Zebra_Pkg"}, version="2.0.0"),
        SimpleNamespace(metadata={"Name": "alpha-pkg"}, version="1.2.3"),
        SimpleNamespace(metadata={"Name": "Alpha_Pkg"}, version="9.9.9"),
        SimpleNamespace(metadata={"Name": "mne-bids"}, version="0.18.0"),
        SimpleNamespace(metadata={}, version="0.0.1"),
        SimpleNamespace(metadata={"Name": "NoVersion"}, version=None),
    ]
    monkeypatch.setattr(metadata, "distributions", lambda: fake_dists)

    packages = get_installed_packages()
    assert packages == [
        "alpha-pkg==1.2.3",
        "mne-bids==0.18.0",
        "Zebra_Pkg==2.0.0",
    ]


def test_collect_provenance_structure():
    prov = collect_provenance(include_environment=True)
    # Timestamp is valid ISO-8601 UTC
    parsed_ts = datetime.fromisoformat(prov["timestamp"])
    assert parsed_ts.tzinfo is not None

    assert prov["python"] == platform.python_version()
    assert prov["platform"] == platform.platform()
    assert set(prov["packages"].keys()) == set(CORE_PACKAGES)
    assert isinstance(prov["environment"], list)
    assert len(prov["environment"]) > 0
    assert all("==" in entry for entry in prov["environment"])
    env_names = {entry.split("==", 1)[0].lower().replace("_", "-") for entry in prov["environment"]}
    assert {"sovabids", "mne", "mne-bids"}.issubset(env_names)

    prov_minimal = collect_provenance(include_environment=False)
    assert "environment" not in prov_minimal
    assert set(prov_minimal["packages"].keys()) == set(CORE_PACKAGES)


def test_format_versions_summary():
    sample = {
        "python": "3.11.5",
        "packages": {"sovabids": "0.1.0", "mne": "1.8.0", "mne-bids": "0.15.0"},
    }
    summary = format_versions_summary(sample)
    assert summary == "sovabids=0.1.0, mne=1.8.0, mne-bids=0.15.0, python=3.11.5"

    live_summary = format_versions_summary()
    assert f"python={platform.python_version()}" in live_summary
    for pkg in CORE_PACKAGES:
        assert f"{pkg}=" in live_summary


def test_write_provenance_accepts_pathlib_and_env_vars(tmp_path, monkeypatch):
    # Path object
    bids_path = tmp_path / "bids_pathlib"
    out_file = write_provenance(bids_path)
    expected = bids_path / "code" / "sovabids" / PROVENANCE_FILENAME
    assert out_file == str(expected)
    assert expected.is_file()

    loaded = json.loads(expected.read_text(encoding="utf-8"))
    assert loaded["python"] == platform.python_version()
    assert set(loaded["packages"].keys()) == set(CORE_PACKAGES)
    assert isinstance(loaded["environment"], list)

    # $VAR expansion
    env_bids = tmp_path / "bids_env"
    monkeypatch.setenv("SOVA_PROV_BIDS", str(env_bids))
    env_out = write_provenance("$SOVA_PROV_BIDS", include_environment=False)
    assert env_out == str(env_bids / "code" / "sovabids" / PROVENANCE_FILENAME)
    env_loaded = json.loads((env_bids / "code" / "sovabids" / PROVENANCE_FILENAME).read_text(encoding="utf-8"))
    assert "environment" not in env_loaded


def test_convert_them_writes_provenance_sidecar_and_logs_versions(tmp_path):
    bids = tmp_path / "bids"
    source = tmp_path / "source"
    source.mkdir()
    bids.mkdir()

    mappings = {
        "General": {"IO": {"source": str(source), "target": str(bids)}},
        "Individual": [],
    }
    convert_them(mappings)

    prov_file = bids / "code" / "sovabids" / PROVENANCE_FILENAME
    assert prov_file.is_file()
    data = json.loads(prov_file.read_text(encoding="utf-8"))

    assert data["python"] == platform.python_version()
    for pkg in CORE_PACKAGES:
        assert data["packages"][pkg] == metadata.version(pkg)
    assert isinstance(data["environment"], list)
    assert any(entry.lower().startswith("mne==") for entry in data["environment"])

    log_text = (bids / "code" / "sovabids" / "sovabids.log").read_text(encoding="utf-8")
    assert "Software versions:" in log_text
    assert f"python={platform.python_version()}" in log_text
    for pkg in CORE_PACKAGES:
        assert f"{pkg}={metadata.version(pkg)}" in log_text


def test_convert_them_continues_if_provenance_write_fails(tmp_path, monkeypatch, caplog):
    import sovabids.convert as sc

    bids = tmp_path / "bids"
    source = tmp_path / "source"
    source.mkdir()
    bids.mkdir()

    def _boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(sc, "write_provenance", _boom)
    mappings = {
        "General": {"IO": {"source": str(source), "target": str(bids)}},
        "Individual": [],
    }
    with caplog.at_level(logging.WARNING, logger="sovabids.convert"):
        result = sc.convert_them(mappings)

    assert result == {"succeeded": [], "skipped": [], "failed": []}
    assert any("Could not write provenance file" in rec.message for rec in caplog.records)


def test_apply_rules_persist_false_creates_no_provenance_files(tmp_path, caplog):
    source = tmp_path / "source"
    source.mkdir()
    bids = tmp_path / "bids"
    bids.mkdir()

    rules = {
        "non-bids": {
            "eeg_extension": ".vhdr",
            "path_analysis": {"pattern": "%subject%.vhdr"},
        }
    }
    with caplog.at_level(logging.INFO, logger="sovabids.rules"):
        apply_rules(source_path=str(source), bids_path=str(bids), rules=rules, persist=False)

    assert not (bids / "code").exists()
    assert any("Software versions:" in rec.message for rec in caplog.records)
