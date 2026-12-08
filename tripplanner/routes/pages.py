from uuid import UUID

from fastapi import APIRouter

from tripplanner.ui import index_page


def build_pages_router() -> APIRouter:
    router = APIRouter()

    @router.get("/", include_in_schema=False)
    async def home():
        return index_page()

    @router.get("/login", include_in_schema=False)
    @router.get("/register", include_in_schema=False)
    @router.get("/verify-email", include_in_schema=False)
    @router.get("/forgot-password", include_in_schema=False)
    @router.get("/reset-password", include_in_schema=False)
    @router.get("/dashboard", include_in_schema=False)
    @router.get("/trips", include_in_schema=False)
    @router.get("/account", include_in_schema=False)
    @router.get("/new", include_in_schema=False)
    async def ui_page():
        return index_page()

    @router.get("/trips/{job_id:uuid}", include_in_schema=False)
    async def trip_page(job_id: UUID):
        return index_page()

    return router
