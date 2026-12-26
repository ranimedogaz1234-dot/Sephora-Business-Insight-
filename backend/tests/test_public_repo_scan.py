"""The repository scan accepts Dependabot's sign-off line and still blocks everything else.

Addresses and secrets are assembled at runtime, because the scan also reads this file.
"""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_public_repo.py"
_spec = importlib.util.spec_from_file_location("check_public_repo", SCRIPT)
scan = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(scan)

SUPPORT = "support" + "@github.com"
PERSONAL = "someone" + "@gmail.com"
FAKE_GITHUB_VALUE = "ghp_" + "a1B2" * 9
SIGN_OFF = f"Signed-off-by: dependabot[bot] <{SUPPORT}>"
EMAIL_FOUND = ["personal email address"]


def message_findings(message: str) -> list[str]:
    return list(scan.commit_message_findings(message.encode()))


def test_dependabot_sign_off_is_accepted():
    assert message_findings(f"Bump eslint from 9 to 10\n\n{SIGN_OFF}\n") == []


@pytest.mark.parametrize(
    "line",
    [
        f"Contact {SUPPORT}",
        f"Signed-off-by: Someone Else <{SUPPORT}>",
        f"{SIGN_OFF} {PERSONAL}",
        f"Signed-off-by: dependabot[bot] <{PERSONAL}>",
        f"Signed-off-by: dependabot[bot] <{SUPPORT}.example.dev>",
        f"Signed-off-by: dependabot[bot] <other-{SUPPORT}>",
    ],
)
def test_any_other_line_with_an_address_is_blocked(line):
    assert message_findings(f"Subject\n\n{line}\n") == EMAIL_FOUND


@pytest.mark.parametrize(
    ("extra", "label"),
    [
        (f"Co-authored-by: Someone <{PERSONAL}>", "personal email address"),
        (f"token {FAKE_GITHUB_VALUE}", "GitHub token"),
        ("key AKIA" + "ABCD1234" * 2, "cloud access key"),
        ("-----BEGIN RSA " + "PRIVATE KEY-----", "private key"),
        ("API_" + "KEY=abc123def456", "possible literal credential assignment"),
    ],
)
def test_sign_off_does_not_hide_other_findings(extra, label):
    assert message_findings(f"Subject\n\n{extra}\n{SIGN_OFF}\n") == [label]


def test_address_is_still_blocked_in_files_and_as_commit_author():
    assert list(scan.findings(SIGN_OFF.encode())) == EMAIL_FOUND
    assert scan.personal_email(SUPPORT)


def run_scan(repo: Path, message: str, content: str = "hello\n") -> subprocess.CompletedProcess:
    """Commit once in a new repository and run the real script there, as CI does."""

    def git(*args: str) -> None:
        subprocess.run(["git", "-c", "core.hooksPath=", "-c", "commit.gpgsign=false", *args], cwd=repo, check=True)

    git("init", "-q")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.com")
    (repo / "notes.txt").write_text(content, encoding="utf-8")
    git("add", "notes.txt")
    git("commit", "-q", "-m", message)
    return subprocess.run([sys.executable, str(SCRIPT)], cwd=repo, capture_output=True, text=True)


def test_full_scan_passes_with_a_dependabot_commit(tmp_path):
    result = run_scan(tmp_path, f"Bump eslint\n\n{SIGN_OFF}")
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("message", "content", "expected"),
    [
        (f"Bump\n\nBy {PERSONAL}\n{SIGN_OFF}", "hello\n", "personal email address in commit message"),
        (f"Bump\n\n{SIGN_OFF}", f"{SIGN_OFF}\n", "personal email address: notes.txt"),
        (f"Bump\n\n{SIGN_OFF}", f"{FAKE_GITHUB_VALUE}\n", "GitHub token: notes.txt"),
    ],
)
def test_full_scan_still_fails_on_real_findings(tmp_path, message, content, expected):
    result = run_scan(tmp_path, message, content)
    assert result.returncode == 1
    assert expected in result.stderr
    assert FAKE_GITHUB_VALUE not in result.stderr
