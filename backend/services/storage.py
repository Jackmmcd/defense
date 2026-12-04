"""Raw source storage on disk (content-addressed)."""
from __future__ import annotations

from pathlib import Path

from backend.config import PROJECT_ROOT, get_settings
from backend.parsers.text_utils import sha256


def _rel(p: Path) -> str:
    try:
        return str(p.relative_to(PROJECT_ROOT)).replace("\\", "/")
    except ValueError:
        return str(p)


def save_html(kind: str, key: str, html: str) -> tuple[str, str]:
    """Save HTML under storage/html/<kind>/<key>/<hash>.html; returns (path, content_hash)."""
    h = sha256(html)
    d = get_settings().html_dir / kind / key
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{h[:16]}.html"
    if not p.exists():
        p.write_text(html, encoding="utf-8")
    return _rel(p), h


def read_html(path: str) -> str:
    p = Path(path)
    if not p.is_absolute():
        p = PROJECT_ROOT / p
    return p.read_text(encoding="utf-8")
