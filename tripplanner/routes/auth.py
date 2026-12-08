from typing import Any
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Depends, Request, Response

from tripplanner.auth import auth_attempt_key, require_user
from tripplanner.config import Settings
from tripplanner.errors import ErrorCode, TripPlannerError
from tripplanner.models import (
    DeleteAccountRequest,
    LoginRequest,
    PasswordResetConfirmRequest,
    PasswordResetRequest,
    RegisterRequest,
    ResendVerificationRequest,
    VerifyEmailRequest,
)
from tripplanner.storage.store import TripPlannerStore


def build_auth_router(
    app_settings: Settings,
    repository: TripPlannerStore,
) -> APIRouter:
    router = APIRouter()
    expose_dev_email_links = (
        app_settings.email_backend == "development"
        and app_settings.app_env != "production"
    )

    def _cookie_secure() -> bool:
        return (
            app_settings.session_cookie_secure
            if app_settings.session_cookie_secure is not None
            else app_settings.app_env == "production"
        )

    def set_session_cookie(response: Response, token: str) -> None:
        response.set_cookie(
            "tripplanner_session",
            token,
            max_age=app_settings.session_ttl_hours * 3600,
            httponly=True,
            secure=_cookie_secure(),
            samesite="lax",
            path="/",
        )

    def clear_session_cookie(response: Response) -> None:
        response.delete_cookie(
            "tripplanner_session",
            path="/",
            httponly=True,
            secure=_cookie_secure(),
            samesite="lax",
        )

    def make_verification_url(token: str) -> str:
        if expose_dev_email_links:
            return f"/verify-email#token={quote(token, safe='')}"
        base_url = str(app_settings.public_base_url).rstrip("/")
        return f"{base_url}/verify-email#token={quote(token, safe='')}"

    def make_password_reset_url(token: str) -> str:
        if expose_dev_email_links:
            return f"/reset-password#token={quote(token, safe='')}"
        base_url = str(app_settings.public_base_url).rstrip("/")
        return f"{base_url}/reset-password#token={quote(token, safe='')}"

    async def send_verification(
        request: Request, user: dict[str, Any]
    ) -> str | None:
        token = await request.app.state.auth_service.issue_email_verification(
            user["id"]
        )
        verification_url = make_verification_url(token)
        await request.app.state.email_sender.send_verification(
            user["email"], verification_url
        )
        if expose_dev_email_links:
            return verification_url
        return None

    @router.post(
        "/api/v1/auth/register", status_code=201, summary="Створити обліковий запис"
    )
    async def register(payload: RegisterRequest, request: Request):
        request.app.state.auth_service.validate_origin(request)
        client_ip = request.client.host if request.client else "unknown"
        attempt_key = auth_attempt_key("register", client_ip)
        if not await repository.record_login_attempt(attempt_key, 900, 10):
            raise TripPlannerError(ErrorCode.RATE_LIMITED, retry_after=900)
        await request.app.state.auth_service.register(payload.email, payload.password)
        return {
            "message": "Обліковий запис створено. Тепер можна увійти.",
        }

    @router.post(
        "/api/v1/auth/verify-email",
        summary="Підтвердити електронну пошту",
    )
    async def verify_email(payload: VerifyEmailRequest, request: Request):
        request.app.state.auth_service.validate_origin(request)
        user = await request.app.state.auth_service.verify_email(payload.token)
        if user is None:
            raise TripPlannerError(ErrorCode.INVALID_VERIFICATION_TOKEN)
        return {"message": "Електронну пошту підтверджено. Тепер можна увійти."}

    @router.post(
        "/api/v1/auth/resend-verification",
        summary="Повторно надіслати лист підтвердження",
    )
    async def resend_verification(
        payload: ResendVerificationRequest,
        request: Request,
    ):
        request.app.state.auth_service.validate_origin(request)
        client_ip = request.client.host if request.client else "unknown"
        attempt_key = auth_attempt_key(
            "resend-verification",
            f"{client_ip}:{payload.email}",
        )
        if not await repository.record_login_attempt(attempt_key, 900, 3):
            raise TripPlannerError(ErrorCode.RATE_LIMITED, retry_after=900)
        user = await repository.get_user_by_email(payload.email)
        verification_url = None
        if user is not None and not user.get("email_verified", False):
            verification_url = await send_verification(request, user)
        elif expose_dev_email_links:
            verification_url = make_verification_url(uuid4().hex)
        return {
            "message": "Якщо для цієї адреси є непідтверджений обліковий запис, ми надіслали лист.",
            "verification_url": verification_url,
            "development_only": expose_dev_email_links,
        }

    @router.post(
        "/api/v1/auth/password-reset",
        summary="Запросити відновлення пароля",
    )
    async def request_password_reset(
        payload: PasswordResetRequest,
        request: Request,
    ):
        request.app.state.auth_service.validate_origin(request)
        client_ip = request.client.host if request.client else "unknown"
        attempt_key = auth_attempt_key(
            "password-reset",
            f"{client_ip}:{payload.email}",
        )
        if not await repository.record_login_attempt(attempt_key, 900, 3):
            raise TripPlannerError(ErrorCode.RATE_LIMITED, retry_after=900)
        user = await repository.get_user_by_email(payload.email)
        reset_url = None
        if user is not None:
            token = await request.app.state.auth_service.issue_password_reset(
                user["id"]
            )
            reset_url = make_password_reset_url(token)
            await request.app.state.email_sender.send_password_reset(
                user["email"], reset_url
            )
            if not expose_dev_email_links:
                reset_url = None
        elif expose_dev_email_links:
            reset_url = make_password_reset_url(uuid4().hex)
        return {
            "message": "Якщо обліковий запис із цією адресою існує, ми надіслали інструкцію з відновлення.",
            "reset_url": reset_url,
            "development_only": expose_dev_email_links,
        }

    @router.post(
        "/api/v1/auth/password-reset/confirm",
        summary="Задати новий пароль",
    )
    async def confirm_password_reset(
        payload: PasswordResetConfirmRequest,
        request: Request,
    ):
        request.app.state.auth_service.validate_origin(request)
        client_ip = request.client.host if request.client else "unknown"
        attempt_key = auth_attempt_key("password-reset-confirm", client_ip)
        if not await repository.record_login_attempt(attempt_key, 900, 10):
            raise TripPlannerError(ErrorCode.RATE_LIMITED, retry_after=900)
        await request.app.state.auth_service.reset_password(
            payload.token, payload.password
        )
        return {"message": "Пароль змінено. Увійдіть із новим паролем."}

    @router.post("/api/v1/auth/login", summary="Увійти до облікового запису")
    async def login(payload: LoginRequest, request: Request, response: Response):
        request.app.state.auth_service.validate_origin(request)
        client_ip = request.client.host if request.client else "unknown"
        attempt_key = auth_attempt_key("login", client_ip)
        user, token, csrf_token = await request.app.state.auth_service.login(
            payload.email, payload.password, attempt_key
        )
        set_session_cookie(response, token)
        return {
            "user": {"id": user["id"], "email": user["email"]},
            "csrf_token": csrf_token,
        }

    @router.get("/api/v1/auth/me", summary="Перевірити активний обліковий запис")
    async def current_user(
        user: dict[str, Any] = Depends(require_user),
    ) -> dict[str, Any]:
        return {
            "user": {"id": user["id"], "email": user["email"]},
            "csrf_token": user["csrf_token"],
        }

    @router.delete(
        "/api/v1/auth/account",
        status_code=204,
        summary="Безповоротно видалити обліковий запис і всі подорожі",
    )
    async def delete_account(
        payload: DeleteAccountRequest,
        request: Request,
        response: Response,
        user: dict[str, Any] = Depends(require_user),
    ) -> None:
        client_ip = request.client.host if request.client else "unknown"
        attempt_key = auth_attempt_key(
            f"delete-account:{user['id']}",
            client_ip,
        )
        if not await repository.record_login_attempt(attempt_key, 900, 5):
            raise TripPlannerError(ErrorCode.RATE_LIMITED, retry_after=900)
        await request.app.state.auth_service.delete_account(
            user["id"], payload.password
        )
        await repository.clear_login_attempts(attempt_key)
        clear_session_cookie(response)

    @router.post(
        "/api/v1/auth/logout", status_code=204, summary="Вийти з облікового запису"
    )
    async def logout(
        request: Request,
        response: Response,
        _: dict[str, Any] = Depends(require_user),
    ) -> None:
        await request.app.state.auth_service.logout(request)
        clear_session_cookie(response)

    return router
