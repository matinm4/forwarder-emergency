from pathlib import Path
import re

from src.config_schema import INVITE_LEAK_RE, SESSION_LEAK_RE

REPO_ROOT = Path(".")
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".venv", "venv"}
# Only test files use fake synthetic strings like "FakeHash999" to test redaction
SKIP_FILES = {
    "test_config_schema.py",
    "test_cleaner.py",
    "test_filters.py",
    "test_dashboard.py",
    "test_security_no_leaks.py",
}
HEX32_SECRET_RE = re.compile(r"\bapi_hash\s*[:=]\s*['\"]?[0-9a-f]{32}['\"]?", re.IGNORECASE)


def test_no_sensitive_tokens_or_private_invites_in_repo():
    offenders: list[str] = []
    for path in REPO_ROOT.rglob("*"):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if not path.is_file() or path.name in SKIP_FILES:
            continue
        if path.name == ".env" or path.suffix in {".session", ".pyc", ".png", ".jpg"}:
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if SESSION_LEAK_RE.search(content):
            offenders.append(f"{path}: potential Telethon session string")
        if HEX32_SECRET_RE.search(content):
            offenders.append(f"{path}: potential hardcoded api_hash")
        # Allow .env.example placeholder
        if path.name != ".env.example" and INVITE_LEAK_RE.search(content):
            offenders.append(f"{path}: plaintext private Telegram invite link")

    assert not offenders, "Sensitive data leak detected:\n" + "\n".join(offenders)
