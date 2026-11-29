import os
from pathlib import Path


def load_dotenv(path: Path = Path(".env")) -> None:
    # shortcut: minimal KEY=VALUE reader, no quoting rules; switch to python-dotenv if .env grows.
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.strip().startswith("#") and value.strip():
                os.environ.setdefault(key.strip(), value.strip())
