"""Ping the MongoDB in MONGO_URI (.env) and report whether login works. Never prints the password."""
import asyncio
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.chdir(os.path.join(os.path.dirname(__file__), ".."))

from motor.motor_asyncio import AsyncIOMotorClient  # noqa: E402
from app.config import settings  # noqa: E402


async def main() -> int:
    client = AsyncIOMotorClient(settings.MONGO_URI, serverSelectionTimeoutMS=15000)
    try:
        await client.admin.command("ping")
        db = client[settings.DATABASE_NAME]
        users = await db["users"].count_documents({})
        print(f"Atlas connection OK (database '{db.name}', {users} users)")
        return 0
    except Exception as e:
        print("Connection failed:", re.sub(r"(://[^:/]+:)[^@]+@", r"\1****@", str(e))[:300])
        return 1


sys.exit(asyncio.run(main()))
