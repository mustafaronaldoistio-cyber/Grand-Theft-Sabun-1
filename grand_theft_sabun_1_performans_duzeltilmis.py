# -*- coding: utf-8 -*-
"""Grand Theft Sabun 1 - performans iyilestirilmis Ursina surumu.

Kontroller:
  WASD: yuru / araba sur
  Space: ziplama / araba freni
  E: etkilesim / arabaya bin
  F: arabadan in
  Sol tik: secili ekipmani kullan
  R (basili): ekipman carkini ac
  1-5: cark acikken ekipman sec
  P: harita ve gorev listesi
  H: (5 gorev bitince) gizli hile paneli
  Tab: fareyi serbest birak / kilitle
  Enter: WASTED ekranindan yeniden basla

Performans notu: Yol isaretleri, agaclar, dallar, lambalar ve bina
camlarinin cogu birlestirilmis statik mesh olarak cizilir. Boylece binlerce
ayri Entity yerine az sayida cizim nesnesi kullanilir.
"""

from ursina import *
from ursina.prefabs.first_person_controller import FirstPersonController
import math
import random
import os
import wave
import struct
import threading

try:
    import winsound
except ImportError:
    winsound = None

# ------------------------------------------------------------
# AYARLAR
# ------------------------------------------------------------
GAME_TITLE = "Grand Theft Sabun 1"
DUNYA = 520
SINIR = DUNYA / 2 - 14
HILE_GEREKEN = 1
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
MUSIC_FILE = os.path.join(SCRIPT_DIR, "polis_sireni.wav")
WASTED_FILE = os.path.join(SCRIPT_DIR, "wasted_sesi.wav")

random.seed(27)

# ------------------------------------------------------------
# OYUN DURUMU
# ------------------------------------------------------------
sabun_sayisi = 0
tamamlanan = 0
t = 0.0
harita_acik = False
hile_acik = False
imlec_modu = False
hile_buf = ""
wheel_open = False
selected_tool = 0
shield_until = 0.0
shield_entity = None
zoom_until = 0.0
wanted = False
wanted_left = 0.0
wanted_pending = 0.0
caught = False
music_audio = None
wasted_audio = None
music_error_shown = False
escape_survived = False
current_vehicle = None
cars = []
polisler = []
_yakin_gorev = None
yakin_npc = None
dialog_npc = None
dialog_i = 0
toast_id = 0
son_ipucu = ""
last_hud_update = 0.0

# ------------------------------------------------------------
# GOREV NOKTALARI
# ------------------------------------------------------------
AYHAN_POZ = (8, -14)
ROTA_NOKTALARI = [(-180, 0), (-180, 180), (180, 180), (180, -180)]
PAKET_NOKTALARI = [(0, -180), (120, 0), (0, 180)]
EGITIM_KONUM = [(-30, -60), (90, -60), (-90, 60), (150, 120), (30, 180), (-180, -120)]

# ------------------------------------------------------------
# GOREVLER
# ------------------------------------------------------------
gorevler = [
    {"ad": "1. Ilk Sabun", "tip": "topla",
     "aciklama": "Dogu tarafindaki parlayan sabunu bul ve E ile al.",
     "poz": (60, 0), "odul": 1, "tamam": False, "obj": None, "nesneler": []},
    {"ad": "2. Sehir Turu", "tip": "rota",
     "aciklama": "Sehirdeki dort kontrol noktasindan sirayla gec.",
     "poz": ROTA_NOKTALARI[0], "rota": ROTA_NOKTALARI,
     "rota_i": 0, "rota_objeleri": [], "odul": 2,
     "tamam": False, "obj": None, "nesneler": []},
    {"ad": "3. Sabun Teslimati", "tip": "teslimat",
     "aciklama": "Uc sabun paketini topla ve Ayhan'a geri gotur.",
     "poz": AYHAN_POZ, "paket_konumlari": PAKET_NOKTALARI,
     "paket_objeleri": [], "paket_sayisi": 0, "odul": 3,
     "tamam": False, "obj": None, "nesneler": []},
    {"ad": "4. Kopuk Egitimi", "tip": "kopuk",
     "aciklama": "Uc farkli egitim NPC'sine kopuk sik ve Ayhan'a don.",
     "poz": AYHAN_POZ, "hedefler": [0, 2, 4], "etiketlenen": set(),
     "odul": 3, "tamam": False, "obj": None, "nesneler": []},
    {"ad": "5. Sirenli Kacis", "tip": "kacis",
     "aciklama": "Kopuk isabetinden sonra baslayan polis takibinden 30 saniye kurtul.",
     "poz": AYHAN_POZ, "odul": 5, "tamam": False, "obj": None, "nesneler": []},
]

# ------------------------------------------------------------
# SES DOSYALARI
# ------------------------------------------------------------
def wav_uret(dosya, tur="siren"):
    """Windows winsound ve Ursina tarafindan okunabilen PCM WAV uretir."""
    rate = 24000
    duration = 5.0 if tur == "siren" else 1.35
    frames = bytearray()
    phase = 0.0
    for i in range(int(rate * duration)):
        tm = i / rate
        if tur == "siren":
            # Iki ton arasinda yumusak gecisli, belirgin polis sireni.
            sweep = 0.5 + 0.5 * math.sin(2 * math.pi * tm / 1.75)
            freq = 600 + 520 * sweep
            phase += 2 * math.pi * freq / rate
            value = (math.sin(phase) * 0.68 + math.sin(phase * 0.5) * 0.18)
            fade = min(1.0, tm * 12, (duration - tm) * 12)
            value *= max(0.0, fade)
        else:
            # Kisa baslangic vuruslu, alcalan sinematik oyun tonu.
            f1 = 150 - 85 * (tm / duration)
            f2 = 95 - 35 * (tm / duration)
            phase += 2 * math.pi * max(35, f1) / rate
            envelope = max(0.0, 1.0 - tm / duration) ** 1.4
            value = (math.sin(phase) * 0.72 + math.sin(2 * math.pi * f2 * tm) * 0.24) * envelope
        sample = int(max(-1.0, min(1.0, value)) * 32767)
        frames.extend(struct.pack("<h", sample))
    with wave.open(dosya, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(frames)


def ses_dosyalarini_hazirla():
    # Her acilista kisa PCM dosyalarini yeniden yaz: eski/bozuk ses dosyalari
    # yuzunden sessiz kalma ihtimalini ortadan kaldirir.
    for path, kind in ((MUSIC_FILE, "siren"), (WASTED_FILE, "wasted")):
        try:
            wav_uret(path, kind)
        except Exception as exc:
            print("Ses dosyasi olusturulamadi:", path, exc)


ses_dosyalarini_hazirla()


def ses(frekans, sure):
    """Kisa UI bipleri; ana muzik/ses efektleri WAV dosyasindan calar."""
    if winsound is None:
        return
    try:
        threading.Thread(target=winsound.Beep,
                         args=(int(frekans), int(sure)), daemon=True).start()
    except Exception:
        pass


def sireni_baslat():
    global music_audio, music_error_shown
    sireni_durdur()
    if winsound is not None:
        try:
            winsound.PlaySound(MUSIC_FILE,
                               winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_LOOP)
            return
        except Exception as exc:
            print("winsound siren hatasi:", exc)
    try:
        music_audio = Audio(MUSIC_FILE, autoplay=True, loop=True, volume=1.0)
        music_audio.volume = 1.0
    except Exception as exc:
        music_audio = None
        if not music_error_shown:
            mesaj_goster("Polis sireni calinamadi: " + str(exc), color.orange, 4)
            music_error_shown = True


def sireni_durdur():
    global music_audio
    if winsound is not None:
        try:
            winsound.PlaySound(None, 0)
        except Exception:
            pass
    if music_audio is not None:
        try:
            music_audio.stop()
        except Exception:
            pass
        music_audio = None


def wasted_sesini_cal():
    global wasted_audio
    sireni_durdur()
    if winsound is not None:
        try:
            winsound.PlaySound(WASTED_FILE,
                               winsound.SND_FILENAME | winsound.SND_ASYNC)
            return
        except Exception as exc:
            print("winsound WASTED hatasi:", exc)
    try:
        wasted_audio = Audio(WASTED_FILE, autoplay=True, loop=False, volume=1.0)
        wasted_audio.volume = 1.0
    except Exception as exc:
        print("WASTED sesi calinamadi:", exc)
        ses(180, 450)

# ------------------------------------------------------------
# MESH YARDIMCILARI - TEK CIZIMDE COK SAYIDA STATIK NESNE
# ------------------------------------------------------------
def yeni_mesh_verisi():
    return {"v": [], "tri": []}


def mesh_kutu(data, center, size):
    cx, cy, cz = center
    sx, sy, sz = size
    base = len(data["v"])
    data["v"].extend([
        Vec3(cx - sx/2, cy - sy/2, cz - sz/2),
        Vec3(cx + sx/2, cy - sy/2, cz - sz/2),
        Vec3(cx + sx/2, cy + sy/2, cz - sz/2),
        Vec3(cx - sx/2, cy + sy/2, cz - sz/2),
        Vec3(cx - sx/2, cy - sy/2, cz + sz/2),
        Vec3(cx + sx/2, cy - sy/2, cz + sz/2),
        Vec3(cx + sx/2, cy + sy/2, cz + sz/2),
        Vec3(cx - sx/2, cy + sy/2, cz + sz/2),
    ])
    faces = [
        (0, 1, 2), (0, 2, 3), (4, 6, 5), (4, 7, 6),
        (0, 4, 5), (0, 5, 1), (3, 2, 6), (3, 6, 7),
        (0, 3, 7), (0, 7, 4), (1, 5, 6), (1, 6, 2),
    ]
    data["tri"].extend([tuple(base + q for q in face) for face in faces])


def mesh_kure(data, center, radius, rings=5, segments=7):
    cx, cy, cz = center
    base = len(data["v"])
    for r in range(rings + 1):
        phi = math.pi * r / rings
        y = math.cos(phi)
        sr = math.sin(phi)
        for s in range(segments):
            theta = 2 * math.pi * s / segments
            data["v"].append(Vec3(
                cx + radius * sr * math.cos(theta),
                cy + radius * y,
                cz + radius * sr * math.sin(theta)
            ))
    for r in range(rings):
        for s in range(segments):
            a = base + r * segments + s
            b = base + r * segments + (s + 1) % segments
            c = base + (r + 1) * segments + (s + 1) % segments
            d = base + (r + 1) * segments + s
            data["tri"].append((a, b, d))
            data["tri"].append((b, c, d))


def mesh_silindir_parca(data, start, end, radius, segments=7):
    a = Vec3(*start)
    b = Vec3(*end)
    axis = b - a
    length = axis.length()
    if length < 0.001:
        return
    direction = axis.normalized()
    helper = Vec3(0, 0, 1) if abs(direction.y) > 0.9 else Vec3(0, 1, 0)
    u = direction.cross(helper).normalized()
    v = direction.cross(u).normalized()
    base = len(data["v"])
    for point in (a, b):
        for i in range(segments):
            angle = 2 * math.pi * i / segments
            offset = (u * math.cos(angle) + v * math.sin(angle)) * radius
            data["v"].append(point + offset)
    for i in range(segments):
        j = (i + 1) % segments
        data["tri"].append((base + i, base + j, base + segments + j))
        data["tri"].append((base + i, base + segments + j, base + segments + i))


def mesh_entity(data, tint, name=None):
    if not data["v"] or not data["tri"]:
        return None
    model = Mesh(vertices=data["v"], triangles=data["tri"], mode="triangle", static=True)
    ent = Entity(model=model, color=tint, double_sided=True, name=name)
    return ent

# ------------------------------------------------------------
# URSINA / GRAFIK
# ------------------------------------------------------------
app = Ursina(title=GAME_TITLE, borderless=False)
window.title = GAME_TITLE
window.size = (1280, 800)
window.color = color.hex("#91c9ed")
window.fps_counter.enabled = True
camera.fov = 90
camera.clip_plane_far = 900
Sky(color=color.hex("#81bce8"))

# Golge hesaplamasi kapali: sehirde FPS icin daha hafif.
sun = DirectionalLight()
sun.look_at(Vec3(1, -2, -1))
AmbientLight(color=color.rgba(155, 165, 185, 0.62))

# ------------------------------------------------------------
# SEHIR YOLLARI - BIRLESTIRILMIS MESH
# ------------------------------------------------------------
YOL_KOORD = list(range(-200, 201, 80))
road_data = yeni_mesh_verisi()
sidewalk_data = yeni_mesh_verisi()
line_data = yeni_mesh_verisi()
for c in YOL_KOORD:
    # Asfalt: her yol tek buyuk kutu mesh parcasi.
    mesh_kutu(road_data, (c, 0.035, 0), (17, 0.10, DUNYA - 24))
    mesh_kutu(road_data, (0, 0.036, c), (DUNYA - 24, 0.10, 17))
    # Kaldirimlar
    for side in (-1, 1):
        mesh_kutu(sidewalk_data, (c + side * 10.2, 0.08, 0), (2.0, 0.18, DUNYA - 24))
        mesh_kutu(sidewalk_data, (0, 0.08, c + side * 10.2), (DUNYA - 24, 0.18, 2.0))
    # Yol kesik cizgileri tek mesh
    for p in range(-230, 231, 32):
        mesh_kutu(line_data, (c, 0.105, p), (0.22, 0.025, 8.0))
        mesh_kutu(line_data, (p, 0.105, c), (8.0, 0.025, 0.22))

Entity(model="plane", scale=(DUNYA, 1, DUNYA), texture="grass",
       texture_scale=(DUNYA / 22, DUNYA / 22), color=color.hex("#79a96e"), collider="mesh")
mesh_entity(road_data, color.hex("#343b49"), "merged_city_roads")
mesh_entity(sidewalk_data, color.hex("#a9adb4"), "merged_sidewalks")
mesh_entity(line_data, color.hex("#e9e2c4"), "merged_road_markings")

# ------------------------------------------------------------
# BINAlAR - AZ SAYIDA COLLIDER + BIRLESTIRILMIS PENCERELER
# ------------------------------------------------------------
SAFE_AREAS = [(0, -24), AYHAN_POZ, (60, 0)] + ROTA_NOKTALARI + PAKET_NOKTALARI + EGITIM_KONUM
BINALAR = []
window_cool = yeni_mesh_verisi()
window_warm = yeni_mesh_verisi()
roof_data = yeni_mesh_verisi()
PALET = ["#75859b", "#9b806b", "#647d88", "#8a7187", "#7f8f77", "#9b9290", "#68748c", "#a17c62"]

for cx in range(-160, 161, 80):
    for cz in range(-160, 161, 80):
        bx = cx + random.uniform(-9, 9)
        bz = cz + random.uniform(-9, 9)
        if any(math.hypot(bx - sx, bz - sz) < 23 for sx, sz in SAFE_AREAS):
            continue
        w = random.uniform(16, 24)
        d = random.uniform(16, 24)
        h = random.uniform(15, 48)
        shade = random.choice(PALET)
        BINALAR.append({"x": bx, "z": bz, "w": w, "d": d, "h": h, "renk": shade})
        Entity(model="cube", color=color.hex(shade), scale=(w, h, d),
               position=(bx, h / 2, bz), collider="box")
        # Pencereler artik her biri ayri Entity degil; iki statik mesh.
        rows = max(2, min(6, int(h // 8)))
        cols = max(2, min(4, int(w // 6)))
        for row in range(rows):
            wy = 3.2 + row * (h - 6) / rows
            for col in range(cols):
                wx = -w / 2 + (col + 0.5) * w / cols
                target = window_warm if random.random() < 0.23 else window_cool
                mesh_kutu(target, (bx + wx, wy, bz + d / 2 + 0.055), (1.25, 1.65, 0.07))
                # Yan cephede daha az pencere
                if col % 2 == 0:
                    mesh_kutu(target, (bx + w / 2 + 0.055, wy, bz + wx * 0.7), (0.07, 1.65, 1.25))
        mesh_kutu(roof_data, (bx, h + 0.45, bz), (w * 0.30, 0.9, d * 0.30))

mesh_entity(window_cool, color.hex("#9bc9d9"), "merged_cool_windows")
mesh_entity(window_warm, color.hex("#f0d18a"), "merged_warm_windows")
mesh_entity(roof_data, color.hex("#414b5c"), "merged_rooftop_units")


def bina_icinde(x, z, pay=2.0):
    for b in BINALAR:
        if abs(x - b["x"]) < b["w"] / 2 + pay and abs(z - b["z"]) < b["d"] / 2 + pay:
            return True
    return False

# ------------------------------------------------------------
# AGACLAR - GORUNUR GOVDE + DALLAR + BIRLESTIRILMIS YAPRAKLAR
# ------------------------------------------------------------
wood_data = yeni_mesh_verisi()
leaf_data = [yeni_mesh_verisi() for _ in range(3)]
leaf_colors = [color.hex("#286744"), color.hex("#347d4e"), color.hex("#438b55")]
tree_positions = []
tries = 0
while len(tree_positions) < 92 and tries < 3000:
    tries += 1
    ax = random.uniform(-225, 225)
    az = random.uniform(-225, 225)
    # Yollarin ve binalarin ustune agac koyma.
    if min(abs(ax - c) for c in YOL_KOORD) < 15 or min(abs(az - c) for c in YOL_KOORD) < 15:
        continue
    if bina_icinde(ax, az, 5):
        continue
    if any(math.hypot(ax - sx, az - sz) < 10 for sx, sz in SAFE_AREAS):
        continue
    tree_positions.append((ax, az))
    height = random.uniform(4.2, 5.4)
    mesh_silindir_parca(wood_data, (ax, 0.1, az), (ax, height, az), 0.34, 7)
    # Dallar govdeden disari ve yukariya uzanir; kahverengi, belirgin geometri.
    for branch in range(5):
        angle = branch * (2 * math.pi / 5) + random.uniform(-0.16, 0.16)
        start_y = height * random.uniform(0.48, 0.78)
        length = random.uniform(1.7, 2.6)
        start = (ax, start_y, az)
        end = (ax + math.cos(angle) * length, start_y + random.uniform(1.1, 1.8),
               az + math.sin(angle) * length)
        mesh_silindir_parca(wood_data, start, end, 0.13, 6)
    li = random.randrange(3)
    mesh_kure(leaf_data[li], (ax, height + 1.2, az), random.uniform(2.2, 2.8), 5, 7)
    mesh_kure(leaf_data[li], (ax - 1.0, height + 1.0, az + 0.45), 1.8, 4, 7)
    mesh_kure(leaf_data[li], (ax + 1.0, height + 1.2, az - 0.55), 1.9, 4, 7)

mesh_entity(wood_data, color.hex("#765039"), "merged_tree_trunks_and_branches")
for i, data in enumerate(leaf_data):
    mesh_entity(data, leaf_colors[i], f"merged_tree_leaves_{i}")

# ------------------------------------------------------------
# SOKAK LAMBALARI - DIREK + YATAY KOL + LAMBA BASLIGI
# ------------------------------------------------------------
lamp_metal = yeni_mesh_verisi()
lamp_glow = yeni_mesh_verisi()
for c in YOL_KOORD:
    for p in range(-200, 201, 80):
        for x, z, direction in ((c + 12, p + 12, 1), (p + 12, c - 12, -1)):
            # Yuksek ve ince dikey direk
            mesh_silindir_parca(lamp_metal, (x, 0.1, z), (x, 7.4, z), 0.16, 7)
            # Yola dogru uzanan kol
            end_x = x + (1.65 * direction)
            mesh_silindir_parca(lamp_metal, (x, 7.0, z), (end_x, 7.0, z), 0.105, 6)
            mesh_kutu(lamp_glow, (end_x, 6.88, z), (0.72, 0.22, 0.48))
mesh_entity(lamp_metal, color.hex("#465160"), "merged_streetlight_poles_and_arms")
mesh_entity(lamp_glow, color.hex("#ffe5a0"), "merged_streetlight_heads")

# ------------------------------------------------------------
# NPC'LER
# ------------------------------------------------------------
NPCLER = [
    {"ad": "Sabun Ayhan", "x": AYHAN_POZ[0], "z": AYHAN_POZ[1], "renk": color.azure,
     "satirlar": ["Selam! Grand Theft Sabun sehrine hos geldin.",
                  "Sabunlari topla, sehir turunu tamamla ve gorevleri bitir.",
                  "R tusunu basili tutarak ekipman carkini acabilirsin."]},
    {"ad": "Omil Purna Yildizi", "x": -16, "z": 16, "renk": color.magenta,
     "satirlar": ["Ben sehrin en meshur sabun koleksiyoncusuyum!",
                  "H tusu bes gorev tamamlaninca gizli paneli acar."]},
    {"ad": "Bekci Mehmet", "x": -36, "z": 0, "renk": color.orange,
     "satirlar": ["Polis sirenini duyarsan dikkatli ol.",
                  "Arabalarin yanina gidip E tusuyla binebilirsin."]},
    {"ad": "Kucuk Elif", "x": 36, "z": -12, "renk": color.lime,
     "satirlar": ["Uc paketi bulunca Ayhan'a geri gotur.",
                  "Haritayi P tusuyla acabilirsin."]},
]

for n in NPCLER:
    root = Entity(position=(n["x"], 0, n["z"]))
    Entity(parent=root, model="cube", color=n["renk"], scale=(0.95, 1.55, 0.62), y=0.78)
    Entity(parent=root, model="sphere", color=color.hex("#f1c8a2"), scale=0.7, y=1.9)
    Entity(parent=root, model="cube", color=color.hex("#202b3d"),
           scale=(0.48, 0.12, 0.12), position=(0, 1.88, 0.34))
    n["entity"] = root

hedef_npler = []
for nx, nz in EGITIM_KONUM:
    root = Entity(position=(nx, 0, nz))
    body = Entity(parent=root, model="cube", color=color.hex("#e7a13c"),
                  scale=(0.95, 1.55, 0.65), y=0.78, collider="box")
    Entity(parent=root, model="sphere", color=color.hex("#f1c8a2"), scale=0.66, y=1.9)
    hedef_npler.append({"entity": root, "body": body,
                        "original_color": color.hex("#e7a13c"),
                        "bubble": None, "bubble_until": 0.0, "stun_until": 0.0})

# ------------------------------------------------------------
# GOREV NESNELERI
# ------------------------------------------------------------
def gorev_nesnesi_olustur(g):
    g["nesneler"] = []
    g["obj"] = None
    if g["tip"] == "rota":
        g["rota_objeleri"] = []
        for i, (gx, gz) in enumerate(g["rota"]):
            ring = Entity(model="sphere", color=color.hex("#ffd84a"),
                          scale=(3.2, 0.22, 3.2), position=(gx, 0.55, gz))
            ring.alpha = 0.72
            ring.enabled = (i == 0)
            g["rota_objeleri"].append(ring)
            g["nesneler"].append(ring)
        return
    if g["tip"] in ("topla", "teslimat"):
        gx, gz = g["poz"]
        tint = color.hex("#ff8fc8") if g["tip"] == "topla" else color.hex("#72e5ff")
        obj = Entity(model="cube", color=tint, scale=(1.0, 0.55, 0.72), position=(gx, 1.2, gz))
        ring = Entity(model="sphere", color=color.hex("#ffe56b"),
                      scale=(2.3, 0.12, 2.3), position=(gx, 0.25, gz))
        ring.alpha = 0.5
        light = Entity(model="cube", color=color.yellow, scale=(0.22, 16, 0.22),
                       position=(gx, 8.0, gz))
        light.alpha = 0.18
        g["obj"] = obj
        g["nesneler"].extend([obj, ring, light])
    if g["tip"] == "teslimat":
        g["paket_objeleri"] = []
        for px, pz in g["paket_konumlari"]:
            pack = Entity(model="cube", color=color.hex("#ff94cf"), scale=0.85,
                          position=(px, 0.9, pz), rotation=(15, 25, 10))
            halo = Entity(model="sphere", color=color.hex("#8cecff"),
                          scale=(1.8, 0.1, 1.8), position=(px, 0.2, pz))
            halo.alpha = 0.4
            g["paket_objeleri"].append({"entity": pack, "halo": halo, "alindi": False})
            g["nesneler"].extend([pack, halo])

for g in gorevler:
    gorev_nesnesi_olustur(g)

# ------------------------------------------------------------
# OYUNCU
# ------------------------------------------------------------
player = FirstPersonController(position=(0, 2, -24), speed=10)
player.gravity = 0.8
player.jump_height = 2
player.jump_duration = 0.45

# ------------------------------------------------------------
# ARACLAR - DUZGUN ORANLI, BASIK OLMAYAN MODELLER
# ------------------------------------------------------------
def arac_olustur(x, z, tint_hex, yaw=0):
    # Root scale=1; tum oranlar parca uzerinde. Onceki basik/uzamis gorunumu giderir.
    root = Entity(position=(x, 0, z), rotation_y=yaw)
    body_color = color.hex(tint_hex)
    Entity(parent=root, model="cube", color=body_color,
           scale=(2.15, 0.78, 4.65), position=(0, 0.68, 0))
    Entity(parent=root, model="cube", color=color.hex("#253246"),
           scale=(1.68, 0.86, 2.15), position=(0, 1.42, -0.25))
    # On/arka camlar ve yan camlar
    Entity(parent=root, model="cube", color=color.rgba(115, 190, 225, 205),
           scale=(1.48, 0.62, 0.07), position=(0, 1.47, 0.84))
    Entity(parent=root, model="cube", color=color.rgba(105, 175, 215, 190),
           scale=(1.48, 0.58, 0.07), position=(0, 1.44, -1.34))
    for side in (-1, 1):
        Entity(parent=root, model="cube", color=color.rgba(105, 175, 215, 180),
               scale=(0.07, 0.52, 1.25), position=(side * 0.86, 1.46, -0.20))
        Entity(parent=root, model="cube", color=color.hex("#171d27"),
               scale=(0.14, 0.35, 0.18), position=(side * 1.12, 1.10, 0.76))
        Entity(parent=root, model="cube", color=color.hex("#fff1ad"),
               scale=(0.42, 0.20, 0.08), position=(side * 0.72, 0.75, 2.34))
        Entity(parent=root, model="cube", color=color.hex("#ff334f"),
               scale=(0.42, 0.20, 0.08), position=(side * 0.72, 0.75, -2.34))
    # Tekerlekler: yerel silindir mesh; cylinder modeli yuklenmez.
    wheel_data = yeni_mesh_verisi()
    for side in (-1, 1):
        for front in (-1, 1):
            wx = side * 1.10
            wz = front * 1.48
            mesh_silindir_parca(wheel_data, (wx - 0.28, 0.42, wz),
                                (wx + 0.28, 0.42, wz), 0.39, 10)
    wheel_ent = mesh_entity(wheel_data, color.hex("#171b22"), "car_wheels")
    wheel_ent.parent = root
    # Jantlar, tek birlesik acik gri mesh
    rim_data = yeni_mesh_verisi()
    for side in (-1, 1):
        for front in (-1, 1):
            mesh_kure(rim_data, (side * 1.39, 0.42, front * 1.48), 0.17, 4, 8)
    rim_ent = mesh_entity(rim_data, color.hex("#87919f"), "car_rims")
    rim_ent.parent = root
    return {"entity": root, "speed": 0.0, "occupied": False, "wheel_mesh": wheel_ent}

ARAC_RENKLERI = ["#db4c54", "#3478bd", "#e0b64d", "#eeeeee", "#333b4b",
                 "#45a27a", "#a66cc4", "#d9894d", "#56a7b4"]
ARAC_KONUM = [(-200, -160, 0), (-120, -80, 90), (-40, 80, 0),
              (40, -160, 90), (120, 80, 0), (200, -80, 90),
              (-120, 160, 0), (120, -160, 90)]
for i, (cx, cz, yaw) in enumerate(ARAC_KONUM):
    cars.append(arac_olustur(cx + (5 if yaw == 0 else 0), cz + (0 if yaw == 0 else 5),
                             ARAC_RENKLERI[i % len(ARAC_RENKLERI)], yaw))

# ------------------------------------------------------------
# HARITA UI - KUCük VE HAFIF
# ------------------------------------------------------------
class HaritaGorunum(Entity):
    def __init__(self, boyut, merkez, nokta):
        super().__init__(parent=camera.ui, position=(merkez[0], merkez[1], 0))
        self.k = boyut / DUNYA
        Entity(parent=self, model="quad", color=color.rgba(8, 14, 23, 235),
               scale=(boyut + 0.025, boyut + 0.025), z=0.05)
        Entity(parent=self, model="quad", color=color.hex("#416b45"),
               scale=(boyut, boyut), z=0.04)
        # Haritadaki yollar tek basit cizgiler
        for c in YOL_KOORD:
            Entity(parent=self, model="quad", color=color.hex("#46505d"),
                   scale=(17 * self.k, boyut), position=(c * self.k, 0, 0.02))
            Entity(parent=self, model="quad", color=color.hex("#46505d"),
                   scale=(boyut, 17 * self.k), position=(0, c * self.k, 0.02))
        self.npc_dots = []
        for n in NPCLER:
            self.npc_dots.append(Entity(parent=self, model="quad", color=color.azure,
                scale=nokta, position=(n["x"] * self.k, n["z"] * self.k, -0.01)))
        self.gorev_dots = []
        for g in gorevler:
            px, pz = g["poz"]
            self.gorev_dots.append(Entity(parent=self, model="quad", color=color.lime,
                scale=nokta * 1.35, position=(px * self.k, pz * self.k, -0.015)))
        self.player_dot = Entity(parent=self, model="quad", color=color.yellow,
                                 scale=nokta * 1.6, z=-0.04)
        self.direction_dot = Entity(parent=self, model="quad", color=color.orange,
                                    scale=nokta * 0.8, z=-0.05)
        self.nokta = nokta

    def guncelle(self):
        pos = oyuncu_pozisyonu()
        px, pz = pos.x * self.k, pos.z * self.k
        self.player_dot.position = (px, pz, -0.04)
        rot = player.rotation_y if current_vehicle is None else current_vehicle["entity"].rotation_y
        r = math.radians(rot)
        self.direction_dot.position = (px + math.sin(r) * self.nokta * 1.5,
                                        pz + math.cos(r) * self.nokta * 1.5, -0.05)
        for g, dot in zip(gorevler, self.gorev_dots):
            dot.enabled = not g["tamam"]


def oyuncu_pozisyonu():
    return current_vehicle["entity"].position if current_vehicle is not None else player.position

aspect = window.aspect_ratio
mini = HaritaGorunum(0.25, (-0.5 * aspect + 0.15, -0.5 + 0.15), 0.011)
harita_buyuk = HaritaGorunum(0.76, (-0.30, 0), 0.020)
harita_buyuk.enabled = False

# ------------------------------------------------------------
# HUD, YILDIZLAR, DIALOG, HILE PANELI
# ------------------------------------------------------------
sabun_text = Text(text="Sabun: 0", origin=(-0.5, 0.5),
                  position=(-0.5 * aspect + 0.03, 0.46), scale=1.0, color=color.hex("#b9ff78"))
gorev_sayac = Text(text="Gorev: 0/5", origin=(-0.5, 0.5),
                   position=(-0.5 * aspect + 0.03, 0.415), scale=0.75, color=color.black)
takip = Text(text="Gorev: 1. Ilk Sabun", origin=(0.5, 0.5),
             position=(0.5 * aspect - 0.03, 0.34), scale=0.78, color=color.hex("#ffe16a"))
Text(text="WASD: Hareket   E: Etkilesim/Araba   R: Cark   H: Hile   P: Harita   F: In",
     origin=(0.5, -0.5), position=(0.5 * aspect - 0.025, -0.48),
     scale=0.55, color=color.hex("#e0e6ef"))
ipucu = Text(text="", origin=(0, 0), position=(0, -0.18), scale=1.05,
             color=color.black, enabled=False)
toast = Text(text="", origin=(0, 0), position=(0, 0.28), scale=0.95,
             color=color.lime, enabled=False)
aranma_sayac = Text(text="", origin=(1, 1),
                    position=(0.5 * aspect - 0.03, 0.39), scale=0.70, color=color.black)
yakalama_text = Text(text="", origin=(0, 0), position=(0, 0.365),
                      scale=0.9, color=color.hex("#fff1a8"), enabled=False)


def yildiz_mesh_olustur():
    verts = [Vec3(0, 0, 0)]
    for i in range(10):
        a = math.pi / 2 + i * math.pi / 5
        r = 0.5 if i % 2 == 0 else 0.22
        verts.append(Vec3(math.cos(a) * r, math.sin(a) * r, 0))
    tris = [(0, i + 1, ((i + 1) % 10) + 1) for i in range(10)]
    return Mesh(vertices=verts, triangles=tris, mode="triangle", static=True)

star_mesh = yildiz_mesh_olustur()
yildizlar = []
for i in range(5):
    yildizlar.append(Entity(parent=camera.ui, model=star_mesh,
        color=color.hex("#586274"), scale=(0.047, 0.057),
        position=(0.5 * aspect - 0.055 - i * 0.058, 0.455, -0.1)))


def yildizlari_guncelle():
    for i, star in enumerate(yildizlar):
        if wanted and i == 0:
            star.color = color.white
            pulse = 1.0 + 0.10 * math.sin(t * 7)
            star.scale = (0.047 * pulse, 0.057 * pulse)
        else:
            star.color = color.hex("#586274")
            star.scale = (0.047, 0.057)

# Dialog

dialog_ui = Entity(parent=camera.ui, enabled=False)
Entity(parent=dialog_ui, model="quad", color=color.rgba(12, 20, 34, 240),
       scale=(1.05, 0.23), position=(0, -0.34, 0.02))
dialog_ad = Text(parent=dialog_ui, text="", origin=(-0.5, 0),
                 position=(-0.48, -0.255, -0.02), scale=1.0, color=color.hex("#ffe36e"))
dialog_satir = Text(parent=dialog_ui, text="", origin=(-0.5, 0.5),
                    position=(-0.48, -0.29, -0.02), scale=0.74, color=color.black)
Text(parent=dialog_ui, text="E: Devam", origin=(0.5, 0),
     position=(0.48, -0.43, -0.02), scale=0.65, color=color.hex("#b8c4d8"))

# Hile paneli sadece H tusuyla acilir. Ekranda hile butonu yoktur.
hile_panel = Entity(parent=camera.ui, enabled=False)
Entity(parent=hile_panel, model="quad", color=color.rgba(13, 18, 31, 245),
       scale=(0.62, 0.38), z=0.02)
Entity(parent=hile_panel, model="quad", color=color.hex("#34415a"),
       scale=(0.56, 0.012), position=(0, 0.13, -0.01))
Text(parent=hile_panel, text="GIZLI HILE TERMINALI", origin=(0, 0),
     position=(0, 0.095, -0.02), scale=1.1, color=color.hex("#8df4ff"))
Entity(parent=hile_panel, model="quad", color=color.hex("#202a3d"),
       scale=(0.50, 0.075), position=(0, -0.005, -0.01))
hile_yazi = Text(parent=hile_panel, text="_", origin=(0, 0),
                 position=(0, -0.005, -0.03), scale=1.05, color=color.lime)
Text(parent=hile_panel, text="ENTER: Onayla     ESC: Kapat", origin=(0, 0),
     position=(0, -0.115, -0.02), scale=0.68, color=color.light_gray)

# ------------------------------------------------------------
# RENKLI EKIPMAN CARKI
# ------------------------------------------------------------
ARACLAR = [
    {"ad": "Kopuk Atici", "kisa": "KOPUK", "aciklama": "Egitim NPC'sini kopuk balonuna al.", "renk": "#39d5ff"},
    {"ad": "Konfeti Dalgasi", "kisa": "KONFETI", "aciklama": "Yakin cevreye renkli konfeti yay.", "renk": "#ff55c8"},
    {"ad": "Sabun Kalkani", "kisa": "KALKAN", "aciklama": "6 saniyelik parlak koruma efekti.", "renk": "#6dff9b"},
    {"ad": "Kopuk Durbunu", "kisa": "DURBUN", "aciklama": "3 saniye boyunca yakinlastir.", "renk": "#b18aff"},
    {"ad": "Konfeti Kuresi", "kisa": "KURE", "aciklama": "Firlat ve renkli konfeti efekti olustur.", "renk": "#ffbd4a"},
]
wheel_root = Entity(parent=camera.ui, enabled=False, scale=0)
Entity(parent=wheel_root, model="circle", color=color.rgba(6, 12, 25, 238),
       scale=(0.82, 0.82), z=0.03)
Entity(parent=wheel_root, model="circle", color=color.rgba(57, 213, 255, 36),
       scale=(0.88, 0.88), z=0.04)
wheel_ring = Entity(parent=wheel_root, model="circle", color=color.rgba(104, 210, 255, 65),
                    scale=(0.91, 0.91), z=0.05)
Text(parent=wheel_root, text="EKIPMAN CARKI", origin=(0, 0),
     position=(0, 0.31, -0.09), scale=1.05, color=color.black)
wheel_name = Text(parent=wheel_root, text="Kopuk Atici", origin=(0, 0),
                  position=(0, 0.015, -0.10), scale=0.95, color=color.hex("#39d5ff"))
wheel_desc = Text(parent=wheel_root, text="", origin=(0, 0),
                  position=(0, -0.30, -0.09), scale=0.63, color=color.hex("#c8d3e4"))
wheel_buttons = []
wheel_positions = [(0, 0.205), (0.225, 0.065), (0.14, -0.18), (-0.14, -0.18), (-0.225, 0.065)]


def arac_sec(index):
    global selected_tool
    selected_tool = max(0, min(4, index))
    data = ARACLAR[selected_tool]
    wheel_name.text = data["ad"]
    wheel_name.color = color.hex(data["renk"])
    wheel_desc.text = data["aciklama"]
    for i, btn in enumerate(wheel_buttons):
        btn.scale = (0.19, 0.19) if i == selected_tool else (0.16, 0.16)
        btn.color = color.black if i == selected_tool else color.hex(ARACLAR[i]["renk"])
        btn.text_color = color.hex("#142338")


for i, (x, y) in enumerate(wheel_positions):
    btn = Button(parent=wheel_root, model="circle", text=ARACLAR[i]["kisa"],
                 color=color.hex(ARACLAR[i]["renk"]), highlight_color=color.black,
                 pressed_color=color.hex("#ffffff"), scale=(0.17, 0.17),
                 position=(x, y, -0.07), text_color=color.hex("#102033"),
                 on_click=lambda i=i: arac_sec(i))
    wheel_buttons.append(btn)
    Entity(parent=wheel_root, model="sphere", color=color.hex(ARACLAR[i]["renk"]),
           scale=0.03, position=(x, y, -0.10))
arac_sec(0)

# ------------------------------------------------------------
# WASTED EKRANI
# ------------------------------------------------------------
wasted_overlay = Entity(parent=camera.ui, enabled=False)
wasted_bg = Entity(parent=wasted_overlay, model="quad", color=color.rgba(35, 0, 7, 225),
                   scale=(2.3, 2.3), z=0.10)
Entity(parent=wasted_overlay, model="quad", color=color.rgba(180, 0, 25, 38),
       scale=(2.2, 0.055), position=(0, 0.30, -0.02))
Entity(parent=wasted_overlay, model="quad", color=color.rgba(180, 0, 25, 38),
       scale=(2.2, 0.055), position=(0, -0.30, -0.02))
wasted_shadow = Text(parent=wasted_overlay, text="WASTED", origin=(0, 0),
                     position=(0.008, 0.025, -0.20), scale=3.5, color=color.hex("#4b0009"))
wasted_title = Text(parent=wasted_overlay, text="WASTED", origin=(0, 0),
                    position=(0, 0.04, -0.22), scale=3.4, color=color.hex("#ff263f"))
wasted_subtitle = Text(parent=wasted_overlay, text="ENTER  -  YENIDEN BASLA",
                       origin=(0, 0), position=(0, -0.16, -0.22),
                       scale=0.9, color=color.black)

# ------------------------------------------------------------
# GENEL UI / GOREV FONKSIYONLARI
# ------------------------------------------------------------
def mesaj_goster(metin, renk=color.lime, sure=2.5):
    global toast_id
    toast_id += 1
    own_id = toast_id
    toast.text = metin
    toast.color = renk
    toast.enabled = True

    def hide_toast():
        if toast_id == own_id:
            toast.enabled = False
    invoke(hide_toast, delay=sure)


def hud_guncelle():
    sabun_text.text = f"Sabun: {sabun_sayisi}"
    gorev_sayac.text = f"Gorev: {tamamlanan}/5"
    active = next((g for g in gorevler if not g["tamam"]), None)
    takip.text = f"Gorev: {active['ad']}" if active else "Butun gorevler tamamlandi!"
    yildizlari_guncelle()


def gorev_listesi_yaz():
    lines = []
    for g in gorevler:
        mark = "[X]" if g["tamam"] else "[ ]"
        lines.append(f"{mark} {g['ad']}")
        lines.append("   " + g["aciklama"])
        if g["tip"] == "rota" and not g["tamam"]:
            lines.append(f"   Kontrol noktasi: {g['rota_i']}/4")
        if g["tip"] == "teslimat" and not g["tamam"]:
            lines.append(f"   Paket: {g['paket_sayisi']}/3")
        if g["tip"] == "kopuk" and not g["tamam"]:
            lines.append(f"   Egitim: {len(g['etiketlenen'])}/3")
        if g["tip"] == "kacis" and not g["tamam"]:
            lines.append("   Polislerden 30 saniye kac.")
        lines.append("")
    lines.append(f"Toplam: {tamamlanan}/5")
    gorev_liste.text = "\n".join(lines)


gorev_panel = Entity(parent=camera.ui, enabled=False)
Entity(parent=gorev_panel, model="quad", color=color.rgba(12, 20, 34, 242),
       scale=(0.62, 0.88), position=(0.39, 0, 0.02))
Text(parent=gorev_panel, text="SEHIR GOREVLERI", origin=(-0.5, 0.5),
     position=(0.11, 0.39, -0.02), scale=1.1, color=color.hex("#ffe16a"))
gorev_liste = Text(parent=gorev_panel, text="", origin=(-0.5, 0.5),
                   position=(0.11, 0.31, -0.02), scale=0.60, color=color.black)
Text(parent=gorev_panel, text="Sari: oyuncu   Mavi: NPC   Yesil: gorev",
     origin=(-0.5, 0), position=(0.11, -0.40, -0.02), scale=0.55,
     color=color.hex("#b8c6d8"))


def durum_guncelle():
    free_mouse = harita_acik or hile_acik or imlec_modu or wheel_open or caught or dialog_ui.enabled
    if current_vehicle is None:
        player.enabled = not free_mouse
    mouse.locked = not free_mouse and current_vehicle is None
    mouse.visible = free_mouse
    harita_buyuk.enabled = harita_acik
    gorev_panel.enabled = harita_acik
    if harita_acik:
        gorev_listesi_yaz()
        harita_buyuk.guncelle()


def hile_yazi_guncelle():
    hile_yazi.text = hile_buf + "_"


def hile_panelini_ac():
    global hile_acik, hile_buf
    if tamamlanan < HILE_GEREKEN:
        mesaj_goster(f"Hile terminali icin 5 gorevi bitir! ({tamamlanan}/5)", color.orange)
        ses(320, 150)
        return
    hile_acik = True
    hile_buf = ""
    hile_yazi_guncelle()
    hile_panel.enabled = True
    durum_guncelle()


def hile_kapat():
    global hile_acik
    hile_acik = False
    hile_panel.enabled = False
    durum_guncelle()


def hile_onayla():
    global sabun_sayisi, hile_buf
    code = hile_buf.strip().upper()
    if code == "SABUNX2":
        sabun_sayisi *= 2
    elif code.startswith("SETSABUN") and code[8:].isdigit() and len(code[8:]) <= 9:
        sabun_sayisi = int(code[8:])
    else:
        mesaj_goster("Gecersiz hile kodu!", color.red)
        hile_buf = ""
        hile_yazi_guncelle()
        ses(260, 180)
        return
    hud_guncelle()
    hile_kapat()
    mesaj_goster("HILE ETKINLESTI!", color.lime)
    ses(1400, 130)


def gorev_tamamla(g):
    global sabun_sayisi, tamamlanan
    if g["tamam"]:
        return
    g["tamam"] = True
    tamamlanan += 1
    sabun_sayisi += g["odul"]
    for item in g.get("nesneler", []):
        if item:
            item.enabled = False
    hud_guncelle()
    mesaj_goster(f"GOREV TAMAMLANDI: {g['ad']}  +{g['odul']} SABUN", color.lime, 3.0)
    ses(920, 100)
    invoke(ses, 1350, 150, delay=0.15)
    if tamamlanan == 5:
        invoke(mesaj_goster, "SEHIRIN EFSANESI OLDUN! H ile gizli terminali ac.", color.yellow, delay=1.0)


def dialog_goster():
    dialog_ad.text = dialog_npc["ad"]
    dialog_satir.text = dialog_npc["satirlar"][dialog_i]
    dialog_ui.enabled = True
    durum_guncelle()


def dialog_kapat():
    global dialog_npc, dialog_i
    dialog_npc = None
    dialog_i = 0
    dialog_ui.enabled = False
    durum_guncelle()

# ------------------------------------------------------------
# POLIS TAKIBI
# ------------------------------------------------------------
def polis_temizle():
    global polisler
    for cop in polisler:
        if cop and cop.get("root"):
            destroy(cop["root"])
    polisler = []


def polis_olustur():
    global polisler
    polis_temizle()
    base = oyuncu_pozisyonu()
    for angle in (35, 155, 275):
        rad = math.radians(angle)
        px = max(-SINIR, min(SINIR, base.x + math.sin(rad) * 26))
        pz = max(-SINIR, min(SINIR, base.z + math.cos(rad) * 26))
        root = Entity(position=(px, 0, pz))
        Entity(parent=root, model="cube", color=color.hex("#263f83"),
               scale=(0.95, 1.55, 0.65), y=0.78)
        Entity(parent=root, model="sphere", color=color.hex("#e9c4a4"), scale=0.66, y=1.9)
        Entity(parent=root, model="cube", color=color.hex("#1c2737"),
               scale=(0.62, 0.2, 0.14), position=(0, 1.92, 0.33))
        Entity(parent=root, model="cube", color=color.white,
               scale=(0.65, 0.18, 0.16), position=(0, 2.52, 0))
        red = Entity(parent=root, model="sphere", color=color.red,
                     scale=(0.28, 0.18, 0.28), position=(-0.22, 2.55, 0))
        blue = Entity(parent=root, model="sphere", color=color.azure,
                      scale=(0.28, 0.18, 0.28), position=(0.22, 2.55, 0))
        polisler.append({"root": root, "red": red, "blue": blue,
                         "phase": random.random() * 2, "speed": random.uniform(8.8, 9.6)})


def polis_takibi_icin_bekle():
    global wanted_pending
    if wanted or wanted_pending > 0 or caught:
        return
    wanted_pending = 5.0
    mesaj_goster("POLISLER KOKUNU ALDI! 5 SANIYE...", color.orange, 3)


def takip_baslat():
    global wanted, wanted_left, wanted_pending
    if wanted or caught:
        return
    wanted_pending = 0.0
    wanted = True
    wanted_left = 30.0
    polis_olustur()
    yildizlari_guncelle()
    mesaj_goster("1 YILDIZ! POLISLER PESINDE - 30 SANIYE KAC!", color.white, 3.5)
    yakalama_text.text = "POLIS TAKIBI BASLADI!"
    yakalama_text.enabled = True
    invoke(setattr, yakalama_text, "enabled", False, delay=3.0)
    sireni_baslat()


def takip_bitir():
    global wanted, wanted_left, escape_survived
    wanted = False
    wanted_left = 0.0
    polis_temizle()
    sireni_durdur()
    yildizlari_guncelle()
    aranma_sayac.text = ""
    yakalama_text.enabled = False
    escape_survived = True
    mesaj_goster("POLISI ATLATTIN! YILDIZ NORMALE DONDU.", color.lime, 3.5)
    active = next((g for g in gorevler if not g["tamam"]), None)
    if active is not None and active["tip"] == "kacis":
        gorev_tamamla(active)


def yakalan():
    global caught, wanted, wanted_pending
    if caught:
        return
    caught = True
    wanted = False
    wanted_pending = 0.0
    polis_temizle()
    wheel_root.enabled = False
    wasted_overlay.enabled = True
    wasted_title.scale = 2.2
    wasted_shadow.scale = 2.2
    wasted_title.animate_scale(3.5, duration=0.55, curve=curve.out_back)
    wasted_shadow.animate_scale(3.55, duration=0.55, curve=curve.out_back)
    wasted_sesini_cal()
    durum_guncelle()

# ------------------------------------------------------------
# KONFETI / EKIPMANLAR
# ------------------------------------------------------------
def konfeti_patlama(pos):
    palette = [color.yellow, color.orange, color.azure, color.magenta,
               color.lime, color.hex("#ff72a8"), color.hex("#b28cff")]
    flash = Entity(model="sphere", color=color.rgba(255, 225, 100, 170),
                   scale=0.3, position=pos)
    flash.animate_scale(3.2, duration=0.32)
    flash.animate_color(color.rgba(255, 225, 100, 0), duration=0.32)
    destroy(flash, delay=0.36)
    # Daha az parcacik, daha az anlik FPS dususu.
    for _ in range(22):
        piece = Entity(model="cube", color=random.choice(palette),
                       scale=random.uniform(0.09, 0.15), position=pos)
        dest = pos + Vec3(random.uniform(-3.2, 3.2), random.uniform(0.5, 3.3),
                          random.uniform(-3.2, 3.2))
        piece.animate_position(dest, duration=0.72, curve=curve.out_quad)
        piece.animate_scale(0, duration=0.72)
        destroy(piece, delay=0.76)
    ses(880, 90)
    invoke(ses, 460, 120, delay=0.1)


def arac_kullan():
    global shield_until, shield_entity, zoom_until
    if wheel_open or caught or harita_acik or hile_acik or imlec_modu or dialog_npc is not None or current_vehicle is not None:
        return
    if selected_tool == 0:
        hit = raycast(camera.world_position, camera.forward, distance=32, ignore=[player])
        target = None
        if hit.hit:
            for npc in hedef_npler:
                if hit.entity == npc["body"]:
                    target = npc
                    break
        if target is None:
            mesaj_goster("Kopuk Atici icin bir egitim NPC'sine bak.", color.orange)
            return
        if target["bubble"] is not None:
            mesaj_goster("Bu NPC zaten kopuk balonunda!", color.orange)
            return
        target["bubble"] = Entity(model="sphere", color=color.hex("#72e8ff"),
                                  position=target["entity"].position + Vec3(0, 1, 0), scale=1.8)
        target["bubble"].alpha = 0.30
        target["bubble"].double_sided = True
        target["bubble_until"] = t + 8.0
        target["body"].color = color.azure
        target["bubble"].animate_scale(2.1, duration=0.30, curve=curve.out_back)
        idx = hedef_npler.index(target)
        active = next((g for g in gorevler if not g["tamam"]), None)
        if active is not None and active["tip"] == "kopuk":
            if idx in active["hedefler"] and idx not in active["etiketlenen"]:
                active["etiketlenen"].add(idx)
                mesaj_goster(f"Kopuk egitimi: {len(active['etiketlenen'])}/3", color.azure)
        mesaj_goster("KOPUK ISABETI! 5 SANIYE SONRA POLISLER GELIYOR...", color.azure, 3)
        polis_takibi_icin_bekle()
        ses(820, 80)
    elif selected_tool == 1:
        count = 0
        pos = oyuncu_pozisyonu()
        for npc in hedef_npler:
            distance = math.hypot(pos.x - npc["entity"].x, pos.z - npc["entity"].z)
            if distance <= 12:
                npc["stun_until"] = t + 3.0
                npc["body"].color = color.magenta
                count += 1
                for _ in range(4):
                    p = Entity(model="sphere", color=random.choice([color.yellow, color.pink, color.azure, color.lime]),
                               scale=0.10, position=npc["entity"].position + Vec3(0, 1, 0))
                    p.animate_position(p.position + Vec3(random.uniform(-2, 2), random.uniform(1, 3), random.uniform(-2, 2)), duration=0.65)
                    p.animate_scale(0, duration=0.65)
                    destroy(p, delay=0.7)
        mesaj_goster(f"Konfeti dalgasi! {count} NPC sasirdi.", color.magenta)
        ses(1100, 80)
    elif selected_tool == 2:
        shield_until = t + 6.0
        if shield_entity is not None:
            destroy(shield_entity)
        shield_entity = Entity(parent=player, model="sphere", color=color.hex("#54dcff"),
                               scale=(2.2, 2.7, 2.2), position=(0, 1, 0))
        shield_entity.alpha = 0.22
        shield_entity.double_sided = True
        shield_entity.animate_scale((2.6, 3.0, 2.6), duration=0.3, curve=curve.out_back)
        mesaj_goster("SABUN KALKANI 6 SANIYE AKTIF!", color.azure)
        ses(1000, 90)
    elif selected_tool == 3:
        camera.fov = 48
        zoom_until = t + 3.0
        mesaj_goster("KAMERA YAKINLASTI - 3 SANIYE", color.hex("#c8a5ff"))
        ses(720, 70)
    elif selected_tool == 4:
        start = camera.world_position + camera.forward * 1.2
        end = start + camera.forward * 18 + Vec3(0, -3.0, 0)
        end.y = max(0.5, end.y)
        orb = Entity(model="sphere", color=color.hex("#ffb7e9"), scale=0.5, position=start)
        orb.animate_position(end, duration=0.8, curve=curve.out_quad)
        orb.animate_rotation(Vec3(420, 420, 420), duration=0.8)
        invoke(konfeti_patlama, end, delay=0.81)
        destroy(orb, delay=0.82)
        mesaj_goster("KONFETI KURESI FIRLATILDI!", color.magenta)

# ------------------------------------------------------------
# ARABA KULLANIMI
# ------------------------------------------------------------
def yakin_arac_bul():
    pos = oyuncu_pozisyonu()
    found = None
    nearest = 5.5
    for car in cars:
        if car["occupied"]:
            continue
        d = math.hypot(pos.x - car["entity"].x, pos.z - car["entity"].z)
        if d < nearest:
            nearest = d
            found = car
    return found


def arabaya_bin(car):
    global current_vehicle
    if current_vehicle is not None:
        return
    current_vehicle = car
    car["occupied"] = True
    car["speed"] = 0.0
    player.enabled = False
    camera.parent = car["entity"]
    camera.position = (0, 4.5, -9.0)
    camera.rotation = (14, 0, 0)
    mouse.locked = True
    mouse.visible = False
    mesaj_goster("ARABAYA BINDIN! WASD sur, F ile in.", color.lime, 3)
    ses(520, 70)


def arabadan_in():
    global current_vehicle
    if current_vehicle is None:
        return
    car = current_vehicle
    root = car["entity"]
    exit_pos = root.position + root.right * 3.2 + Vec3(0, 2, 0)
    exit_pos.x = max(-SINIR, min(SINIR, exit_pos.x))
    exit_pos.z = max(-SINIR, min(SINIR, exit_pos.z))
    car["occupied"] = False
    car["speed"] = 0.0
    current_vehicle = None
    camera.parent = player
    camera.position = (0, 1.5, 0)
    camera.rotation = (0, 0, 0)
    player.position = exit_pos
    player.enabled = True
    durum_guncelle()
    mesaj_goster("Arabadan indin.", color.white)


def araba_guncelle():
    if current_vehicle is None:
        return
    car = current_vehicle
    root = car["entity"]
    forward_input = held_keys["w"] - held_keys["s"]
    steer_input = held_keys["d"] - held_keys["a"]
    if forward_input:
        car["speed"] += forward_input * 22.0 * time.dt
    else:
        car["speed"] *= max(0.0, 1.0 - 1.15 * time.dt)
    if held_keys["space"]:
        car["speed"] *= max(0.0, 1.0 - 4.0 * time.dt)
    car["speed"] = max(-10.0, min(31.0, car["speed"]))
    if abs(car["speed"]) > 0.35:
        root.rotation_y += steer_input * 65 * time.dt * (1 if car["speed"] > 0 else -1)
        step = root.forward * car["speed"] * time.dt
        nx, nz = root.x + step.x, root.z + step.z
        # Basit bina/parkli arac carpismasi; raycast yerine daha hafif kontrol.
        blocked = bina_icinde(nx, nz, pay=2.5)
        if not blocked:
            for other in cars:
                if other is car:
                    continue
                if math.hypot(nx - other["entity"].x, nz - other["entity"].z) < 3.5:
                    blocked = True
                    break
        if blocked:
            car["speed"] *= -0.12
        else:
            root.position += step
    root.x = max(-SINIR, min(SINIR, root.x))
    root.z = max(-SINIR, min(SINIR, root.z))

# ------------------------------------------------------------
# ETKILESIM / EKIPMAN CARKI
# ------------------------------------------------------------
def etkilesim():
    global dialog_npc, dialog_i
    if current_vehicle is not None:
        mesaj_goster("F tusu ile arabadan in.", color.orange)
        return
    if dialog_npc is not None:
        dialog_i += 1
        if dialog_i >= len(dialog_npc["satirlar"]):
            dialog_kapat()
        else:
            dialog_goster()
            ses(700, 40)
        return
    if _yakin_gorev is not None:
        g = _yakin_gorev
        if g["tip"] == "topla":
            gorev_tamamla(g)
        elif g["tip"] == "rota":
            mesaj_goster("Kontrol noktalarindan sirayla gecmelisin!", color.orange)
        elif g["tip"] == "teslimat":
            if g["paket_sayisi"] >= 3:
                gorev_tamamla(g)
            else:
                mesaj_goster(f"Once 3 paketi topla: {g['paket_sayisi']}/3", color.orange)
        elif g["tip"] == "kopuk":
            if len(g["etiketlenen"]) >= 3:
                gorev_tamamla(g)
            else:
                mesaj_goster(f"Once 3 farkli NPC'ye kopuk sik: {len(g['etiketlenen'])}/3", color.orange)
        elif g["tip"] == "kacis":
            if escape_survived:
                gorev_tamamla(g)
            else:
                mesaj_goster("Bir NPC'ye kopuk at; 5 saniye sonra polis takibi baslar.", color.orange)
        return
    if yakin_npc is not None:
        dialog_npc = yakin_npc
        dialog_i = 0
        dialog_goster()
        ses(700, 40)
        return
    car = yakin_arac_bul()
    if car is not None:
        arabaya_bin(car)


def arac_carki_ac():
    global wheel_open
    if harita_acik or hile_acik or imlec_modu or caught or wheel_open or dialog_npc is not None or current_vehicle is not None:
        return
    wheel_open = True
    wheel_root.enabled = True
    wheel_root.scale = 0
    wheel_root.animate_scale(1, duration=0.16, curve=curve.out_back)
    durum_guncelle()


def arac_carki_kapat():
    global wheel_open
    if not wheel_open:
        return
    wheel_open = False
    wheel_root.animate_scale(0, duration=0.10, curve=curve.in_back)
    invoke(setattr, wheel_root, "enabled", False, delay=0.11)
    durum_guncelle()

# ------------------------------------------------------------
# INPUT
# ------------------------------------------------------------
def input(key):
    global harita_acik, imlec_modu, hile_buf
    if caught:
        if key == "enter":
            yeniden_baslat()
        return
    if key == "r":
        arac_carki_ac()
        return
    if key == "r up":
        arac_carki_kapat()
        return
    if wheel_open:
        if key in ("1", "2", "3", "4", "5"):
            arac_sec(int(key) - 1)
        elif key == "scroll up":
            arac_sec((selected_tool + 1) % 5)
        elif key == "scroll down":
            arac_sec((selected_tool - 1) % 5)
        return
    if hile_acik:
        if key == "enter":
            hile_onayla()
            return
        if key == "escape":
            hile_kapat()
            return
        if key == "backspace":
            hile_buf = hile_buf[:-1]
        elif len(key) == 1 and key.isalnum() and len(hile_buf) < 20:
            hile_buf += key
        hile_yazi_guncelle()
        return
    if key == "p":
        harita_acik = not harita_acik
        durum_guncelle()
        return
    if harita_acik:
        return
    if key == "tab":
        imlec_modu = not imlec_modu
        durum_guncelle()
    elif key == "h":
        hile_panelini_ac()
    elif key == "e":
        etkilesim()
    elif key == "f":
        arabadan_in()
    elif key == "left mouse down":
        arac_kullan()

# ------------------------------------------------------------
# RESET
# ------------------------------------------------------------
def yeniden_baslat():
    global caught, wanted, wanted_left, wanted_pending, escape_survived
    global sabun_sayisi, tamamlanan, shield_until, shield_entity, zoom_until
    global harita_acik, hile_acik, hile_buf, wheel_open, imlec_modu
    global current_vehicle, dialog_npc, dialog_i
    caught = False
    wanted = False
    wanted_left = 0.0
    wanted_pending = 0.0
    escape_survived = False
    sireni_durdur()
    sabun_sayisi = 0
    tamamlanan = 0
    polis_temizle()
    wasted_overlay.enabled = False
    yakalama_text.enabled = False
    yakalama_text.text = ""
    if wasted_audio is not None:
        try:
            wasted_audio.stop()
        except Exception:
            pass
    if shield_entity is not None:
        destroy(shield_entity)
        shield_entity = None
    shield_until = 0.0
    zoom_until = 0.0
    camera.fov = 90
    if current_vehicle is not None:
        current_vehicle["occupied"] = False
        current_vehicle["speed"] = 0.0
        current_vehicle = None
    camera.parent = player
    camera.position = (0, 1.5, 0)
    camera.rotation = (0, 0, 0)
    player.position = (0, 2, -24)
    player.rotation_y = 0
    player.enabled = True
    for g in gorevler:
        g["tamam"] = False
        for item in g.get("nesneler", []):
            if item:
                item.enabled = True
        if g["tip"] == "rota":
            g["rota_i"] = 0
            for i, ring in enumerate(g["rota_objeleri"]):
                ring.enabled = (i == 0)
        if g["tip"] == "teslimat":
            g["paket_sayisi"] = 0
            for pack in g["paket_objeleri"]:
                pack["alindi"] = False
                pack["entity"].enabled = True
                pack["halo"].enabled = True
        if g["tip"] == "kopuk":
            g["etiketlenen"].clear()
    for npc in hedef_npler:
        if npc["bubble"] is not None:
            destroy(npc["bubble"])
            npc["bubble"] = None
        npc["bubble_until"] = 0
        npc["stun_until"] = 0
        npc["body"].color = npc["original_color"]
    for car in cars:
        car["occupied"] = False
        car["speed"] = 0.0
    for i, (cx, cz, yaw) in enumerate(ARAC_KONUM):
        cars[i]["entity"].position = (cx + (5 if yaw == 0 else 0), 0,
                                       cz + (0 if yaw == 0 else 5))
        cars[i]["entity"].rotation_y = yaw
    harita_acik = False
    hile_acik = False
    hile_buf = ""
    wheel_open = False
    imlec_modu = False
    dialog_npc = None
    dialog_i = 0
    wheel_root.enabled = False
    hile_panel.enabled = False
    dialog_ui.enabled = False
    camera.fov = 90
    durum_guncelle()
    hud_guncelle()
    mesaj_goster("Yeniden basladin. Iyi oyunlar!", color.lime)

# ------------------------------------------------------------
# UPDATE - MINIMUM PER-FRAME IS
# ------------------------------------------------------------
def update():
    global t, wanted_pending, wanted_left, _yakin_gorev, yakin_npc
    global son_ipucu, shield_until, shield_entity, zoom_until, last_hud_update
    t += time.dt

    if wheel_root.enabled:
        wheel_ring.rotation_z += 12 * time.dt

    if zoom_until and t >= zoom_until:
        camera.fov = 90
        zoom_until = 0.0

    if shield_until and t >= shield_until:
        shield_until = 0.0
        if shield_entity is not None:
            destroy(shield_entity)
            shield_entity = None

    # Kopuk NPC balonlari: yalnizca 6 NPC kontrol edilir.
    for npc in hedef_npler:
        if npc["bubble"] is not None:
            npc["bubble"].position = npc["entity"].position + Vec3(0, 1.0, 0)
            if t >= npc["bubble_until"]:
                destroy(npc["bubble"])
                npc["bubble"] = None
                npc["body"].color = npc["original_color"]
        if npc["stun_until"] and t >= npc["stun_until"]:
            npc["stun_until"] = 0
            if npc["bubble"] is None:
                npc["body"].color = npc["original_color"]

    # Kopuk isabetinden 5 saniye sonra polis takibi baslar.
    if wanted_pending > 0 and not wanted and not caught:
        wanted_pending = max(0.0, wanted_pending - time.dt)
        if wanted_pending <= 0:
            takip_baslat()

    # Polis takibi
    if wanted and not caught:
        wanted_left = max(0.0, wanted_left - time.dt)
        aranma_sayac.text = f"KACIS: {int(math.ceil(wanted_left))}s"
        target_pos = oyuncu_pozisyonu()
        for cop in polisler:
            root = cop["root"]
            diff = Vec3(target_pos.x - root.x, 0, target_pos.z - root.z)
            dist = diff.length()
            if dist > 0.05:
                root.position += diff.normalized() * cop["speed"] * time.dt
                root.look_at(Vec3(target_pos.x, root.y, target_pos.z))
            flash_on = math.sin(t * 9 + cop["phase"]) > 0
            cop["red"].enabled = flash_on
            cop["blue"].enabled = not flash_on
            if dist < 1.8:
                yakalan()
                break
        if wanted and wanted_left <= 0 and not caught:
            takip_bitir()
    else:
        aranma_sayac.text = ""

    if caught:
        pulse = 0.5 + 0.5 * math.sin(t * 8)
        wasted_bg.color = color.rgba(35 + int(pulse * 55), 0, 10, 225)
        wasted_title.x = math.sin(t * 22) * 0.006
        wasted_title.color = color.hex("#ff263f") if int(t * 7) % 2 == 0 else color.hex("#ff6372")
        return

    # Araba kontrolu
    araba_guncelle()

    # Aktif gorev ve yakinlik
    active = next((g for g in gorevler if not g["tamam"]), None)
    _yakin_gorev = None
    pos = oyuncu_pozisyonu()
    if active is not None:
        kind = active["tip"]
        if kind == "topla" and current_vehicle is None:
            if active["obj"] is not None and active["obj"].enabled:
                active["obj"].rotation_y += 75 * time.dt
                active["obj"].y = 1.2 + 0.18 * math.sin(t * 2.2)
            if math.hypot(pos.x - active["poz"][0], pos.z - active["poz"][1]) < 3.4:
                _yakin_gorev = active
        elif kind == "rota":
            idx = active["rota_i"]
            if idx < len(active["rota"]):
                gx, gz = active["rota"][idx]
                ring = active["rota_objeleri"][idx]
                if ring.enabled:
                    ring.rotation_y += 70 * time.dt
                    if math.hypot(pos.x - gx, pos.z - gz) < 5.0:
                        ring.enabled = False
                        active["rota_i"] += 1
                        if active["rota_i"] >= len(active["rota"]):
                            gorev_tamamla(active)
                        else:
                            active["rota_objeleri"][active["rota_i"]].enabled = True
                            mesaj_goster(f"KONTROL NOKTASI {active['rota_i']}/4", color.yellow)
        elif kind == "teslimat":
            for pack in active["paket_objeleri"]:
                if pack["alindi"]:
                    continue
                ent = pack["entity"]
                if math.hypot(pos.x - ent.x, pos.z - ent.z) < 3.0:
                    pack["alindi"] = True
                    ent.enabled = False
                    pack["halo"].enabled = False
                    active["paket_sayisi"] += 1
                    mesaj_goster(f"SABUN PAKETI {active['paket_sayisi']}/3", color.lime)
            if math.hypot(pos.x - active["poz"][0], pos.z - active["poz"][1]) < 4.0:
                _yakin_gorev = active
        elif kind == "kopuk" and current_vehicle is None:
            if len(active["etiketlenen"]) >= 3 and math.hypot(pos.x - active["poz"][0], pos.z - active["poz"][1]) < 4.0:
                _yakin_gorev = active
        elif kind == "kacis" and escape_survived:
            _yakin_gorev = active

    # Hikaye NPC yakinligi - sadece oyuncu yururken
    yakin_npc = None
    if current_vehicle is None:
        smallest = 4.6
        for n in NPCLER:
            d = math.hypot(player.x - n["x"], player.z - n["z"])
            if d < 11:
                n["entity"].look_at(Vec3(player.x, n["entity"].y, player.z))
            if d < smallest:
                smallest = d
                yakin_npc = n

    if dialog_npc is not None and current_vehicle is None:
        if math.hypot(player.x - dialog_npc["x"], player.z - dialog_npc["z"]) > 9:
            dialog_kapat()

    hint = ""
    if current_vehicle is not None:
        hint = "F: Arabadan in   WASD: Sur   SPACE: Fren"
    elif not (harita_acik or hile_acik or imlec_modu or wheel_open) and dialog_npc is None:
        if _yakin_gorev is not None:
            if _yakin_gorev["tip"] == "topla":
                hint = "E: PARLAYAN SABUNU AL"
            elif _yakin_gorev["tip"] == "teslimat":
                hint = "E: PAKETLERI AYHAN'A TESLIM ET"
            elif _yakin_gorev["tip"] == "kopuk":
                hint = "E: KOPUK EGITIMINI TAMAMLA"
            elif _yakin_gorev["tip"] == "kacis":
                hint = "E: KACIS GOREVINI TAMAMLA"
        elif yakin_npc is not None:
            hint = f"E: {yakin_npc['ad']} ile konus"
        elif yakin_arac_bul() is not None:
            hint = "E: ARABAYA BIN"

    if hint != son_ipucu:
        son_ipucu = hint
        ipucu.text = hint
        ipucu.enabled = bool(hint)

    # Harita kucuk harita guncellemesi
    mini.guncelle()
    if harita_acik:
        harita_buyuk.guncelle()
        if t - last_hud_update > 0.5:
            gorev_listesi_yaz()
            last_hud_update = t
    yildizlari_guncelle()

    # Sehir sinirlari
    if current_vehicle is None:
        if abs(player.x) > SINIR:
            player.x = max(-SINIR, min(SINIR, player.x))
        if abs(player.z) > SINIR:
            player.z = max(-SINIR, min(SINIR, player.z))
        if player.y < -10:
            player.position = (0, 2, -24)

# ------------------------------------------------------------
# BASLANGIC
# ------------------------------------------------------------
hud_guncelle()
mesaj_goster("GRAND THEFT SABUN 1 - Sehre hos geldin! R: ekipman carki", color.hex("#9ff7ff"), 5)
app.run()
