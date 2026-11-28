# Grand Theft Sabun 1 - oda eslestirme sunucusu
# Render gibi bir Python Web Service uzerinde calistirilmak icindir.

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from typing import Dict
import secrets
import string
import time
import threading

app = FastAPI(title="Grand Theft Sabun 1 Room Server")
_rooms: Dict[str, dict] = {}
_lock = threading.Lock()
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_ROOM_IDLE_SECONDS = 25.0
_MAX_PLAYERS = 2


class NameRequest(BaseModel):
    name: str = Field(default="Oyuncu", max_length=16)


class JoinRequest(BaseModel):
    code: str = Field(min_length=5, max_length=5)
    name: str = Field(default="Oyuncu", max_length=16)


class SyncRequest(BaseModel):
    code: str = Field(min_length=5, max_length=5)
    player_id: str = Field(min_length=8, max_length=64)
    name: str = Field(default="Oyuncu", max_length=16)
    x: float
    z: float
    yaw: float = 0.0


class LeaveRequest(BaseModel):
    code: str = Field(min_length=5, max_length=5)
    player_id: str = Field(min_length=8, max_length=64)


def _clean_name(value: str) -> str:
    value = " ".join((value or "Oyuncu").split())
    return value[:16] or "Oyuncu"


def _prune_rooms(now: float) -> None:
    """Baglantisi kalmamis odalari ve uzun suredir guncellenmeyen oyunculari temizle."""
    expired = []
    for code, room in list(_rooms.items()):
        for pid, player in list(room["players"].items()):
            if now - player["updated"] > _ROOM_IDLE_SECONDS:
                room["players"].pop(pid, None)
        if not room["players"]:
            expired.append(code)
    for code in expired:
        _rooms.pop(code, None)


def _new_code() -> str:
    for _ in range(100):
        code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(5))
        if code not in _rooms:
            return code
    raise HTTPException(status_code=503, detail="Su anda oda kodu olusturulamadi.")


@app.get("/")
def health():
    return {"ok": True, "service": "Grand Theft Sabun 1 oda sunucusu"}


@app.post("/room/create")
def create_room(data: NameRequest):
    now = time.time()
    with _lock:
        _prune_rooms(now)
        code = _new_code()
        player_id = secrets.token_urlsafe(18)
        _rooms[code] = {
            "created": now,
            "players": {
                player_id: {
                    "name": _clean_name(data.name),
                    "x": 0.0,
                    "z": 0.0,
                    "yaw": 0.0,
                    "updated": now,
                }
            },
        }
    return {"ok": True, "code": code, "player_id": player_id}


@app.post("/room/join")
def join_room(data: JoinRequest):
    code = data.code.upper()
    now = time.time()
    with _lock:
        _prune_rooms(now)
        room = _rooms.get(code)
        if room is None:
            raise HTTPException(status_code=404, detail="Bu oda bulunamadi veya suresi doldu.")
        if len(room["players"]) >= _MAX_PLAYERS:
            raise HTTPException(status_code=409, detail="Bu oda dolu. En fazla 2 oyuncu katilabilir.")
        player_id = secrets.token_urlsafe(18)
        room["players"][player_id] = {
            "name": _clean_name(data.name),
            "x": 0.0,
            "z": 0.0,
            "yaw": 0.0,
            "updated": now,
        }
    return {"ok": True, "code": code, "player_id": player_id}


@app.post("/room/sync")
def sync_room(data: SyncRequest):
    code = data.code.upper()
    now = time.time()
    with _lock:
        _prune_rooms(now)
        room = _rooms.get(code)
        if room is None or data.player_id not in room["players"]:
            raise HTTPException(status_code=404, detail="Oda baglantisi sona erdi. Yeni oda kur veya tekrar katil.")
        own = room["players"][data.player_id]
        own["name"] = _clean_name(data.name)
        own["x"] = max(-260.0, min(260.0, float(data.x)))
        own["z"] = max(-260.0, min(260.0, float(data.z)))
        own["yaw"] = float(data.yaw) % 360.0
        own["updated"] = now
        peers = []
        for pid, other in room["players"].items():
            if pid == data.player_id:
                continue
            peers.append({
                "player_id": pid,
                "name": other["name"],
                "x": other["x"],
                "z": other["z"],
                "yaw": other["yaw"],
            })
    return {"ok": True, "players": peers}


@app.post("/room/leave")
def leave_room(data: LeaveRequest):
    code = data.code.upper()
    with _lock:
        room = _rooms.get(code)
        if room is not None:
            room["players"].pop(data.player_id, None)
            if not room["players"]:
                _rooms.pop(code, None)
    return {"ok": True}
