#!/usr/bin/env python3
"""studio_v2/theme.py - Bảng màu, font và kiểu hiển thị dùng chung cho DCV Game Factory Studio.

Mọi màu là cặp (sáng, tối) — CustomTkinter tự chọn theo chế độ giao diện.
Widget Tk thuần (không phải CTk) dùng resolve(color) để lấy màu theo chế độ hiện tại.
"""
import os
import customtkinter as ctk

MIN_W, MIN_H = 1440, 900

# (sáng, tối)
PALETTE = {
    "bg":        ("#EEF0F3", "#12141A"),
    "panel":     ("#FFFFFF", "#1B1E26"),
    "panel_alt": ("#E4E7EC", "#242836"),
    "border":    ("#CBD0D9", "#323848"),
    "text":      ("#1B1E24", "#E7E9EE"),
    "muted":     ("#5A6272", "#9AA2B1"),
    "accent":    ("#A67C00", "#E0B43C"),   # vàng đồng — màu nhấn của dự án
    "primary":   ("#2E8B57", "#2FA066"),   # nút chạy
    "primary_h": ("#256F46", "#27885A"),
    "danger":    ("#C0392B", "#D64533"),
    "danger_h":  ("#9E2E22", "#B53A2A"),
    "neutral":   ("#D5D9E0", "#2C3140"),
    "neutral_h": ("#C3C8D2", "#383E50"),
    "info":      ("#2563EB", "#4C8DF6"),
    "warn":      ("#B7791F", "#E3A33B"),
    "ok":        ("#2E8B57", "#3DBB78"),
    "bad":       ("#C0392B", "#EF5B4B"),
}

# Trạng thái task → (nhãn tiếng Việt, khoá màu)
STATUS = {
    "PENDING": ("Chờ", "muted"), "RUNNING": ("Đang chạy", "info"), "PASS": ("Đạt", "ok"), "RETRY": ("Sửa lại", "warn"),
    "STALE": ("Cũ (dữ liệu đổi)", "warn"), "USER_EDITED": ("Bạn đã sửa", "accent"), "FAILED": ("Lỗi", "bad"),
    "NEEDS_CLAUDE": ("Cần Claude", "bad"), "NEEDS_HUMAN": ("Cần bạn", "warn"), "CANCELLED": ("Đã huỷ", "muted"), "BLOCKED": ("Bị chặn", "muted"),
}

# Màu nhận diện 7 trạm
STATION_COLORS = {"s1": "#8E6BD8", "s2": "#3B82F6", "s3": "#16A34A", "s4": "#E11D8F", "s5": "#F59E0B", "s6": "#06B6D4", "s7": "#EF6C3A"}
STATION_NAMES = {"s1": "Lore", "s2": "Văn bản", "s3": "Bản đồ", "s4": "Mỹ thuật", "s5": "Mã Unity", "s6": "QA", "s7": "Đóng gói"}

QWEN_STATES = {"ready": ("Sẵn sàng", "ok"), "busy": ("Đang sinh", "info"), "loading": ("Đang nạp model", "warn"), "down": ("Chưa chạy", "bad")}

_FONT_CACHE = {}


def color(name):
    """Cặp màu (sáng, tối) theo tên token."""
    return PALETTE[name]


def mode_index():
    """0 nếu đang chế độ sáng, 1 nếu tối."""
    return 1 if ctk.get_appearance_mode() == "Dark" else 0


def resolve(c):
    """Đổi token/cặp màu thành chuỗi màu cho widget Tk thuần."""
    if isinstance(c, str) and c in PALETTE:
        c = PALETTE[c]
    return c[mode_index()] if isinstance(c, (tuple, list)) else c


def status_style(status):
    """(nhãn tiếng Việt, cặp màu) của một trạng thái task."""
    label, key = STATUS.get(status, (status, "muted"))
    return label, PALETTE[key]


def font(size=13, bold=False, mono=False):
    """CTkFont có cache; ưu tiên Segoe UI/Consolas trên Windows."""
    k = (size, bold, mono)
    if k not in _FONT_CACHE:
        fam = ("Consolas" if os.name == "nt" else "DejaVu Sans Mono") if mono else ("Segoe UI" if os.name == "nt" else None)
        _FONT_CACHE[k] = ctk.CTkFont(family=fam, size=size, weight="bold" if bold else "normal") if fam else ctk.CTkFont(size=size, weight="bold" if bold else "normal")
    return _FONT_CACHE[k]


def apply_theme(mode="dark"):
    """Đặt chế độ giao diện: 'dark' hoặc 'light'."""
    ctk.set_appearance_mode("dark" if mode == "dark" else "light")
    ctk.set_default_color_theme("dark-blue")


def humanize_seconds(s):
    """Đổi số giây thành 'mm:ss' hoặc 'h:mm:ss'."""
    s = int(max(0, s))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60:02d}:{s % 60:02d}"
