from orchestrator import guardrails


def test_public_url_ok():
    ok, _ = guardrails.validate_target_url("https://example.com/some/page")
    assert ok


def test_private_hosts_rejected():
    for url in ("http://localhost:8080/admin", "http://127.0.0.1/x",
                "http://10.0.0.5/internal", "http://192.168.1.1/",
                "http://172.17.0.2/"):
        ok, reason = guardrails.validate_target_url(url)
        assert not ok, url
        assert reason


def test_non_http_rejected():
    ok, _ = guardrails.validate_target_url("ftp://example.com/file")
    assert not ok


def test_secret_scan_finds_kinds_not_values():
    found = guardrails.scan_for_secrets("key = 'AKIAIOSFODNN7EXAMPLE'")
    assert found == ["aws_access_key"]
    assert guardrails.scan_for_secrets("nothing sensitive here") == []


def test_change_plan_rejects_missing_patch(tmp_path):
    ok, problems = guardrails.check_change_plan(
        {"kind": "patch", "patch": "scenarios/fixtures/nope.patch"}, str(tmp_path))
    assert not ok
    assert problems


def test_change_plan_rejects_forbidden_paths(tmp_path):
    patch = tmp_path / "evil.patch"
    patch.write_text("diff --git a/.env b/.env\n")
    ok, problems = guardrails.check_change_plan(
        {"kind": "patch", "patch": str(patch)}, str(tmp_path))
    assert not ok


def test_generated_patch_paths_must_stay_in_allowed_roots():
    ok, problems = guardrails.validate_patch_text(
        "diff --git a/shortener/src/A.java b/shortener/src/A.java\n"
        "+++ b/shortener/src/A.java\n")
    assert ok
    ok, problems = guardrails.validate_patch_text(
        "diff --git a/README.md b/README.md\n+++ b/README.md\n")
    assert not ok
    assert "outside allowed roots" in problems[0]


def test_generated_patch_rejects_traversal_and_absolute_paths():
    for path in ("shortener/../../outside.txt", "/tmp/outside.txt",
                 r"shortener\..\outside.txt"):
        ok, problems = guardrails.validate_patch_text(f"+++ b/{path}\n")
        assert not ok
        assert problems


def test_tool_budget():
    assert guardrails.check_tool_budget(10)[0]
    assert not guardrails.check_tool_budget(50)[0]
