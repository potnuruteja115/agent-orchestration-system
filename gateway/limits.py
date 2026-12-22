"""One request credit per call, plus a daily budget measured in estimated tokens."""

import sqlite3
import time
from datetime import datetime, timezone
from threading import Lock

from fastapi import HTTPException


class Quotas:
    def __init__(self, path, burst=12, rpm=60, budget=10000, redis_url=None):
        self.path = path
        self.burst, self.rate, self.budget = burst, rpm / 60, budget
        self.lock = Lock()
        self.buckets = {}
        self.redis = None
        if redis_url:
            from redis import Redis

            self.redis = Redis.from_url(
                redis_url, socket_timeout=2, socket_connect_timeout=2
            )
        with sqlite3.connect(path) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS usage(day TEXT,team TEXT,n INT,PRIMARY KEY(day,team))"
            )

    @staticmethod
    def today():
        return datetime.now(timezone.utc).date().isoformat()

    def take_credit(self, team):
        if self.redis:
            # Use Redis time so multiple application processes share a single clock.
            script = """
            local clock = redis.call('TIME')
            local now = clock[1] + clock[2]/1000000
            local old = redis.call('HMGET',KEYS[1],'credit','stamp')
            local capacity, rate = tonumber(ARGV[1]), tonumber(ARGV[2])
            local value = math.min(capacity,(tonumber(old[1]) or capacity) +
                          math.max(0,now - (tonumber(old[2]) or now))*rate)
            if value < 1 then return 0 end
            redis.call('HSET',KEYS[1],'credit',value-1,'stamp',now)
            redis.call('EXPIRE',KEYS[1],math.ceil(capacity/rate)+1)
            return 1
            """
            try:
                return self.redis.eval(
                    script, 1, "lab:bucket:" + team, self.burst, self.rate
                )
            except Exception:
                raise HTTPException(503, "Rate limiter unavailable") from None
        with self.lock:
            now = time.monotonic()
            credits, then = self.buckets.get(team, (self.burst, now))
            credits = min(self.burst, credits + max(0, now - then) * self.rate)
            if credits < 1:
                return False
            self.buckets[team] = (credits - 1, now)
            return True

    def reserve(self, team, n):
        day = self.today()
        with sqlite3.connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR IGNORE INTO usage VALUES(?,?,0)", (day, team))
            cursor = db.execute(
                "UPDATE usage SET n=n+? WHERE team=? AND day=? AND n+?<=?",
                (n, team, day, n, self.budget),
            )
            if not cursor.rowcount:
                raise HTTPException(429, "Daily token budget exceeded")
        return day

    def release(self, team, day, unused):
        with sqlite3.connect(self.path) as db:
            db.execute(
                "UPDATE usage SET n=max(0,n-?) WHERE day=? AND team=?",
                (unused, day, team),
            )

    def used(self, team):
        with sqlite3.connect(self.path) as db:
            row = db.execute(
                "SELECT n FROM usage WHERE team=? AND day=?", (team, self.today())
            ).fetchone()
        return row[0] if row else 0
