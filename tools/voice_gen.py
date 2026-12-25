#!/usr/bin/env python3
"""tools/voice_gen.py - Sinh giọng đọc hội thoại bằng VieNeu-TTS (Apache 2.0). Cài: pip install vieneu (tự tải model lần chạy đầu).

Đọc StreamingAssets/Data/dialogue/*.txt (dòng "Người nói: câu"), ghi Data/voice/<map>_NN.wav. API theo README của VieNeu-TTS.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "UnityProject/Assets/StreamingAssets/Data"
VOICES = {"Đinh Bộ Lĩnh": "Phạm Tuyên", "Người dẫn chuyện": "Mai Anh"}


def main():
    try:
        from vieneu import Vieneu
    except ImportError:
        print("Chưa cài VieNeu-TTS: pip install vieneu"); return 1
    tts, out = Vieneu(), DATA / "voice"
    out.mkdir(parents=True, exist_ok=True)
    for f in sorted((DATA / "dialogue").glob("*.txt")):
        for i, line in enumerate((l for l in f.read_text(encoding="utf-8").splitlines() if ":" in l), 1):
            who, text = line.split(":", 1)
            if who == "Gợi ý": continue
            target = out / f"{f.stem}_{i:02d}.wav"
            if target.exists(): continue
            tts.save(tts.infer(text.strip(), voice=VOICES.get(who, "Phạm Tuyên")), str(target)); print(target.name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
