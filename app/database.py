"""MongoDB operational metadata; never store file bytes, filenames or tokens."""
import asyncio
from datetime import datetime, timezone

def now():
    return datetime.now(timezone.utc)

def day_start():
    return now().replace(hour=0, minute=0, second=0, microsecond=0)

class Store:
    def __init__(self):
        self.client = None
        self.db = None

    @property
    def enabled(self):
        return self.db is not None

    def connect(self, uri, name):
        from pymongo import MongoClient
        client = MongoClient(uri, serverSelectionTimeoutMS=5000, timeoutMS=8000)
        try:
            client.admin.command("ping")
        except Exception:
            client.close()
            raise RuntimeError("MongoDB connection failed. Check URI and Atlas network access.") from None
        self.client = client
        self.db = client[name]

    def close(self):
        if self.client is not None:
            self.client.close()
        self.client = self.db = None

    async def call(self, func, *args):
        return await asyncio.to_thread(func, *args)

    def touch(self, uid):
        self.db.users.update_one({"_id": uid}, {"$set": {"last_seen": now()},
            "$setOnInsert": {"first_seen": now(), "blocked": False, "subscribed": False}}, upsert=True)

    def get_keyboard(self, uid):
        user = self.db.users.find_one({"_id": uid}, {"last_keyboard_message_id": 1, "last_keyboard_menu_screen": 1}) or {}
        return user.get("last_keyboard_message_id"), bool(user.get("last_keyboard_menu_screen", False))

    def set_keyboard(self, uid, message_id, menu_screen=False):
        update = {"$unset": {"last_keyboard_message_id": "", "last_keyboard_menu_screen": ""}} if message_id is None else {"$set": {"last_keyboard_message_id": message_id, "last_keyboard_menu_screen": menu_screen}}
        self.db.users.update_one({"_id": uid}, update)

    def policy(self):
        doc = self.db.settings.find_one({"_id": "global"}) or {}
        return {"maintenance": bool(doc.get("maintenance", False)), "limit": int(doc.get("limit", 20))}

    def access(self, uid):
        user = self.db.users.find_one({"_id": uid}) or {}
        return user.get("blocked", False), self.policy()["maintenance"]

    def reserve(self, uid):
        from pymongo.errors import DuplicateKeyError
        limit = self.policy()["limit"]
        key = f"{uid}:{day_start().date().isoformat()}"
        try:
            self.db.usage.update_one({"_id": key, "count": {"$lt": limit}},
                {"$inc": {"count": 1}, "$setOnInsert": {"user_id": uid, "day": day_start()}}, upsert=True)
            return True
        except DuplicateKeyError:
            return False

    def record(self, job_id, uid, action, success, inputs):
        self.db.jobs.update_one({"_id": job_id}, {"$setOnInsert": {
            "user_id": uid, "action": action, "success": success, "inputs": inputs,
            "at": now()}}, upsert=True)

    def stats(self):
        users = self.db.users
        jobs = self.db.jobs
        total = jobs.count_documents({})
        success = jobs.count_documents({"success": True})
        rows = list(jobs.aggregate([{"$match": {"success": True}}, {"$group": {"_id": None, "count": {"$sum": "$inputs"}}}]))
        return {"users": users.count_documents({}), "active": users.count_documents({"last_seen": {"$gte": day_start()}}),
                "blocked": users.count_documents({"blocked": True}), "jobs": total, "success": success,
                "files": rows[0]["count"] if rows else 0, "failures": total - success}

    def user_usage(self, uid):
        key = f"{uid}:{day_start().date().isoformat()}"
        usage = self.db.usage.find_one({"_id": key}) or {}
        return {"today": usage.get("count", 0), "limit": self.policy()["limit"],
                "successful": self.db.jobs.count_documents({"user_id": uid, "success": True})}

    def recent_users(self):
        return list(self.db.users.find({}, {"_id": 1, "blocked": 1}).sort("last_seen", -1).limit(10))

    def recent_errors(self):
        return list(self.db.jobs.find({"success": False}, {"_id": 0, "action": 1, "at": 1}).sort("at", -1).limit(10))

    def set_block(self, uid, blocked):
        return self.db.users.update_one({"_id": uid}, {"$set": {"blocked": blocked}}).matched_count > 0

    def set_policy(self, key, value):
        self.db.settings.update_one({"_id": "global"}, {"$set": {key: value}}, upsert=True)

    def subscribe(self, uid, value):
        self.db.users.update_one({"_id": uid}, {"$set": {"subscribed": value}})

    def subscribers(self):
        return [u["_id"] for u in self.db.users.find({"subscribed": True, "blocked": False}, {"_id": 1}).limit(101)]

    def is_subscribed(self, uid):
        return self.db.users.find_one({"_id": uid, "subscribed": True, "blocked": False}, {"_id": 1}) is not None

store = Store()
