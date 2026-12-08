from typing import Any

from fastapi import APIRouter, Depends

from tripplanner.auth import require_user
from tripplanner.config import Settings
from tripplanner.errors import ErrorCode, TripPlannerError
from tripplanner.models import ProviderModeRequest
from tripplanner.storage.store import TripPlannerStore


def build_settings_router(
    app_settings: Settings,
    repository: TripPlannerStore,
) -> APIRouter:
    router = APIRouter()

    def is_app_admin(user: dict[str, Any]) -> bool:
        return bool(
            app_settings.app_admin_email
            and user.get("email", "").strip().lower() == app_settings.app_admin_email
        )

    def provider_settings(mode: str, user: dict[str, Any]) -> dict[str, Any]:
        available_modes = ["mock"]
        if app_settings.ollama_available:
            available_modes.append("ollama")
        if app_settings.openai_compat_available:
            available_modes.append("openai_compat")
        return {
            "mode": mode,
            "available_modes": available_modes,
            "is_admin": is_app_admin(user),
            "admin_configured": app_settings.app_admin_email is not None,
            "model": (
                app_settings.ollama_model
                if mode == "ollama"
                else app_settings.openai_compat_model
                if mode == "openai_compat"
                else None
            ),
        }

    @router.get("/api/v1/settings/provider", summary="Перевірити режим AI-провайдера")
    async def get_provider_settings(
        user: dict[str, Any] = Depends(require_user),
    ) -> dict[str, Any]:
        mode = await repository.get_provider_mode(
            app_settings.default_provider_mode
        )
        return provider_settings(mode, user)

    @router.put("/api/v1/settings/provider", summary="Змінити глобальний режим AI")
    async def update_provider_settings(
        payload: ProviderModeRequest,
        user: dict[str, Any] = Depends(require_user),
    ) -> dict[str, Any]:
        if not is_app_admin(user):
            raise TripPlannerError(ErrorCode.NOT_FOUND)
        if (
            payload.mode == "openai_compat"
            and not app_settings.openai_compat_available
        ):
            raise TripPlannerError(ErrorCode.PROVIDER_UNAVAILABLE)
        if payload.mode == "ollama" and not app_settings.ollama_available:
            raise TripPlannerError(ErrorCode.PROVIDER_UNAVAILABLE)
        await repository.set_provider_mode(payload.mode)
        return provider_settings(payload.mode, user)

    @router.get(
        "/api/v1/settings/account-provider",
        summary="Перевірити особистий режим AI",
    )
    async def get_account_provider_settings(
        user: dict[str, Any] = Depends(require_user),
    ) -> dict[str, Any]:
        default_mode = await repository.get_provider_mode(
            app_settings.default_provider_mode
        )
        account_mode = await repository.get_account_provider_mode(user["id"])
        mode = account_mode or default_mode
        return {
            "mode": mode,
            "default_mode": default_mode,
            "uses_global_default": account_mode is None,
            **provider_settings(mode, user),
        }

    @router.put(
        "/api/v1/settings/account-provider",
        summary="Зберегти особистий режим AI",
    )
    async def update_account_provider_settings(
        payload: ProviderModeRequest,
        user: dict[str, Any] = Depends(require_user),
    ) -> dict[str, Any]:
        if (
            payload.mode == "openai_compat"
            and not app_settings.openai_compat_available
        ):
            raise TripPlannerError(ErrorCode.PROVIDER_UNAVAILABLE)
        if payload.mode == "ollama" and not app_settings.ollama_available:
            raise TripPlannerError(ErrorCode.PROVIDER_UNAVAILABLE)
        await repository.set_account_provider_mode(user["id"], payload.mode)
        default_mode = await repository.get_provider_mode(
            app_settings.default_provider_mode
        )
        return {
            "mode": payload.mode,
            "default_mode": default_mode,
            "uses_global_default": False,
            **provider_settings(payload.mode, user),
        }

    return router
