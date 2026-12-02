import hashlib
from pathlib import Path

from fastapi.responses import HTMLResponse


STATIC_DIR = Path(__file__).parent / "static"
INDEX_HTML_PATH = STATIC_DIR / "index.html"


def _asset_version() -> str:
    digest = hashlib.sha256()
    for rel_path in ("css/styles.css", "js/app.js"):
        target = STATIC_DIR / rel_path
        if target.exists():
            digest.update(target.read_bytes())
    return digest.hexdigest()[:10]


def index_page() -> HTMLResponse:
    version = _asset_version()
    html = INDEX_HTML_PATH.read_text(encoding="utf-8")
    html = html.replace(
        'href="/assets/css/styles.css"',
        f'href="/assets/css/styles.css?v={version}"',
    ).replace(
        'await import("/assets/js/app.js")',
        f'await import("/assets/js/app.js?v={version}")',
    )
    return HTMLResponse(
        html,
        headers={"Cache-Control": "no-store"},
    )
