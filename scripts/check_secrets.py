#!/usr/bin/env python3
"""
Refuses to let secrets, personal data, datasets or model weights reach the public repo.

    python scripts/check_secrets.py            checks what is staged for commit (used by the git hook)
    python scripts/check_secrets.py --all      checks every tracked file (used by GitHub Actions)

Extra private words (real names, account names, phone numbers ...) can be listed one per line in
.git/private-words.txt. That file lives inside .git, so it can never be committed.
"""
import re
import subprocess
import sys
from pathlib import Path

BLOCKED_NAMES = [
    (r"(^|/)\.env($|\.(?!example$))", ".env files hold secrets"),
    (r"\.(onnx|pt|pth|safetensors)$", "model weights must not be shared (dataset licence)"),
    (r"\.(pem|key|p12|pfx)$", "private key file"),
    (r"(^|/)DEMO_LOGINS", "local demo passwords"),
    (r"(^|/)(id_rsa|id_ed25519)", "SSH key"),
    (r"\.(sqlite3?|db|dump)$", "database file"),
]
PATTERNS = [
    (r"gh[opsu]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}", "GitHub token"),
    (r"AKIA[0-9A-Z]{16}", "AWS access key"),
    (r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----", "private key"),
    (r"(?i)(?:private[_-]?key|secret[_-]?key|mnemonic)[\"']?\s*[:=]\s*[\"'](?:0x)?[0-9a-f]{64}[\"']", "hex private key"),
    (r"(?i)\b(?:password|passwd|pwd)[\"']?\s*[:=]\s*[\"'][^\"'\s{}$<>]{8,}[\"']", "hard-coded password"),
    (r"xox[baprs]-[A-Za-z0-9-]{10,}", "Slack token"),
    (r"[A-Za-z0-9._%+-]+@(?:gmail|outlook|hotmail|yahoo|icloud)\.[a-z.]+", "personal email address"),
    (r"(?<![\w.])(?:\+91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?![\w.])", "looks like a real Indian mobile number"),
    (r"\bSCM\d{2}[A-Z]{2}\d{3}\b", "college register number"),
    (r"(?i)[A-Z]:\\+Users\\+[^\\\s\"']+", "personal folder path"),
]
ALLOW_MARK = "check-secrets: allow"      # put this on a line that is a deliberate false positive
TEXT_LIMIT = 2_000_000
MAX_FILE = 5_000_000


def git(*args, binary=False):
    out = subprocess.run(["git", *args], capture_output=True, check=True).stdout
    return out if binary else out.decode("utf-8", "replace")


def main() -> int:
    check_all = "--all" in sys.argv
    listing = git("ls-files", "-z") if check_all else git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z")
    files = [f for f in listing.split("\0") if f]
    words = []
    private = Path(git("rev-parse", "--git-dir").strip()) / "private-words.txt"
    if private.exists():
        words = [w.strip() for w in private.read_text(encoding="utf-8").splitlines() if w.strip()]

    problems = []
    for name in files:
        for pattern, why in BLOCKED_NAMES:
            if re.search(pattern, name):
                problems.append(f"{name}: {why}")
        data = Path(name).read_bytes() if check_all else git("show", f":{name}", binary=True)
        if len(data) > MAX_FILE:
            problems.append(f"{name}: {len(data) / 1e6:.1f} MB is too large for the repo")
        if b"\0" in data[:8000] or len(data) > TEXT_LIMIT or name.endswith("package-lock.json"):
            continue
        for number, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            if ALLOW_MARK in line:
                continue
            for pattern, why in PATTERNS:
                if re.search(pattern, line):
                    problems.append(f"{name}:{number}: {why}")
            for word in words:
                if re.search(rf"(?i)(?<![a-z]){re.escape(word)}(?![a-z])", line):
                    problems.append(f"{name}:{number}: private word")
    if problems:
        print("Commit blocked. Remove these before pushing to the public repo:")
        print("\n".join("  - " + p for p in problems[:60]))
        return 1
    print(f"Secret check passed ({len(files)} files).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
