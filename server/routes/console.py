"""Public UI shell and an exact asset allowlist. Never serve the repository."""
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

router = APIRouter(include_in_schema=False)
ROOT = Path(__file__).resolve().parents[2]
ASSETS = {
    "three.min.js": ROOT / "web" / "vendor" / "three.min.js",
    "OrbitControls.js": ROOT / "web" / "vendor" / "OrbitControls.js",
    "desktop.js": ROOT / "web" / "desktop.js",
    "overnight.js": ROOT / "web" / "overnight.js",
    "companion.js": ROOT / "web" / "companion.js",
}
HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; "
        "connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
}


@router.get("/console")
def console():
    return FileResponse(ROOT / "aura_web_ui.html", media_type="text/html", headers=HEADERS)


@router.get("/console/assets/{name}")
def console_asset(name: str):
    path = ASSETS.get(name)
    if path is None or not path.is_file():
        raise HTTPException(404, "Asset not found")
    return FileResponse(path, media_type="text/javascript", headers=HEADERS)
