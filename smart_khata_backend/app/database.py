import asyncio
from typing import Any, Dict, List, Optional
from datetime import datetime, timezone
import copy
from contextvars import ContextVar

try:
    from motor.motor_asyncio import AsyncIOMotorClient
    HAS_MOTOR = True
except ImportError:
    HAS_MOTOR = False

from app.config import settings

class InMemoryCursor:
    def __init__(self, docs: List[Dict[str, Any]]):
        self._docs = docs
        self._sort_key = None
        self._sort_direction = 1
        self._skip_count = 0
        self._limit_count = None

    def sort(self, key_or_list, direction=1):
        if isinstance(key_or_list, list):
            if key_or_list:
                self._sort_key, self._sort_direction = key_or_list[0][0], key_or_list[0][1]
        else:
            self._sort_key = key_or_list
            self._sort_direction = direction
        return self

    def skip(self, count: int):
        self._skip_count = count
        return self

    def limit(self, count: int):
        self._limit_count = count
        return self

    async def to_list(self, length: Optional[int] = None) -> List[Dict[str, Any]]:
        docs = list(self._docs)
        if self._sort_key:
            reverse = self._sort_direction == -1
            docs.sort(key=lambda x: x.get(self._sort_key, ""), reverse=reverse)
        if self._skip_count:
            docs = docs[self._skip_count:]
        if self._limit_count is not None:
            docs = docs[:self._limit_count]
        if length is not None:
            docs = docs[:length]
        return [copy.deepcopy(d) for d in docs]

class InMemoryCollection:
    def __init__(self, name: str):
        self.name = name
        self.docs: List[Dict[str, Any]] = []

    def _matches(self, doc: Dict[str, Any], query: Dict[str, Any]) -> bool:
        for k, v in query.items():
            if k == "$or" and isinstance(v, list):
                if not any(self._matches(doc, q) for q in v):
                    return False
                continue
            if k == "$and" and isinstance(v, list):
                if not all(self._matches(doc, q) for q in v):
                    return False
                continue
            
            doc_val = doc.get(k)
            if isinstance(v, dict):
                for op, target in v.items():
                    if op == "$gte" and not (doc_val is not None and doc_val >= target):
                        return False
                    elif op == "$gt" and not (doc_val is not None and doc_val > target):
                        return False
                    elif op == "$lte" and not (doc_val is not None and doc_val <= target):
                        return False
                    elif op == "$lt" and not (doc_val is not None and doc_val < target):
                        return False
                    elif op == "$ne" and doc_val == target:
                        return False
                    elif op == "$regex" and isinstance(target, str):
                        import re
                        options = v.get("$options", "")
                        flags = re.IGNORECASE if "i" in options else 0
                        if not doc_val or not re.search(target, str(doc_val), flags):
                            return False
                    elif op == "$in" and doc_val not in target:
                        return False
                    elif op == "$exists" and (k in doc) != bool(target):
                        return False
            else:
                if doc_val != v:
                    return False
        return True

    async def insert_one(self, doc: Dict[str, Any]):
        d = copy.deepcopy(doc)
        if "_id" not in d:
            import uuid
            d["_id"] = str(uuid.uuid4())
        elif any(x.get("_id") == d["_id"] for x in self.docs):  # MongoDB's unique _id index
            from pymongo.errors import DuplicateKeyError
            raise DuplicateKeyError(f"E11000 duplicate key error: _id {d['_id']!r}")
        self.docs.append(d)
        class InsertOneResult:
            inserted_id = d["_id"]
        return InsertOneResult()

    async def insert_many(self, docs: List[Dict[str, Any]]):
        inserted_ids = []
        for doc in docs:
            res = await self.insert_one(doc)
            inserted_ids.append(res.inserted_id)
        class InsertManyResult:
            def __init__(self, ids):
                self.inserted_ids = ids
        return InsertManyResult(inserted_ids)

    async def find_one(self, query: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        for d in self.docs:
            if self._matches(d, query):
                return copy.deepcopy(d)
        return None

    def find(self, query: Optional[Dict[str, Any]] = None) -> InMemoryCursor:
        query = query or {}
        matched = [d for d in self.docs if self._matches(d, query)]
        return InMemoryCursor(matched)

    async def update_one(self, query: Dict[str, Any], update: Dict[str, Any], upsert: bool = False):
        matched = None
        for d in self.docs:
            if self._matches(d, query):
                matched = d
                break
        
        class UpdateResult:
            matched_count = 1 if matched else 0
            modified_count = 0
            upserted_id = None

        res = UpdateResult()
        if not matched and upsert:
            import uuid
            matched = copy.deepcopy(query)
            # Remove operators from query if present
            matched = {k: v for k, v in matched.items() if not k.startswith("$")}
            matched["_id"] = str(uuid.uuid4())
            self.docs.append(matched)
            res.upserted_id = matched["_id"]

        if matched:
            res.modified_count = 1
            if "$set" in update:
                for k, v in update["$set"].items():
                    matched[k] = copy.deepcopy(v)
            if "$inc" in update:
                for k, v in update["$inc"].items():
                    matched[k] = matched.get(k, 0) + v
            if "$push" in update:
                for k, v in update["$push"].items():
                    if k not in matched or not isinstance(matched[k], list):
                        matched[k] = []
                    matched[k].append(copy.deepcopy(v))
        return res

    async def update_many(self, query: Dict[str, Any], update: Dict[str, Any]):
        count = 0
        for d in self.docs:
            if self._matches(d, query):
                count += 1
                for k, v in update.get("$set", {}).items():
                    d[k] = copy.deepcopy(v)
                for k, v in update.get("$inc", {}).items():
                    d[k] = d.get(k, 0) + v

        class UpdateManyResult:
            matched_count = count
            modified_count = count
        return UpdateManyResult()

    async def delete_many(self, query: Dict[str, Any]):
        before = len(self.docs)
        self.docs = [d for d in self.docs if not self._matches(d, query)]

        class DeleteManyResult:
            deleted_count = before - len(self.docs)
        return DeleteManyResult()

    async def delete_one(self, query: Dict[str, Any]):
        for i, d in enumerate(self.docs):
            if self._matches(d, query):
                self.docs.pop(i)
                class DeleteResult:
                    deleted_count = 1
                return DeleteResult()
        class DeleteResult:
            deleted_count = 0
        return DeleteResult()

    async def count_documents(self, query: Dict[str, Any]) -> int:
        return len([d for d in self.docs if self._matches(d, query)])


class InMemoryDatabase:
    def __init__(self):
        self.collections: Dict[str, InMemoryCollection] = {}

    def get_collection(self, name: str) -> InMemoryCollection:
        if name not in self.collections:
            self.collections[name] = InMemoryCollection(name)
        return self.collections[name]

    def __getitem__(self, name: str) -> InMemoryCollection:
        return self.get_collection(name)

    def snapshot(self) -> Dict[str, List[Dict[str, Any]]]:
        return {name: copy.deepcopy(c.docs) for name, c in self.collections.items()}

    def restore(self, snap: Dict[str, List[Dict[str, Any]]]) -> None:
        for name, coll in self.collections.items():
            coll.docs = snap.get(name, [])


_db_instance = None
_use_mock_db = False

def set_mock_db(flag: bool = True):
    global _use_mock_db, _db_instance
    _use_mock_db = flag
    if flag:
        _db_instance = InMemoryDatabase()

# ---------------------------------------------------------------------------
# Tenant isolation (SRS 1.2, 5.2, 5.7; SDD 1.2)
# Every request carries the shop_id from the caller's login token. While it is
# set, every collection except users/shops is wrapped so that each query gets a
# {"shop_id": ...} filter and each insert is stamped with the shop_id. A record
# that belongs to another shop is therefore simply "not found".
# ---------------------------------------------------------------------------
_current_shop: ContextVar[Optional[str]] = ContextVar("current_shop", default=None)
UNSCOPED_COLLECTIONS = {"users", "shops"}

# The MongoDB session of the running transaction (or _MEMORY_TXN for the
# in-memory store), so every collection call inside it joins the transaction.
_current_session: ContextVar[Any] = ContextVar("current_session", default=None)
_MEMORY_TXN = object()


def set_current_shop(shop_id: Optional[str]):
    return _current_shop.set(shop_id)


def reset_current_shop(token) -> None:
    _current_shop.reset(token)


def get_current_shop() -> Optional[str]:
    return _current_shop.get()


class ScopedCollection:
    """Adds the shop filter (when shop_id is set) and the transaction session to every call."""

    def __init__(self, collection, shop_id: Optional[str]):
        self._c = collection
        self._shop = shop_id

    def _q(self, query: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        q = dict(query or {})
        if self._shop:
            q["shop_id"] = self._shop
        return q

    def _u(self, update: Dict[str, Any]) -> Dict[str, Any]:
        u = dict(update)
        if self._shop and "$set" in u and "shop_id" in u["$set"]:
            u["$set"] = {k: v for k, v in u["$set"].items() if k != "shop_id"}
        return u

    def _stamp(self, doc: Dict[str, Any]) -> Dict[str, Any]:
        d = dict(doc)
        if self._shop:
            d["shop_id"] = self._shop
        return d

    @staticmethod
    def _kw(kwargs: Dict[str, Any]) -> Dict[str, Any]:
        session = _current_session.get()
        if session is not None and session is not _MEMORY_TXN:
            kwargs.setdefault("session", session)
        return kwargs

    def find(self, query: Optional[Dict[str, Any]] = None, *args, **kwargs):
        return self._c.find(self._q(query), *args, **self._kw(kwargs))

    async def find_one(self, query: Optional[Dict[str, Any]] = None, *args, **kwargs):
        return await self._c.find_one(self._q(query), *args, **self._kw(kwargs))

    async def update_one(self, query, update, upsert: bool = False, **kwargs):
        return await self._c.update_one(self._q(query), self._u(update), upsert=upsert, **self._kw(kwargs))

    async def update_many(self, query, update, **kwargs):
        return await self._c.update_many(self._q(query), self._u(update), **self._kw(kwargs))

    async def delete_one(self, query, **kwargs):
        return await self._c.delete_one(self._q(query), **self._kw(kwargs))

    async def delete_many(self, query, **kwargs):
        return await self._c.delete_many(self._q(query), **self._kw(kwargs))

    async def count_documents(self, query: Optional[Dict[str, Any]] = None, **kwargs):
        return await self._c.count_documents(self._q(query), **self._kw(kwargs))

    async def insert_one(self, doc: Dict[str, Any], **kwargs):
        return await self._c.insert_one(self._stamp(doc), **self._kw(kwargs))

    async def insert_many(self, docs: List[Dict[str, Any]], **kwargs):
        return await self._c.insert_many([self._stamp(d) for d in docs], **self._kw(kwargs))


class ScopedDatabase:
    def __init__(self, raw_db, shop_id: str):
        self._raw = raw_db
        self._shop = shop_id

    def __getitem__(self, name: str):
        coll = self._raw[name]
        return ScopedCollection(coll, None if name in UNSCOPED_COLLECTIONS else self._shop)


def _in_session() -> bool:
    s = _current_session.get()
    return s is not None and s is not _MEMORY_TXN


def get_database():
    raw = _raw_instance()
    shop_id = _current_shop.get()
    return ScopedDatabase(raw, shop_id) if (shop_id or _in_session()) else raw


def get_raw_database():
    """Database without the shop filter (users, shops); still joins a running transaction."""
    raw = _raw_instance()
    return ScopedDatabase(raw, None) if _in_session() else raw


# ---------------------------------------------------------------------------
# Transactions (SRS 2.3 / SDD 3.1.2: each operation that changes several
# records runs in one database transaction). On MongoDB Atlas this is a real
# multi-document transaction, retried on transient write conflicts; on the
# in-memory store a snapshot is restored on error. A standalone local mongod
# without a replica set cannot run transactions, so there the work runs
# without one.
# ---------------------------------------------------------------------------
_transactions_supported: Optional[bool] = None
_memory_locks: Dict[Any, asyncio.Lock] = {}


def _memory_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    if loop not in _memory_locks:
        _memory_locks.clear()  # drop locks bound to closed loops (tests use one loop each)
        _memory_locks[loop] = asyncio.Lock()
    return _memory_locks[loop]


async def run_transaction(fn, *args, **kwargs):
    """Runs `await fn(*args, **kwargs)` atomically. Nested calls join the outer transaction."""
    global _transactions_supported
    if _current_session.get() is not None:
        return await fn(*args, **kwargs)

    raw = _raw_instance()
    if isinstance(raw, InMemoryDatabase):
        # One in-memory transaction at a time, so a rollback can never undo
        # another request's work (stands in for MongoDB's isolation).
        async with _memory_lock():
            snap = raw.snapshot()
            token = _current_session.set(_MEMORY_TXN)
            try:
                return await fn(*args, **kwargs)
            except BaseException:
                raw.restore(snap)
                raise
            finally:
                _current_session.reset(token)

    client = getattr(raw, "client", None)
    if client is None or _transactions_supported is False:
        return await fn(*args, **kwargs)

    from pymongo.errors import OperationFailure, PyMongoError
    for attempt in range(3):
        async with await client.start_session() as session:
            token = _current_session.set(session)
            try:
                session.start_transaction()
                result = await fn(*args, **kwargs)
                await session.commit_transaction()
                _transactions_supported = True
                return result
            except PyMongoError as e:
                if session.in_transaction:
                    await session.abort_transaction()
                no_replica_set = isinstance(e, OperationFailure) and (
                    e.code == 20 or "replica set" in str(e).lower()
                )
                if no_replica_set:
                    _transactions_supported = False
                    _current_session.reset(token)
                    token = None
                    return await fn(*args, **kwargs)
                if e.has_error_label("TransientTransactionError") and attempt < 2:
                    continue
                raise
            except BaseException:
                if session.in_transaction:
                    await session.abort_transaction()
                raise
            finally:
                if token is not None:
                    _current_session.reset(token)


def remote_mongo_configured() -> bool:
    uri = getattr(settings, "MONGO_URI", "") or ""
    return bool(uri) and not uri.startswith(("mongodb://localhost", "mongodb://127.0.0.1"))


def _raw_instance():
    global _db_instance
    if _use_mock_db:
        if _db_instance is None or not isinstance(_db_instance, InMemoryDatabase):
            _db_instance = InMemoryDatabase()
        return _db_instance

    if _db_instance is not None:
        return _db_instance
    
    # Check if a real remote MongoDB URI is provided
    mongo_uri = getattr(settings, "MONGO_URI", "")
    is_remote_mongo = (
        mongo_uri
        and HAS_MOTOR
        and not mongo_uri.startswith("mongodb://localhost")
        and not mongo_uri.startswith("mongodb://127.0.0.1")
    )

    if is_remote_mongo:
        # Errors here (bad URI, DNS) are raised, not hidden behind the in-memory store.
        client = AsyncIOMotorClient(mongo_uri, serverSelectionTimeoutMS=8000)
        _db_instance = client[settings.DATABASE_NAME]
        return _db_instance
    else:
        _db_instance = InMemoryDatabase()
        return _db_instance
