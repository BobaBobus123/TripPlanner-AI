from pathlib import Path

from fastapi.responses import HTMLResponse


INDEX_HTML_PATH = Path(__file__).parent / "static" / "index.html"


def index_page() -> HTMLResponse:
    return HTMLResponse(INDEX_HTML_PATH.read_text(encoding="utf-8"))
