import os

import pytest

from scenarios.run_scenario import _directory_differences, _scenario_lock, _tools_env


def test_scenario_lock_rejects_a_concurrent_run():
    with _scenario_lock("lock-test"):
        with pytest.raises(RuntimeError, match="already running"):
            with _scenario_lock("lock-test"):
                pass


def test_tools_env_adds_configured_maven_and_java_bins(tmp_path, monkeypatch):
    maven_home = tmp_path / "maven"
    java_home = tmp_path / "jdk"
    (maven_home / "bin").mkdir(parents=True)
    (java_home / "bin").mkdir(parents=True)
    monkeypatch.setenv("MAVEN_HOME", str(maven_home))
    monkeypatch.setenv("JAVA_HOME", str(java_home))
    monkeypatch.setenv("PATH", "existing-path")

    env = _tools_env()

    assert env["PATH"].split(os.pathsep)[:2] == [
        str(maven_home / "bin"), str(java_home / "bin")]


def test_directory_comparison_ignores_generated_directories(tmp_path):
    work = tmp_path / "work"
    expected = tmp_path / "expected"
    (work / "src").mkdir(parents=True)
    (expected / "src").mkdir(parents=True)
    (work / "src" / "Main.java").write_text("same")
    (expected / "src" / "Main.java").write_text("same")
    (work / "target").mkdir()
    (expected / "target").mkdir()
    (work / "target" / "build.tmp").write_text("work build")
    (expected / "target" / "build.tmp").write_text("expected build")

    assert _directory_differences(work, expected) == []


def test_directory_comparison_reports_content_and_presence_differences(tmp_path):
    work = tmp_path / "work"
    expected = tmp_path / "expected"
    work.mkdir()
    expected.mkdir()
    (work / "changed.txt").write_text("work")
    (expected / "changed.txt").write_text("expected")
    (expected / "missing.txt").write_text("expected only")

    assert _directory_differences(work, expected) == [
        "changed.txt",
        "missing.txt",
    ]