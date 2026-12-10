from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import auth_rate_limiter, enforce_rate_limit, get_current_admin
from app.db.models import User
from app.db.session import get_db
from app.logging_config import get_logger
from app.schemas.auth import ChangePasswordRequest, LoginRequest, TokenResponse, UserResponse
from app.security.auth import (
    create_access_token,
    hash_password,
    password_needs_rehash,
    verify_password,
)

logger = get_logger(__name__)
router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    enforce_rate_limit(auth_rate_limiter, request, "auth_login")

    user = await db.scalar(select(User).where(User.username == payload.username.strip()))
    if user is None or not verify_password(payload.password, user.password_hash):
        logger.warning("auth_login_failed", username=payload.username.strip())
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is disabled",
        )

    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(payload.password)
    user.last_login_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(user)

    token, expires_at = create_access_token(
        user_id=user.id,
        username=user.username,
        is_admin=user.is_admin,
    )
    logger.info("auth_login_succeeded", username=user.username)
    return TokenResponse(
        access_token=token,
        expires_at=expires_at,
        user=UserResponse.model_validate(user),
    )


@router.get("/me", response_model=UserResponse)
async def me(current_user: User = Depends(get_current_admin)) -> UserResponse:
    return UserResponse.model_validate(current_user)


@router.post("/change-password")
async def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    current_user: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    enforce_rate_limit(auth_rate_limiter, request, "auth_change_pw")
    if not verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )
    current_user.password_hash = hash_password(payload.new_password)
    await db.commit()
    logger.info("auth_password_changed", username=current_user.username)
    return {"status": "password_updated"}


@router.post("/logout")
async def logout(current_user: User = Depends(get_current_admin)) -> dict[str, str]:
    logger.info("auth_logout", username=current_user.username)
    return {"status": "logged_out"}
