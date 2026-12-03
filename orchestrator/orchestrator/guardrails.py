"""Policy guardrails — enforced before any high-impact action.

The assignment requires policy guardrails for security, compliance and
change control. These run inside the orchestrator (defence in depth: the
service enforces the same URL rules again server-side).
"""

import re
from pathlib import Path
from pathlib import PurePosixPath

# --- URL policy (mirrors the service-side SSRF guard) -----------------------
_PRIVATE_HOST = re.compile(
    r"^(localhost|::1|127\.\d+\.\d+\.\d+|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+"
    r"|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+)$", re.IGNORECASE)


def validate_target_url(url: str) -> tuple[bool, str]:
    """Return (ok, reason). Only public http(s) targets are acceptable."""
    if not url or len(url) > 2048:
        return False, "URL is empty or too long"
    if not re.match(r"^https?://", url, re.IGNORECASE):
        return False, "URL must use http or https"
    host = re.sub(r"^https?://", "", url, flags=re.IGNORECASE).split("/")[0].split(":")[0]
    if _PRIVATE_HOST.match(host):
        return False, f"URL points at a private/local host ({host})"
    return True, ""


# --- Secret scanning ---------------------------------------------------------
SECRET_PATTERNS = {
    "aws_access_key": re.compile(r"AKIA[0-9A-Z]{16}"),
    "github_token": re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    "generic_api_key": re.compile(r"(?i)(api[_-]?key|secret|passwd|password)\s*[:=]\s*['\"][^'\"]{8,}['\"]"),
    "private_key": re.compile(r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "bearer_token": re.compile(r"Bearer [A-Za-z0-9\-._~+/]{20,}"),
}


def scan_for_secrets(text: str) -> list[str]:
    """Return the kinds of secrets found in generated text (never the values)."""
    return [kind for kind, pattern in SECRET_PATTERNS.items() if pattern.search(text)]


# --- Change-control policy ----------------------------------------------------
ALLOWED_CHANGE_ROOTS = ("shortener/", "scenarios/output/")
FORBIDDEN_PATHS = (".env", "credentials", ".ssh/", "id_rsa", ".pem", ".key")


def validate_patch_text(text: str, allowed_roots: tuple[str, ...] =
                        ALLOWED_CHANGE_ROOTS) -> tuple[bool, list[str]]:
    """Validate every destination path in a unified patch before applying it."""
    problems = []
    paths = [line[len("+++ b/"):].strip()
             for line in text.splitlines() if line.startswith("+++ b/")]
    if not paths:
        return False, ["patch contains no destination files"]

    for raw_path in paths:
        path = PurePosixPath(raw_path)
        normalized = path.as_posix()
        if path.is_absolute() or ".." in path.parts or "\\" in raw_path:
            problems.append(f"patch path escapes workspace: {raw_path}")
            continue
        if not any(normalized.startswith(root) for root in allowed_roots):
            problems.append(f"patch path is outside allowed roots: {raw_path}")
        if any(fragment in normalized for fragment in FORBIDDEN_PATHS):
            problems.append(f"patch touches forbidden path fragment: {raw_path}")

    found = scan_for_secrets(text)
    if found:
        problems.append(f"patch contains secret-like content: {found}")
    return not problems, problems


def check_change_plan(plan: dict, repo_root: str) -> tuple[bool, list[str]]:
    """Validate a change plan before the Implement stage touches the disk."""
    problems = []
    kind = plan.get("kind")
    if kind not in ("patch", "materialize"):
        problems.append(f"unknown change-plan kind: {kind!r}")
        return False, problems
    if kind == "patch":
        patch = Path(plan.get("patch", ""))
        if not patch.is_absolute():
            patch = Path(repo_root) / patch
        if not patch.exists():
            problems.append(f"patch file does not exist: {patch}")
        else:
            text = patch.read_text(errors="replace")
            valid, patch_problems = validate_patch_text(text)
            problems.extend(patch_problems)
    if kind == "materialize":
        source_ref = plan.get("source_ref", "")
        if not source_ref:
            problems.append("materialize plan is missing source_ref")
    return (not problems), problems


# --- Tool-call budget ----------------------------------------------------------
MAX_TOOL_CALLS_PER_RUN = 50


def check_tool_budget(calls_made: int) -> tuple[bool, str]:
    if calls_made >= MAX_TOOL_CALLS_PER_RUN:
        return False, f"tool-call budget exceeded ({calls_made}/{MAX_TOOL_CALLS_PER_RUN})"
    return True, ""
