from typing import Dict, Any, Optional
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from app.auth.security import decode_access_token
from app.database import get_raw_database, set_current_shop

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


async def get_current_user(token: str = Depends(oauth2_scheme)) -> Dict[str, Any]:
    """Verifies the JWT, the user, and the shop on every request (SRS FR-01, 5.2).

    The shop_id is taken only from the stored user record (and must match the
    token), then set as the request's tenant so every query is scoped to it.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    payload = decode_access_token(token)
    if payload is None or payload.get("typ") not in (None, "access"):
        raise credentials_exception
    user_id: Optional[str] = payload.get("sub")
    if not user_id:
        raise credentials_exception

    db = get_raw_database()
    user = await db["users"].find_one({"_id": user_id})
    if user is None:
        raise credentials_exception
    if user.get("is_active") is False:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account has been disabled.")

    shop_id = user.get("shop_id")
    if not shop_id or payload.get("shop_id") not in (None, shop_id):
        raise credentials_exception
    shop = await db["shops"].find_one({"_id": shop_id})
    if shop is not None and shop.get("is_active") is False:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This shop has been disabled.")

    set_current_shop(shop_id)
    return user


async def require_owner(current_user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    if current_user.get("role") != "owner":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: Owner role required."
        )
    return current_user


async def require_employee_or_owner(current_user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    role = current_user.get("role")
    if role not in ["owner", "employee"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: Insufficient permissions."
        )
    return current_user
