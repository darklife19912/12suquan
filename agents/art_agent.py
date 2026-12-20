#!/usr/bin/env python3
"""agents/art_agent.py - Trạm 4: Art Agent (2D, chi phí 0, chạy trên CPU).

Sinh tài nguyên giữ chỗ tất định theo id nhân vật bằng Pillow (không dùng công cụ ngoài, không 3D):
- chân dung 256×256 và token 128×128 cho mỗi nhân vật trong characters.json,
- token 128×128 cho mỗi unit_generic_* xuất hiện trong map/map_plan,
- 10 ô địa hình 64×64 và một atlas ngang.
Kết quả vào Data/art/ cùng art_manifest.json (id → đường dẫn tương đối với Data/) để ArtLoader trong Unity đọc.

Chưa cài Pillow → tự rơi về ảnh PNG màu phẳng viết bằng zlib (vẫn đủ manifest, pipeline không đứt).
Chạy lại chỉ vẽ lại mục nào đổi (so hash trong manifest), nên nhanh và không ghi đè vô ích.
Muốn thay bằng ảnh thật: đặt file cùng tên vào Data/art/... rồi đặt art.backend = "manual" (agent chỉ kiểm tồn tại).
"""
import json, random, re, struct, sys, zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agents.base_agent import BaseAgent, MissingInputError, Task, issue, sha, slug

ART_VERSION = 1
TERRAIN_ORDER = "PRFHMWBVKS"
RIVAL_ARCH = {"Rival General", "Scheming Warlord", "Proud Remnant"}
FACTION_RING = {"player": (66, 133, 244), "enemy": (219, 68, 55), "ally": (52, 168, 83), "neutral": (150, 150, 150)}
ARCH = {  # màu chủ đạo, kiểu trang phục đầu
    "Lord": ((200, 60, 50), "crown"), "Mentor": ((60, 100, 170), "beard"), "Rival General": ((150, 40, 60), "helmet"),
    "Scheming Warlord": ((110, 60, 140), "hat"), "Proud Remnant": ((40, 130, 130), "topknot"),
    "Brave Companion": ((210, 130, 40), "headband"), "Tactician": ((70, 70, 160), "scholar"),
    "Cleric": ((90, 160, 110), "veil"), "Young Cavalier": ((50, 150, 190), "plume")}
SKIN = [(236, 200, 170), (224, 180, 145), (205, 160, 120), (190, 140, 100)]
TILE_COLORS = {"P": (112, 168, 84), "R": (196, 170, 120), "F": (50, 110, 60), "H": (150, 130, 80), "M": (120, 120, 125),
               "W": (60, 120, 200), "B": (150, 110, 70), "V": (130, 170, 90), "K": (130, 130, 135), "S": (95, 105, 60)}

try:
    from PIL import Image, ImageDraw, ImageFont
    HAVE_PIL = True
except ImportError:  # noqa
    HAVE_PIL = False


# ---------------------------------------------------------------- PNG không cần Pillow
def solid_png(path, w, h, rgb):
    """Ghi PNG màu phẳng bằng zlib (dự phòng khi không có Pillow)."""
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(data)


def png_size(path):
    """Đọc (rộng, cao) từ header PNG; None nếu không phải PNG hợp lệ."""
    try:
        b = Path(path).read_bytes()[:24]
        return struct.unpack(">II", b[16:24]) if b[:8] == b"\x89PNG\r\n\x1a\n" else None
    except OSError:
        return None


def mix(c, k):
    """Nhân màu với hệ số k (tối/sáng), cắt trong 0–255."""
    return tuple(max(0, min(255, int(v * k))) for v in c)


def base_color(arch, key):
    """Màu chủ đạo theo archetype; archetype lạ thì lấy từ hash id."""
    if arch in ARCH: return ARCH[arch][0]
    h = int(sha(key), 16)
    return (60 + h % 150, 60 + (h >> 8) % 150, 60 + (h >> 16) % 150)


def find_font(cfg_path, size):
    """Tìm font có tiếng Việt (cấu hình → Windows → Linux/macOS). None nếu không có."""
    if not HAVE_PIL: return None
    for p in ([cfg_path] if cfg_path else []) + ["C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
              "/Library/Fonts/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf"]:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return None


# ---------------------------------------------------------------- Vẽ bằng Pillow
def render_portrait(e, size, font_path):
    """Chân dung bán thân giữ chỗ: nền gradient theo vai, đầu, trang phục theo archetype, thanh tên."""
    S = size * 2
    img = Image.new("RGB", (S, S)); d = ImageDraw.Draw(img)
    base, gear = ARCH.get(e["archetype"], (base_color(e["archetype"], e["id"]), "none"))
    top, bot = mix(base, 0.30), mix(base, 0.95)
    for y in range(S):
        t = y / S
        d.line([(0, y), (S, y)], fill=tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3)))
    skin = SKIN[int(sha(e["id"]), 16) % len(SKIN)]
    d.ellipse([S * .10, S * .64, S * .90, S * 1.30], fill=mix(base, .85), outline=(20, 20, 20), width=S // 64)
    d.rectangle([S * .44, S * .50, S * .56, S * .68], fill=mix(skin, .85))
    d.ellipse([S * .30, S * .18, S * .70, S * .62], fill=skin, outline=(30, 20, 20), width=S // 80)
    for ex in (.42, .58):
        d.ellipse([S * ex - S * .018, S * .38, S * ex + S * .018, S * .42], fill=(25, 20, 20))
    d.arc([S * .43, S * .46, S * .57, S * .56], 20, 160, fill=(120, 50, 50), width=S // 110)
    steel, gold, white = (150, 155, 165), (235, 200, 70), (235, 235, 235)
    if gear == "crown": d.polygon([(S * .32, S * .24), (S * .36, S * .10), (S * .43, S * .20), (S * .50, S * .07), (S * .57, S * .20), (S * .64, S * .10), (S * .68, S * .24)], fill=gold, outline=(90, 70, 10))
    elif gear == "beard": d.ellipse([S * .34, S * .44, S * .66, S * .72], fill=white, outline=(120, 120, 120)); d.ellipse([S * .30, S * .14, S * .70, S * .30], fill=white)
    elif gear == "helmet": d.pieslice([S * .28, S * .12, S * .72, S * .56], 180, 360, fill=steel, outline=(60, 60, 70), width=S // 90); d.rectangle([S * .485, S * .10, S * .515, S * .22], fill=(180, 40, 40))
    elif gear == "hat": d.ellipse([S * .20, S * .20, S * .80, S * .32], fill=mix(base, .5), outline=(20, 20, 20)); d.polygon([(S * .34, S * .24), (S * .50, S * .04), (S * .66, S * .24)], fill=mix(base, .6))
    elif gear == "topknot": d.ellipse([S * .44, S * .08, S * .56, S * .22], fill=(30, 25, 25)); d.pieslice([S * .30, S * .16, S * .70, S * .44], 180, 360, fill=(30, 25, 25))
    elif gear == "headband": d.pieslice([S * .30, S * .16, S * .70, S * .44], 180, 360, fill=(35, 30, 30)); d.rectangle([S * .30, S * .26, S * .70, S * .31], fill=(190, 40, 40))
    elif gear == "scholar": d.rectangle([S * .32, S * .12, S * .68, S * .26], fill=mix(base, .55), outline=(20, 20, 20)); d.rectangle([S * .28, S * .24, S * .72, S * .28], fill=mix(base, .45))
    elif gear == "veil": d.pieslice([S * .24, S * .12, S * .76, S * .76], 180, 360, fill=(225, 240, 230), outline=(150, 170, 150), width=S // 90); d.ellipse([S * .32, S * .24, S * .68, S * .62], fill=skin)
    elif gear == "plume": d.pieslice([S * .30, S * .14, S * .70, S * .52], 180, 360, fill=steel, outline=(60, 60, 70), width=S // 90); d.arc([S * .50, S * .0, S * .86, S * .30], 200, 340, fill=(60, 180, 200), width=S // 35)
    d.rectangle([0, S * .86, S, S], fill=(10, 10, 14))
    f = find_font(font_path, S // 11)
    label = e["name"] if f else slug(e["name"]).replace("_", " ").upper()
    if f:
        while d.textlength(label, font=f) > S * .92 and f.size > 10:
            f = find_font(font_path, f.size - 2) or f
            if f.size <= 10: break
    tw = d.textlength(label, font=f) if f else len(label) * S / 40
    d.text(((S - tw) / 2, S * .875), label, fill=(240, 240, 240), font=f)
    d.rectangle([0, 0, S - 1, S - 1], outline=mix(base, 1.3), width=S // 40)
    return img.resize((size, size), Image.LANCZOS)


def render_token(e, size, font_path):
    """Token tròn: viền theo phe, nền theo vai, chữ cái đầu."""
    S = size * 2
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
    base = base_color(e["archetype"], e["id"])
    d.ellipse([2, 2, S - 3, S - 3], fill=FACTION_RING[e["faction"]])
    m = S // 9
    d.ellipse([m, m, S - m - 1, S - m - 1], fill=base, outline=mix(base, .5), width=S // 50)
    d.ellipse([m * 2, m * 2, S - m * 2 - 1, S - m * 2 - 1], outline=mix(base, 1.4), width=S // 64)
    f = find_font(font_path, int(S * .42))
    words = (e["name"] if f else slug(e["name"]).replace("_", " ")).split()
    ch = (words[-1][:1] if words else "?").upper()
    if f:
        bb = d.textbbox((0, 0), ch, font=f)
        d.text(((S - (bb[2] - bb[0])) / 2 - bb[0], (S - (bb[3] - bb[1])) / 2 - bb[1]), ch, fill=(250, 250, 250), font=f)
    return img.resize((size, size), Image.LANCZOS)


def render_tile(t, size):
    """Ô địa hình 64×64 giữ chỗ cho 10 loại P R F H M W B V K S."""
    S, rnd = size * 2, random.Random(ord(t))
    c = TILE_COLORS[t]
    img = Image.new("RGB", (S, S), c); d = ImageDraw.Draw(img)
    r = lambda lo=0.0, hi=1.0: S * (lo + rnd.random() * (hi - lo))
    if t in "PR":
        for _ in range(26): x, y = r(), r(); d.ellipse([x, y, x + S * .04, y + S * .03], fill=mix(c, 1.15 if t == "P" else .8))
    elif t == "F":
        for _ in range(6): x, y = r(.1, .8), r(.15, .75); d.rectangle([x + S * .05, y + S * .12, x + S * .08, y + S * .22], fill=(80, 50, 30)); d.ellipse([x, y, x + S * .14, y + S * .16], fill=mix(c, rnd.uniform(.7, 1.0)), outline=(20, 60, 30))
    elif t == "H":
        for cx, cy, w in ((.30, .60, .5), (.68, .72, .4)): d.pieslice([S * (cx - w / 2), S * (cy - w / 2), S * (cx + w / 2), S * (cy + w / 2)], 180, 360, fill=mix(c, 1.15), outline=mix(c, .6), width=S // 50)
    elif t == "M":
        for cx, h in ((.30, .6), (.62, .8)): d.polygon([(S * (cx - .25), S * .9), (S * cx, S * (.9 - h)), (S * (cx + .25), S * .9)], fill=mix(c, .85), outline=(50, 50, 55)); d.polygon([(S * (cx - .07), S * (.9 - h * .75)), (S * cx, S * (.9 - h)), (S * (cx + .07), S * (.9 - h * .75))], fill=(240, 240, 245))
    elif t in "WB":
        for i in range(5): y = S * (.12 + i * .2); d.arc([S * .0, y, S * .5, y + S * .12], 0, 180, fill=mix(TILE_COLORS["W"], 1.35), width=S // 50); d.arc([S * .5, y, S * 1.0, y + S * .12], 0, 180, fill=mix(TILE_COLORS["W"], 1.35), width=S // 50)
        if t == "B":
            d.rectangle([S * .0, S * .30, S, S * .70], fill=c, outline=(70, 45, 25), width=S // 45)
            for i in range(1, 8): d.line([(S * i / 8, S * .30), (S * i / 8, S * .70)], fill=(90, 60, 35), width=S // 60)
    elif t == "V":
        for hx, hy in ((.12, .30), (.52, .45)):
            d.rectangle([S * hx, S * (hy + .12), S * (hx + .30), S * (hy + .36)], fill=(220, 200, 150), outline=(80, 60, 30)); d.polygon([(S * (hx - .03), S * (hy + .12)), (S * (hx + .15), S * hy), (S * (hx + .33), S * (hy + .12))], fill=(150, 70, 45))
    elif t == "K":
        d.rectangle([S * .05, S * .30, S * .95, S * .95], fill=mix(c, .9), outline=(50, 50, 55), width=S // 45)
        for i in range(5): d.rectangle([S * (.05 + i * .19), S * .15, S * (.15 + i * .19), S * .30], fill=mix(c, 1.0), outline=(50, 50, 55))
        for _ in range(8): x, y = r(.1, .85), r(.35, .85); d.line([(x, y), (x + S * .10, y)], fill=mix(c, .6), width=S // 60)
    elif t == "S":
        for _ in range(5): x, y = r(.05, .7), r(.1, .8); d.ellipse([x, y, x + S * .25, y + S * .14], fill=mix(c, .6))
        for _ in range(7): x, y = r(.05, .9), r(.2, .8); d.line([(x, y), (x, y - S * .14)], fill=(150, 160, 80), width=S // 60)
    d.rectangle([0, 0, S - 1, S - 1], outline=mix(c, .7), width=2)
    return img.resize((size, size), Image.LANCZOS)


# ---------------------------------------------------------------- Agent
class ArtAgent(BaseAgent):
    """Một Task `s4:art` duy nhất (CPU, nhanh); incremental theo hash từng mục trong manifest."""

    station = "s4"
    name = "Art & Asset Agent (2D)"
    pool = "cpu"

    def plan_tasks(self):
        """Phụ thuộc nhân vật và mọi map (để biết quân generic)."""
        deps = ["s1:characters"] + [f"s3:{c['map_id']}" for c in self.ctx.chapter_plan().values()]
        return [Task("s4:art", "s4", "art", deps, {}, "cpu", "off")]

    def retries(self, task):
        """Không dùng AI nên không có vòng sửa."""
        return 0

    # ------------------------------------------------------------ Đầu vào
    def art_cfg(self):
        """Khối cấu hình art với mặc định."""
        a = {"backend": "pillow", "portrait_size": 256, "token_size": 128, "tile_size": 64, "font_path": ""}
        a.update(self.ctx.cfg.get("art", {}))
        return a

    def collect(self):
        """Gom nhân vật và đơn vị generic (từ map đã sinh + map_plan) cùng phe của chúng."""
        cx = self.ctx
        chars = cx.characters()
        if not chars:
            raise MissingInputError("Chưa có characters.json")
        enemy_g, player_g = set(), set()
        plan = (cx.read("meta/map_plan.json") or {}).get("maps", {})
        for p in plan.values():
            enemy_g.update(p.get("enemy_units", [])); player_g.update(p.get("player_extra_units", []))
        mdir = cx.data / "maps"
        for f in sorted(mdir.glob("map_*.json")) if mdir.exists() else []:
            m = cx.read(f"maps/{f.name}") or {}
            for e in m.get("enemy_spawns", []):
                if str(e.get("unit_ref", "")).startswith("unit_generic_"): enemy_g.add(e["unit_ref"])
        ent = {}
        for k, c in chars.items():
            fac = "enemy" if c.get("class_archetype") in RIVAL_ARCH else "player"
            ent[k] = {"id": k, "kind": "char", "name": c["name"], "archetype": c.get("class_archetype", ""), "faction": fac}
        for g in sorted(enemy_g | player_g):
            nm = g.replace("unit_generic_", "").replace("_", " ").title()
            ent[g] = {"id": g, "kind": "unit", "name": nm, "archetype": "generic", "faction": "enemy" if g in enemy_g else "player"}
        return ent

    def inputs_for_hash(self, task):
        """Nhân vật, đơn vị generic, kích thước và phiên bản vẽ."""
        return [sorted(self.collect().values(), key=lambda e: e["id"]), self.art_cfg(), ART_VERSION, HAVE_PIL]

    def generate(self, task, feedback=None):
        """Lập bản mô tả (spec) cần vẽ; chưa ghi file."""
        a = self.art_cfg()
        backend = a["backend"]
        warn = []
        if backend == "pillow" and not HAVE_PIL:
            backend = "solid"; warn.append("Chưa cài Pillow (pip install pillow): dùng ảnh màu phẳng; cài rồi chạy lại để có ảnh đẹp hơn.")
        sizes = {"portrait": int(a["portrait_size"]), "token": int(a["token_size"]), "tile": int(a["tile_size"])}
        ent = self.collect()
        for e in ent.values():
            e["hash"] = sha([e, sizes, backend, ART_VERSION])
        return {"backend": backend, "sizes": sizes, "entries": ent, "warnings": warn,
                "terrain_hash": sha([sizes["tile"], backend, ART_VERSION])}, "", 0

    # ------------------------------------------------------------ Kiểm & ghi
    def check(self, task, spec):
        """Mọi nhân vật có mục; kích thước hợp lệ; cảnh báo nếu thiếu Pillow."""
        out = []
        for k in self.ctx.characters():
            if k not in spec["entries"]:
                out.append(issue(k, "Nhân vật chưa có mục art", "Blocker", "Chạy lại trạm 4"))
        for k, v in spec["sizes"].items():
            if not 16 <= v <= 1024:
                out.append(issue("art", f"Kích thước {k}={v} ngoài 16–1024", "Blocker", "Sửa art.* trong config.json"))
        for w in spec["warnings"]:
            out.append(issue("art", w, "Minor", "Cài Pillow"))
        return out

    def rel(self, p):
        """Đường dẫn tương đối với Data/ (dấu gạch chéo xuôi) để ghi vào manifest."""
        return p.relative_to(self.ctx.data).as_posix()

    def commit(self, task, spec):
        """Vẽ các mục mới/đổi, ghi art_manifest.json, rồi xác minh file."""
        cx, out_dir = self.ctx, self.ctx.data / "art"
        man_p = out_dir / "art_manifest.json"
        old = json.loads(man_p.read_text(encoding="utf-8")) if man_p.exists() else {}
        old_e = old.get("entries", {})
        font, sz, pil = self.art_cfg()["font_path"], spec["sizes"], spec["backend"] == "pillow"
        files, entries = [], {}
        for k, e in spec["entries"].items():
            tok = out_dir / "tokens" / f"{k}.png"
            port = out_dir / "portraits" / f"{k}.png" if e["kind"] == "char" else None
            todo = old_e.get(k, {}).get("hash") != e["hash"] or not tok.exists() or (port and not port.exists())
            if todo:
                tok.parent.mkdir(parents=True, exist_ok=True)
                if pil:
                    render_token(e, sz["token"], font).save(tok, optimize=True)
                    if port: port.parent.mkdir(parents=True, exist_ok=True); render_portrait(e, sz["portrait"], font).save(port, optimize=True)
                else:
                    col = base_color(e["archetype"], k)
                    solid_png(tok, sz["token"], sz["token"], col)
                    if port: solid_png(port, sz["portrait"], sz["portrait"], col)
            rec = {"kind": e["kind"], "faction": e["faction"], "token": self.rel(tok), "hash": e["hash"], "placeholder": True}
            if port: rec["portrait"] = self.rel(port)
            entries[k] = rec
            files += [tok] + ([port] if port else [])
        tdir, tiles = out_dir / "terrain", {}
        atlas = tdir / "atlas.png"
        need_t = old.get("terrain", {}).get("hash") != spec["terrain_hash"] or not atlas.exists() or any(not (tdir / f"{t}.png").exists() for t in TERRAIN_ORDER)
        if need_t:
            tdir.mkdir(parents=True, exist_ok=True)
            if pil:
                ims = {t: render_tile(t, sz["tile"]) for t in TERRAIN_ORDER}
                at = Image.new("RGB", (sz["tile"] * len(TERRAIN_ORDER), sz["tile"]))
                for i, t in enumerate(TERRAIN_ORDER):
                    ims[t].save(tdir / f"{t}.png", optimize=True); at.paste(ims[t], (i * sz["tile"], 0))
                at.save(atlas, optimize=True)
            else:
                for t in TERRAIN_ORDER: solid_png(tdir / f"{t}.png", sz["tile"], sz["tile"], TILE_COLORS[t])
                solid_png(atlas, sz["tile"] * len(TERRAIN_ORDER), sz["tile"], (112, 168, 84))
        for t in TERRAIN_ORDER:
            tiles[t] = self.rel(tdir / f"{t}.png"); files.append(tdir / f"{t}.png")
        files.append(atlas)
        manifest = {"schema_version": "1.0", "backend": spec["backend"], "placeholder": True, "sizes": sz, "entries": entries,
                    "terrain": {"order": TERRAIN_ORDER, "tile_size": sz["tile"], "tiles": tiles, "atlas": self.rel(atlas), "hash": spec["terrain_hash"]},
                    "warnings": spec["warnings"]}
        self.tools.write_json(man_p, manifest)
        bad = [i for i in self.verify_assets(manifest) if i["sev"] == "Blocker"]
        if bad:
            raise MissingInputError("Tài nguyên ghi lỗi: " + "; ".join(i["err"] for i in bad[:3]))
        return [man_p] + files

    # ------------------------------------------------------------ Skill dùng chung với Trạm 6
    def verify_assets(self, manifest=None):
        """Kiểm file trong manifest tồn tại, là PNG và đúng kích thước; mọi nhân vật có chân dung và token."""
        cx = self.ctx
        manifest = manifest or cx.read("art/art_manifest.json")
        if not manifest:
            return [issue("art_manifest.json", "Chưa có manifest", "Blocker", "Chạy trạm 4")]
        out, sz = [], manifest["sizes"]
        for k in cx.characters():
            e = manifest["entries"].get(k)
            if not e or "portrait" not in e or "token" not in e:
                out.append(issue(k, "Thiếu chân dung/token trong manifest", "Blocker", "Chạy lại trạm 4"))
        for k, e in manifest["entries"].items():
            for kind, want in (("portrait", sz["portrait"]), ("token", sz["token"])):
                if kind in e:
                    got = png_size(cx.data / e[kind])
                    if got is None: out.append(issue(k, f"{e[kind]} thiếu hoặc không phải PNG", "Blocker", "Vẽ lại"))
                    elif tuple(got) != (want, want): out.append(issue(k, f"{e[kind]} kích thước {got}, cần {want}×{want}", "Major", "Vẽ lại"))
        for t, p in manifest["terrain"]["tiles"].items():
            if png_size(cx.data / p) is None: out.append(issue(t, f"Ô địa hình {p} thiếu", "Blocker", "Vẽ lại"))
        return out
