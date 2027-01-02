"""Durable shared companion state, used by both HTTP and the XiaoZhi MCP process."""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
import time
from datetime import date, datetime
from pathlib import Path

DB = Path(__file__).resolve().parents[1] / "data" / "pet.sqlite3"
KEY = DB.with_name("pet-pair.key")


def pairing_key() -> str:
    KEY.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(KEY, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(32))
    return KEY.read_text().strip()


def initial(now: int) -> dict:
    return dict(name="慕斯", hunger=85, joy=80, energy=90, bond=28, xp=0,
                focusCount=0, focusDate=_day(now), updated=now,
                timer=dict(duration=1500000, remaining=1500000, end=None),
                last=dict(speech="你好呀！今天也一起开心地成长吧。", emotion="happy",
                          motion="nod", extras={"event": "hello"}))


def _day(now):
    return datetime.fromtimestamp(now / 1000).date().isoformat()


def _response(s, speech, event, emotion="happy"):
    s["last"] = dict(speech=speech, emotion=emotion, motion="nod",
                     extras={"source": "shared-pet", "event": event})


def _add(s, k, amount):
    s[k] = max(0, min(100, s[k] + amount))


def _advance(s, now):
    hours = min(24, max(0, now - s["updated"]) / 3600000)
    for k, rate in (("hunger", 4.5), ("joy", 2.5), ("energy", 2)):
        _add(s, k, -hours * rate)
    s["updated"] = now
    if s["focusDate"] != _day(now):
        s["focusDate"], s["focusCount"] = _day(now), 0
    t = s["timer"]
    if t["end"] is not None and now >= t["end"]:
        end = t["end"]
        t.update(end=None, remaining=t["duration"])
        if _day(end) == _day(now):
            s["focusCount"] += 1
        points = {60000: 10, 300000: 20, 1500000: 50}[t["duration"]]
        s["xp"] += points
        _add(s, "bond", 5)
        _response(s, "专注完成！你真棒，我们又一起进步了一点。", "focus-complete", "excited")


def update(action="status", *, name="", minutes="", score="", now=None):
    now = int(time.time()*1000) if now is None else now
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB, timeout=5)
    try:
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS pet (id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL)")
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT value FROM pet WHERE id=1").fetchone()
            s = json.loads(row[0]) if row else initial(now)
            _advance(s, now)
            t = s["timer"]
            if action in ("feed", "pet", "rest"):
                k, gain, xp, speech, emotion = {
                    "feed": ("hunger",22,12,"草莓好甜！又有满满的能量啦。","excited"),
                    "pet": ("bond",8,8,"嘿嘿，摸摸头好舒服。今天也很喜欢你！","excited"),
                    "rest": ("energy",27,7,"呼……小憩一会儿，重新充满电。","sleepy")
                }[action]
                if s[k] >= 99 and (action != "pet" or s["joy"] >= 99):
                    _response(s, "我已经很满足啦，过会儿再来吧。", action+"-full")
                else:
                    _add(s,k,gain); _add(s,"joy",{"feed":4,"pet":12,"rest":3}[action])
                    s["xp"] += xp
                    _response(s,speech,action,emotion)
            elif action == "rename":
                name = name.strip()
                if not name or len(name)>18 or not name.isprintable():
                    raise ValueError("名字需为 1 到 18 个可显示字符。")
                s["name"] = name
                _response(s, "从今天起，我就是"+name+"啦！", action, "excited")
            elif action in ("focus-start","focus-select"):
                if t["end"] is not None:
                    if action == "focus-select":
                        raise ValueError("请先暂停或结束专注。")
                else:
                    if minutes:
                        if str(minutes) not in ("1","5","25"):
                            raise ValueError("请选择 1、5 或 25 分钟。")
                        duration = int(minutes)*60000
                        if duration != t["duration"] or action == "focus-select":
                            t.update(duration=duration,remaining=duration)
                    if action == "focus-start":
                        t["end"] = now + t["remaining"]
                        _response(s,"我会安静陪着你。加油，我们一起专注！",action)
            elif action == "focus-pause":
                if t["end"] is not None:
                    t.update(remaining=max(0,t["end"]-now),end=None)
                    _response(s,"休息一下吧，想继续就告诉我。",action)
            elif action == "focus-stop":
                t.update(end=None,remaining=t["duration"])
                _response(s,"计时器已重置。",action)
            elif action == "game":
                points = min(10,max(0,int(score)))
                if s["energy"] < 8:
                    raise ValueError("精力不足，请先休息。")
                _add(s,"energy",-8); _add(s,"joy",10); _add(s,"bond",4)
                s["xp"] += points*4
                _response(s,"星星挑战完成！", "game-complete","excited")
            elif action != "status":
                raise ValueError("未知宠物操作。")
            db.execute("INSERT OR REPLACE INTO pet VALUES (1,?)",(json.dumps(s,ensure_ascii=False),))
            return s
    finally:
        db.close()


def summary(s):
    t=s["timer"]
    remaining=max(0,t["end"]-s["updated"]) if t["end"] is not None else t["remaining"]
    return {"speech":s["last"]["speech"],"name":s["name"],
            "level":1+s["xp"]//100,"xp":s["xp"],
            **{k:round(s[k]) for k in ("hunger","joy","energy","bond")},
            "focus_active":t["end"] is not None,"focus_remaining_seconds":(remaining+999)//1000,
            "focus_count_today":s["focusCount"]}
