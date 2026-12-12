import re

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from fastapi.security import OAuth2PasswordRequestForm

from backend.database.models import User, UserRole
from backend.database.session import SessionLocal
from backend.security import create_token_pair, hash_password, limiter, verify_password

router = APIRouter(prefix="/api/auth", tags=["authentication"])
EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
SELF_SERVICE_ROLES = {
    UserRole.VIEWER.value: UserRole.VIEWER,
    UserRole.PRICING_ANALYST.value: UserRole.PRICING_ANALYST,
    UserRole.DISPATCHER.value: UserRole.DISPATCHER,
}


class RegistrationRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=128)
    tenant_id: str = Field(default="mfc_navi_mumbai", min_length=1, max_length=100)
    role: str = Field(default=UserRole.VIEWER.value, min_length=1, max_length=32)


@router.post("/login")
@limiter.limit("5/minute")
async def login(
    request: Request, response: Response, form: OAuth2PasswordRequestForm = Depends()
):
    async with SessionLocal() as session:
        user = await session.scalar(select(User).where(User.email == form.username.lower()))
    if (
        user is None
        or not user.is_active
        or not verify_password(form.password, user.hashed_password)
    ):
        raise HTTPException(
            status_code=401,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return {
        **create_token_pair(user),
        "user": {
            "id": user.id,
            "email": user.email,
            "role": user.role.value,
            "tenant_id": user.tenant_id,
        },
    }


@router.post("/register", status_code=201)
@limiter.limit("5/minute")
async def register(request: Request, response: Response, body: RegistrationRequest):
    email = body.email.strip().lower()
    if not EMAIL_PATTERN.fullmatch(email):
        raise HTTPException(status_code=422, detail="A valid email address is required")
    role_name = body.role.strip().upper()
    if role_name == UserRole.ADMIN.value:
        raise HTTPException(status_code=403, detail="Administrator accounts cannot self-register")
    role = SELF_SERVICE_ROLES.get(role_name)
    if role is None:
        raise HTTPException(
            status_code=422,
            detail="Role must be VIEWER, PRICING_ANALYST, or DISPATCHER",
        )

    async with SessionLocal() as session:
        if await session.scalar(select(User.id).where(User.email == email)) is not None:
            raise HTTPException(status_code=409, detail="An account with this email already exists")
        user = User(
            email=email,
            hashed_password=hash_password(body.password),
            role=role,
            tenant_id=body.tenant_id.strip() or "mfc_navi_mumbai",
            is_active=True,
        )
        session.add(user)
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            raise HTTPException(
                status_code=409, detail="An account with this email already exists"
            )
        await session.refresh(user)

    return {
        **create_token_pair(user),
        "user": {
            "id": user.id,
            "email": user.email,
            "role": user.role.value,
            "tenant_id": user.tenant_id,
        },
    }
