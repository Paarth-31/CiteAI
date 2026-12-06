"""Fail CI on common provider credentials in checked-in source files."""
from pathlib import Path
import re
import subprocess

PATTERNS = (
    re.compile(r"AIza[0-9A-Za-z_-]{32,}"),
    re.compile(r"(?:gh[pousr]_|github_pat_|sk_live_)[A-Za-z0-9_]{20,}"),
    re.compile(r"(?:GEMINI_API_KEY|INDIAN_KANOON_API_TOKEN)\s*[=:]\s*['\"]?[0-9a-fA-F]{32,}"),
)


def main() -> int:
    filenames = subprocess.check_output(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"])
    flagged = False
    for raw in filenames.split(b"\x00"):
        if not raw:
            continue
        path = Path(raw.decode())
        if path.suffix not in {".py", ".ts", ".tsx", ".js", ".mjs", ".md", ".yml", ".yaml", ".example"} or not path.is_file():
            continue
        for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if any(pattern.search(line) for pattern in PATTERNS):
                print(f"{path}:{line_number}: possible checked-in provider credential")
                flagged = True
    return int(flagged)


if __name__ == "__main__":
    raise SystemExit(main())
