"""شغل تقيل من سطر الأوامر — بيستخدمه GitHub Actions كجهاز كلود احتياطي.
أمثلة:
  python jobs.py transcribe-url <رابط> out/
  python jobs.py video-analyze <رابط> out/
  python jobs.py voiceover "النص" out/
  python jobs.py bg-remove صورة.jpg out/
"""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))


def main():
    job, arg, outdir = sys.argv[1], sys.argv[2], Path(sys.argv[3] if len(sys.argv) > 3 else "out")
    outdir.mkdir(parents=True, exist_ok=True)
    if job in ("transcribe-url", "video-analyze"):
        subprocess.run([sys.executable, "-m", "yt_dlp", "--no-playlist",
                        "-f", "best[height<=720]/best",
                        "-o", str(outdir / "video.%(ext)s"), arg], check=True)
        video = next(p for p in outdir.glob("video.*") if p.suffix != ".part")
        from app import transcribe_path
        tr = transcribe_path(str(video))
        (outdir / "transcript.txt").write_text(tr["timestamped"], encoding="utf-8")
        (outdir / "transcript.json").write_text(
            json.dumps(tr, ensure_ascii=False, indent=1), encoding="utf-8")
        if job == "video-analyze":
            dur, n = max(tr["duration"], 1), 8
            for i in range(n):
                subprocess.run(["ffmpeg", "-y", "-ss", str(dur * (i + .5) / n),
                                "-i", str(video), "-frames:v", "1",
                                "-vf", "scale=640:-1", str(outdir / f"frame{i}.jpg")],
                               capture_output=True)
    elif job == "voiceover":
        import os
        os.environ.setdefault("WORKER_SECRET", "cli")
        from app import VoiceReq, voiceover
        resp = voiceover(VoiceReq(text=arg))
        (outdir / "voice.wav").write_bytes(resp.body)
    elif job == "bg-remove":
        import asyncio
        import os
        os.environ.setdefault("WORKER_SECRET", "cli")
        from fastapi import UploadFile
        from app import bg_remove
        f = UploadFile(filename=Path(arg).name, file=open(arg, "rb"))
        resp = asyncio.run(bg_remove(file=f, mode="studio", color="#ffffff",
                                     x_worker_token="cli", authorization=None))
        (outdir / "studio.jpg").write_bytes(resp.body)
    else:
        raise SystemExit(f"شغلانة مش معروفة: {job}")
    print("done", job, "->", outdir)


if __name__ == "__main__":
    main()
