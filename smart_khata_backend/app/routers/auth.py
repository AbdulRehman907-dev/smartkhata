import secrets
import uuid
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, status  # type: ignore
from app.models.schemas import (
    UserRegister, UserLogin, TokenResponse, PasswordChange, PasswordReset, PartnerCreate, utc_now_iso,
)
from app.auth.dependencies import get_current_user, require_owner
from app.database import get_raw_database, run_transaction
from app.auth.security import hash_password, verify_password, create_access_token, needs_rehash

router = APIRouter(prefix="/api/auth", tags=["Auth"])

MAX_FAILED_LOGINS = 5
LOCK_MINUTES = 15
MIN_PASSWORD_LENGTH = 8


def _token_for(user: dict) -> str:
    return create_access_token({
        "sub": user["_id"],
        "username": user["username"],
        "role": user["role"],
        "shop_id": user.get("shop_id"),
        "typ": "access",
    })


# Recovery codes: no e-mail or SMS needed to reset a forgotten password (SRS UC-01).
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I


def _new_recovery_code() -> str:
    raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(12))
    return f"{raw[:4]}-{raw[4:8]}-{raw[8:]}"


def _normalise_code(code: str) -> str:
    return "".join(ch for ch in (code or "").upper() if ch.isalnum())


def _hash_code(code: str) -> str:
    return hash_password(_normalise_code(code))


def _response(user: dict, shop: dict | None) -> TokenResponse:
    return TokenResponse(
        access_token=_token_for(user),
        role=user["role"],
        username=user["username"],
        name=user["name"],
        store_name=(shop or {}).get("name") or user.get("store_name") or "Smart Khata Store",
        shop_id=user.get("shop_id"),
        employee_id=user.get("employee_id"),
    )


@router.post("/register", response_model=TokenResponse)
async def register(user_data: UserRegister):
    """Registers a new shop together with its owner account (SRS UC-01, FR-01).

    The role is always "owner": employee logins can only be created by an owner
    for their own shop (POST /api/employees with create_login).
    """
    if user_data.role and user_data.role.lower() != "owner":
        raise HTTPException(status_code=400, detail="Only shop owners can register. Employee accounts are created by the owner.")
    if len(user_data.password) < MIN_PASSWORD_LENGTH:
        raise HTTPException(status_code=400, detail=f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")

    db = get_raw_database()
    if await db["users"].find_one({"username": user_data.username}):
        raise HTTPException(status_code=400, detail="Username is already registered.")

    now = utc_now_iso()
    shop_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    store_name = user_data.store_name or f"{user_data.name}'s Kiryana Store"
    shop = {
        "_id": shop_id,
        "name": store_name,
        "store_type": user_data.store_type or "Kiryana / General Store",
        "phone": user_data.phone,
        "city": user_data.city or "Sahiwal",
        "owner_user_id": user_id,
        "next_invoice_no": 1,
        "is_active": True,
        "created_at": now,
    }
    recovery_code = _new_recovery_code()
    user = {
        "_id": user_id,
        "shop_id": shop_id,
        "username": user_data.username,
        "recovery_code_hash": _hash_code(recovery_code),
        "hashed_password": hash_password(user_data.password),
        "name": user_data.name,
        "role": "owner",
        "employee_id": None,
        "store_name": store_name,
        "phone": user_data.phone,
        "is_active": True,
        "failed_logins": 0,
        "locked_until": None,
        "created_at": now,
    }
    async def _create():
        tx = get_raw_database()
        await tx["shops"].insert_one(shop)
        await tx["users"].insert_one(user)

    await run_transaction(_create)
    res = _response(user, shop)
    res.recovery_code = recovery_code
    return res


@router.post("/login", response_model=TokenResponse)
async def login(credentials: UserLogin):
    db = get_raw_database()
    user = await db["users"].find_one({"username": credentials.username})
    generic = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect username or password")
    if not user:
        raise generic

    now = datetime.now(timezone.utc)
    locked_until = user.get("locked_until")
    if locked_until and datetime.fromisoformat(locked_until) > now:
        raise HTTPException(status_code=423, detail="Account locked after too many failed attempts. Try again in 15 minutes.")

    if not verify_password(credentials.password, user["hashed_password"]):
        failed = int(user.get("failed_logins") or 0) + 1
        update = {"failed_logins": failed}
        if failed >= MAX_FAILED_LOGINS:
            update = {"failed_logins": 0, "locked_until": (now + timedelta(minutes=LOCK_MINUTES)).isoformat()}
        await db["users"].update_one({"_id": user["_id"]}, {"$set": update})
        raise generic

    if user.get("is_active") is False:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account has been disabled.")

    update = {"failed_logins": 0, "locked_until": None}
    if needs_rehash(user["hashed_password"]):
        update["hashed_password"] = hash_password(credentials.password)
    await db["users"].update_one({"_id": user["_id"]}, {"$set": update})

    shop = await db["shops"].find_one({"_id": user.get("shop_id")}) if user.get("shop_id") else None
    return _response(user, shop)


@router.post("/change-password")
async def change_password(data: PasswordChange, current_user: dict = Depends(get_current_user)):
    """Logged-in user (owner or employee) changes their own password."""
    if not verify_password(data.current_password, current_user["hashed_password"]):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    if len(data.new_password) < MIN_PASSWORD_LENGTH:
        raise HTTPException(status_code=400, detail=f"New password must be at least {MIN_PASSWORD_LENGTH} characters.")
    if data.new_password == data.current_password:
        raise HTTPException(status_code=400, detail="New password must be different from the current one.")
    db = get_raw_database()
    await db["users"].update_one({"_id": current_user["_id"]}, {"$set": {
        "hashed_password": hash_password(data.new_password),
        "failed_logins": 0, "locked_until": None, "password_changed_at": utc_now_iso(),
    }})
    return {"message": "Password changed."}


@router.post("/recovery-code")
async def new_recovery_code(current_user: dict = Depends(get_current_user)):
    """Creates a new recovery code for the logged-in user (the old one stops working).
    Owners who signed up before recovery codes existed get theirs here."""
    code = _new_recovery_code()
    await get_raw_database()["users"].update_one(
        {"_id": current_user["_id"]}, {"$set": {"recovery_code_hash": _hash_code(code)}})
    return {"recovery_code": code}


@router.post("/reset-password")
async def reset_password(data: PasswordReset):
    """Forgotten password: username + recovery code -> new password. The code is used
    up and a new one is returned. Wrong codes count towards the login lock-out."""
    db = get_raw_database()
    user = await db["users"].find_one({"username": data.username})
    generic = HTTPException(status_code=400, detail="Username or recovery code is incorrect.")
    if not user or not user.get("recovery_code_hash"):
        raise generic

    now = datetime.now(timezone.utc)
    locked_until = user.get("locked_until")
    if locked_until and datetime.fromisoformat(locked_until) > now:
        raise HTTPException(status_code=423, detail="Too many failed attempts. Try again in 15 minutes.")
    if not verify_password(_normalise_code(data.recovery_code), user["recovery_code_hash"]):
        failed = int(user.get("failed_logins") or 0) + 1
        update = {"failed_logins": failed}
        if failed >= MAX_FAILED_LOGINS:
            update = {"failed_logins": 0, "locked_until": (now + timedelta(minutes=LOCK_MINUTES)).isoformat()}
        await db["users"].update_one({"_id": user["_id"]}, {"$set": update})
        raise generic
    if user.get("is_active") is False:
        raise HTTPException(status_code=403, detail="This account has been disabled.")
    if len(data.new_password) < MIN_PASSWORD_LENGTH:
        raise HTTPException(status_code=400, detail=f"New password must be at least {MIN_PASSWORD_LENGTH} characters.")

    code = _new_recovery_code()
    await db["users"].update_one({"_id": user["_id"]}, {"$set": {
        "hashed_password": hash_password(data.new_password),
        "recovery_code_hash": _hash_code(code),
        "failed_logins": 0, "locked_until": None, "password_changed_at": utc_now_iso(),
    }})
    return {"message": "Password reset.", "recovery_code": code}


# ── Partners: extra owner logins for the same shop ──────────────────────────
def _partner_out(u: dict, shop: dict | None) -> dict:
    return {
        "id": u["_id"], "name": u.get("name"), "username": u.get("username"),
        "is_active": u.get("is_active", True),
        "is_main_owner": bool(shop and shop.get("owner_user_id") == u["_id"]),
    }


@router.get("/partners")
async def list_partners(current_user: dict = Depends(require_owner)):
    db = get_raw_database()
    shop = await db["shops"].find_one({"_id": current_user.get("shop_id")})
    owners = await db["users"].find({"shop_id": current_user.get("shop_id"), "role": "owner"}).to_list(100)
    return [_partner_out(u, shop) for u in owners]


@router.post("/partners")
async def add_partner(data: PartnerCreate, current_user: dict = Depends(require_owner)):
    """Adds a partner with full owner access to this shop."""
    if len(data.password) < MIN_PASSWORD_LENGTH:
        raise HTTPException(status_code=400, detail=f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    if not data.username.strip() or not data.name.strip():
        raise HTTPException(status_code=400, detail="Name and username are required.")
    db = get_raw_database()
    if await db["users"].find_one({"username": data.username.strip()}):
        raise HTTPException(status_code=400, detail="Username is already registered.")
    shop = await db["shops"].find_one({"_id": current_user.get("shop_id")})
    user = {
        "_id": str(uuid.uuid4()),
        "shop_id": current_user.get("shop_id"),
        "username": data.username.strip(),
        "hashed_password": hash_password(data.password),
        "name": data.name.strip(),
        "role": "owner",
        "employee_id": None,
        "store_name": (shop or {}).get("name"),
        "is_active": True,
        "failed_logins": 0,
        "locked_until": None,
        "added_by": current_user["_id"],
        "created_at": utc_now_iso(),
    }
    await db["users"].insert_one(user)
    return _partner_out(user, shop)


@router.delete("/partners/{user_id}")
async def remove_partner(user_id: str, current_user: dict = Depends(require_owner)):
    """Disables a partner's login. The shop's main owner and yourself cannot be removed."""
    db = get_raw_database()
    shop = await db["shops"].find_one({"_id": current_user.get("shop_id")})
    user = await db["users"].find_one({"_id": user_id, "shop_id": current_user.get("shop_id"), "role": "owner"})
    if not user:
        raise HTTPException(status_code=404, detail="Partner not found.")
    if user_id == current_user["_id"]:
        raise HTTPException(status_code=400, detail="You cannot remove your own login.")
    if shop and shop.get("owner_user_id") == user_id:
        raise HTTPException(status_code=400, detail="The shop's main owner cannot be removed.")
    await db["users"].update_one({"_id": user_id}, {"$set": {"is_active": False}})
    return {"message": "Partner login disabled.", "id": user_id}
