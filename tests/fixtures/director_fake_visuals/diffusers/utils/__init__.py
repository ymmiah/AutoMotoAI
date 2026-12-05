"""Stand-ins for diffusers.utils: load_image and export_to_video (a real video, via ffmpeg)."""
import subprocess

from diffusers import Image


def load_image(path):
    data = open(path, "rb").read()
    w, h = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    return Image(w, h)


def export_to_video(frames, path, fps=24):
    w, h = frames[0].size
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s={w // 4}x{h // 4}:r={fps}",
                    "-frames:v", str(len(frames)), "-vf", f"scale={w}:{h}", "-pix_fmt", "yuv420p", str(path)], check=True)
    return str(path)
