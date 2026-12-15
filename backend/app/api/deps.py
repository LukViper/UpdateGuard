from __future__ import annotations

import hmac

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.rate_limit import limiter
from app.core.security import hash_token
from app.db.models import Device
from app.db.session import get_db
from app.services.jobs import JobManager

_bearer = HTTPBearer(auto_error=False)


def client_ip(request: Request) -> str:
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def current_device(creds: HTTPAuthorizationCredentials | None = Depends(_bearer), db: Session = Depends(get_db)) -> Device:
    if creds is None or creds.scheme.lower() != "bearer":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "device token required", headers={"WWW-Authenticate": "Bearer"})
    device = db.scalar(select(Device).where(Device.token_hash == hash_token(creds.credentials)))
    if device is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid device token", headers={"WWW-Authenticate": "Bearer"})
    return device


def owned_device(device_id: str, device: Device = Depends(current_device)) -> Device:
    if device.id != device_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "device not found")
    return device


def app_settings(request: Request) -> Settings:
    return getattr(request.app.state, "settings", None) or get_settings()


def rate_limit_register(request: Request, settings: Settings = Depends(app_settings)) -> None:
    ip = client_ip(request)
    if not limiter.allow(f"register:{ip}", settings.register_rate_limit_per_hour, 3600.0):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "registration rate limit exceeded; try again later")


def rate_limit_assess(
    request: Request,
    device: Device = Depends(owned_device),
    settings: Settings = Depends(app_settings),
) -> Device:
    ip = client_ip(request)
    if not limiter.allow(f"assess-ip:{ip}", settings.assess_rate_limit_per_hour * 2, 3600.0):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "assessment rate limit exceeded; try again later")
    if not limiter.allow(f"assess-device:{device.id}", settings.assess_rate_limit_per_hour, 3600.0):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "assessment rate limit exceeded; try again later")
    return device


def jobs(request: Request) -> JobManager:
    return request.app.state.jobs


def require_admin(x_admin_token: str | None = Header(default=None), settings: Settings = Depends(get_settings)) -> None:
    if not settings.admin_token:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "manual resolutions are disabled (UG_ADMIN_TOKEN not set)")
    if not x_admin_token or not hmac.compare_digest(x_admin_token, settings.admin_token):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid admin token")
