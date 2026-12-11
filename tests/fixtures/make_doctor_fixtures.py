"""Writes the two sample reports the Doctor page can show in demo mode:  python tests/fixtures/make_doctor_fixtures.py

    python scripts/doctor/mewlith_doctor.py --ui --from-report tests/fixtures/doctor_problem.json

The data is made up (a Windows laptop). Nothing on a real computer is read.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("mewlith_doctor", HERE.parent.parent / "scripts" / "doctor" / "mewlith_doctor.py")
d = importlib.util.module_from_spec(spec)
sys.modules["mewlith_doctor"] = d
spec.loader.exec_module(d)
PASS, WARN, FAIL, INFO = d.PASS, d.WARN, d.FAIL, d.INFO
S = d.S_INSTALL, d.S_RUNTIME, d.S_AI, d.S_MEDIA, d.S_DIRECTOR, d.S_CONFIG, d.S_NET, d.S_LOGS, d.S_HW, d.S_SYS, d.S_SEC


def build(problem: bool) -> dict:
    r = d.Report(lambda s: str(s))
    A = r.add
    A("install.type", d.S_INSTALL, "Mewlith install found", PASS, "Microsoft Store 5.6.2 (package 5.6.299.0)")
    A("install.version", d.S_INSTALL, "Mewlith version", PASS, "Running/installed version: 5.6.2")
    A("data.dir", d.S_INSTALL, "Data folder", PASS, "~/.mewlith (default)")
    if problem:
        A("server.port", d.S_RUNTIME, "Local server port 8765", PASS, "Something is listening on 127.0.0.1:8765.")
        A("server.health", d.S_RUNTIME, "Health endpoint /api/health", PASS, "Mewlith 5.6.2 on Windows.")
    else:
        A("server.port", d.S_RUNTIME, "Local server port 8765", PASS, "Something is listening on 127.0.0.1:8765.")
        A("server.health", d.S_RUNTIME, "Health endpoint /api/health", PASS, "Mewlith 5.6.2 on Windows.")
    if problem:
        A("ai.ollama", d.S_AI, "Ollama", INFO, "Installed (C:\\Users\\<user>\\AppData\\Local\\Programs\\Ollama\\ollama.exe) but not running.", "Start it by opening the Ollama app, or run:", "ollama serve")
        A("media.ffmpeg", d.S_MEDIA, "ffmpeg", FAIL, "ffmpeg was not found, so Make a video cannot cut, mix or export.", "Install FFmpeg (it includes ffprobe), then reopen Mewlith so it re-detects it.", "winget install Gyan.FFmpeg")
        A("media.ffprobe", d.S_MEDIA, "ffprobe", FAIL, "ffprobe was not found, so Make a video cannot cut, mix or export.", "Install FFmpeg (it includes ffprobe), then reopen Mewlith so it re-detects it.", "winget install Gyan.FFmpeg")
        A("engine.kokoro", d.S_DIRECTOR, "Kokoro-82M v1.0", WARN, "Not downloaded (needed for narration). Kokoro-82M v1.0 licence Apache-2.0, verdict INCLUDE.", "Make a video > Engines > Download Kokoro-82M v1.0.")
    else:
        A("ai.ollama", d.S_AI, "Ollama", PASS, "Running on port 11434 with 2 model(s): qwen3:4b, llama3.2:3b.")
        A("media.ffmpeg", d.S_MEDIA, "ffmpeg", PASS, "ffmpeg 7.1.1 (C:\\Users\\<user>\\AppData\\Local\\Microsoft\\WinGet\\Links\\ffmpeg.exe)")
        A("media.ffprobe", d.S_MEDIA, "ffprobe", PASS, "ffprobe 7.1.1")
        A("engine.kokoro", d.S_DIRECTOR, "Kokoro-82M v1.0", PASS, "Downloaded and the right size.")
    A("engine.whisper", d.S_DIRECTOR, "faster-whisper", PASS, "Downloaded and the right size.")
    A("cfg.settings", d.S_CONFIG, "settings.json", PASS, "Valid JSON, 14 settings.")
    A("cfg.task.chat", d.S_CONFIG, "AI for: Chat and writing", PASS, "3 options ready: Google Gemini, Groq, Ollama (automatic failover).")
    A("cfg.task.agent", d.S_CONFIG, "AI for: Agent (tool use)", PASS, "3 options ready: Google Gemini, Groq, Ollama (automatic failover).")
    A("net.github", d.S_NET, "GitHub (updates, downloads)", PASS, "https://github.com answered (HTTP 200, 120 ms). No key was sent.")
    A("net.gemini", d.S_NET, "Google Gemini (your provider)", PASS, "https://generativelanguage.googleapis.com answered (HTTP 404, 90 ms). No key was sent.")
    A("hw.ram", d.S_HW, "Memory (RAM)", PASS, "15.6 GB total, 8.2 GB free right now.")
    A("hw.disk", d.S_HW, "Free disk space", PASS, "212.0 GB free of 476 GB on the drive that holds ~/.mewlith.")
    A("hw.gpu", d.S_HW, "Graphics card (GPU)", PASS, "NVIDIA GeForce RTX 5060, 8 GB, driver 572.83.")
    A("sys.os", d.S_SYS, "Operating system", PASS, "Windows 11 Home 24H2 (build 26100).")
    A("sys.updates", d.S_SYS, "Pending system updates", PASS, "Nothing is waiting for a restart.")
    if problem:
        A("sys.power", d.S_SYS, "Power plan", WARN, "The 'Power saver' plan is active: the CPU is held back, so video exports and local AI are slower.", "Switch to Balanced or High performance.", "powercfg /setactive SCHEME_BALANCED")
        A("sys.longpaths", d.S_SYS, "Long file paths", WARN, "Windows long paths are off (LongPathsEnabled = 0).", "Turn it on once from an administrator PowerShell, then restart:",
          'New-ItemProperty -Path "HKLM:\\SYSTEM\\CurrentControlSet\\Control\\FileSystem" -Name LongPathsEnabled -Value 1 -PropertyType DWORD -Force')
    else:
        A("sys.power", d.S_SYS, "Power plan", PASS, "Balanced.")
        A("sys.longpaths", d.S_SYS, "Long file paths", PASS, "Windows long paths are on.")
    A("sys.webview2", d.S_SYS, "WebView2 runtime (the Mewlith window)", PASS if not problem else FAIL, "Microsoft Edge WebView2 131.0.2903.112 is installed." if not problem else
      "WebView2 was not found; the Mewlith desktop window cannot open without it (the browser version still works).", "" if not problem else "Install the free runtime from Microsoft.",
      "" if not problem else "winget install Microsoft.EdgeWebView2Runtime")
    A("sys.time", d.S_SYS, "Time zone and clock", PASS, "Time zone: GMT Standard Time. Clock is within 1 s of real time.")
    if problem:
        A("sec.keyperms", d.S_SEC, "Key files are private to your account", FAIL, ".env is readable by BUILTIN\\Users and API keys are stored in plain text.", "Make the file readable only by you.",
          'icacls "$env:USERPROFILE\\.mewlith\\.env" /inheritance:r /grant:r "${env:USERNAME}:F"', "high")
        A("sec.exposure", d.S_SEC, "Mewlith server visible on the network", FAIL, "The Mewlith server is bound to all network interfaces (reachable at 192.168.1.20:8765 from other devices; it refuses them with HTTP 403 without a token).",
          "Restart it on this computer only unless you really share it.", "mewlith serve --host 127.0.0.1", "high")
        A("sec.version", d.S_SEC, "Mewlith is up to date", WARN, "5.6.2 is one minor version behind the latest release (5.7.0).", "Update from the Microsoft Store or download the latest release.", "", "medium")
    else:
        A("sec.keyperms", d.S_SEC, "Key files are private to your account", PASS, "1 key(s) are stored in plain text in .env (normal for Mewlith); only your account can read the file.")
        A("sec.exposure", d.S_SEC, "Mewlith server visible on the network", PASS, "Port 8765 answers only on 127.0.0.1 (tried 192.168.1.20).")
        A("sec.version", d.S_SEC, "Mewlith is up to date", PASS, "5.6.2 is the latest release (5.6.2).")
    A("sec.noauth", d.S_SEC, "Local API refuses requests without sign-in", PASS, "/api/status answered HTTP 403 without a token, as it should.")
    A("sec.defender", d.S_SEC, "Antivirus is on", PASS, "Microsoft Defender real-time protection is on.")
    A("sec.firewall", d.S_SEC, "Firewall is on", PASS, "Windows Firewall is on for all profiles.")
    # fix ids
    ids = {"media.ffmpeg": "install_ffmpeg", "media.ffprobe": "install_ffmpeg", "engine.kokoro": "download_engine:kokoro", "sys.webview2": "install_webview2",
           "sec.keyperms": "keyperms", "sec.exposure": "server_local_only", "ai.ollama": "start_ollama"}
    for c in r.checks:
        if c.status in (WARN, FAIL):
            c.fix_id = ids.get(c.id, "check:" + c.id)
    comp = [
        d._component("app", "Mewlith app", "installed", "5.6.2", "Microsoft Store"),
        d._component("python", "Python (runs the AI engine)", "not_needed", note="Built into the app.", optional=True),
        d._component("ffmpeg", "FFmpeg (cuts and joins video)", "missing" if problem else "installed", "" if problem else "7.1.1", fix_id="install_ffmpeg" if problem else "",
                     plain="Without this, Make a video cannot cut, mix or save your video." if problem else ""),
        d._component("ffprobe", "ffprobe (reads video details)", "missing" if problem else "installed", "" if problem else "7.1.1", fix_id="install_ffmpeg" if problem else ""),
        d._component("webview2", "WebView2 (the Mewlith window)", "missing" if problem else "installed", "" if problem else "131.0.2903.112", fix_id="install_webview2" if problem else ""),
        d._component("llamacpp", "Built-in AI engine (llama.cpp)", "installed", "build 12360"),
        d._component("model", "Offline AI model file", "installed", "1 file(s), 2.5 GB"),
        d._component("ollama", "Ollama (free local AI)", "not_running" if problem else "installed", "0.9.6", optional=True, fix_id="start_ollama" if problem else ""),
        d._component("lmstudio", "LM Studio (local AI app)", "missing", optional=True, fix_id="install_lmstudio"),
        d._component("comfyui", "ComfyUI (advanced picture and video maker)", "missing", optional=True, fix_id="guide:comfyui"),
        d._component("gpu", "Graphics driver and CUDA", "installed", "driver 572.83, CUDA 12.8"),
        d._component("server", "Mewlith server (this computer only)", "installed", "5.6.2", note="Running"),
        d._component("disk", "Disk space for AI models", "installed", "212 GB free"),
        d._component("internet", "Internet and AI providers", "working", "2 of 2 reachable"),
    ]
    for x in comp:
        x["fix_kind"] = "do" if x["fix_id"] and not x["fix_id"].startswith("guide:") else ("guide" if x["fix_id"] else "")
    kinds = {c.fix_id: ("do" if not c.fix_id.startswith("check:") else "guide") for c in r.checks if c.fix_id}
    data = {"tool": "mewlith-doctor", "doctor_version": d.DOCTOR_VERSION, "generated": "2026-12-11T10:00:00Z", "seconds": 4.2,
            "platform": {"os": "windows", "release": "Windows-11-10.0.26100", "machine": "AMD64", "python": "3.12.8"}, "mewlith_version": "5.6.2",
            "installs": [{"type": "Microsoft Store", "version": "5.6.2", "where": "package ymmiah.AutoMotoAI 5.6.299.0"}],
            "summary": r.summary(), "checks": [d._ui_check(c, kinds) for c in r.checks], "components": comp, "history": [],
            "privacy": "Sample data. Nothing was read from a real computer."}
    return data


if __name__ == "__main__":
    for name, prob in (("doctor_healthy.json", False), ("doctor_problem.json", True)):
        (HERE / name).write_text(json.dumps(build(prob), indent=2), encoding="utf-8")
        print("wrote", HERE / name)
