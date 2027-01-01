"""The scan of the locked packages for known flaws, without the network."""

from __future__ import annotations

import json
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import dependency_scan as scan  # noqa: E402

LOCK = {
    "package": [
        {"name": "libcurl", "version": "8.23.0", "dependencies": {"openssl": ">=3"}},
        {"name": "vtk-base", "version": "9.7.0", "dependencies": {"python": ">=3.12"}},
        {"name": "vtk-base", "version": "9.7.0", "dependencies": {"python": ">=3.12"}},
        {"name": "gmp", "version": "6.3.0", "dependencies": {}},
    ]
}


def _report(*groups: dict[str, Any], flaws: tuple[dict[str, Any], ...] = ()) -> dict[str, Any]:
    package = {"name": "lib", "version": "1.0"}
    found = {"package": package, "groups": list(groups), "vulnerabilities": list(flaws)}
    return {"results": [{"packages": [found]}]}


def test_each_kind_of_package_is_looked_up_its_way() -> None:
    asked: list[tuple[str, str]] = []

    def commit(repository: str, tag: str) -> str:
        asked.append((repository, tag))
        return "abc"

    data, others = scan.scanner_input(LOCK, commit)
    assert [entry["package"] for entry in data["results"][0]["packages"]] == [
        {"name": "libcurl", "version": "8.23.0", "commit": "abc"},
        {"name": "vtk", "version": "9.7.0", "ecosystem": "PyPI"},
    ]
    assert asked == [("https://github.com/curl/curl", "curl-8_23_0")]
    assert others == ["gmp 6.3.0"]


def test_a_release_without_its_tag_is_an_error() -> None:
    """The scanner would find nothing, and say that all is well."""
    with pytest.raises(scan.ScanError, match=r"libcurl 8\.23\.0: .* has no tag curl-8_23_0"):
        scan.scanner_input(LOCK, lambda *_: None)


def test_the_libraries_are_in_the_lock() -> None:
    lock = yaml.load((ROOT / "conda-lock.yml").read_text(encoding="utf-8"), yaml.CSafeLoader)
    names = {name for name, _ in scan.locked(lock)}
    assert not scan.LIBRARIES.keys() - names
    assert not scan.PYPI_NAMES.keys() - names


@pytest.mark.parametrize(("score", "code"), [("7.0", 1), ("9.8", 1), ("6.9", 0), ("", 0)])
def test_only_a_high_or_critical_flaw_fails(tmp_path: Path, score: str, code: int) -> None:
    report, config = tmp_path / "found.json", tmp_path / "osv-scanner.toml"
    report.write_text(json.dumps(_report({"ids": ["CVE-1"], "max_severity": score})))
    config.write_text("")
    assert scan.main(["check", str(report), "--config", str(config)]) == code


def test_a_severity_in_words_counts() -> None:
    flaw = {"id": "CURL-1", "database_specific": {"severity": "High"}}
    assert scan.findings(_report({"ids": ["CURL-1"]}, flaws=(flaw,))) == [(7.0, "lib 1.0: CURL-1")]
    assert scan.findings(_report({"ids": ["OSV-1"]}, flaws=({"id": "OSV-1"},)))[0][0] is None


def test_an_exception_needs_its_reason_and_its_date() -> None:
    config = tomllib.loads('[[IgnoredVulns]]\nid = "CVE-1"\nreason = " "\n[[PackageOverrides]]\n')
    assert scan.exception_problems(config) == [
        "PackageOverrides: only IgnoredVulns is used here",
        "CVE-1: write the reason",
        "CVE-1: write the date it ends (effectiveUntil)",
    ]


def test_the_exceptions_of_the_project_are_complete() -> None:
    config = tomllib.loads((ROOT / "osv-scanner.toml").read_text(encoding="utf-8"))
    assert scan.exception_problems(config) == []
