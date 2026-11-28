# -*- coding: utf-8 -*-
"""
Grand Theft Sabun 1 - arkadaslik/oda istemcisi
Bu dosya ana oyun dosyasiyla ayni klasorde bulunmalidir.
Sunucu: https://grand-theft-sabun-oda.onrender.com
"""
import json
import queue
import threading
import time as pytime
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from ursina import Entity, Button, Text, InputField, camera, color, Vec3, time, destroy

SERVER = "https://grand-theft-sabun-oda.onrender.com"


def _post(path, payload):
    raw = json.dumps(payload).encode("utf-8")
    req = Request(
        SERVER + path,
        data=raw,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req, timeout=4) as response:
        return json.loads(response.read().decode("utf-8"))


class OnlineArkadas(Entity):
    """Iki oyunculu oda sistemi; diger oyuncuyu sehirde gosterir."""

    def __init__(self, player, vehicle_getter, **kwargs):
        super().__init__(**kwargs)
        self.player = player
        self.vehicle_getter = vehicle_getter
        self.jobs = queue.Queue()
        self.results = queue.Queue()
        self.stop_event = threading.Event()
        self.session = None
        self.room_code = ""
        self.peers = {}
        self.last_error = ""
        self._busy = False

        self.panel = Entity(parent=camera.ui, position=(-0.68, 0.39, -0.2))
        Entity(parent=self.panel, model="quad", color=color.rgba(10, 20, 35, 220),
               scale=(0.56, 0.42), z=0.02)
        Text(parent=self.panel, text="ARKADASLIK", position=(-0.25, 0.145, -0.03),
             scale=0.85, color=color.azure)
        self.name_input = InputField(parent=self.panel, default_value="Oyuncu",
                                     position=(-0.22, 0.07, -0.04), scale=(0.42, 0.055))
        self.code_input = InputField(parent=self.panel, default_value="",
                                     position=(-0.22, -0.01, -0.04), scale=(0.42, 0.055))
        self.create_button = Button(parent=self.panel, text="ODA KUR",
                                    position=(-0.13, -0.095, -0.05),
                                    scale=(0.19, 0.065), color=color.azure,
                                    on_click=self.create_room)
        self.join_button = Button(parent=self.panel, text="ODA KATIL",
                                  position=(0.13, -0.095, -0.05),
                                  scale=(0.19, 0.065), color=color.lime,
                                  on_click=self.join_room)
        self.status = Text(parent=self.panel, text="Sunucu hazir",
                           position=(-0.25, -0.17, -0.05), scale=0.58,
                           color=color.white)
        self.code_label = Text(parent=self.panel, text="Oda kodu: -",
                               position=(-0.25, -0.205, -0.05), scale=0.62,
                               color=color.yellow)

        self.worker = threading.Thread(target=self._network_loop, daemon=True)
        self.worker.start()

    def _name(self):
        value = (self.name_input.text or "Oyuncu").strip()
        return value[:16] or "Oyuncu"

    def create_room(self):
        if self._busy or self.session:
            self.status.text = "Zaten bir odadasin."
            return
        self._busy = True
        self.status.text = "Oda kuruluyor..."
        self.jobs.put(("create", {"name": self._name()}))

    def join_room(self):
        if self._busy or self.session:
            self.status.text = "Zaten bir odadasin."
            return
        code = (self.code_input.text or "").strip().upper()
        if len(code) != 5:
            self.status.text = "5 karakterli oda kodu gir."
            return
        self._busy = True
        self.status.text = "Odaya katiliniyor..."
        self.jobs.put(("join", {"name": self._name(), "code": code}))

    def _network_loop(self):
        next_sync = 0.0
        while not self.stop_event.is_set():
            try:
                action, payload = self.jobs.get_nowait()
            except queue.Empty:
                action = None

            if action in ("create", "join"):
                try:
                    path = "/room/create" if action == "create" else "/room/join"
                    data = _post(path, payload)
                    self.session = {
                        "code": data["code"],
                        "player_id": data["player_id"],
                        "name": payload["name"],
                    }
                    self.results.put(("session", data))
                    next_sync = 0.0
                except Exception as exc:
                    self.results.put(("error", "Baglanti kurulamadi: " + str(exc)))

            if self.session and pytime.monotonic() >= next_sync:
                try:
                    vehicle = self._network_vehicle
                    x, z, yaw = vehicle
                    data = _post("/room/sync", {
                        "code": self.session["code"],
                        "player_id": self.session["player_id"],
                        "name": self.session["name"],
                        "x": x, "z": z, "yaw": yaw,
                    })
                    self.results.put(("peers", data.get("players", [])))
                except HTTPError as exc:
                    if exc.code in (404, 409):
                        self.results.put(("error", "Oda baglantisi sona erdi. Yeni oda kur veya tekrar katil."))
                        self.session = None
                    else:
                        self.results.put(("error", "Sunucu yaniti: " + str(exc.code)))
                except (URLError, TimeoutError, OSError) as exc:
                    self.results.put(("error", "Sunucuya baglanilamadi: " + str(exc)))
                except Exception as exc:
                    self.results.put(("error", "Senkronizasyon hatasi: " + str(exc)))
                next_sync = pytime.monotonic() + 0.22

            self.stop_event.wait(0.04)

        if self.session:
            try:
                _post("/room/leave", {
                    "code": self.session["code"],
                    "player_id": self.session["player_id"],
                })
            except Exception:
                pass

    @property
    def _network_vehicle(self):
        vehicle = self.vehicle_getter()
        if vehicle is not None:
            root = vehicle["entity"]
            return (float(root.x), float(root.z), float(root.rotation_y))
        return (float(self.player.x), float(self.player.z), float(self.player.rotation_y))

    def _make_peer(self, peer):
        root = Entity(position=(peer["x"], 0, peer["z"]))
        Entity(parent=root, model="cube", color=color.azure,
               scale=(0.9, 1.55, 0.62), y=0.78)
        Entity(parent=root, model="sphere", color=color.hex("#f1c8a2"),
               scale=0.66, y=1.9)
        tag = Text(parent=root, text=peer.get("name", "Arkadas"),
                   position=(0, 2.65, 0), scale=5, billboard=True,
                   color=color.white)
        return {"root": root, "tag": tag, "target": Vec3(peer["x"], 0, peer["z"])}

    def _apply_peers(self, peers):
        seen = set()
        for peer in peers:
            pid = peer.get("player_id")
            if not pid:
                continue
            seen.add(pid)
            if pid not in self.peers:
                self.peers[pid] = self._make_peer(peer)
            item = self.peers[pid]
            item["target"] = Vec3(float(peer["x"]), 0, float(peer["z"]))
            item["root"].rotation_y = float(peer.get("yaw", 0))
            item["tag"].text = peer.get("name", "Arkadas")
        for pid in list(self.peers):
            if pid not in seen:
                destroy(self.peers[pid]["root"])
                self.peers.pop(pid, None)

    def update(self):
        while True:
            try:
                kind, data = self.results.get_nowait()
            except queue.Empty:
                break
            if kind == "session":
                self._busy = False
                self.session = {
                    "code": data["code"],
                    "player_id": data["player_id"],
                    "name": self._name(),
                }
                self.room_code = data["code"]
                self.code_label.text = "Oda kodu: " + self.room_code
                self.status.text = "Oda acik. Arkadasin kodla katilsin."
            elif kind == "peers":
                self._apply_peers(data)
                self.status.text = "Arkadas bagli!" if data else "Oda acik, arkadas bekleniyor..."
            elif kind == "error":
                self._busy = False
                self.status.text = data[:58]
        for item in self.peers.values():
            item["root"].position = item["root"].position + (
                item["target"] - item["root"].position
            ) * min(1.0, time.dt * 12)

    def on_destroy(self):
        self.stop_event.set()
