import hashlib
import json
from typing import Dict, Any
from app.database import get_database, get_current_shop
from app.models.schemas import utc_now_iso

BACKUP_VERSION = "1.1"
# Every shop collection (users and their passwords are never included)
COLLECTIONS = ["products", "suppliers", "customers", "orders", "employees", "attendance", "expenses",
               "customer_payments", "returns", "purchase_orders", "supplier_payments",
               "payroll_runs", "leave_requests", "wallet_transfers"]


def _whole_floats_as_ints(value: Any) -> Any:
    """320.0 -> 320, so a file re-encoded by the web app (which writes 320) still verifies."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, list):
        return [_whole_floats_as_ints(v) for v in value]
    if isinstance(value, dict):
        return {k: _whole_floats_as_ints(v) for k, v in value.items()}
    return value


def _checksum(backup: Dict[str, Any], whole_floats_as_ints: bool = True) -> str:
    """SHA-256 over the shop id, version and records, so edited files are rejected (FR-12).

    Only the collections present in the file are hashed, so backups made before
    collections were added (7 of them) still verify; new exports contain all of them.
    """
    body = {k: backup[k] for k in COLLECTIONS if k in backup}
    body["shop_id"] = backup.get("shop_id")
    body["version"] = backup.get("version")
    if whole_floats_as_ints:
        body = _whole_floats_as_ints(body)
    canonical = json.dumps(body, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _checksum_ok(backup: Dict[str, Any]) -> bool:
    # Files exported before the whole-number rule used the raw json.dumps form.
    return backup["checksum"] in (_checksum(backup), _checksum(backup, whole_floats_as_ints=False))


async def generate_full_backup() -> Dict[str, Any]:
    db = get_database()
    backup: Dict[str, Any] = {"version": BACKUP_VERSION, "exported_at": utc_now_iso(), "shop_id": get_current_shop()}
    counts = {}
    for name in COLLECTIONS:
        docs = await db[name].find({}).to_list(100000)
        for doc in docs:
            doc["id"] = doc.get("_id", doc.get("id"))
            doc.pop("shop_id", None)
        backup[name] = docs
        counts[name] = len(docs)
    backup["counts"] = counts
    backup["checksum"] = _checksum(backup)
    return backup


async def restore_from_backup(backup_data: Dict[str, Any]) -> Dict[str, Any]:
    shop_id = get_current_shop()
    if backup_data.get("shop_id") and backup_data.get("shop_id") != shop_id:
        raise ValueError("This backup belongs to another shop.")
    if "checksum" in backup_data:
        if not _checksum_ok(backup_data):
            raise ValueError("Checksum mismatch: the backup file is damaged or was edited.")
    elif backup_data.get("version") not in (None, "1.0"):
        raise ValueError("Backup file has no checksum.")

    db = get_database()
    restored_counts = {}
    for col_name in COLLECTIONS:
        count = 0
        for item in backup_data.get(col_name, []):
            item_id = item.get("id") or item.get("_id")
            if not item_id:
                continue
            item = dict(item)
            item["_id"] = item_id
            item.pop("shop_id", None)
            await db[col_name].update_one({"_id": item_id}, {"$set": item}, upsert=True)
            count += 1
        restored_counts[col_name] = count

    return {
        "status": "success",
        "restored_at": utc_now_iso(),
        "counts": restored_counts
    }
