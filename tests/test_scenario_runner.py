from scenarios.run_scenario import _directory_differences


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