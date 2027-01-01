#!/usr/bin/env python3
"""Mewlith Doctor: a read-only health, system and security check for an installed Mewlith.

Runs against what is already on the computer (Microsoft Store app, Windows installer, macOS .dmg, pip /
pipx / install script, or a source checkout) without a new Mewlith release. Standard library only,
Python 3.8 or newer.

* Read-only. It never changes a file, setting or process, never needs admin rights and never uploads anything.
  The only files it writes are the ones you ask for with ``--json``.
* Secrets stay secret. Keys, tokens and passwords are never printed; anything that looks like one is replaced
  by ``[REDACTED]`` and home folders become ``~``. Provider checks are a bare TCP/HTTPS HEAD with no keys.
* Network use is small and public: ``HEAD`` requests to provider hosts and one ``GET`` of the public GitHub
  "latest release" page. ``--no-network`` turns all of it off.

Exit code: 0 = no FAIL, 1 = at least one FAIL, 2 = bad arguments.
Design notes for the in-app Health page that will reuse these checks: docs/DOCTOR.md.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

DOCTOR_VERSION = "1.0.0"
REPO = "ymmiah/AutoMotoAI"
LATEST_RELEASE_URL = "https://api.github.com/repos/%s/releases/latest" % REPO
DEFAULT_PORT = 8765
MSIX_NAME = "ymmiah.AutoMotoAI"
MSIX_PFN = "ymmiah.AutoMotoAI_ydh9e0ps1rk80"
PINNED_LLAMACPP_BUILD = 12360   # mewlith/gguf_runtime.py RUNTIME_TAG "b12360" when this Doctor was written

PASS, WARN, FAIL, INFO = "PASS", "WARN", "FAIL", "INFO"
SEVERITIES = ("critical", "high", "medium", "low")
SEV_WEIGHT = {"critical": 3.0, "high": 2.0, "medium": 1.5, "low": 1.0}

# Providers Mewlith can use (kept in step with mewlith/providers.py by tests/test_doctor.py).
#            id          label                       key env vars                     host                                  tools vision local
PROVIDERS: List[Tuple[str, str, Tuple[str, ...], str, bool, bool, bool]] = [
    ("nim", "NVIDIA NIM", ("NVIDIA_API_KEY", "NIM_API_KEY"), "integrate.api.nvidia.com", True, True, False),
    ("gemini", "Google Gemini", ("GEMINI_API_KEY", "GOOGLE_API_KEY"), "generativelanguage.googleapis.com", True, True, False),
    ("groq", "Groq", ("GROQ_API_KEY",), "api.groq.com", True, True, False),
    ("openrouter", "OpenRouter", ("OPENROUTER_API_KEY",), "openrouter.ai", False, True, False),
    ("openai", "OpenAI", ("OPENAI_API_KEY",), "api.openai.com", True, True, False),
    ("claude", "Anthropic Claude", ("ANTHROPIC_API_KEY",), "api.anthropic.com", True, True, False),
    ("zai", "Z.ai GLM", ("ZAI_API_KEY",), "api.z.ai", True, True, False),
    ("kimi", "Moonshot Kimi", ("KIMI_API_KEY", "MOONSHOT_API_KEY"), "api.moonshot.ai", True, True, False),
    ("cerebras", "Cerebras", ("CEREBRAS_API_KEY",), "api.cerebras.ai", True, False, False),
    ("sambanova", "SambaNova", ("SAMBANOVA_API_KEY",), "api.sambanova.ai", True, False, False),
    ("mistral", "Mistral", ("MISTRAL_API_KEY",), "api.mistral.ai", True, True, False),
    ("freellmapi", "FreeLLMApi", ("FREELLMAPI_API_KEY",), "", True, True, True),
    ("kilo", "Kilo AI Gateway (free, no key)", (), "ai-gateway.kilo.ai", True, False, False),
    ("ovh", "OVH AI Endpoints (free, no key)", (), "oai.endpoints.kepler.ai.cloud.ovh.net", True, False, False),
    ("llm7", "LLM7.io (free, no key)", (), "api.llm7.io", True, False, False),
    ("aihorde", "AI Horde (free, no key)", (), "oai.aihorde.net", False, False, False),
    ("freeai", "Free.ai (free, no key)", (), "api.free.ai", True, False, False),
    ("pollinations", "Pollinations (free, no key)", (), "text.pollinations.ai", True, False, False),
    ("apisfreellm", "APIsFreeLLM (free, no key)", (), "api.apisfreellm.com", False, False, False),
    ("flm", "flm (free, no key)", (), "flm.stonech.at", True, False, False),
    ("blockrun", "BlockRun (free, no key)", (), "blockrun.ai", True, False, False),
    ("mlvoca", "mlvoca (free, no key)", (), "mlvoca.com", False, False, False),
    ("keyless", "Free Keyless (automatic failover)", (), "ai-gateway.kilo.ai", True, False, True),
    ("custom", "Custom OpenAI-compatible endpoint", ("CUSTOM_LLM_API_KEY",), "", True, False, True),
    ("ollama", "Ollama", (), "", True, False, True),
    ("local", "Built-in / local server", (), "", True, False, True),
]
PROVIDER_IDS = {p[0] for p in PROVIDERS}
PLACEHOLDER_PREFIXES = ("your_", "replace", "changeme", "xxx", "<")

# ---------------------------------------------------------------------------------------------- redaction
_SECRET_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)", re.S),
    re.compile(r"\b(?:sk|pk|rk)-(?:or-v1-|ant-|proj-|live-|test-)?[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"),
    re.compile(r"\bnvapi-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\bgsk_[A-Za-z0-9]{16,}"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bglpat-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\bhf_[A-Za-z0-9]{20,}"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"),
    re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=\-]{12,}"),
    re.compile(r"(?i)(?<=://)[^/\s:@]+:[^/\s@]+(?=@)"),                      # user:password@host
]
_KV_PATTERN = re.compile(
    r"""(?ix)
    (\b[\w.\-]*(?:api[_\-]?key|apikey|secret|token|passw(?:or)?d|passwd|authorization|cookie|credential|private[_\-]?key)[\w.\-]*\b
        ["']?\s*[:=]\s*["']?)
    ([^\s"',;&]{3,})""")
_LONG_TOKEN = re.compile(r"\b(?=[A-Za-z0-9_\-]*[A-Za-z])(?=[A-Za-z0-9_\-]*\d)[A-Za-z0-9_\-]{32,}\b")


def redact(text: Any) -> str:
    """Replace anything that looks like an API key, token, password or credential with [REDACTED]."""
    s = text if isinstance(text, str) else str(text)
    for pat in _SECRET_PATTERNS:
        s = pat.sub("[REDACTED]", s)
    s = _KV_PATTERN.sub(lambda m: m.group(1) + "[REDACTED]", s)
    s = _LONG_TOKEN.sub("[REDACTED]", s)
    return s


def looks_secret(value: str) -> bool:
    return redact(value) != value


class Scrubber:
    """redact() plus: the person's home folder becomes ``~`` and their user name becomes ``<user>`` in paths."""

    def __init__(self, home: Path, user: str = "", windows: bool = False):
        self.home = str(home)
        self.user = user
        self.windows = windows

    def command(self, text: Any) -> str:
        """For a command the person will paste: redacted, and their home folder becomes a variable that still works
        inside quotes ($HOME, or $env:USERPROFILE in PowerShell) instead of a ``~`` that would not expand."""
        s = redact(text)
        token = "$env:USERPROFILE" if self.windows else "$HOME"
        if self.home and len(self.home) > 3:
            for variant in {self.home, self.home.replace("\\", "/"), self.home.replace("/", "\\")}:
                s = s.replace(variant, token)
        return s

    def __call__(self, text: Any) -> str:
        s = redact(text)
        if self.home and len(self.home) > 3:
            for variant in {self.home, self.home.replace("\\", "/"), self.home.replace("/", "\\")}:
                s = s.replace(variant, "~")
                s = s.replace(variant.lower(), "~")
        if self.user and len(self.user) > 2:
            s = re.sub(r"(?i)([\\/](?:Users|home)[\\/])" + re.escape(self.user) + r"(?=[\\/]|\b)", r"\1<user>", s)
        return s


# ---------------------------------------------------------------------------------------------- model
class Check:
    __slots__ = ("id", "section", "title", "status", "detail", "fix", "command", "severity", "fix_id")

    def __init__(self, id: str, section: str, title: str, status: str, detail: str = "", fix: str = "",
                 command: str = "", severity: str = ""):
        self.id, self.section, self.title, self.status = id, section, title, status
        self.detail, self.fix, self.command, self.severity = detail, fix, command, severity
        self.fix_id = ""

    def as_dict(self) -> Dict[str, Any]:
        d = {k: getattr(self, k) for k in self.__slots__}
        for k in ("severity", "command", "fix_id"):
            if not d[k]:
                d.pop(k)
        return d


class Report:
    def __init__(self, scrub: Callable[[Any], str], scrub_command: Optional[Callable[[Any], str]] = None):
        self.checks: List[Check] = []
        self.scrub = scrub
        self.scrub_command = scrub_command or scrub

    def add(self, id: str, section: str, title: str, status: str, detail: str = "", fix: str = "",
            command: str = "", severity: str = "") -> Check:
        if severity and severity not in SEVERITIES:
            raise ValueError("bad severity " + severity)
        c = Check(id, section, title, status, self.scrub(detail), self.scrub(fix), self.scrub_command(command), severity)
        self.checks.append(c)
        return c

    def summary(self) -> Dict[str, Any]:
        counts = {PASS: 0, WARN: 0, FAIL: 0, INFO: 0}
        earned = total = 0.0
        sec = {s: 0 for s in SEVERITIES}
        for c in self.checks:
            counts[c.status] = counts.get(c.status, 0) + 1
            if c.status == INFO:
                continue
            w = SEV_WEIGHT.get(c.severity, 1.0)
            total += w
            earned += w * {PASS: 1.0, WARN: 0.5, FAIL: 0.0}[c.status]
            if c.severity and c.status in (WARN, FAIL):
                sec[c.severity] += 1
        score = int(round(100.0 * earned / total)) if total else 100
        if score >= 90 and not counts[FAIL]:
            grade = "Healthy"
        elif score >= 70 and sec["critical"] == 0:
            grade = "Needs attention"
        else:
            grade = "Unhealthy"
        if sec["critical"]:
            grade = "Unhealthy"
        return {"score": score, "grade": grade, "pass": counts[PASS], "warn": counts[WARN], "fail": counts[FAIL],
                "info": counts[INFO], "security_issues": sec}


# ---------------------------------------------------------------------------------------------- environment
class Ctx:
    """Everything the checks touch outside plain files. Tests replace the methods; the checks never call
    subprocess / socket / urllib directly."""

    def __init__(self, args: argparse.Namespace, env: Optional[Dict[str, str]] = None, home: Optional[Path] = None,
                 system: Optional[str] = None):
        self.args = args
        self.env = dict(os.environ if env is None else env)
        self.home = Path(home) if home else Path(os.path.expanduser("~"))
        s = system or platform.system()
        self.os = {"Windows": "windows", "Darwin": "macos"}.get(s, "linux")
        self.network = not getattr(args, "no_network", False)
        self.timeout = float(getattr(args, "timeout", 4.0) or 4.0)
        self.t0 = time.time()

    # -- processes ------------------------------------------------------------------------------
    def run(self, cmd: Sequence[str], timeout: float = 15.0) -> Tuple[int, str]:
        """(exit code, stdout+stderr text). (-1, '') if the program is missing or times out."""
        try:
            kw: Dict[str, Any] = {}
            if self.os == "windows":
                kw["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
            p = subprocess.run(list(cmd), check=False, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout,  # nosec B603
                               stdin=subprocess.DEVNULL, **kw)
            return p.returncode, p.stdout.decode("utf-8", "replace")
        except (OSError, subprocess.SubprocessError, ValueError):
            return -1, ""

    def powershell(self, script: str, timeout: float = 25.0) -> Tuple[int, str]:
        exe = shutil.which("powershell") or shutil.which("pwsh")
        if not exe:
            return -1, ""
        return self.run([exe, "-NoProfile", "-NonInteractive", "-Command", script], timeout)

    def which(self, name: str, extra: Sequence[str] = ()) -> Optional[str]:
        found = shutil.which(name)
        if found:
            return found
        for p in extra:
            p = os.path.expandvars(os.path.expanduser(p))
            if os.path.isfile(p):
                return p
        return None

    # -- network --------------------------------------------------------------------------------
    def tcp(self, host: str, port: int, timeout: Optional[float] = None) -> bool:
        try:
            with socket.create_connection((host, port), timeout=timeout or self.timeout):
                return True
        except OSError:
            return False

    def http(self, url: str, method: str = "GET", timeout: Optional[float] = None, loopback: bool = False,
             limit: int = 262144) -> Tuple[int, Dict[str, str], bytes]:
        """One request, no credentials of any kind. Any HTTP status counts as an answer; raises OSError otherwise."""
        req = urllib.request.Request(url, method=method, headers={"User-Agent": "mewlith-doctor/" + DOCTOR_VERSION,
                                                                  "Accept": "*/*"})
        handlers: List[Any] = []
        if loopback:
            handlers.append(urllib.request.ProxyHandler({}))
        opener = urllib.request.build_opener(*handlers, _NoRedirect())
        try:
            r = opener.open(req, timeout=timeout or self.timeout)  # nosec B310 - fixed http(s) URLs built by this file
            with r:
                body = r.read(limit) if method != "HEAD" else b""
                return r.status, {k.lower(): v for k, v in r.headers.items()}, body
        except urllib.error.HTTPError as e:
            try:
                body = e.read(limit) if method != "HEAD" else b""
            except OSError:
                body = b""
            return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, body
        except (urllib.error.URLError, ssl.SSLError, socket.timeout, ValueError) as e:
            raise OSError(getattr(e, "reason", e)) from None

    def local_ips(self) -> List[str]:
        """This computer's non-loopback IPv4 addresses (no packets are sent)."""
        ips: List[str] = []
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.connect(("192.0.2.1", 9))  # TEST-NET-1: a UDP connect only picks the outgoing interface
                ips.append(s.getsockname()[0])
            finally:
                s.close()
        except OSError:
            pass
        try:
            for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
                if ip not in ips:
                    ips.append(ip)
        except OSError:
            pass
        return [i for i in ips if not i.startswith("127.") and not i.startswith("169.254.") and i != "0.0.0.0"]  # nosec B104 - filtering that address out, not binding to it

    # -- only used by fixes, after a person pressed Fix --------------------------------------------
    def spawn(self, argv: Sequence[str], env: Dict[str, str], logfile: Path) -> None:
        """Start a program in the background that keeps running after Doctor closes."""
        e = dict(os.environ)
        e.update(env)
        kw: Dict[str, Any] = {}
        if self.os == "windows":
            kw["creationflags"] = 0x00000008 | 0x00000200 | 0x08000000  # DETACHED_PROCESS | NEW_PROCESS_GROUP | NO_WINDOW
        else:
            kw["start_new_session"] = True
        with open(str(logfile), "ab") as lf:
            subprocess.Popen(list(argv), stdin=subprocess.DEVNULL, stdout=lf, stderr=lf, env=e, **kw)  # nosec B603 - argv built from fixed plans

    def download(self, url: str, dest: Path, size: int, sha256: str, progress: Optional[Callable[[int, int], None]] = None) -> None:
        """Download one pinned file, check its size and SHA-256, and only then put it in place. No credentials are sent."""
        u = urllib.parse.urlparse(url)
        if u.scheme != "https" or not (u.hostname or "").endswith(("huggingface.co", "hf.co")):
            raise OSError("Doctor only downloads engine files from huggingface.co.")

        class _Safe(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
                h = urllib.parse.urlparse(newurl)
                if h.scheme != "https" or not (h.hostname or "").endswith(("huggingface.co", "hf.co")):
                    raise urllib.error.URLError("redirect to an address that is not allowed")
                return super().redirect_request(req, fp, code, msg, headers, newurl)

        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        h = hashlib.sha256()
        got = 0
        req = urllib.request.Request(url, headers={"User-Agent": "mewlith-doctor/" + DOCTOR_VERSION})
        try:
            with urllib.request.build_opener(_Safe()).open(req, timeout=30) as r, open(str(part), "wb") as out:  # nosec B310 - https host checked above
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    out.write(chunk)
                    h.update(chunk)
                    got += len(chunk)
                    if got > size:
                        break
                    if progress:
                        progress(got, size)
            if got != size or h.hexdigest() != sha256:
                raise OSError("The download did not match its published fingerprint, so it was thrown away and not used.")
            os.replace(str(part), str(dest))
        finally:
            if part.exists():
                try:
                    part.unlink()
                except OSError:
                    pass

    # -- registry (Windows) ---------------------------------------------------------------------
    def reg(self, key: str, name: str) -> Any:
        """Read one registry value, e.g. reg(r'HKLM\\SYSTEM\\...', 'LongPathsEnabled'); None if absent."""
        if self.os != "windows":
            return None
        try:
            import winreg  # type: ignore[import-not-found]  # noqa: WPS433
            hive, _, sub = key.partition("\\")
            h = getattr(winreg, hive)
            with winreg.OpenKey(h, sub, 0, winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0)) as k:  # type: ignore[attr-defined]
                return winreg.QueryValueEx(k, name)[0]  # type: ignore[attr-defined]
        except (OSError, ImportError, AttributeError):
            return None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a: Any, **k: Any) -> None:  # a redirect is an answer; never follow it with headers
        return None


def read_text(p: Path, limit: int = 2_000_000) -> str:
    try:
        with open(str(p), "rb") as f:
            return f.read(limit).decode("utf-8", "replace")
    except OSError:
        return ""


def read_json(p: Path) -> Tuple[Any, str]:
    """(value, error). error is '' when the file parsed."""
    try:
        with open(str(p), "rb") as f:
            raw = f.read(5_000_000)
    except OSError as e:
        return None, "cannot read: %s" % e.__class__.__name__
    try:
        return json.loads(raw.decode("utf-8-sig")), ""
    except ValueError as e:
        return None, "not valid JSON (%s)" % str(e)[:80]


def tail_lines(p: Path, n: int) -> List[str]:
    try:
        size = p.stat().st_size
        with open(str(p), "rb") as f:
            f.seek(max(0, size - 400_000))
            data = f.read()
    except OSError:
        return []
    return data.decode("utf-8", "replace").splitlines()[-n:]


def parse_dotenv(p: Path) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for line in read_text(p).splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k = k.replace("export ", "").strip()
        out[k] = v.strip().strip("'\"")
    return out


def real_value(v: Optional[str]) -> bool:
    v = (v or "").strip()
    return bool(v) and not v.lower().startswith(PLACEHOLDER_PREFIXES)


def parse_version(s: str) -> Optional[Tuple[int, int, int, int, int]]:
    """(major, minor, patch, rank, n): final > rc > beta > alpha. Reads 5.6.2, 5.6.2b1, 5.6.2-beta.1, v5.6.2."""
    m = re.match(r"\s*v?(\d+)\.(\d+)(?:\.(\d+))?(?:[.\-]?(alpha|beta|a|b|rc)[.\-]?(\d+)?)?", s or "")
    if not m:
        return None
    rank = {None: 9, "rc": 3, "b": 2, "beta": 2, "a": 1, "alpha": 1}[m.group(4)]
    return int(m.group(1)), int(m.group(2)), int(m.group(3) or 0), rank, int(m.group(5) or 0)


def msix_to_app_version(v: str) -> str:
    """Store package 5.6.299.0 -> 5.6.2 (n=99 means stable); 5.6.203.0 -> 5.6.2-beta.3 (see packaging/msstore/msix.py)."""
    m = re.match(r"(\d+)\.(\d+)\.(\d+)\.\d+$", v.strip())
    if not m:
        return v
    x, y, build = int(m.group(1)), int(m.group(2)), int(m.group(3))
    z, n = divmod(build, 100)
    return "%d.%d.%d" % (x, y, z) if n == 99 else "%d.%d.%d-beta.%d" % (x, y, z, n)


def human_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%d %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0
    return "%d B" % n


# ---------------------------------------------------------------------------------------------- discovery
class Facts:
    """What discovery found. Filled once, read by the checks."""

    def __init__(self) -> None:
        self.data_dir: Optional[Path] = None
        self.data_dir_source = ""
        self.legacy_data_dir: Optional[Path] = None
        self.settings: Dict[str, Any] = {}
        self.settings_error = ""
        self.settings_file: Optional[Path] = None
        self.env_file: Optional[Path] = None
        self.env_keys: Dict[str, bool] = {}        # variable name -> has a real (non-placeholder) value (.env + environment)
        self.env_file_keys: Dict[str, bool] = {}   # the same, from the .env file only
        self.installs: List[Dict[str, str]] = []   # {type, version, where}
        self.venv_pythons: List[Path] = []
        self.engine_python: Optional[Path] = None
        self.engine_version = ""
        self.package_root: Optional[Path] = None   # folder that contains skills_bundled/ and web/
        self.app_version = ""                      # best single answer: running server, else engine, else app
        self.health: Dict[str, Any] = {}
        self.server_up = False
        self.port = DEFAULT_PORT
        self.ffmpeg = ""
        self.ffprobe = ""
        self.llama_binary: Optional[Path] = None
        self.llama_version = ""
        self.configured: Dict[str, bool] = {}      # provider id -> usable now
        self.logs: List[Path] = []
        self.hardware: Dict[str, Any] = {}


def _pythons_in(venv: Path, os_name: str) -> Optional[Path]:
    p = venv / ("Scripts/python.exe" if os_name == "windows" else "bin/python")
    return p if p.is_file() else None


def _dist_version(venv: Path) -> str:
    cands = [venv / "Lib" / "site-packages"]
    lib = venv / "lib"
    try:
        cands += [d / "site-packages" for d in sorted(lib.iterdir())]
    except OSError:
        pass
    for sp in cands:
        try:
            names = os.listdir(str(sp))
        except OSError:
            continue
        for n in names:
            m = re.match(r"(?:mewlith|automoto_ai)-(.+)\.dist-info$", n)
            if m:
                return m.group(1)
    return ""


def _site_packages_mewlith(venv: Path) -> Optional[Path]:
    cands = [venv / "Lib" / "site-packages"]
    try:
        cands += [d / "site-packages" for d in sorted((venv / "lib").iterdir())]
    except OSError:
        pass
    for sp in cands:
        if (sp / "mewlith" / "__init__.py").is_file():
            return sp / "mewlith"
    return None


def candidate_venvs(ctx: Ctx) -> List[Tuple[Path, str]]:
    """Folders that may hold the Mewlith engine's virtualenv, with how each was installed."""
    e, h = ctx.env, ctx.home
    out: List[Tuple[Path, str]] = []
    for var in ("MEWLITH_VENV", "AUTOMOTO_VENV"):
        if e.get(var):
            out.append((Path(e[var]), "custom (%s)" % var))
    for var in ("MEWLITH_PYTHON", "AUTOMOTO_PYTHON"):
        if e.get(var):
            py = Path(e[var])
            out.append((py.parent.parent, "custom (%s)" % var))
    if ctx.os == "windows":
        local = Path(e.get("LOCALAPPDATA") or (h / "AppData" / "Local"))
        for d in ("mewlith", "automoto-ai"):
            out.append((local / d / "venv", "install script" if d == "mewlith" else "legacy install script"))
            out.append((local / "Packages" / MSIX_PFN / "LocalCache" / "Local" / d / "venv", "install script (Store-virtualised)"))
        out.append((h / "pipx" / "venvs" / "mewlith", "pipx"))
        out.append((h / ".local" / "pipx" / "venvs" / "mewlith", "pipx"))
    else:
        data = Path(e.get("XDG_DATA_HOME") or (h / ".local" / "share"))
        for d in ("mewlith", "automoto-ai"):
            out.append((data / d / "venv", "install script" if d == "mewlith" else "legacy install script"))
        out.append((h / ".local" / "pipx" / "venvs" / "mewlith", "pipx"))
    return out


def discover(ctx: Ctx, report_scrub: Callable[[Any], str]) -> Facts:
    f = Facts()
    e, h, a = ctx.env, ctx.home, ctx.args
    f.port = int(getattr(a, "port", None) or e.get("MEWLITH_PORT") or DEFAULT_PORT)
    # data folder
    explicit = getattr(a, "data_dir", None)
    for src, val in (("--data-dir", explicit), ("MEWLITH_DATA_DIR", e.get("MEWLITH_DATA_DIR")),
                     ("AUTOMOTO_DATA_DIR", e.get("AUTOMOTO_DATA_DIR"))):
        if val:
            f.data_dir, f.data_dir_source = Path(os.path.expanduser(val)), src
            break
    else:
        f.data_dir, f.data_dir_source = h / ".mewlith", "default"
        if not f.data_dir.exists() and (h / ".automoto").is_dir():
            f.data_dir, f.data_dir_source = h / ".automoto", "legacy AutoMoto folder"
    if (h / ".automoto").is_dir() and f.data_dir != h / ".automoto":
        f.legacy_data_dir = h / ".automoto"
    d = f.data_dir
    f.settings_file = d / "settings.json"
    if f.settings_file.is_file():
        val, err = read_json(f.settings_file)
        f.settings, f.settings_error = (val if isinstance(val, dict) else {}), err or ("" if isinstance(val, dict) else "top level is not an object")
    if (d / ".env").is_file():
        f.env_file = d / ".env"
        for k, v in parse_dotenv(f.env_file).items():
            f.env_keys[k] = f.env_file_keys[k] = real_value(v)
    for k, v in e.items():
        if re.search(r"(KEY|TOKEN)$", k) and real_value(v):
            f.env_keys[k] = True
    # installs
    msix_ver = ""
    if ctx.os == "windows":
        rc, out = ctx.powershell("Get-AppxPackage -Name %s | Select-Object -First 1 Version,InstallLocation | ConvertTo-Json -Compress" % MSIX_NAME, 20)
        if rc == 0 and out.strip().startswith("{"):
            try:
                j = json.loads(out)
                msix_ver = str(j.get("Version") or "")
                f.installs.append({"type": "Microsoft Store (MSIX)", "version": msix_to_app_version(msix_ver),
                                   "where": "package %s %s" % (MSIX_NAME, msix_ver), "location": str(j.get("InstallLocation") or "")})
            except ValueError:
                pass
        for base_var in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
            base = e.get(base_var)
            if not base:
                continue
            for sub in ("Mewlith", "Programs/Mewlith"):
                exe = Path(base) / sub / "Mewlith.exe"
                if exe.is_file():
                    f.installs.append({"type": "Windows installer (MSI/NSIS)", "version": "", "where": str(exe.parent)})
    elif ctx.os == "macos":
        for app in (Path("/Applications/Mewlith.app"), h / "Applications" / "Mewlith.app"):
            if app.is_dir():
                plist = read_text(app / "Contents" / "Info.plist", 200000)
                m = re.search(r"<key>CFBundleShortVersionString</key>\s*<string>([^<]+)</string>", plist)
                f.installs.append({"type": "macOS app (.dmg)", "version": m.group(1) if m else "", "where": str(app)})
    for venv, how in candidate_venvs(ctx):
        py = _pythons_in(venv, ctx.os)
        if py:
            f.venv_pythons.append(py)
            ver = _dist_version(venv)
            f.installs.append({"type": "engine (%s)" % how, "version": ver, "where": str(venv)})
            if f.engine_python is None:
                f.engine_python, f.engine_version = py, ver
            if f.package_root is None:
                f.package_root = _site_packages_mewlith(venv)
    # a pip install into the interpreter running this script, or a source checkout around it
    try:
        from importlib import metadata as _md
        v = _md.version("mewlith")
        if not any(i["version"] == v and i["type"].startswith("pip") for i in f.installs):
            f.installs.append({"type": "pip (this Python)", "version": v, "where": sys.prefix})
            if not f.engine_version:
                f.engine_version = v
            if f.package_root is None:
                import importlib.util
                spec = importlib.util.find_spec("mewlith")
                if spec and spec.origin:
                    f.package_root = Path(spec.origin).parent
    except Exception:  # noqa: BLE001 - not installed here
        pass
    here = Path(getattr(a, "package_dir", None) or "")
    if not getattr(a, "package_dir", None):
        here = Path(__file__).resolve().parents[2] / "mewlith"
    elif not (here / "skills_bundled").is_dir() and (here / "mewlith" / "skills_bundled").is_dir():
        here = here / "mewlith"   # given the checkout folder instead of the package folder inside it
    if (here / "skills_bundled").is_dir() and (f.package_root is None or getattr(a, "package_dir", None)):
        f.package_root = here
        if (here.parent / "pyproject.toml").is_file() and not any(i["type"].startswith("source") for i in f.installs):
            m = re.search(r'^version\s*=\s*"([^"]+)"', read_text(here.parent / "pyproject.toml", 20000), re.M)
            f.installs.append({"type": "source checkout", "version": m.group(1) if m else "", "where": str(here.parent)})
            if not f.engine_version and m:
                f.engine_version = m.group(1)
    f.ffmpeg = ctx.which("ffmpeg", _ffmpeg_extras(ctx)) or ""
    f.ffprobe = ctx.which("ffprobe", [x.replace("ffmpeg", "ffprobe") for x in _ffmpeg_extras(ctx)]) or ""
    return f


def _ffmpeg_extras(ctx: Ctx) -> List[str]:
    if ctx.os == "windows":
        return ["%LOCALAPPDATA%\\Microsoft\\WinGet\\Links\\ffmpeg.exe", "C:\\ffmpeg\\bin\\ffmpeg.exe",
                "C:\\Program Files\\ffmpeg\\bin\\ffmpeg.exe", "%ProgramData%\\chocolatey\\bin\\ffmpeg.exe",
                "%USERPROFILE%\\scoop\\shims\\ffmpeg.exe"]
    return ["/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg", "/usr/bin/ffmpeg", "/snap/bin/ffmpeg"]


def registry_path(f: Facts) -> Optional[Path]:
    if f.package_root:
        p = f.package_root / "skills_bundled" / "mewlith-director" / "data" / "engine_registry.json"
        if p.is_file():
            return p
    return None


# ---------------------------------------------------------------------------------------------- checks: install
S_INSTALL, S_RUNTIME, S_AI, S_MEDIA, S_DIRECTOR, S_CONFIG, S_NET, S_LOGS = (
    "Install", "Running app", "Local AI", "Video tools", "Director engines", "Settings", "Network", "Recent errors")
S_HW, S_SYS, S_SEC = "Hardware", "System settings", "Security"
SECTION_ORDER = [S_INSTALL, S_RUNTIME, S_AI, S_MEDIA, S_DIRECTOR, S_CONFIG, S_NET, S_LOGS, S_HW, S_SYS, S_SEC]


def _os_pick(ctx: Ctx, win: str, mac: str, lin: str) -> str:
    return {"windows": win, "macos": mac, "linux": lin}[ctx.os]


def check_install(ctx: Ctx, f: Facts, r: Report) -> None:
    s = S_INSTALL
    if f.installs:
        shown = "; ".join("%s%s at %s" % (i["type"], " " + i["version"] if i["version"] else "", i["where"]) for i in f.installs[:6])
        r.add("install.type", s, "Mewlith install found", PASS, shown)
    else:
        r.add("install.type", s, "Mewlith install found", FAIL, "No Mewlith app or engine was found in the usual places.",
              "Install Mewlith first (Microsoft Store on Windows, the .dmg on a Mac, or the install script), then run the Doctor again. "
              "If it lives somewhere unusual, set MEWLITH_PYTHON to its python and re-run.")
    # versions
    app = [i for i in f.installs if i["type"].startswith(("Microsoft", "Windows installer", "macOS"))]
    eng = [i for i in f.installs if i["version"] and i["type"].startswith(("engine", "pip", "source"))]
    served = str(f.health.get("version") or "")
    f.app_version = served or (eng[0]["version"] if eng else "") or (app[0]["version"] if app and app[0]["version"] else "")
    if f.app_version:
        r.add("install.version", s, "Mewlith version", PASS, "Running/installed version: %s" % f.app_version)
    else:
        r.add("install.version", s, "Mewlith version", WARN, "Could not read a version (nothing running and no engine metadata found).",
              "Open Mewlith once and run the Doctor again so it can read the version from the running app.")
    old = [i for i in eng if (parse_version(i["version"]) or (9, 9, 9, 9, 9)) < (5, 6, 1, 0, 0)]
    if old:
        r.add("install.rename", s, "Engine is from before the Mewlith rename", FAIL,
              "Engine %s still opens the old AutoMoto AI window." % old[0]["version"],
              "Update the engine: in the Mewlith app choose Install the local engine, or re-run the install script.",
              command=_os_pick(ctx, "powershell -ExecutionPolicy Bypass -File scripts\\install.ps1", "./scripts/install.sh", "./scripts/install.sh"))
    ver_app = parse_version(app[0]["version"]) if app and app[0]["version"] else None
    ver_eng = parse_version(eng[0]["version"]) if eng else None
    if ver_app and ver_eng and ver_eng[:3] < ver_app[:3]:
        r.add("install.match", s, "App and engine versions agree", WARN,
              "The app is %s but its engine is %s." % (app[0]["version"], eng[0]["version"]),
              "Open Mewlith and use Install the local engine (it updates the engine to match the app).")
    elif ver_app and ver_eng:
        r.add("install.match", s, "App and engine versions agree", PASS, "App %s, engine %s." % (app[0]["version"], eng[0]["version"]))
    # engine venv
    if f.engine_python:
        venv = f.engine_python.parent.parent
        cfg = read_text(venv / "pyvenv.cfg", 20000)
        m = re.search(r"(?im)^home\s*=\s*(.+)$", cfg)
        home_ok = (not m) or Path(m.group(1).strip()).is_dir()
        rc, out = ctx.run([str(f.engine_python), "--version"], 15)
        if not home_ok:
            r.add("install.venv", s, "Engine Python environment", FAIL,
                  "The environment points at a Python that is gone (%s)." % m.group(1).strip() if m else "broken",
                  "Re-run the install script; it rebuilds the environment. Your data in ~/.mewlith is kept.",
                  command=_os_pick(ctx, "powershell -ExecutionPolicy Bypass -File scripts\\install.ps1", "./scripts/install.sh", "./scripts/install.sh"))
        elif rc != 0:
            r.add("install.venv", s, "Engine Python environment", FAIL, "The engine's python would not start.",
                  "Re-run the install script to rebuild it.")
        else:
            pv = out.strip().replace("Python ", "")
            f.hardware["engine_python"] = pv
            r.add("install.venv", s, "Engine Python environment", PASS, "%s (Python %s)" % (venv, pv))
    elif any(i["type"].startswith(("Microsoft", "Windows installer", "macOS")) for i in f.installs):
        r.add("install.venv", s, "Engine Python environment", WARN, "No engine environment found next to the app.",
              "Open Mewlith and choose Install the local engine.")
    # data dir
    d = f.data_dir
    assert d is not None
    if d.is_dir():
        writable = os.access(str(d), os.W_OK)
        r.add("data.dir", s, "Data folder", PASS if writable else FAIL,
              "%s (%s)%s" % (d, f.data_dir_source, "" if writable else " - not writable"),
              "" if writable else "Give your user write access to this folder.")
    else:
        r.add("data.dir", s, "Data folder", INFO, "%s does not exist yet (%s). It is created the first time Mewlith runs." % (d, f.data_dir_source))
    if f.legacy_data_dir:
        r.add("data.legacy", s, "Old AutoMoto data folder", INFO,
              "%s is left over from before the rename; Mewlith copied it to %s once and no longer uses it." % (f.legacy_data_dir, d))


# ---------------------------------------------------------------------------------------------- checks: running app
def check_runtime(ctx: Ctx, f: Facts, r: Report) -> None:
    s = S_RUNTIME
    base = "http://127.0.0.1:%d" % f.port
    f.server_up = ctx.tcp("127.0.0.1", f.port, 1.0)
    if not f.server_up:
        r.add("server.port", s, "Local server port %d" % f.port, WARN,
              "Nothing is listening on 127.0.0.1:%d, so Mewlith is not running." % f.port,
              "Open the Mewlith app (or run `mewlith serve`), wait 10 seconds, then run the Doctor again to check the live app.",
              command="mewlith serve")
        return
    r.add("server.port", s, "Local server port %d" % f.port, PASS, "Something is listening on 127.0.0.1:%d." % f.port)
    try:
        code, _h, body = ctx.http(base + "/api/health", loopback=True)
        j = json.loads(body.decode("utf-8", "replace")) if code == 200 else {}
    except (OSError, ValueError):
        code, j = 0, {}
    if code != 200 or not isinstance(j, dict) or not j.get("ok"):
        r.add("server.health", s, "Health endpoint /api/health", FAIL,
              "Port %d answered, but not like Mewlith (HTTP %s). Another program may be using it." % (f.port, code or "no reply"),
              "Close the other program using this port, or start Mewlith on another port with `mewlith serve --port 8800`.")
        return
    f.health = j
    brand = str(j.get("brand") or j.get("app") or "")
    if "automoto" in brand.lower() and "mewlith" not in brand.lower():
        r.add("server.health", s, "Health endpoint /api/health", FAIL, "Answers as the old \"%s\" (version %s)." % (brand, j.get("version")),
              "An engine from before the rename is still running. Quit it (Task Manager > python.exe) and start the new Mewlith.")
    else:
        r.add("server.health", s, "Health endpoint /api/health", PASS, "%s %s on %s." % (brand, j.get("version"), j.get("os", "")))
    # static files the video editor loads (transitions live in director-storyboard.js)
    bad = []
    for name in ("app.js", "copy.js", "director-storyboard.js"):
        try:
            code, _h, body = ctx.http(base + "/static/" + name, loopback=True, limit=2_000_000)
        except OSError:
            code, body = 0, b""
        if code != 200 or len(body) < 500:
            bad.append("%s (%s)" % (name, code or "no reply"))
    r.add("server.static", s, "Web files load (editor, transitions)", FAIL if bad else PASS,
          ("These did not load: " + ", ".join(bad)) if bad else "app.js, copy.js and director-storyboard.js all load.",
          "Fully quit Mewlith and reopen it. If it persists, reinstall the engine (the web files ship inside it)." if bad else "")
    r.add("server.process", s, "What owns the port", INFO, _port_owner(ctx, f.port))


def _port_owner(ctx: Ctx, port: int) -> str:
    try:
        if ctx.os == "windows":
            rc, out = ctx.run(["netstat", "-ano", "-p", "tcp"], 10)
            for line in out.splitlines():
                if re.search(r":%d\s+\S+\s+LISTENING" % port, line):
                    pid = line.split()[-1]
                    rc2, o2 = ctx.run(["tasklist", "/FI", "PID eq %s" % pid, "/FO", "CSV", "/NH"], 10)
                    name = o2.strip().split(",")[0].strip('"') if rc2 == 0 and o2.strip() else "pid " + pid
                    return "%s (pid %s) listening: %s" % (name, pid, line.split()[1])
        elif ctx.os == "macos":
            rc, out = ctx.run(["lsof", "-nP", "-iTCP:%d" % port, "-sTCP:LISTEN"], 10)
            lines = out.strip().splitlines()
            if len(lines) > 1:
                return " ".join(lines[1].split()[:1] + ["pid", lines[1].split()[1], "-", lines[1].split()[-2]])
        else:
            rc, out = ctx.run(["ss", "-ltnH", "sport = :%d" % port], 10)
            if out.strip():
                return out.strip().splitlines()[0][:120]
    except (IndexError, ValueError):
        pass
    return "unknown (the system would not say without admin rights)"


# ---------------------------------------------------------------------------------------------- checks: local AI
def find_llama_binary(f: Facts) -> Optional[Path]:
    assert f.data_dir is not None
    root = f.data_dir / "llama"
    name = "llama-server.exe" if os.name == "nt" else "llama-server"
    if not root.is_dir():
        return None
    base_depth = len(root.parts)
    for dirpath, dirnames, filenames in os.walk(str(root)):
        if len(Path(dirpath).parts) - base_depth > 5:
            dirnames[:] = []
            continue
        if name in filenames:
            return Path(dirpath) / name
    return None


def gguf_catalog(f: Facts) -> Dict[str, str]:
    """id -> file name, read from the installed package's catalogue (empty if it can't be found)."""
    if not f.package_root:
        return {}
    text = read_text(f.package_root / "gguf_runtime.py", 400000)
    out: Dict[str, str] = {}
    for m in re.finditer(r'GGUFModel\(\s*"([^"]+)",\s*"[^"]*",\s*"[^"]*",\s*"[^"]*",\s*"([^"]*)"', text):
        out[m.group(1)] = m.group(2)
    return out


def check_ai(ctx: Ctx, f: Facts, r: Report) -> None:
    s = S_AI
    assert f.data_dir is not None
    st = f.settings
    offline = bool(st.get("offline")) or (ctx.env.get("MEWLITH_OFFLINE", "").lower() in ("1", "true", "yes", "on"))
    f.hardware["offline_mode"] = offline
    f.llama_binary = find_llama_binary(f)
    gdir = f.data_dir / "models" / "gguf"
    ggufs = sorted(gdir.glob("*.gguf")) if gdir.is_dir() else []
    parts = sorted(gdir.glob("*.part")) + sorted(gdir.glob("*.tmp")) if gdir.is_dir() else []
    wants_local = offline or bool(st.get("gguf_model")) or bool(st.get("local_model"))
    # llama.cpp engine
    if f.llama_binary:
        rc, out = ctx.run([str(f.llama_binary), "--version"], 15)
        m = re.search(r"version:\s*(\d+)", out)
        f.llama_version = m.group(1) if m else ""
        if rc not in (0, 1) and not f.llama_version:
            r.add("ai.llamacpp", s, "Built-in engine (llama.cpp)", FAIL, "llama-server is there but will not start (%s)." % (redact(out.strip().splitlines()[0])[:100] if out.strip() else "no output"),
                  "Reinstall it: Settings > Offline AI > Download the engine. On Windows, a missing Visual C++ runtime is the usual cause.",
                  command="winget install Microsoft.VCRedist.2015+.x64" if ctx.os == "windows" else "")
        else:
            backend = "GPU (Vulkan)" if "vulkan" in str(f.llama_binary).lower() else "CPU"
            r.add("ai.llamacpp", s, "Built-in engine (llama.cpp)", PASS,
                  "llama-server build %s, %s, at %s" % (f.llama_version or "?", backend, f.llama_binary.parent))
    elif wants_local:
        r.add("ai.llamacpp", s, "Built-in engine (llama.cpp)", FAIL, "Offline AI is on or a built-in model is chosen, but the llama.cpp engine is not downloaded.",
              "Open Settings > Offline AI and press Download the engine (needs internet once).")
    else:
        r.add("ai.llamacpp", s, "Built-in engine (llama.cpp)", INFO, "Not downloaded yet. It is fetched the first time you turn on Offline AI.")
    # models
    if ggufs or parts or wants_local:
        index, ierr = read_json(gdir / "index.json") if (gdir / "index.json").is_file() else ({}, "")
        bad = []
        for p in ggufs:
            try:
                with open(str(p), "rb") as fh:
                    magic = fh.read(4)
                if magic != b"GGUF":
                    bad.append(p.name + " (not a GGUF file)")
                elif p.stat().st_size < 50_000_000:
                    bad.append(p.name + " (suspiciously small)")
            except OSError:
                bad.append(p.name + " (unreadable)")
        sel = st.get("gguf_model")
        sel_note = ""
        sel_missing = False
        if isinstance(sel, str) and sel:
            fname = ""
            if isinstance(index, dict) and isinstance(index.get(sel), dict):
                fname = str(index[sel].get("file") or "")
            fname = fname or gguf_catalog(f).get(sel, "")
            if fname and not (gdir / fname).is_file():
                sel_missing = True
            elif not fname and ggufs:
                sel_note = " (could not match the chosen model %s to a file)" % sel
            elif fname:
                sel_note = " Chosen model: %s." % sel
            elif not ggufs:
                sel_missing = True
        total = sum(p.stat().st_size for p in ggufs if p.exists())
        detail = "%d model file(s), %s.%s%s" % (len(ggufs), human_bytes(total), sel_note,
                                                (" Largest: %s." % max(ggufs, key=lambda p: p.stat().st_size).name) if ggufs else "")
        if ierr:
            bad.append("index.json is " + ierr)
        if bad or parts or sel_missing:
            problems = bad + ["unfinished download %s" % p.name for p in parts]
            if sel_missing:
                problems.append("the model chosen in Settings (%s) is not on disk" % sel)
            r.add("ai.models", s, "Built-in model files", FAIL if (bad or sel_missing) else WARN, detail + " Problems: " + "; ".join(problems) + ".",
                  "Delete the broken file and download the model again in Settings > Offline AI (the app re-checks its size).")
        elif ggufs:
            r.add("ai.models", s, "Built-in model files", PASS, detail)
        else:
            r.add("ai.models", s, "Built-in model files", FAIL if wants_local else INFO,
                  "No model downloaded yet." + (" Offline AI needs one." if wants_local else ""),
                  "Open Settings > Offline AI and pick a model (Qwen3 4B or 8B is a good start)." if wants_local else "")
        biggest = max([p.stat().st_size for p in ggufs] or [0])
        ram = f.hardware.get("ram_total")
        if ram and biggest and biggest > 0.8 * ram:
            r.add("ai.fit", s, "Model fits in memory", WARN,
                  "The biggest model (%s) is more than 80%% of your RAM (%s); it will swap or crash." % (human_bytes(biggest), human_bytes(ram)),
                  "Pick a smaller model (4B-8B at Q4) in Settings > Offline AI.")
    # Ollama
    ol_host = ctx.env.get("OLLAMA_HOST") or ""
    ol_port = 11434
    m = re.search(r":(\d+)$", ol_host)
    if m:
        ol_port = int(m.group(1))
    ol_bin = ctx.which("ollama", _os_pick(ctx, "%LOCALAPPDATA%\\Programs\\Ollama\\ollama.exe",
                                          "/Applications/Ollama.app/Contents/Resources/ollama", "/usr/local/bin/ollama").split("|"))
    ol_models: List[str] = []
    f.configured["ollama_running"] = False
    if ctx.tcp("127.0.0.1", ol_port, 1.0):
        try:
            code, _h, body = ctx.http("http://127.0.0.1:%d/api/tags" % ol_port, loopback=True)
            j = json.loads(body.decode("utf-8", "replace")) if code == 200 else {}
            ol_models = [str(x.get("name")) for x in (j.get("models") or []) if isinstance(x, dict)]
        except (OSError, ValueError):
            pass
        f.configured["ollama_running"] = True
        r.add("ai.ollama", s, "Ollama", PASS if ol_models else WARN,
              "Running on port %d with %d model(s)%s." % (ol_port, len(ol_models), (": " + ", ".join(ol_models[:6])) if ol_models else ""),
              "" if ol_models else "Download a model, for example:", command="" if ol_models else "ollama pull qwen3:4b")
    elif ol_bin:
        r.add("ai.ollama", s, "Ollama", INFO, "Installed (%s) but not running." % ol_bin, "Start it by opening the Ollama app, or run:", command="ollama serve")
    else:
        r.add("ai.ollama", s, "Ollama", INFO, "Not installed (optional). It is a free alternative local engine: https://ollama.com/download")
    f.hardware["ollama_models"] = ol_models
    # LM Studio
    lm_up = ctx.tcp("127.0.0.1", 1234, 1.0)
    lm_models: List[str] = []
    if lm_up:
        try:
            code, _h, body = ctx.http("http://127.0.0.1:1234/v1/models", loopback=True)
            j = json.loads(body.decode("utf-8", "replace")) if code == 200 else {}
            lm_models = [str(x.get("id")) for x in (j.get("data") or []) if isinstance(x, dict)]
        except (OSError, ValueError):
            pass
        r.add("ai.lmstudio", s, "LM Studio server", PASS if lm_models else WARN,
              "Running on port 1234 with %d model(s)." % len(lm_models), "" if lm_models else "Load a model in LM Studio and start the local server.")
    elif (ctx.home / ".lmstudio").is_dir():
        r.add("ai.lmstudio", s, "LM Studio server", INFO, "LM Studio is installed but its local server is off (optional).")
    f.configured["lmstudio_running"] = bool(lm_models)
    # custom local URL
    url = ctx.env.get("LOCAL_LLM_URL") or (parse_dotenv(f.env_file).get("LOCAL_LLM_URL", "") if f.env_file else "")
    if url:
        mm = re.match(r"https?://([^/:]+)(?::(\d+))?", url)
        if mm:
            host, port = mm.group(1), int(mm.group(2) or 80)
            up = ctx.tcp(host, port, 1.5)
            r.add("ai.localurl", s, "LOCAL_LLM_URL server", PASS if up else FAIL, "%s:%d %s." % (host, port, "answers" if up else "does not answer"),
                  "" if up else "Start that server, or remove LOCAL_LLM_URL from your .env.")
            f.configured["local_url"] = up
    f.configured["builtin_ready"] = bool(f.llama_binary and ggufs)


# ---------------------------------------------------------------------------------------------- checks: video tools
def _ffmpeg_version(out: str) -> Tuple[str, Optional[Tuple[int, int]]]:
    m = re.search(r"version\s+(\S+)", out)
    if not m:
        return "", None
    v = m.group(1)
    mm = re.match(r"n?(\d+)\.(\d+)", v)
    return v, ((int(mm.group(1)), int(mm.group(2))) if mm else None)


def check_media(ctx: Ctx, f: Facts, r: Report) -> None:
    s = S_MEDIA
    fix_install = _os_pick(ctx, "winget install Gyan.FFmpeg", "brew install ffmpeg", "sudo apt install ffmpeg")
    for tool, path in (("ffmpeg", f.ffmpeg), ("ffprobe", f.ffprobe)):
        if not path:
            r.add("media." + tool, s, tool, FAIL, "%s was not found, so Make a video cannot cut, mix or export." % tool,
                  "Install FFmpeg (it includes ffprobe), then reopen Mewlith so it re-detects it.", command=fix_install)
            continue
        rc, out = ctx.run([path, "-version"], 15)
        ver, mm = _ffmpeg_version(out)
        if rc != 0 or not ver:
            r.add("media." + tool, s, tool, FAIL, "%s is at %s but did not run." % (tool, path), "Reinstall FFmpeg.", command=fix_install)
            continue
        if tool == "ffmpeg":
            f.hardware["ffmpeg_version"] = ver
            f.hardware["ffmpeg_mm"] = mm
        r.add("media." + tool, s, tool, PASS, "%s %s (%s)" % (tool, ver, path))
    if f.ffmpeg:
        rc, filt = ctx.run([f.ffmpeg, "-hide_banner", "-filters"], 20)
        rc2, enc = ctx.run([f.ffmpeg, "-hide_banner", "-encoders"], 20)
        missing = []
        if not re.search(r"\sxfade\s", filt):
            missing.append("xfade filter (transitions: dissolve, wipe, slide, fade)")
        if not re.search(r"\sacrossfade\s", filt):
            missing.append("acrossfade filter (audio crossfades)")
        if "libx264" not in enc:
            missing.append("libx264 encoder (MP4 export)")
        if not re.search(r"\saac\s", enc):
            missing.append("aac encoder (sound in MP4)")
        r.add("media.features", s, "FFmpeg has what Director needs", FAIL if any("xfade" in m or "libx264" in m for m in missing) else (WARN if missing else PASS),
              ("Missing: " + "; ".join(missing)) if missing else "xfade, acrossfade, libx264 and aac are all present.",
              ("Install a full FFmpeg build (the Gyan.FFmpeg / Homebrew / distro builds include everything)." if missing else ""),
              command=fix_install if missing else "")
    py = f.engine_python
    if py:
        rc, out = ctx.run([str(py), "-c", "import importlib.util as u;print(u.find_spec('numpy') is not None)"], 20)
        has = "True" in out
        r.add("media.numpy", s, "numpy (colour match and LUTs)", PASS if has else WARN,
              "numpy is installed in the engine." if has else "numpy is missing, so colour matching and LUTs are off (the rest of Director works).",
              "" if has else "Install it into the engine environment:",
              command="" if has else '"%s" -m pip install numpy' % py)


# ---------------------------------------------------------------------------------------------- checks: Director
def pin_groups(f: Facts) -> Dict[str, Dict[str, Any]]:
    """engine id -> {"groups": [(folder name, {rel: meta})...], "optional_any": bool} from the pin files in the package."""
    out: Dict[str, Dict[str, Any]] = {}
    if not f.package_root:
        return out
    data = f.package_root / "skills_bundled" / "mewlith-director" / "data"
    eng, _ = read_json(data / "engines.json")
    voices, _ = read_json(data / "voices.json")
    vis, _ = read_json(data / "visual_models.json")
    if isinstance(eng, dict) and isinstance(eng.get("kokoro"), dict):
        k = eng["kokoro"]
        files = dict(k.get("files") or {})
        out["kokoro"] = {"groups": [(k.get("id", "kokoro-82m"), files)], "voices": (k.get("id"), k.get("voices") or {})}
    if isinstance(eng, dict) and isinstance(eng.get("whisper"), dict):
        sizes = eng["whisper"].get("sizes") or {}
        out["whisper"] = {"alts": {n: [(v.get("id"), v.get("files") or {})] for n, v in sizes.items() if isinstance(v, dict)}}
    ve = (voices or {}).get("engines") if isinstance(voices, dict) else None
    if isinstance(ve, dict):
        if isinstance(ve.get("canora"), dict):
            out["canora"] = {"alts": {lang: [(m.get("id"), {k: v for k, v in (m.get("files") or {}).items() if not k.startswith("voices/")})]
                                      for lang, m in (ve["canora"].get("models") or {}).items() if isinstance(m, dict)}}
        if isinstance(ve.get("piper"), dict):
            pv = ve["piper"]
            out["piper"] = {"alts": {n: [(pv.get("id"), v.get("files") or {})] for n, v in (pv.get("voices") or {}).items() if isinstance(v, dict)}}
        if isinstance(ve.get("parler"), dict):
            pa = ve["parler"]
            tok = pa.get("tokenizer") or {}
            out["parler"] = {"groups": [(pa.get("id"), pa.get("files") or {}), (tok.get("id"), tok.get("files") or {})]}
    for name in ("flux", "wan"):
        if isinstance(vis, dict) and isinstance(vis.get(name), dict):
            v = vis[name]
            base = v.get("base") or {}
            quants = v.get("quants") or {}
            out[name] = {"groups": [(base.get("id"), base.get("files") or {})],
                         "alts": {q: [(qq.get("id"), qq.get("files") or {})] for q, qq in quants.items() if isinstance(qq, dict)}}
    return out


def _group_state(root: Path, files: Dict[str, Any]) -> Tuple[int, int, List[str]]:
    """(files present with the pinned size, total files, files present but with the WRONG size)."""
    ok, wrong = 0, []
    for rel, meta in files.items():
        p = root / rel
        try:
            size = p.stat().st_size
        except OSError:
            continue
        if isinstance(meta, dict) and "size" in meta and size != int(meta["size"]):
            wrong.append(rel)
        else:
            ok += 1
    return ok, len(files), wrong


def engine_states(f: Facts) -> Dict[str, Dict[str, Any]]:
    assert f.data_dir is not None
    root = f.data_dir / "director" / "models"
    out: Dict[str, Dict[str, Any]] = {}
    for eid, spec in pin_groups(f).items():
        ok = total = 0
        wrong: List[str] = []
        for gid, files in spec.get("groups", []):
            a, t, w = _group_state(root / str(gid), files)
            ok, total = ok + a, total + t
            wrong += ["%s/%s" % (gid, x) for x in w]
        ready_alts: List[str] = []
        partial_alts = 0
        for alt, groups in spec.get("alts", {}).items():
            a_ok = a_total = 0
            for gid, files in groups:
                a, t, w = _group_state(root / str(gid), files)
                a_ok, a_total = a_ok + a, a_total + t
                wrong += ["%s/%s" % (gid, x) for x in w]
            if a_total and a_ok == a_total:
                ready_alts.append(alt)
            elif a_ok:
                partial_alts += 1
        if spec.get("voices"):
            vid, vfiles = spec["voices"]
            vok = sum(1 for n in vfiles if (root / str(vid) / "voices" / ("%s.pt" % n)).is_file())
            out.setdefault(eid, {})["voices"] = vok
        base_ready = total > 0 and ok == total
        has_alts = bool(spec.get("alts"))
        if has_alts and eid in ("flux", "wan"):
            ready = base_ready and bool(ready_alts)
        elif has_alts:
            ready = bool(ready_alts) and (total == 0 or base_ready)
        else:
            ready = base_ready
        any_files = ok > 0 or bool(ready_alts) or partial_alts > 0
        out.setdefault(eid, {}).update({"ready": ready, "partial": any_files and not ready, "ok": ok, "total": total,
                                        "ready_alts": ready_alts, "wrong": wrong})
    return out


def check_director(ctx: Ctx, f: Facts, r: Report) -> None:
    s = S_DIRECTOR
    assert f.data_dir is not None
    reg_path = registry_path(f)
    if not reg_path:
        r.add("director.registry", s, "Engine registry (licence gate)", WARN,
              "Could not find data/engine_registry.json inside the installed Mewlith package.",
              "This is normal if no engine is installed yet. Otherwise reinstall the engine, or pass --package-dir to the folder that holds `skills_bundled`.")
        return
    reg, err = read_json(reg_path)
    if err or not isinstance(reg, dict) or not isinstance(reg.get("engines"), dict):
        r.add("director.registry", s, "Engine registry (licence gate)", FAIL, "engine_registry.json is %s." % (err or "missing its engines list"),
              "Reinstall the engine; do not edit this file by hand (it is the licence gate).")
        return
    engines = reg["engines"]
    verdicts: Dict[str, int] = {}
    for e in engines.values():
        verdicts[e.get("verdict", "?")] = verdicts.get(e.get("verdict", "?"), 0) + 1
    r.add("director.registry", s, "Engine registry (licence gate)", PASS,
          "%d engines known (schema %s, checked %s): %s." % (len(engines), reg.get("schema"), reg.get("checked"),
                                                           ", ".join("%d %s" % (v, k) for k, v in sorted(verdicts.items()))))
    if os.environ.get("MEWLITH_ENGINE_REGISTRY", "").lower() == "legacy" or ctx.env.get("MEWLITH_ENGINE_REGISTRY", "").lower() == "legacy":
        r.add("director.legacy", s, "Registry dispatch mode", INFO, "MEWLITH_ENGINE_REGISTRY=legacy is set: the built-in engine list is used (the licence gate still runs).")
    states = engine_states(f)
    core = {"kokoro": "narration", "whisper": "captions"}
    for eid, e in engines.items():
        if e.get("status") != "active":
            continue
        st = states.get(eid)
        lic = "%s licence %s, verdict %s" % (e.get("name", eid), e.get("licence"), e.get("verdict"))
        verdict = e.get("verdict")
        cond = " Needs you to accept its conditions before first use." if verdict == "COND" else ""
        if not st:
            r.add("engine." + eid, s, e.get("name", eid), INFO, "%s. Could not read its file list from the package." % lic)
        elif st["ready"]:
            extra = " (%d voices)" % st["voices"] if st.get("voices") else (" (%s)" % ", ".join(st["ready_alts"][:6]) if st.get("ready_alts") else "")
            r.add("engine." + eid, s, e.get("name", eid), PASS, "Installed%s. %s.%s" % (extra, lic, cond))
        elif st["partial"]:
            r.add("engine." + eid, s, e.get("name", eid), WARN,
                  "Download incomplete or damaged (%d of %d pinned files OK%s). %s." % (st["ok"], st["total"], ", wrong size: " + ", ".join(st["wrong"][:3]) if st["wrong"] else "", lic),
                  "Run the download again from Make a video > Engines; it only fetches what is missing and checks the SHA-256.")
        else:
            why = " (needed for %s)" % core[eid] if eid in core else " (optional)"
            r.add("engine." + eid, s, e.get("name", eid), WARN if eid in core else INFO,
                  "Not downloaded%s. %s.%s" % (why, lic, cond),
                  "Make a video > Engines > Download %s." % e.get("name", eid) if eid in core else "")
    # python env + packages
    env_py = _os_pick(ctx, "director/env/Scripts/python.exe", "director/env/bin/python", "director/env/bin/python")
    vis_py = env_py.replace("env/", "visual-env/")
    dpy = f.data_dir / env_py
    vpy = f.data_dir / vis_py
    use = dpy if dpy.is_file() else f.engine_python
    if use:
        rc, out = ctx.run([str(use), "-c",
                           "import importlib.util as u,json;print(json.dumps({n:u.find_spec(n) is not None for n in ['kokoro','faster_whisper','torch','numpy']}))"], 30)
        try:
            have = json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            have = {}
        kst = states.get("kokoro", {})
        missing_pkgs = [k for k in ("kokoro", "faster_whisper") if not have.get(k)]
        which = "Director environment" if use == dpy else "engine Python"
        if have and missing_pkgs and (kst.get("ready") or states.get("whisper", {}).get("ready")):
            r.add("director.python", s, "Narration/caption packages", WARN, "Models are downloaded but the %s lacks: %s." % (which, ", ".join(missing_pkgs)),
                  "Install them into the Director environment (Make a video > Engines shows the exact lines).")
        elif have:
            r.add("director.python", s, "Narration/caption packages", PASS if not missing_pkgs else INFO,
                  "%s: kokoro %s, faster-whisper %s, torch %s." % (which, *("yes" if have.get(k) else "no" for k in ("kokoro", "faster_whisper", "torch"))))
    r.add("director.visualenv", s, "Picture engine environment", INFO,
          "visual-env %s." % ("present" if vpy.is_file() else "not created yet (only needed for AI stills and clips on an NVIDIA GPU)"))
    # skill assets
    sk = f.package_root / "skills_bundled" / "mewlith-director" if f.package_root else None
    if sk and sk.is_dir():
        need_scripts = ["assemble.py", "narrate.py", "transcribe.py", "validate_shotlist.py", "qc_check.py", "make_visuals.py",
                        "mix_audio.py", "burn_captions.py", "sync_check.py", "motion_check.py", "_registry.py"]
        miss = [n for n in need_scripts if not (sk / "scripts" / n).is_file()]
        bad_json = []
        for rel in ("data/engines.json", "data/voices.json", "data/visual_models.json", "data/presets.json", "templates/example_shotlist.json",
                    "schema/shotlist.schema.json"):
            if (sk / rel).is_file():
                _v, e2 = read_json(sk / rel)
                if e2:
                    bad_json.append(rel)
            else:
                miss.append(rel)
        r.add("director.assets", s, "Director scripts, templates and data", FAIL if (miss or bad_json) else PASS,
              ("Missing: %s. Damaged: %s." % (", ".join(miss) or "none", ", ".join(bad_json) or "none")) if (miss or bad_json) else
              "All %d scripts, data files, schema and the example shot list are present and valid." % len(need_scripts),
              "Reinstall the engine; these files ship inside it." if (miss or bad_json) else "")
    override = f.data_dir / "skills" / "mewlith-director"
    if override.is_dir():
        r.add("director.override", s, "Your own Director skill overrides the built-in one", WARN,
              "%s shadows the bundled skill, so fixes shipped in updates to the Director instructions are not used." % override,
              "Rename that folder to try the built-in version (the Doctor does not touch it).",
              command=_os_pick(ctx, 'Rename-Item "%s" mewlith-director.off' % override, 'mv "%s" "%s.off"' % (override, override), 'mv "%s" "%s.off"' % (override, override)))
    # transitions: the editor's JS and the ffmpeg xfade filter together
    js = f.package_root / "web" / "static" / "director-storyboard.js" if f.package_root else None
    if js and js.is_file():
        text = read_text(js, 3_000_000)
        names = ["dissolve", "fade_black", "fade_white", "wipe_left", "wipe_right", "slide_left", "slide_right"]
        missing_t = [n for n in names if n not in text]
        r.add("director.transitions", s, "Transitions in the clip editor", FAIL if missing_t else PASS,
              ("The editor file is missing: " + ", ".join(missing_t)) if missing_t else
              "All 7 transitions (plus cut) are in the editor; exports render them with FFmpeg xfade (see the Video tools check).",
              "Reinstall the engine." if missing_t else "")
    elif f.package_root:
        r.add("director.transitions", s, "Transitions in the clip editor", FAIL, "web/static/director-storyboard.js is missing from the package.", "Reinstall the engine.")


# ---------------------------------------------------------------------------------------------- checks: settings
def provider_has_key(f: Facts, pid: str) -> bool:
    for p in PROVIDERS:
        if p[0] == pid:
            return any(f.env_keys.get(k) for k in p[2])
    return False


def check_config(ctx: Ctx, f: Facts, r: Report) -> None:
    s = S_CONFIG
    st = f.settings
    if f.settings_file and f.settings_file.is_file():
        if f.settings_error:
            r.add("cfg.settings", s, "settings.json", FAIL, "%s is %s." % (f.settings_file, f.settings_error),
                  "Close Mewlith and rename the file (Mewlith recreates it with defaults).",
                  command=_os_pick(ctx, 'Rename-Item "%s" settings.json.bad' % f.settings_file, 'mv "%s" "%s.bad"' % (f.settings_file, f.settings_file),
                                   'mv "%s" "%s.bad"' % (f.settings_file, f.settings_file)))
        else:
            probs: List[str] = []
            for key, typ in (("provider_order", list), ("allowed_roots", list), ("offline", bool), ("auto_memory", bool)):
                if key in st and not isinstance(st[key], typ):
                    probs.append("%s should be %s" % (key, typ.__name__))
            acc = st.get("accent")
            if acc is not None and not re.fullmatch(r"#[0-9A-Fa-f]{6}", str(acc)):
                probs.append("accent is not #rrggbb")
            order = st.get("provider_order")
            if isinstance(order, list):
                unknown = [str(x) for x in order if str(x) not in PROVIDER_IDS]
                if unknown:
                    probs.append("provider_order has unknown provider(s): " + ", ".join(unknown[:4]))
            for key in ("task_models", "ai_models", "model_picks", "tasks", "task_providers"):
                v = st.get(key)
                if isinstance(v, dict):
                    for task, pick in v.items():
                        pid = pick.get("provider") if isinstance(pick, dict) else pick
                        if isinstance(pid, str) and pid and pid not in PROVIDER_IDS and pid not in ("auto", "builtin", "built-in", "default"):
                            probs.append("%s.%s names an unknown provider (%s)" % (key, task, pid[:20]))
            r.add("cfg.settings", s, "settings.json", WARN if probs else PASS,
                  ("Readable, but: " + "; ".join(probs) + ".") if probs else "Valid JSON, %d settings." % len(st),
                  "Open Settings > AI and pick the provider again; the file is rewritten for you." if probs else "")
    else:
        r.add("cfg.settings", s, "settings.json", INFO, "No settings file yet: this is a fresh install (it starts in Offline mode).")
    # which provider can serve which job
    usable: Dict[str, bool] = {}
    for pid, _label, _keys, _host, _tools, _vis, local in PROVIDERS:
        if not local:
            usable[pid] = provider_has_key(f, pid)
    # Public keyless providers need no key. They are skipped while Offline only is on.
    offline_only = bool(st.get("offline")) or (ctx.env.get("MEWLITH_OFFLINE", "").lower() in ("1", "true", "yes", "on"))
    if not (f.settings_file and f.settings_file.is_file()):
        offline_only = True  # a fresh install starts in Offline mode
    if not offline_only:
        for pid in ("kilo", "ovh", "llm7", "aihorde"):
            usable[pid] = True
    usable["ollama"] = bool(f.configured.get("ollama_running") and f.hardware.get("ollama_models"))
    usable["local"] = bool(f.configured.get("builtin_ready") or f.configured.get("local_url") or f.configured.get("lmstudio_running"))
    f.configured.update({"p_" + k: v for k, v in usable.items()})
    jobs = [("chat", "Chat and writing", lambda p: True),
            ("agent", "Agent (tool use)", lambda p: p[4]),
            ("vision", "Reading pictures", lambda p: p[5]),
            ("director", "Video planning (shot lists, edits)", lambda p: True)]
    names = {p[0]: p[1] for p in PROVIDERS}
    for jid, jtitle, pred in jobs:
        cands = [p[0] for p in PROVIDERS if pred(p) and usable.get(p[0])]
        title = "AI for: " + jtitle
        if len(cands) >= 2:
            r.add("cfg.task." + jid, s, title, PASS, "%d options ready: %s (automatic failover)." % (len(cands), ", ".join(names[c] for c in cands[:5])))
        elif len(cands) == 1:
            r.add("cfg.task." + jid, s, title, WARN, "Only %s can do this, so there is no failover if it is busy or offline." % names[cands[0]],
                  "Add a second free provider key (Groq, Gemini and NVIDIA NIM have free tiers) or a local model in Settings > AI.")
        else:
            fix = ("Add a free key (for example GEMINI_API_KEY or GROQ_API_KEY in ~/.mewlith/.env) or download a built-in model in Settings > Offline AI."
                   if jid != "vision" else "Pictures need a cloud vision model: add GEMINI_API_KEY, GROQ_API_KEY or NVIDIA_API_KEY (all have free tiers).")
            r.add("cfg.task." + jid, s, title, FAIL, "Nothing is set up to do this job.", fix)
    if f.env_file:
        r.add("cfg.env", s, "Keys file (.env)", INFO, "%s holds %d setting(s); %d look like real keys (names only, values are never read out)." %
              (f.env_file, len(parse_dotenv(f.env_file)), sum(1 for v in f.env_file_keys.values() if v)))


# ---------------------------------------------------------------------------------------------- checks: network
def check_network(ctx: Ctx, f: Facts, r: Report) -> None:
    s = S_NET
    if not ctx.network:
        r.add("net.skipped", s, "Network checks", INFO, "Skipped because of --no-network.")
        return
    hosts: List[Tuple[str, str, bool, str]] = [("github.com", "GitHub (updates, downloads)", False, ""),
                                               ("huggingface.co", "Hugging Face (model downloads)", False, "")]
    for pid, label, _k, host, _t, _v, local in PROVIDERS:
        if not local and provider_has_key(f, pid):
            hosts.append((host, label + " (your provider)", True, pid))
    proxies = [k for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY") if ctx.env.get(k)]
    if proxies:
        r.add("net.proxy", s, "Proxy", INFO, "A proxy is set (%s); checks below go through it." % ", ".join(proxies))
    for host, label, mine, pid in hosts:
        t0 = time.time()
        try:
            code, hdr, _b = ctx.http("https://%s/" % host, method="HEAD", timeout=ctx.timeout + 2)
            ms = int((time.time() - t0) * 1000)
            if hdr.get("date") and (host == "github.com" or "server_date" not in f.hardware):
                f.hardware["server_date"] = hdr["date"]
            r.add("net." + (pid or host.split(".")[0]), s, label, PASS, "https://%s answered (HTTP %d, %d ms). No key was sent." % (host, code, ms))
        except OSError as e:
            r.add("net." + (pid or host.split(".")[0]), s, label, FAIL if mine else WARN,
                  "Could not reach https://%s (%s)." % (host, redact(str(e))[:80]),
                  "Check your internet, VPN, proxy or firewall; this provider will be skipped until it works." if mine else
                  "Needed only for updates and model downloads; Mewlith works offline without it.")


# ---------------------------------------------------------------------------------------------- checks: logs
ERROR_RE = re.compile(r"(?i)\b(traceback|exception|fatal|panic|error|failed|unable to|out of memory|cuda error|segmentation fault|"
                      r"access is denied|permission denied|no such file|address already in use|ssl:|certificate)\b")
NOISE_RE = re.compile(r"(?i)\b(0 errors?|errors?: 0|no errors?)\b")


def log_files(ctx: Ctx, f: Facts) -> List[Path]:
    assert f.data_dir is not None
    cands: List[Path] = []
    for d in (f.data_dir / "logs",):
        if d.is_dir():
            cands += sorted(d.glob("*.log")) + sorted(d.glob("*.txt"))
    cands.append(f.data_dir / "routines.log")
    e, h = ctx.env, ctx.home
    app_dirs: List[Path] = []
    if ctx.os == "windows":
        local = Path(e.get("LOCALAPPDATA") or h / "AppData" / "Local")
        app_dirs = [local / "com.ymmiah.mewlith" / "logs", local / "Packages" / MSIX_PFN / "LocalCache" / "Local" / "com.ymmiah.mewlith" / "logs"]
    elif ctx.os == "macos":
        app_dirs = [h / "Library" / "Logs" / "com.ymmiah.mewlith"]
    else:
        app_dirs = [Path(e.get("XDG_DATA_HOME") or h / ".local" / "share") / "com.ymmiah.mewlith" / "logs"]
    for d in app_dirs:
        if d.is_dir():
            cands += sorted(d.glob("*.log"))
    seen, out = set(), []
    for p in cands:
        if p.is_file() and str(p) not in seen:
            seen.add(str(p))
            out.append(p)
    out.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return out[:8]


def check_logs(ctx: Ctx, f: Facts, r: Report) -> None:
    s = S_LOGS
    n = int(getattr(ctx.args, "log_lines", 300) or 300)
    files = log_files(ctx, f)
    f.logs = files
    if not files:
        r.add("logs.none", s, "Log files", INFO, "No log files yet (they appear after Mewlith has run and had something to say).")
        return
    now = time.time()
    for p in files:
        lines = tail_lines(p, n)
        hits = [ln for ln in lines if ERROR_RE.search(ln) and not NOISE_RE.search(ln)]
        age_d = (now - p.stat().st_mtime) / 86400.0
        recent = age_d <= 7
        big = p.stat().st_size > 500 * 1024 * 1024
        title = "Log: %s" % p.name
        sample = "; ".join(redact(h.strip())[:170] for h in hits[-3:])
        if hits and recent:
            r.add("logs." + re.sub(r"\W+", "_", p.name), s, title, WARN,
                  "%d error-like line(s) in the last %d lines (file changed %.1f days ago). Latest: %s" % (len(hits), n, age_d, sample),
                  _log_fix(hits))
        elif big:
            r.add("logs." + re.sub(r"\W+", "_", p.name), s, title, WARN, "The log is %s." % human_bytes(p.stat().st_size),
                  "Close Mewlith and delete or archive this log file; it is only a record.")
        else:
            r.add("logs." + re.sub(r"\W+", "_", p.name), s, title, PASS,
                  "No errors in the last %d lines%s." % (min(n, len(lines)), " (old errors exist, last change %.0f days ago)" % age_d if hits else ""))


def _log_fix(hits: List[str]) -> str:
    text = " ".join(hits[-6:]).lower()
    if "out of memory" in text or "cuda error" in text:
        return "The GPU or RAM ran out: pick a smaller model or lower the video resolution, and close other GPU programs."
    if "address already in use" in text:
        return "Another program holds the port. Quit the old Mewlith (Task Manager > python.exe) and start again."
    if "permission denied" in text or "access is denied" in text:
        return "A folder is locked. Close programs using Mewlith's files, and make sure the data folder is writable."
    if "certificate" in text or "ssl" in text:
        return "A secure connection failed: check the PC clock and time zone, antivirus HTTPS scanning, or a company proxy."
    if "no such file" in text:
        return "A file Mewlith expected is missing. Reinstall the engine, or re-download the model named in the log."
    return "Read the lines above in the log file; if they repeat, share the Doctor report (--json) when you ask for help."


# ---------------------------------------------------------------------------------------------- checks: hardware
def total_ram(ctx: Ctx) -> Tuple[int, int]:
    """(total bytes, available bytes); 0 if unknown."""
    try:
        if ctx.os == "linux":
            kv = {}
            for line in read_text(Path("/proc/meminfo"), 100000).splitlines():
                k, _, v = line.partition(":")
                kv[k] = int(v.split()[0]) * 1024 if v.split() else 0
            return kv.get("MemTotal", 0), kv.get("MemAvailable", kv.get("MemFree", 0))
        if ctx.os == "macos":
            rc, out = ctx.run(["sysctl", "-n", "hw.memsize"], 5)
            total = int(out.strip()) if rc == 0 and out.strip().isdigit() else 0
            rc, vm = ctx.run(["vm_stat"], 5)
            pm = re.search(r"page size of (\d+)", vm)
            page = int(pm.group(1)) if pm else 4096
            free = 0
            for k in ("Pages free", "Pages inactive", "Pages speculative"):
                km = re.search(r"%s:\s+(\d+)" % k, vm)
                if km:
                    free += int(km.group(1))
            free *= page
            return total, free
        import ctypes

        class MEMSTAT(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong), ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MEMSTAT()
        m.dwLength = ctypes.sizeof(MEMSTAT)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))  # type: ignore[attr-defined]
        return int(m.ullTotalPhys), int(m.ullAvailPhys)
    except (OSError, ValueError, AttributeError, ImportError):
        return 0, 0


def detect_gpus(ctx: Ctx) -> List[Dict[str, Any]]:
    """[{vendor, name, vram_mb, driver, driver_date}] using only read-only tools."""
    gpus: List[Dict[str, Any]] = []
    smi = ctx.which("nvidia-smi", ["C:\\Windows\\System32\\nvidia-smi.exe", "C:\\Program Files\\NVIDIA Corporation\\NVSMI\\nvidia-smi.exe"])
    if smi:
        rc, out = ctx.run([smi, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"], 15)
        if rc == 0:
            for line in out.strip().splitlines():
                parts = [x.strip() for x in line.split(",")]
                if len(parts) >= 3 and parts[1].replace(".", "").isdigit():
                    gpus.append({"vendor": "NVIDIA", "name": parts[0], "vram_mb": int(float(parts[1])), "driver": parts[2], "driver_date": ""})
    if ctx.os == "windows":
        rc, out = ctx.powershell("Get-CimInstance Win32_VideoController | Select-Object Name,AdapterCompatibility,DriverVersion,DriverDate,AdapterRAM | ConvertTo-Json -Compress", 25)
        try:
            j = json.loads(out) if rc == 0 and out.strip() else []
        except ValueError:
            j = []
        for g in ([j] if isinstance(j, dict) else j):
            name = str(g.get("Name") or "")
            if any(x["name"] == name for x in gpus):
                for x in gpus:
                    if x["name"] == name:
                        x["driver_date"] = _wmi_date(str(g.get("DriverDate") or ""))
                continue
            if re.search(r"(?i)microsoft basic|remote|virtual", name):
                continue
            vendor = str(g.get("AdapterCompatibility") or "").split()[0] if g.get("AdapterCompatibility") else "unknown"
            ram = g.get("AdapterRAM")
            gpus.append({"vendor": vendor, "name": name, "vram_mb": int(ram / 1048576) if isinstance(ram, int) and ram > 0 else 0,
                         "driver": str(g.get("DriverVersion") or ""), "driver_date": _wmi_date(str(g.get("DriverDate") or "")), "vram_capped": True})
    elif ctx.os == "macos":
        rc, out = ctx.run(["system_profiler", "SPDisplaysDataType", "-json"], 25)
        try:
            for g in json.loads(out).get("SPDisplaysDataType", []):
                gpus.append({"vendor": str(g.get("spdisplays_vendor", "")).replace("sppci_vendor_", "").title() or "Apple",
                             "name": str(g.get("sppci_model", "")), "vram_mb": 0, "driver": "macOS built-in", "driver_date": "",
                             "unified": "Apple" in str(g.get("sppci_model", "")) or "apple" in str(g.get("spdisplays_vendor", "")).lower()})
        except ValueError:
            pass
    else:
        for card in sorted(Path("/sys/class/drm").glob("card[0-9]")) if Path("/sys/class/drm").is_dir() else []:
            vend = read_text(card / "device" / "vendor", 100).strip()
            name = {"0x10de": "NVIDIA", "0x1002": "AMD", "0x8086": "Intel"}.get(vend) or ""
            if not name or any(g["vendor"] == name and name == "NVIDIA" for g in gpus):
                continue
            vram = read_text(card / "device" / "mem_info_vram_total", 100).strip()
            drv = os.path.basename(os.path.realpath(str(card / "device" / "driver"))) if (card / "device" / "driver").exists() else ""
            gpus.append({"vendor": name, "name": name + " GPU", "vram_mb": int(vram) // 1048576 if vram.isdigit() else 0, "driver": drv, "driver_date": ""})
    return gpus


def _wmi_date(s: str) -> str:
    m = re.match(r"(\d{4})(\d{2})(\d{2})", s)
    if m:
        return "%s-%s-%s" % m.groups()
    m = re.search(r"/Date\((\d+)\)/", s)
    if m:
        return _dt.datetime.utcfromtimestamp(int(m.group(1)) / 1000.0).strftime("%Y-%m-%d")
    return s[:10] if re.match(r"\d{4}-\d{2}-\d{2}", s) else ""


def check_hardware(ctx: Ctx, f: Facts, r: Report) -> None:
    s = S_HW
    total, avail = total_ram(ctx)
    f.hardware["ram_total"] = total
    if total:
        gb = total / 1024.0 ** 3
        st = PASS if gb >= 15 else (WARN if gb >= 7.5 else FAIL)
        r.add("hw.ram", s, "Memory (RAM)", st, "%.1f GB total, %.1f GB free right now." % (gb, avail / 1024.0 ** 3),
              "" if st == PASS else "Local AI and video editing want 16 GB. With less, use small models (4B) and close other apps.")
    else:
        r.add("hw.ram", s, "Memory (RAM)", INFO, "Could not read the amount of RAM.")
    # CPU
    r.add("hw.cpu", s, "Processor", INFO, "%s, %s logical cores, %s." % (platform.machine() or "?", os.cpu_count() or "?", platform.processor() or "unknown model"))
    # disk
    assert f.data_dir is not None
    probe = f.data_dir
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        du = shutil.disk_usage(str(probe))
        gb = du.free / 1024.0 ** 3
        st = PASS if gb >= 20 else (WARN if gb >= 5 else FAIL)
        r.add("hw.disk", s, "Free disk space", st, "%.1f GB free of %.0f GB on the drive that holds %s." % (gb, du.total / 1024.0 ** 3, probe),
              "" if st == PASS else "Models are big (a video model is 10-25 GB). Free up space or move the data folder with MEWLITH_DATA_DIR.")
    except OSError:
        r.add("hw.disk", s, "Free disk space", INFO, "Could not read the disk size.")
    # GPU
    gpus = detect_gpus(ctx)
    f.hardware["gpus"] = gpus
    if not gpus:
        r.add("hw.gpu", s, "Graphics card (GPU)", WARN, "No GPU was detected (or its tools are not installed).",
              "Mewlith still works on the CPU: small local models and Ken Burns zoom for video. An NVIDIA GPU with 6+ GB unlocks AI video clips.")
        return
    best = max(gpus, key=lambda g: g.get("vram_mb", 0))
    desc = "; ".join("%s %s, %s, driver %s%s" % (g["vendor"], g["name"], ("%.1f GB VRAM" % (g["vram_mb"] / 1024.0)) if g.get("vram_mb") else
                                                 ("unified memory" if g.get("unified") else "VRAM unknown"),
                                                 g["driver"] or "?", " (%s)" % g["driver_date"] if g.get("driver_date") else "") for g in gpus[:3])
    vram = best.get("vram_mb", 0)
    if best.get("vram_capped") and vram >= 4000:
        desc += " (Windows reports at most 4 GB through this method; install NVIDIA drivers so nvidia-smi can show the true amount)"
    nvidia = best["vendor"].upper().startswith("NVIDIA")
    if nvidia and vram and vram < 6000:
        r.add("hw.gpu", s, "Graphics card (GPU)", WARN, desc + ". Under 6 GB: AI video clips are off; shots use a slow zoom instead.",
              "A GPU with 8 GB or more runs Wan video clips and larger local models.")
    elif not nvidia and not best.get("unified"):
        r.add("hw.gpu", s, "Graphics card (GPU)", INFO, desc + ". Local text models can use it through Vulkan; AI video clips need NVIDIA CUDA.")
    else:
        r.add("hw.gpu", s, "Graphics card (GPU)", PASS, desc + ".")


# ---------------------------------------------------------------------------------------------- checks: system settings
WIN11_SUPPORTED_BUILD = 26100       # 24H2; 23H2 Home/Pro stopped getting updates in Nov 2025
EOL_PYTHON = {(3, 8): "2024-10-07", (3, 9): "2025-10-31", (3, 10): "2026-10-31", (3, 11): "2027-10-31",
              (3, 12): "2028-10-31", (3, 13): "2029-10-31", (3, 14): "2030-10-31"}


def _today() -> _dt.date:
    return _dt.date.today()


def _days_since(date_s: str) -> Optional[int]:
    try:
        return (_today() - _dt.datetime.strptime(date_s[:10], "%Y-%m-%d").date()).days
    except ValueError:
        return None


def check_system(ctx: Ctx, f: Facts, r: Report) -> None:
    s = S_SYS
    ram = f.hardware.get("ram_total") or 0
    # -- OS version and build
    if ctx.os == "windows":
        ver = platform.version()
        build = int(ver.split(".")[-1]) if ver.split(".")[-1].isdigit() else 0
        name = "Windows 11" if build >= 22000 else "Windows 10"
        if 0 < build < 17763:
            r.add("sys.os", s, "Operating system", FAIL, "%s build %d is older than Windows 10 1809, which Mewlith needs." % (name, build),
                  "Update Windows: Settings > Windows Update.", command="start ms-settings:windowsupdate")
        elif name == "Windows 10":
            r.add("sys.os", s, "Operating system", WARN, "%s build %d. Windows 10 stopped getting free security updates on 14 Oct 2025." % (name, build),
                  "Upgrade to Windows 11 if your PC supports it (Settings > Windows Update), or enrol in Extended Security Updates.", command="start ms-settings:windowsupdate")
        elif 0 < build < WIN11_SUPPORTED_BUILD:
            r.add("sys.os", s, "Operating system", WARN, "%s build %d is an older release that no longer gets security fixes." % (name, build),
                  "Install the latest Windows 11 feature update: Settings > Windows Update.", command="start ms-settings:windowsupdate")
        else:
            r.add("sys.os", s, "Operating system", PASS, "%s build %d (%s)." % (name, build, platform.machine()))
    elif ctx.os == "macos":
        ver = platform.mac_ver()[0] or ""
        major = int(ver.split(".")[0]) if ver.split(".")[0].isdigit() else 0
        if 0 < major < 15:
            r.add("sys.os", s, "Operating system", WARN, "macOS %s is older than the three releases Apple still patches." % ver,
                  "Update macOS: System Settings > General > Software Update.", command="open x-apple.systempreferences:com.apple.Software-Update-Settings.extension")
        else:
            r.add("sys.os", s, "Operating system", PASS, "macOS %s on %s." % (ver, platform.machine()))
    else:
        osr = {}
        for line in read_text(Path("/etc/os-release"), 20000).splitlines():
            k, _, v = line.partition("=")
            osr[k] = v.strip().strip('"')
        eol = {"ubuntu": {"16.04", "18.04", "20.04"}, "debian": {"9", "10", "11"}}
        if osr.get("VERSION_ID", "") in eol.get(osr.get("ID", ""), set()):
            r.add("sys.os", s, "Operating system", WARN, "%s is past its standard support." % osr.get("PRETTY_NAME"),
                  "Upgrade to a supported release of your distribution.")
        else:
            r.add("sys.os", s, "Operating system", PASS, "%s, kernel %s (%s)." % (osr.get("PRETTY_NAME", "Linux"), platform.release(), platform.machine()))
    # -- pending updates (offline reads only unless --check-updates)
    online = bool(getattr(ctx.args, "check_updates", False))
    if ctx.os == "windows":
        script = ("$o=[ordered]@{};"
                  "$o.rebootRequired=(Test-Path 'HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\WindowsUpdate\\Auto Update\\RebootRequired');"
                  "$o.rebootPending=(Test-Path 'HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Component Based Servicing\\RebootPending');"
                  "$h=Get-HotFix -ErrorAction SilentlyContinue|Where-Object InstalledOn|Sort-Object InstalledOn -Descending|Select-Object -First 1;"
                  "if($h){$o.lastHotfix=$h.InstalledOn.ToString('yyyy-MM-dd')};")
        if online:
            script += ("try{$o.pending=(New-Object -ComObject Microsoft.Update.Session).CreateUpdateSearcher().Search('IsInstalled=0 and IsHidden=0').Updates.Count}catch{};")
        script += "$o|ConvertTo-Json -Compress"
        rc, out = ctx.powershell(script, 90 if online else 40)
        try:
            j = json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            j = {}
        if not j:
            r.add("sys.updates", s, "Pending Windows updates", INFO, "Could not read update state without admin rights.", "Check manually: Settings > Windows Update.",
                  command="start ms-settings:windowsupdate")
        else:
            age = _days_since(str(j.get("lastHotfix") or ""))
            notes = []
            st = PASS
            if j.get("rebootRequired") or j.get("rebootPending"):
                notes.append("a restart is waiting to finish an update")
                st = WARN
            if age is not None and age > 90:
                notes.append("the last update was installed %d days ago" % age)
                st = WARN
            if online and isinstance(j.get("pending"), int) and j["pending"] > 0:
                notes.append("%d update(s) are waiting" % j["pending"])
                st = WARN
            r.add("sys.updates", s, "Pending Windows updates", st, ("; ".join(notes) + ".").capitalize() if notes else
                  "No restart pending%s%s." % (", last update installed %d days ago" % age if age is not None else "",
                                              "" if online else " (add --check-updates to also ask Windows Update what is waiting)"),
                  "Restart and run Windows Update." if st != PASS else "", command="start ms-settings:windowsupdate" if st != PASS else "")
    elif ctx.os == "macos":
        rc, out = ctx.run(["defaults", "read", "/Library/Preferences/com.apple.SoftwareUpdate"], 10)
        recs = len(re.findall(r'"?Display Name"?\s*=', out)) if out else 0
        last = re.search(r'LastSuccessfulDate\s*=\s*"?([0-9\-]{10})', out)
        if online:
            rc2, out2 = ctx.run(["softwareupdate", "-l"], 90)
            recs = len(re.findall(r"^\s*\*\s+Label:", out2, re.M)) or recs
        age = _days_since(last.group(1)) if last else None
        st = WARN if recs or (age is not None and age > 60) else PASS
        r.add("sys.updates", s, "Pending macOS updates", st,
              ("%d update(s) available" % recs if recs else "No updates listed by the last check") + (", last check %d days ago" % age if age is not None else "") + ".",
              "Install them: System Settings > General > Software Update." if st != PASS else "",
              command="softwareupdate -l" if st != PASS else "")
    else:
        notes = []
        if Path("/var/run/reboot-required").exists():
            notes.append("a restart is needed to finish updates")
        text = read_text(Path("/var/lib/update-notifier/updates-available"), 4000)
        m = re.search(r"(\d+) updates? can be applied", text)
        if m and int(m.group(1)):
            notes.append("%s update(s) can be applied" % m.group(1))
        if notes:
            r.add("sys.updates", s, "Pending system updates", WARN, "; ".join(notes).capitalize() + ".", "Update your system.",
                  command="sudo apt update && sudo apt upgrade" if shutil.which("apt") else "sudo dnf upgrade" if shutil.which("dnf") else "")
        else:
            r.add("sys.updates", s, "Pending system updates", PASS, "Nothing pending that the system reports without admin rights.")
    # -- power plan / battery saver
    if ctx.os == "windows":
        rc, out = ctx.run(["powercfg", "/getactivescheme"], 10)
        m = re.search(r"\(([^)]+)\)\s*$", out.strip())
        plan = m.group(1) if m else ""
        rc2, o2 = ctx.powershell("$b=Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue;if($b){'battery '+$b.BatteryStatus+' '+$b.EstimatedChargeRemaining}else{'desktop'}", 15)
        on_batt = o2.strip().startswith("battery 1")
        if plan and re.search(r"(?i)saver", plan):
            r.add("sys.power", s, "Power plan", WARN, "Active plan: %s. This throttles the CPU and GPU, so local AI and video renders run slowly." % plan,
                  "Switch to Balanced or Best performance (Settings > System > Power), at least while rendering.",
                  command="powercfg /setactive 381b4222-f694-41f0-9685-ff5bb260df2e")
        else:
            r.add("sys.power", s, "Power plan", PASS, "Active plan: %s%s." % (plan or "unknown", " (running on battery)" if on_batt else ""))
    elif ctx.os == "macos":
        rc, out = ctx.run(["pmset", "-g"], 10)
        low = re.search(r"lowpowermode\s+1", out) is not None
        rc, b = ctx.run(["pmset", "-g", "batt"], 10)
        r.add("sys.power", s, "Power mode", WARN if low else PASS,
              "Low Power Mode is on, which slows long renders and local AI." if low else "Low Power Mode is off%s." % (" (on battery)" if "Battery Power" in b else ""),
              "Turn it off: System Settings > Battery > Low Power Mode > Never." if low else "")
    else:
        rc, out = ctx.run(["powerprofilesctl", "get"], 10)
        prof = out.strip() if rc == 0 else ""
        if prof == "power-saver":
            r.add("sys.power", s, "Power profile", WARN, "Power profile is power-saver: CPU and GPU are throttled.", "Switch to balanced:",
                  command="powerprofilesctl set balanced")
        else:
            r.add("sys.power", s, "Power profile", PASS if prof else INFO, ("Power profile: %s." % prof) if prof else "No power-profiles daemon; nothing throttles the CPU that Mewlith can see.")
    # -- GPU driver version and age
    g = [x for x in f.hardware.get("gpus", []) if x.get("driver")]
    if g:
        x = max(g, key=lambda y: y.get("vram_mb", 0))
        age = _days_since(x.get("driver_date", "")) if x.get("driver_date") else None
        dnotes: List[str] = []
        fix = ""
        cmd = ""
        if x["vendor"].upper().startswith("NVIDIA"):
            mj = re.match(r"(\d+)", x["driver"])
            major = int(mj.group(1)) if mj else 0
            rtx50 = re.search(r"RTX\s*50\d\d", x["name"]) is not None
            if rtx50 and 0 < major < 570:
                dnotes.append("RTX 50-series needs driver 570 or newer for CUDA 12.8 (video clips will fail)")
            elif 0 < major < 535:
                dnotes.append("driver %d is too old for current CUDA 12 builds" % major)
            fix = "Install the newest driver from the NVIDIA App or https://www.nvidia.com/drivers."
            cmd = "winget install Nvidia.NvidiaApp" if ctx.os == "windows" else ""
        if age is not None and age > 730:
            dnotes.append("the driver is %.1f years old" % (age / 365.0))
            fix = fix or "Update the graphics driver from your GPU maker or Windows Update."
        r.add("sys.gpudriver", s, "Graphics driver", WARN if dnotes else PASS,
              "%s %s: driver %s%s%s." % (x["vendor"], x["name"], x["driver"], (", dated %s" % x["driver_date"]) if x.get("driver_date") else "",
                                         ("; " + "; ".join(dnotes)) if dnotes else ""), fix if dnotes else "", command=cmd if dnotes else "")
    # -- pagefile / swap
    if ctx.os == "windows":
        rc, out = ctx.powershell("$p=Get-CimInstance Win32_PageFileUsage|Measure-Object AllocatedBaseSize -Sum;"
                                 "$c=Get-CimInstance Win32_ComputerSystem;"
                                 "@{count=$p.Count;mb=$p.Sum;auto=$c.AutomaticManagedPagefile}|ConvertTo-Json -Compress", 20)
        try:
            j = json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            j = {}
        if j:
            mb = int(j.get("mb") or 0)
            if not j.get("count") and not j.get("auto"):
                r.add("sys.pagefile", s, "Virtual memory (pagefile)", WARN, "No pagefile: big models or video renders can crash when RAM runs out.",
                      "Turn on automatic management: Advanced system settings > Performance > Advanced > Virtual memory.", command="SystemPropertiesPerformance.exe")
            elif mb and mb < 4096 and ram and ram < 17 * 1024 ** 3 and not j.get("auto"):
                r.add("sys.pagefile", s, "Virtual memory (pagefile)", WARN, "Pagefile is only %d MB with %.0f GB of RAM." % (mb, ram / 1024.0 ** 3),
                      "Let Windows manage it automatically.", command="SystemPropertiesPerformance.exe")
            else:
                r.add("sys.pagefile", s, "Virtual memory (pagefile)", PASS, "%s%s." % ("Automatically managed" if j.get("auto") else "Fixed size", ", %d MB allocated" % mb if mb else ""))
    elif ctx.os == "macos":
        rc, out = ctx.run(["sysctl", "vm.swapusage"], 5)
        r.add("sys.pagefile", s, "Swap", PASS, (out.strip() or "macOS manages swap automatically.")[:120])
    else:
        swap = 0
        for line in read_text(Path("/proc/meminfo"), 100000).splitlines():
            if line.startswith("SwapTotal:"):
                swap = int(line.split()[1]) * 1024
        if swap == 0 and ram and ram < 17 * 1024 ** 3:
            r.add("sys.pagefile", s, "Swap", WARN, "No swap with %.0f GB of RAM: the kernel may kill Mewlith when a model does not fit." % (ram / 1024.0 ** 3),
                  "Add a swap file (needs admin).", command="sudo fallocate -l 8G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile")
        else:
            r.add("sys.pagefile", s, "Swap", PASS, "%s of swap." % human_bytes(swap))
    # -- Windows-only: long paths, WebView2, default browser
    if ctx.os == "windows":
        lp = ctx.reg(r"HKLM\SYSTEM\CurrentControlSet\Control\FileSystem", "LongPathsEnabled")
        if lp == 1:
            r.add("sys.longpaths", s, "Long file paths", PASS, "Long path support is on.")
        else:
            r.add("sys.longpaths", s, "Long file paths", WARN, "Windows still limits paths to 260 characters; deep model and project folders can fail to unpack.",
                  "Turn it on once from an administrator PowerShell, then restart:",
                  command='New-ItemProperty -Path "HKLM:\\SYSTEM\\CurrentControlSet\\Control\\FileSystem" -Name LongPathsEnabled -Value 1 -PropertyType DWORD -Force')
        wv = None
        for key in (r"HKLM\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
                    r"HKLM\SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
                    r"HKCU\Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"):
            wv = ctx.reg(key, "pv")
            if wv:
                break
        if wv:
            r.add("sys.webview2", s, "WebView2 runtime (the Mewlith window)", PASS, "Microsoft Edge WebView2 %s is installed." % wv)
        else:
            r.add("sys.webview2", s, "WebView2 runtime (the Mewlith window)", FAIL if any(i["type"].startswith(("Microsoft", "Windows installer")) for i in f.installs) else WARN,
                  "WebView2 was not found; the Mewlith desktop window cannot open without it (the browser version still works).",
                  "Install the free runtime from Microsoft.", command="winget install Microsoft.EdgeWebView2Runtime")
        prog = ctx.reg(r"HKCU\Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice", "ProgId")
        names = {"ChromeHTML": "Google Chrome", "MSEdgeHTM": "Microsoft Edge", "FirefoxURL": "Firefox", "BraveHTML": "Brave", "OperaStable": "Opera", "VivaldiHTM": "Vivaldi"}
        label = next((v for k, v in names.items() if prog and str(prog).startswith(k)), str(prog) if prog else "not set")
        r.add("sys.browser", s, "Default browser", PASS if prog else INFO, "%s. Mewlith's browser version opens here; any modern browser works." % label)
    else:
        if ctx.os == "linux":
            rc, out = ctx.run(["xdg-settings", "get", "default-web-browser"], 8)
            r.add("sys.browser", s, "Default browser", PASS if out.strip() and rc == 0 else INFO, ("%s." % out.strip()) if rc == 0 and out.strip() else "No default browser configured; open the link Mewlith prints yourself.")
        else:
            r.add("sys.browser", s, "Default browser", INFO, "macOS uses your default browser for the web version.")
    # -- locale
    loc = ""
    if ctx.os == "windows":
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(85)
            ctypes.windll.kernel32.GetUserDefaultLocaleName(buf, 85)  # type: ignore[attr-defined]
            loc = buf.value
        except (OSError, AttributeError, ImportError):
            loc = ""
        utf8 = str(ctx.reg(r"HKLM\SYSTEM\CurrentControlSet\Control\Nls\CodePage", "ACP")) == "65001"
        r.add("sys.locale", s, "Language and region", PASS if loc else INFO,
              "Region/language: %s. Mewlith handles any language; the Windows 'Beta: UTF-8' option is %s." % (loc or "unknown", "on" if utf8 else "off (fine; only needed for old non-Unicode tools)"))
    else:
        if ctx.os == "macos":
            rc, out = ctx.run(["defaults", "read", "-g", "AppleLocale"], 8)
            loc = out.strip() if rc == 0 else ""
        else:
            loc = ctx.env.get("LC_ALL") or ctx.env.get("LANG") or ""
        bad = ctx.os == "linux" and (not loc or loc in ("C", "POSIX") or ("." in loc and "utf" not in loc.lower()))
        r.add("sys.locale", s, "Language and region", WARN if bad else PASS,
              ("Locale is '%s': non-English file names and captions may break." % (loc or "unset")) if bad else "Locale: %s." % (loc or "unknown"),
              "Use a UTF-8 locale." if bad else "", command='export LANG=en_GB.UTF-8' if bad else "")
    # -- time zone and clock
    tz = ""
    if ctx.os == "windows":
        rc, out = ctx.run(["tzutil", "/g"], 8)
        tz = out.strip() if rc == 0 else ""
    elif ctx.os == "linux":
        rc, out = ctx.run(["timedatectl", "show", "-p", "Timezone", "-p", "NTPSynchronized"], 8)
        mt, mn = re.search(r"Timezone=(.+)", out), re.search(r"NTPSynchronized=(\w+)", out)
        tz = (mt.group(1).strip() if mt else "") or ""
        if mn and mn.group(1) == "no":
            r.add("sys.ntp", s, "Clock synchronisation", WARN, "The system clock is not synchronised with a time server.", "Turn automatic time on:",
                  command="sudo timedatectl set-ntp true")
        elif mn:
            r.add("sys.ntp", s, "Clock synchronisation", PASS, "The clock is synchronised with a time server.")
    else:
        try:
            tz = os.path.realpath("/etc/localtime").split("zoneinfo/")[-1]
        except OSError:
            tz = ""
    if not tz:
        tz = time.tzname[0]
    skew = None
    sd = f.hardware.get("server_date")
    if sd:
        try:
            from email.utils import parsedate_to_datetime
            dt = parsedate_to_datetime(sd)
            skew = abs((_dt.datetime.now(_dt.timezone.utc) - dt).total_seconds())
        except (TypeError, ValueError):
            skew = None
    tzinfo = "Time zone: %s (UTC%s)." % (tz, time.strftime("%z"))
    if skew is None:
        r.add("sys.time", s, "Time zone and clock", INFO, tzinfo + " Clock accuracy was not checked (needs network).")
    elif skew > 300:
        r.add("sys.time", s, "Time zone and clock", FAIL, "%s The clock is %d minutes off real time; secure connections and sign-in will fail." % (tzinfo, skew // 60),
              "Turn on automatic time and time zone (Settings > Time & language), then sync now (the command needs an administrator PowerShell on Windows).",
              command=_os_pick(ctx, "w32tm /resync", "sudo sntp -sS time.apple.com", "sudo timedatectl set-ntp true"))
    elif skew > 60:
        r.add("sys.time", s, "Time zone and clock", WARN, "%s The clock is %d seconds off." % (tzinfo, skew), "Turn on automatic time and sync now.",
              command=_os_pick(ctx, "w32tm /resync", "sudo sntp -sS time.apple.com", "sudo timedatectl set-ntp true"))
    else:
        r.add("sys.time", s, "Time zone and clock", PASS, tzinfo + " Clock is within %d s of real time." % max(1, int(skew)))
    if ctx.os == "windows":
        rc, out = ctx.run(["w32tm", "/query", "/status"], 12)
        src = re.search(r"Source:\s*(.+)", out)
        if rc == 0 and src:
            r.add("sys.ntp", s, "Clock synchronisation", PASS if "Local CMOS" not in src.group(1) and "Free-running" not in src.group(1) else WARN,
                  "Time source: %s." % src.group(1).strip(), "Sync with the internet time server." if "Local CMOS" in src.group(1) or "Free-running" in src.group(1) else "",
                  command="w32tm /resync" if "Local CMOS" in src.group(1) or "Free-running" in src.group(1) else "")
        else:
            r.add("sys.ntp", s, "Clock synchronisation", INFO, "The Windows Time service did not answer (not running or no admin rights to query).")


# ---------------------------------------------------------------------------------------------- checks: security
def sec(r: Report, id: str, title: str, severity: str, ok: bool, detail_ok: str, detail_bad: str, fix: str = "", command: str = "") -> None:
    """One security row: PASS when ok, otherwise WARN (medium, low) or FAIL (high, critical) with the severity shown."""
    if ok:
        r.add(id, S_SEC, title, PASS, detail_ok)
    else:
        r.add(id, S_SEC, title, FAIL if severity in ("critical", "high") else WARN, detail_bad, fix, command, severity)


def _secret_keys_in(obj: Any, path: str = "") -> List[str]:
    """Names (never values) of settings that hold something that looks like a real secret."""
    found: List[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            here = "%s.%s" % (path, k) if path else str(k)
            if isinstance(v, str) and re.search(r"(?i)(key|token|secret|passw)", str(k)) and real_value(v) and len(v) >= 8:
                found.append(here)
            else:
                found += _secret_keys_in(v, here)
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:50]):
            found += _secret_keys_in(v, "%s[%d]" % (path, i))
    return found


def _file_exposed(ctx: Ctx, p: Path) -> str:
    """'' if only the owner can read it, else a plain-English description of who else can. Read-only."""
    if ctx.os == "windows":
        rc, out = ctx.run(["icacls", str(p)], 10)
        m = re.findall(r"(?im)^\s*(?:.*?\s)?((?:Everyone|BUILTIN\\Users|NT AUTHORITY\\Authenticated Users|BUILTIN\\Guests)):\(([^)]*)\)", out)
        bad = [who for who, perm in m if re.search(r"R|F|M", perm)]
        return "readable by " + ", ".join(sorted(set(bad))) if bad else ""
    try:
        mode = p.stat().st_mode & 0o777
    except OSError:
        return ""
    if mode & 0o004:
        return "readable by every user on this computer (mode %o)" % mode
    if mode & 0o040:
        return "readable by the owner's group (mode %o)" % mode
    return ""


def _firewall_allow_rules(ctx: Ctx, ports: Sequence[int]) -> List[str]:
    if ctx.os != "windows":
        return []
    pat = "|".join(str(p) for p in ports)
    rc, out = ctx.powershell("Get-NetFirewallRule -Enabled True -Direction Inbound -Action Allow -ErrorAction SilentlyContinue|"
                             "ForEach-Object{$pf=$_|Get-NetFirewallPortFilter;if($pf.LocalPort -match '^(%s)$'){$_.DisplayName+' ['+$_.Profile+'] port '+$pf.LocalPort}}" % pat, 45)
    return [ln.strip() for ln in out.splitlines() if ln.strip() and rc == 0][:5]


def check_security(ctx: Ctx, f: Facts, r: Report) -> None:
    assert f.data_dir is not None
    st = f.settings
    # 1. network exposure: is anything reachable from the LAN / bound to 0.0.0.0 ?
    ips = ctx.local_ips()
    watched = [(f.port, "Mewlith server", True), (11434, "Ollama", False), (1234, "LM Studio", False), (8080, "llama.cpp server", False)]
    exposed: List[Tuple[str, int, str, bool]] = []
    listening: List[str] = []
    for port, name, is_mew in watched:
        if not ctx.tcp("127.0.0.1", port, 0.6):
            continue
        listening.append("%s:%d" % (name, port))
        for ip in ips:
            if ctx.tcp(ip, port, 0.8):
                exposed.append((name, port, ip, is_mew))
                break
    mew_exp = [e for e in exposed if e[3]]
    other_exp = [e for e in exposed if not e[3]]
    if mew_exp:
        name, port, ip, _ = mew_exp[0]
        code = 0
        try:
            code, _h, _b = ctx.http("http://%s:%d/api/status" % (ip, port), timeout=3)
        except OSError:
            pass
        if code == 200:
            sec(r, "sec.exposure", "Mewlith server visible on the network", "critical", False, "",
                "The Mewlith server answers other devices at %s:%d and /api/status needs no sign-in." % (ip, port),
                "Stop it now and restart bound to this computer only: `mewlith serve` (default host 127.0.0.1). Never use --host 0.0.0.0 without MEWLITH_API_TOKEN.",
                "mewlith serve --host 127.0.0.1")
        else:
            sec(r, "sec.exposure", "Mewlith server visible on the network", "high", False, "",
                "The Mewlith server is bound to all network interfaces (reachable at %s:%d from other devices; it refuses them with HTTP %s without a token)." % (ip, port, code or "?"),
                "Restart it on this computer only unless you really share it.", "mewlith serve --host 127.0.0.1")
    elif f.server_up:
        sec(r, "sec.exposure", "Mewlith server visible on the network", "high", True,
            "Port %d answers only on 127.0.0.1 (tried %s)." % (f.port, ", ".join(ips) or "no LAN address found"), "", "")
    else:
        r.add("sec.exposure", S_SEC, "Mewlith server visible on the network", INFO, "Mewlith is not running, so exposure could not be tested. Run the Doctor again while it is open.")
    for name, port, ip, _ in other_exp:
        sec(r, "sec.exposure." + str(port), name + " visible on the network", "high", False, "",
            "%s on port %d is reachable from other devices at %s. It has no sign-in, so anyone on the network can use your models and GPU." % (name, port, ip),
            "Bind it to localhost only (%s)." % {"Ollama": "set OLLAMA_HOST=127.0.0.1", "LM Studio": "turn off Serve on Local Network", "llama.cpp server": "start with --host 127.0.0.1"}[name],
            "OLLAMA_HOST=127.0.0.1" if name == "Ollama" else "")
    rules = _firewall_allow_rules(ctx, [p for p, _n, _m in watched]) if ctx.os == "windows" else []
    if rules:
        sec(r, "sec.fwrule", "Firewall allows inbound access to a Mewlith/AI port", "medium", False, "",
            "Windows Firewall has allow rule(s): %s." % "; ".join(rules),
            "Remove the rule if you did not add it on purpose (Windows Security > Firewall > Advanced settings > Inbound Rules). The command needs an administrator PowerShell; replace <rule name> with the name shown above.",
            'Get-NetFirewallRule -DisplayName "<rule name>" | Remove-NetFirewallRule')
    # 2. endpoints that answer without sign-in
    if f.server_up:
        try:
            code, _h, _b = ctx.http("http://127.0.0.1:%d/api/status" % f.port, loopback=True)
        except OSError:
            code = 0
        sec(r, "sec.noauth", "Local API refuses requests without sign-in", "critical", code in (401, 403, 0),
            "/api/status answered HTTP %s without a token, as it should (only /api/health and static files are open)." % code,
            "/api/status answered HTTP 200 with no token: any program or web page on this computer can drive Mewlith.",
            "Update Mewlith to the latest version immediately and restart it.")
    open_local = [x.split(":")[0] for x in listening if not x.startswith("Mewlith")]
    if open_local:
        r.add("sec.localai", S_SEC, "Local AI servers have no sign-in", WARN,
              "%s answer on localhost without any password (by design); any program running as you can use them." % ", ".join(open_local),
              "Fine on a personal PC. On a shared PC, stop them when not in use.", "", "low")
    # 3. keys in plain text
    files = [p for p in (f.env_file, f.data_dir / "mcp.json") if p and p.is_file()]
    exposed_files = [(p, _file_exposed(ctx, p)) for p in files]
    exposed_files = [(p, w) for p, w in exposed_files if w]
    has_keys = any(f.env_file_keys.values())
    if exposed_files:
        p0 = exposed_files[0][0]
        sec(r, "sec.keyperms", "Key files are private to your account", "high" if any("every user" in w or "Everyone" in w for _p, w in exposed_files) else "medium", False, "",
            "; ".join("%s is %s" % (p.name, w) for p, w in exposed_files) + (" and API keys are stored in plain text" if has_keys else "") + ".",
            "Make the file readable only by you.",
            _os_pick(ctx, 'icacls "%s" /inheritance:r /grant:r "${env:USERNAME}:F"' % p0, 'chmod 600 "%s"' % p0, 'chmod 600 "%s"' % p0))
    else:
        sec(r, "sec.keyperms", "Key files are private to your account", "medium", True,
            ("%d key(s) are stored in plain text in .env (normal for Mewlith); only your account can read the file." % sum(1 for v in f.env_file_keys.values() if v)) if has_keys else
            "No API keys stored in files.", "")
    leaked = _secret_keys_in(st)
    if leaked:
        sec(r, "sec.settingskeys", "No secrets inside settings.json", "high", False, "",
            "settings.json contains secret-looking value(s) under: %s (values not shown). Mewlith never stores keys there." % ", ".join(leaked[:5]),
            "Remove them from settings.json and put keys in ~/.mewlith/.env (mode 600) instead; rotate the key if the file was shared.")
    else:
        sec(r, "sec.settingskeys", "No secrets inside settings.json", "high", True, "settings.json holds only preferences.", "")
    log_hits = 0
    for p in f.logs:
        log_hits += sum(1 for ln in tail_lines(p, 300) if looks_secret(ln) and re.search(r"(?i)(key|token|secret|bearer|passw|sk-|AIza|ghp_)", ln))
    sec(r, "sec.logkeys", "Logs do not contain keys", "medium", log_hits == 0, "No key-like text in the recent log lines.",
        "%d recent log line(s) contain something that looks like a key or token. They are redacted here, but not in the file." % log_hits,
        "Do not share the raw log files. Rotate any key that may be in them, then delete the old logs.")
    # 4. outdated Mewlith
    if ctx.network and f.app_version:
        try:
            code, _h, body = ctx.http(LATEST_RELEASE_URL, timeout=ctx.timeout + 4)
            tag = str(json.loads(body.decode("utf-8", "replace")).get("tag_name", "")) if code == 200 else ""
        except (OSError, ValueError):
            tag = ""
        cur, new = parse_version(f.app_version), parse_version(tag)
        if cur and new:
            if cur[:3] < new[:3]:
                gap = "major" if cur[0] < new[0] else "minor" if cur[1] < new[1] else "patch"
                sev = {"major": "high", "minor": "medium", "patch": "low"}[gap]
                store = any(i["type"].startswith("Microsoft") for i in f.installs)
                sec(r, "sec.version", "Mewlith is up to date", sev, False, "",
                    "You run %s; the latest release is %s (%s version behind), so you are missing security fixes." % (f.app_version, tag.lstrip("v"), gap),
                    "Open Microsoft Store > Library > Get updates." if store else "Update Mewlith (Settings > Update, or re-run the installer for the new version).",
                    "start ms-windows-store://downloadsandupdates" if store else "")
            else:
                sec(r, "sec.version", "Mewlith is up to date", "medium", True, "%s is the latest release (%s)." % (f.app_version, tag.lstrip("v")), "")
        else:
            r.add("sec.version", S_SEC, "Mewlith is up to date", INFO, "Could not read the latest release from GitHub.")
    elif not ctx.network:
        r.add("sec.version", S_SEC, "Mewlith is up to date", INFO, "Skipped (--no-network).")
    # 5. OS protections
    if ctx.os == "windows":
        rc, out = ctx.powershell("$o=@{};try{$m=Get-MpComputerStatus;$o.rtp=$m.RealTimeProtectionEnabled;$o.av=$m.AntivirusEnabled;$o.sigage=$m.AntivirusSignatureAge}catch{};"
                                 "try{$o.other=@(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct|Where-Object{$_.displayName -notmatch 'Defender'}|ForEach-Object{$_.displayName})}catch{};"
                                 "try{$o.fw=@(Get-NetFirewallProfile|ForEach-Object{$_.Name+'='+$_.Enabled})}catch{};$o|ConvertTo-Json -Compress", 40)
        try:
            j = json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            j = {}
        other = j.get("other") or []
        other = [other] if isinstance(other, str) else other
        if "rtp" in j:
            if j.get("rtp") and j.get("av"):
                sec(r, "sec.defender", "Antivirus is on", "high", True, "Microsoft Defender real-time protection is on%s." %
                    (", signatures %s day(s) old" % j.get("sigage") if j.get("sigage") is not None else ""), "")
            elif other:
                r.add("sec.defender", S_SEC, "Antivirus is on", INFO, "Defender is off because another antivirus is registered: %s." % ", ".join(other[:3]))
            else:
                sec(r, "sec.defender", "Antivirus is on", "high", False, "", "Microsoft Defender real-time protection is OFF and no other antivirus is registered.",
                    "Turn it on: Windows Security > Virus & threat protection > Manage settings > Real-time protection.", "start windowsdefender:")
            sg = j.get("sigage")
            if isinstance(sg, int) and sg > 7 and (j.get("rtp") or not other):
                sec(r, "sec.avsig", "Antivirus signatures are fresh", "low", False, "", "Defender signatures are %d days old." % sg,
                    "Update them: Windows Security > Virus & threat protection > Protection updates.", "start windowsdefender:")
        else:
            r.add("sec.defender", S_SEC, "Antivirus is on", INFO, "Could not read Defender's state without admin rights%s." % ((" (another antivirus is registered: %s)" % ", ".join(other[:2])) if other else ""))
        fw = j.get("fw") or []
        fw = [fw] if isinstance(fw, str) else fw
        off = [x.split("=")[0] for x in fw if x.lower().endswith("=false")]
        if fw:
            sec(r, "sec.firewall", "Firewall is on", "high" if "Public" in off else "medium", not off, "Windows Firewall is on for all profiles (%s)." % ", ".join(x.split("=")[0] for x in fw),
                "Windows Firewall is OFF for: %s." % ", ".join(off), "Turn it back on: Windows Security > Firewall & network protection.", "start windowsdefender://network")
    elif ctx.os == "macos":
        rc, out = ctx.run(["spctl", "--status"], 8)
        if rc != -1:
            sec(r, "sec.gatekeeper", "Gatekeeper is on", "high", "enabled" in out, "Gatekeeper checks downloaded apps.", "Gatekeeper is OFF: any downloaded app can run unchecked.",
                "Turn it on (needs your password):", "sudo spctl --master-enable")
        rc, out = ctx.run(["csrutil", "status"], 8)
        if rc != -1:
            sec(r, "sec.sip", "System Integrity Protection is on", "high", "enabled" in out.lower() and "disabled" not in out.lower(), "SIP is enabled.",
                "System Integrity Protection is OFF.", "Re-enable it from Recovery: restart holding the power button, open Terminal, run:", "csrutil enable")
        rc, out = ctx.run(["/usr/libexec/ApplicationFirewall/socketfilterfw", "--getglobalstate"], 8)
        if rc != -1:
            sec(r, "sec.firewall", "Firewall is on", "low", "enabled" in out.lower(), "The macOS application firewall is on.", "The macOS application firewall is off.",
                "System Settings > Network > Firewall > turn on.", "sudo /usr/libexec/ApplicationFirewall/socketfilterfw --setglobalstate on")
        rc, out = ctx.run(["fdesetup", "status"], 8)
        if rc != -1:
            sec(r, "sec.diskcrypt", "Disk encryption (FileVault)", "low", "On" in out, "FileVault is on, so keys in ~/.mewlith are encrypted at rest.",
                "FileVault is off: anyone with the disk can read your stored keys.", "System Settings > Privacy & Security > FileVault > Turn On.")
    else:
        active = ""
        for unit in ("ufw", "firewalld", "nftables"):
            rc, out = ctx.run(["systemctl", "is-active", unit], 8)
            if out.strip() == "active":
                active = unit
                break
        if active:
            sec(r, "sec.firewall", "Firewall is on", "low", True, "%s is active." % active, "")
        else:
            r.add("sec.firewall", S_SEC, "Firewall is on", INFO, "No ufw, firewalld or nftables service reported active (a rootless check cannot see every setup).")
    # 6. old tools (age heuristics, not a CVE scan)
    mm = f.hardware.get("ffmpeg_mm")
    if mm:
        if mm < (6, 1):
            sec(r, "sec.ffmpeg", "FFmpeg is recent", "medium", False, "", "FFmpeg %s is old; many decoder security fixes landed in 6.1 and later (age check, not a CVE scan)." % f.hardware.get("ffmpeg_version"),
                "Update FFmpeg.", _os_pick(ctx, "winget upgrade Gyan.FFmpeg", "brew upgrade ffmpeg", "sudo apt install --only-upgrade ffmpeg"))
        elif mm < (7, 1):
            sec(r, "sec.ffmpeg", "FFmpeg is recent", "low", False, "", "FFmpeg %s is more than two years old; newer releases have more fixes (age check)." % f.hardware.get("ffmpeg_version"),
                "Update FFmpeg when convenient.", _os_pick(ctx, "winget upgrade Gyan.FFmpeg", "brew upgrade ffmpeg", "sudo apt install --only-upgrade ffmpeg"))
        else:
            sec(r, "sec.ffmpeg", "FFmpeg is recent", "low", True, "FFmpeg %s is recent." % f.hardware.get("ffmpeg_version"), "")
    if f.llama_version.isdigit():
        pinned = PINNED_LLAMACPP_BUILD
        rt = f.package_root / "gguf_runtime.py" if f.package_root else None
        m = re.search(r'RUNTIME_TAG\s*=\s*"b(\d+)"', read_text(rt, 400000)) if rt else None
        if m:
            pinned = int(m.group(1))
        have = int(f.llama_version)
        sec(r, "sec.llamacpp", "llama.cpp engine is current", "medium" if have + 1500 < pinned else "low", have >= pinned,
            "llama.cpp build %d is the one this Mewlith ships (b%d)." % (have, pinned),
            "llama.cpp build %d is older than the build this Mewlith is tested with (b%d); it may lack security fixes for model-file parsing." % (have, pinned),
            "Delete the old engine folder in ~/.mewlith/llama and let Settings > Offline AI download the current one.")
    pv = f.hardware.get("engine_python")
    if pv:
        mpy = re.match(r"(\d+)\.(\d+)", pv)
        if mpy:
            key = (int(mpy.group(1)), int(mpy.group(2)))
            eol = EOL_PYTHON.get(key)
            days_left = (_dt.datetime.strptime(eol, "%Y-%m-%d").date() - _today()).days if eol else None
            if key < (3, 8) or (days_left is not None and days_left < 0):
                sec(r, "sec.python", "Engine Python is supported", "medium", False, "", "Python %s no longer gets security fixes (end of life %s)." % (pv, eol or "long ago"),
                    "Re-run the install script; it creates the engine with a supported Python.")
            elif days_left is not None and days_left < 120:
                sec(r, "sec.python", "Engine Python is supported", "low", False, "", "Python %s reaches end of life on %s." % (pv, eol), "Plan to reinstall the engine with a newer Python.")
            else:
                sec(r, "sec.python", "Engine Python is supported", "medium", True, "Python %s is still supported." % pv, "")
    # 7. engine / model files vs the registry
    check_registry_integrity(ctx, f, r)
    # 8. risky settings
    risky: List[Tuple[str, str]] = []
    if str(st.get("approval_mode") or "").lower() == "auto" or ctx.env.get("MEWLITH_AUTO_APPROVE"):
        risky.append(("medium", "the agent runs tools without asking first (auto-approve)"))
    if ctx.env.get("MEWLITH_ALLOW_SHELL", "").lower() in ("1", "true", "yes", "on"):
        risky.append(("medium", "the agent may run shell commands (MEWLITH_ALLOW_SHELL)"))
    roots = [str(x) for x in (st.get("allowed_roots") or []) if isinstance(x, str)]
    broad = [x for x in roots if x.rstrip("/\\") in ("", "~", str(ctx.home)) or re.fullmatch(r"[A-Za-z]:[\\/]?", x)]
    if broad:
        risky.append(("high", "the agent may reach a whole drive or your entire home folder (%s)" % broad[0]))
    token = ctx.env.get("MEWLITH_API_TOKEN") or (parse_dotenv(f.env_file).get("MEWLITH_API_TOKEN", "") if f.env_file else "")
    if token and len(token) < 20:
        risky.append(("high", "MEWLITH_API_TOKEN is short (%d characters), so it can be guessed" % len(token)))
    worst = "high" if any(s_ == "high" for s_, _ in risky) else "medium"
    sec(r, "sec.settings", "Safe agent settings", worst, not risky, "Approval mode, shell access and folder access are at safe defaults.",
        "Risky setting(s): %s." % "; ".join(m for _s, m in risky),
        "Open Settings > Safety and put approvals back to Ask, narrow the allowed folders, and use a long random MEWLITH_API_TOKEN (40+ characters).")
    # elevated?
    elevated = False
    try:
        if ctx.os == "windows":
            import ctypes
            elevated = bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
        else:
            elevated = os.geteuid() == 0  # type: ignore[attr-defined]
    except (OSError, AttributeError):
        pass
    if elevated:
        sec(r, "sec.elevated", "Doctor ran as a normal user", "low", False, "", "This Doctor run has administrator/root rights. It never needs them.",
            "Run it from a normal (non-admin) terminal so the results reflect what Mewlith itself sees.")


def check_registry_integrity(ctx: Ctx, f: Facts, r: Report) -> None:
    reg_path = registry_path(f)
    reg = read_json(reg_path)[0] if reg_path else None
    if not isinstance(reg, dict) or not isinstance(reg.get("engines"), dict):
        r.add("sec.registry", S_SEC, "Engine files match the registry", INFO, "Engine registry not found, so licences and file sizes were not compared.")
        return
    assert f.package_root is not None and f.data_dir is not None
    problems: List[Tuple[str, str]] = []   # (severity, text)
    classes = reg.get("licence_classes") or {}
    nc = {x.lower() for x in classes.get("non_commercial", [])}
    for eid, e in reg["engines"].items():
        lic = str(e.get("licence", "")).lower()
        if e.get("status") == "active" and (e.get("verdict") == "EXCLUDE" or (lic in nc and e.get("verdict") == "INCLUDE")):
            problems.append(("high", "%s is runnable but its licence (%s) is not commercially usable" % (eid, e.get("licence"))))
    # pin files vs registry licences
    data = f.package_root / "skills_bundled" / "mewlith-director" / "data"
    eng, _e1 = read_json(data / "engines.json")
    voices, _e2 = read_json(data / "voices.json")
    vis, _e3 = read_json(data / "visual_models.json")
    pinned_lic: Dict[str, str] = {}
    if isinstance(eng, dict):
        for k in ("kokoro", "whisper"):
            if isinstance(eng.get(k), dict) and eng[k].get("licence"):
                pinned_lic[k] = str(eng[k]["licence"])
    if isinstance(voices, dict):
        for k, v in (voices.get("engines") or {}).items():
            if isinstance(v, dict) and v.get("licence") and not str(v["licence"]).lower().startswith("per voice"):
                pinned_lic[k] = str(v["licence"])
    if isinstance(vis, dict):
        for k in ("flux", "wan"):
            if isinstance(vis.get(k), dict) and vis[k].get("licence"):
                pinned_lic[k] = str(vis[k]["licence"])
    for k, lic in pinned_lic.items():
        e = reg["engines"].get(k)
        if e and str(e.get("licence", "")).strip().lower() != lic.strip().lower() and not str(e.get("licence", "")).startswith(lic.split(" ")[0]):
            problems.append(("high", "%s: the model pin says %s but the registry says %s" % (k, lic, e.get("licence"))))
    # files on disk
    states = engine_states(f)
    for eid, stt in states.items():
        if stt.get("wrong"):
            problems.append(("high", "%s has file(s) whose size differs from the pinned size (%s)" % (eid, ", ".join(stt["wrong"][:2]))))
    mism = _hash_mismatches(f, deep=bool(getattr(ctx.args, "deep", False)))
    for item in mism[:5]:
        problems.append(("critical", "SHA-256 mismatch: %s" % item))
    root = f.data_dir / "director" / "models"
    if root.is_dir():
        known = {str(g[0]) for sp in pin_groups(f).values() for g in list(sp.get("groups", [])) + [x for v in sp.get("alts", {}).values() for x in v]}
        excluded = [eid for eid, e in reg["engines"].items() if e.get("verdict") == "EXCLUDE"]
        for d in sorted(p for p in root.iterdir() if p.is_dir())[:200]:
            if d.name in known:
                continue
            hit = next((x for x in excluded if x.replace("-", "") in d.name.lower().replace("-", "").replace("_", "")), None)
            if hit:
                problems.append(("medium", "folder %s looks like the %s model, which is not licensed for commercial use" % (d.name, hit)))
    sevs = [p[0] for p in problems]
    worst = next((s_ for s_ in SEVERITIES if s_ in sevs), "high")
    sec(r, "sec.registry", "Engine files match the registry", worst, not problems,
        "Licences in the model pins match the registry, and every downloaded engine file has the pinned size%s." % (" and SHA-256" if getattr(ctx.args, "deep", False) else " (small files also hash-checked; --deep hashes everything)"),
        "; ".join(t for _s, t in problems[:6]) + ".",
        "Delete the flagged model folder and download it again from Make a video > Engines (downloads are checked against the pinned SHA-256). Do not use non-commercial models for paid work.")


def _sha256(path: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(str(path), "rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _hash_mismatches(f: Facts, deep: bool) -> List[str]:
    assert f.data_dir is not None
    root = f.data_dir / "director" / "models"
    bad: List[str] = []
    for spec in pin_groups(f).values():
        groups = list(spec.get("groups", [])) + [g for v in spec.get("alts", {}).values() for g in v]
        for gid, files in groups:
            for rel, meta in files.items():
                p = root / str(gid) / rel
                if not (isinstance(meta, dict) and meta.get("sha256") and p.is_file()):
                    continue
                try:
                    size = p.stat().st_size
                    if size != int(meta["size"]) or (size > 64 * 1024 * 1024 and not deep):
                        continue
                    if _sha256(p) != meta["sha256"]:
                        bad.append("%s/%s" % (gid, rel))
                except OSError:
                    continue
    return bad


# ---------------------------------------------------------------------------------------------- run + output
CHECKS: List[Tuple[str, Callable[[Ctx, Facts, Report], None]]] = [
    (S_HW, check_hardware), (S_INSTALL, check_install), (S_RUNTIME, check_runtime), (S_AI, check_ai), (S_MEDIA, check_media),
    (S_DIRECTOR, check_director), (S_CONFIG, check_config), (S_NET, check_network), (S_LOGS, check_logs),
    (S_SYS, check_system), (S_SEC, check_security),
]


def run_all(ctx: Ctx, only: Optional[Sequence[str]] = None) -> Tuple[Report, Facts]:
    only = [x.strip() for o in (only or []) for x in o.split(",") if x.strip()]
    home = ctx.home
    user = ctx.env.get("USERNAME") or ctx.env.get("USER") or ctx.env.get("LOGNAME") or home.name
    scrubber = Scrubber(home, user, windows=(ctx.os == "windows"))
    report = Report(scrubber, scrubber.command)
    facts = discover(ctx, report.scrub)
    # the running app is probed first so later checks can use its version
    order = [(n, fn) for n, fn in CHECKS]
    order.sort(key=lambda x: {S_HW: 0, S_RUNTIME: 1, S_INSTALL: 2}.get(x[0], 3))
    for name, fn in order:
        if only and name.lower() not in [o.lower() for o in only]:
            continue
        try:
            fn(ctx, facts, report)
        except Exception as e:  # noqa: BLE001 - one broken check must never stop the others
            report.add("doctor." + re.sub(r"\W+", "_", name.lower()), name, "%s checks" % name, WARN,
                       "This group of checks stopped early (%s: %s). Everything else still ran." % (e.__class__.__name__, str(e)[:100]),
                       "Re-run with the latest Doctor; if it repeats, share the --json report so it can be fixed.")
    report.checks.sort(key=lambda c: SECTION_ORDER.index(c.section) if c.section in SECTION_ORDER else 99)
    return report, facts


def build_json(ctx: Ctx, report: Report, facts: Facts, components: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    sc = report.scrub
    out = {
        "tool": "mewlith-doctor", "doctor_version": DOCTOR_VERSION,
        "generated": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "seconds": round(time.time() - ctx.t0, 1),
        "platform": {"os": ctx.os, "release": sc(platform.platform()), "machine": platform.machine(), "python": platform.python_version()},
        "mewlith_version": facts.app_version or None,
        "installs": [{k: sc(v) for k, v in i.items() if k != "location"} for i in facts.installs],
        "summary": report.summary(),
        "checks": [c.as_dict() for c in report.checks],
        "privacy": "Keys, tokens and passwords are redacted; home folders are shown as ~. Nothing was uploaded.",
    }
    if components is not None:
        out["components"] = [{k: sc(v) if isinstance(v, str) else v for k, v in c.items()} for c in components]
    return out


def _wrap(text: str, width: int, indent: str) -> List[str]:
    import textwrap
    return textwrap.wrap(text, width=max(30, width - len(indent)), initial_indent=indent, subsequent_indent=indent) or [indent.rstrip()]


def render(ctx: Ctx, report: Report, facts: Facts, color: bool = False, quiet: bool = False) -> str:
    width = min(shutil.get_terminal_size((100, 24)).columns, 110)
    col = {PASS: "32", WARN: "33", FAIL: "31", INFO: "36"}

    def paint(txt: str, code: str) -> str:
        return "\033[%sm%s\033[0m" % (code, txt) if color else txt

    out: List[str] = []
    out.append(paint("Mewlith Doctor %s" % DOCTOR_VERSION, "1") + "  -  read-only health, system and security check")
    out.append("%s %s, %s  |  Mewlith %s  |  %s" % (ctx.os.capitalize(), platform.release(), platform.machine(), facts.app_version or "version unknown",
                                                    _dt.datetime.now().strftime("%Y-%m-%d %H:%M")))
    cur = ""
    for c in report.checks:
        if quiet and c.status in (PASS, INFO):
            continue
        if c.section != cur:
            cur = c.section
            out.append("")
            out.append(paint("== %s " % cur + "=" * max(3, width - len(cur) - 4), "1"))
        sev = ("[%s] " % c.severity.upper()) if c.severity and c.status in (WARN, FAIL) else ""
        out.append("%s %s%s - %s" % (paint("%-4s" % c.status, col[c.status]), sev, c.title, ""))
        out[-1] = out[-1].rstrip(" -")
        out += _wrap(c.detail, width, "       ") if c.detail else []
        if c.fix and c.status in (WARN, FAIL):
            out += _wrap("Fix: " + c.fix, width, "       ")
        if c.command and c.status in (WARN, FAIL):
            out.append("       $ " + c.command)
    s = report.summary()
    out.append("")
    out.append("=" * width)
    sec_n = sum(s["security_issues"].values())
    out.append("Health score: %s/100 (%s)   PASS %d   WARN %d   FAIL %d   INFO %d" % (paint(str(s["score"]), "1"), s["grade"], s["pass"], s["warn"], s["fail"], s["info"]))
    if sec_n:
        si = s["security_issues"]
        out.append(paint("Security: %d issue(s) - %d critical, %d high, %d medium, %d low" % (sec_n, si["critical"], si["high"], si["medium"], si["low"]),
                         "31" if si["critical"] or si["high"] else "33"))
    else:
        out.append(paint("Security: no issues found", "32"))
    out.append("Nothing was changed, nothing was uploaded, and keys were never printed. Share a report with --json FILE.")
    return "\n".join(out)


# ---------------------------------------------------------------------------------------------- what Mewlith needs
STATE_WORDS = {"installed": "Installed", "missing": "Missing", "not_running": "Not running", "not_needed": "Not needed",
               "working": "Working", "unreachable": "Not reachable", "unchecked": "Not checked"}


def _component(cid: str, name: str, state: str, version: str = "", note: str = "", optional: bool = False,
               fix_id: str = "", plain: str = "") -> Dict[str, Any]:
    return {"id": cid, "name": name, "state": state, "status_text": STATE_WORDS.get(state, state), "version": version,
            "note": note, "optional": optional, "fix_id": fix_id, "plain": plain}


def _first_line(text: str, limit: int = 60) -> str:
    for line in text.splitlines():
        if line.strip():
            return line.strip()[:limit]
    return ""


def _nvidia_cuda(ctx: Ctx) -> str:
    smi = ctx.which("nvidia-smi", ["C:\\Windows\\System32\\nvidia-smi.exe", "C:\\Program Files\\NVIDIA Corporation\\NVSMI\\nvidia-smi.exe"])
    if not smi:
        return ""
    rc, out = ctx.run([smi], 15)
    m = re.search(r"CUDA Version:\s*([\d.]+)", out)
    return m.group(1) if m else ""


def build_inventory(ctx: Ctx, f: Facts, r: Report) -> List[Dict[str, Any]]:
    """Every piece Mewlith needs or can use, as Installed / Missing / Not running, with its version."""
    by = {c.id: c for c in r.checks}
    comp: List[Dict[str, Any]] = []
    # the Mewlith app
    apps = [i for i in f.installs if not i["type"].startswith("engine")]
    if apps or f.app_version:
        a = apps[0] if apps else {"type": "Mewlith", "version": f.app_version}
        comp.append(_component("app", "Mewlith app", "installed", f.app_version or a.get("version", ""), a["type"],
                               plain="Mewlith is installed on this computer."))
    else:
        comp.append(_component("app", "Mewlith app", "missing", plain="Doctor could not find Mewlith on this computer.", fix_id="guide:app"))
    # Python / engine runtime
    venv = by.get("install.venv")
    needs_py = any(i["type"].startswith(("pip", "source", "engine")) for i in f.installs)
    if f.engine_python or needs_py:
        ver = str(f.hardware.get("engine_python") or "")
        if not ver and f.engine_python:
            ver = _first_line(ctx.run([str(f.engine_python), "--version"], 10)[1]).replace("Python ", "")
        comp.append(_component("python", "Python (runs the AI engine)", "installed", ver or platform.python_version(), plain="Python is ready."))
    elif venv and venv.status in (WARN, FAIL):
        comp.append(_component("python", "Python (runs the AI engine)", "missing", plain="The AI engine's Python is missing, so some tools cannot start.", fix_id="install_python"))
    else:
        comp.append(_component("python", "Python (runs the AI engine)", "not_needed", note="Built into the app.", optional=True))
    # FFmpeg
    for tool in ("ffmpeg", "ffprobe"):
        path = getattr(f, tool)
        if path:
            tool_ver: Optional[str] = f.hardware.get("ffmpeg_version") if tool == "ffmpeg" else _ffmpeg_version(ctx.run([path, "-version"], 10)[1])[0]
            comp.append(_component(tool, "FFmpeg (cuts and joins video)" if tool == "ffmpeg" else "ffprobe (reads video details)", "installed", str(tool_ver or ""),
                                   plain="Video tools are ready."))
        else:
            comp.append(_component(tool, "FFmpeg (cuts and joins video)" if tool == "ffmpeg" else "ffprobe (reads video details)", "missing",
                                   plain="Without this, Make a video cannot cut, mix or save your video.", fix_id="install_ffmpeg"))
    # WebView2
    if ctx.os == "windows":
        wv = by.get("sys.webview2")
        m = re.search(r"WebView2 (\S+) is installed", wv.detail) if wv else None
        if wv and wv.status == PASS:
            comp.append(_component("webview2", "WebView2 (the Mewlith window)", "installed", m.group(1) if m else ""))
        else:
            comp.append(_component("webview2", "WebView2 (the Mewlith window)", "missing", plain="The Mewlith window cannot open without it. The browser version still works.",
                                   fix_id="install_webview2"))
    # built-in llama.cpp and default model
    wants_local = bool(f.hardware.get("offline_mode")) or bool(f.settings.get("gguf_model"))
    if f.llama_binary:
        comp.append(_component("llamacpp", "Built-in AI engine (llama.cpp)", "installed", ("build " + f.llama_version) if f.llama_version else "", plain="The offline AI engine is ready."))
    else:
        comp.append(_component("llamacpp", "Built-in AI engine (llama.cpp)", "missing", optional=not wants_local, fix_id="guide:llamacpp",
                               plain="Needed only for offline AI. Mewlith downloads it when you turn on Offline AI."))
    gdir = (f.data_dir / "models" / "gguf") if f.data_dir else None
    ggufs = sorted(gdir.glob("*.gguf")) if gdir and gdir.is_dir() else []
    mchk = by.get("ai.models")
    if ggufs and not (mchk and mchk.status in (WARN, FAIL)):
        total = sum(p.stat().st_size for p in ggufs if p.exists())
        comp.append(_component("model", "Offline AI model file", "installed", "%d file(s), %s" % (len(ggufs), human_bytes(total)), plain="An offline AI model is downloaded."))
    elif ggufs:
        comp.append(_component("model", "Offline AI model file", "missing", note="A model file is broken or unfinished.", fix_id="clear_partial", plain="A downloaded model file is broken or unfinished."))
    else:
        comp.append(_component("model", "Offline AI model file", "missing", optional=not wants_local, fix_id="guide:model",
                               plain="Needed only for offline AI. Pick a model in Settings > Offline AI."))
    # Ollama
    ol_bin = ctx.which("ollama", _os_pick(ctx, "%LOCALAPPDATA%\\Programs\\Ollama\\ollama.exe", "/Applications/Ollama.app/Contents/Resources/ollama", "/usr/local/bin/ollama").split("|"))
    ol_up = bool(f.configured.get("ollama_running")) or ctx.tcp("127.0.0.1", 11434, 0.8)
    ol_ver = ""
    if ol_bin:
        ol_ver = (re.search(r"(\d+\.\d+[\w.\-]*)", ctx.run([ol_bin, "--version"], 10)[1]) or [None, ""])[1] or ""
    if ol_up:
        comp.append(_component("ollama", "Ollama (free local AI)", "installed", ol_ver, note="Running", optional=True, plain="Ollama is running."))
    elif ol_bin:
        comp.append(_component("ollama", "Ollama (free local AI)", "not_running", ol_ver, optional=True, fix_id="start_ollama", plain="Ollama is installed but switched off."))
    else:
        comp.append(_component("ollama", "Ollama (free local AI)", "missing", optional=True, fix_id="install_ollama", plain="Optional. A free way to run AI on this computer."))
    # LM Studio
    lm_up = bool(f.configured.get("lmstudio_running")) or ctx.tcp("127.0.0.1", 1234, 0.8)
    lms = ctx.which("lms", [str(ctx.home / ".lmstudio" / "bin" / "lms"), str(ctx.home / ".lmstudio" / "bin" / "lms.exe")])
    lm_installed = bool(lms) or (ctx.home / ".lmstudio").is_dir() or any(Path(os.path.expandvars(p)).exists() for p in _os_pick(
        ctx, "%LOCALAPPDATA%\\Programs\\LM Studio|%LOCALAPPDATA%\\LM-Studio", "/Applications/LM Studio.app", "/opt/lm-studio").split("|"))
    if lm_up:
        comp.append(_component("lmstudio", "LM Studio (local AI app)", "installed", note="Running", optional=True, plain="LM Studio's server is running."))
    elif lm_installed:
        comp.append(_component("lmstudio", "LM Studio (local AI app)", "not_running", optional=True, fix_id="start_lmstudio" if lms else "guide:lmstudio",
                               plain="LM Studio is installed but its server is off."))
    else:
        comp.append(_component("lmstudio", "LM Studio (local AI app)", "missing", optional=True, fix_id="install_lmstudio", plain="Optional. Another free way to run AI on this computer."))
    # ComfyUI (optional)
    comfy_up = ctx.tcp("127.0.0.1", 8188, 0.8)
    comfy_dir = any(p.is_dir() for p in (ctx.home / "ComfyUI", ctx.home / "Documents" / "ComfyUI", ctx.home / "AppData" / "Local" / "Programs" / "ComfyUI"))
    if comfy_up:
        comp.append(_component("comfyui", "ComfyUI (advanced picture and video maker)", "installed", note="Running", optional=True, plain="ComfyUI is running."))
    elif comfy_dir:
        comp.append(_component("comfyui", "ComfyUI (advanced picture and video maker)", "not_running", optional=True, fix_id="guide:comfyui", plain="ComfyUI is installed but switched off."))
    else:
        comp.append(_component("comfyui", "ComfyUI (advanced picture and video maker)", "missing", optional=True, fix_id="guide:comfyui",
                               plain="Optional. Only for advanced picture and video models."))
    # graphics driver / CUDA
    gpus = detect_gpus(ctx)
    nv = [g for g in gpus if g["vendor"].upper().startswith("NVIDIA")]
    if nv:
        cuda = _nvidia_cuda(ctx)
        smi_ok = bool(ctx.which("nvidia-smi", ["C:\\Windows\\System32\\nvidia-smi.exe", "C:\\Program Files\\NVIDIA Corporation\\NVSMI\\nvidia-smi.exe"]))
        if smi_ok or nv[0].get("driver"):
            comp.append(_component("gpu", "Graphics driver and CUDA", "installed", "driver %s%s" % (nv[0].get("driver") or "?", (", CUDA " + cuda) if cuda else ""),
                                   plain="Your NVIDIA graphics card is ready for AI."))
        else:
            comp.append(_component("gpu", "Graphics driver and CUDA", "missing", fix_id="guide:gpu", plain="An NVIDIA graphics card was found but its driver is missing."))
    elif gpus:
        comp.append(_component("gpu", "Graphics driver and CUDA", "not_needed", note="%s (CUDA is NVIDIA-only; Mewlith uses the CPU or Vulkan)" % gpus[0]["name"], optional=True))
    else:
        comp.append(_component("gpu", "Graphics driver and CUDA", "not_needed", note="No graphics card detected; Mewlith uses the CPU.", optional=True))
    # Mewlith's own server
    if f.server_up and f.health:
        comp.append(_component("server", "Mewlith server (this computer only)", "installed", str(f.health.get("version") or ""), note="Running", plain="Mewlith is running."))
    elif f.server_up:
        comp.append(_component("server", "Mewlith server (this computer only)", "not_running", note="Something else uses the port", fix_id="guide:port",
                               plain="Another program is using Mewlith's port."))
    else:
        comp.append(_component("server", "Mewlith server (this computer only)", "not_running", fix_id="start_server", plain="Mewlith is not running right now."))
    # disk for models
    try:
        free = shutil.disk_usage(str(f.data_dir if f.data_dir and f.data_dir.exists() else ctx.home)).free
        gb = free / 1024.0 ** 3
        if gb >= 10:
            comp.append(_component("disk", "Disk space for AI models", "installed", "%.0f GB free" % gb, plain="There is room for AI models."))
        else:
            comp.append(_component("disk", "Disk space for AI models", "missing", "%.1f GB free" % gb, fix_id="guide:disk",
                                   plain="Only %.1f GB left. AI models need several GB." % gb))
    except OSError:
        comp.append(_component("disk", "Disk space for AI models", "unchecked", note="Could not read the disk."))
    # internet / providers
    nets = [c for c in r.checks if c.id.startswith("net.")]
    if not nets or not ctx.network:
        comp.append(_component("internet", "Internet and AI providers", "unchecked", note="Network checks were skipped.", optional=True))
    elif any(c.status == PASS for c in nets) and not any(c.status == FAIL for c in nets if c.id not in ("net.github", "net.huggingface")):
        comp.append(_component("internet", "Internet and AI providers", "working", "%d of %d reachable" % (sum(1 for c in nets if c.status == PASS), len(nets)),
                               plain="Your internet and AI providers answer."))
    else:
        comp.append(_component("internet", "Internet and AI providers", "unreachable", "%d of %d reachable" % (sum(1 for c in nets if c.status == PASS), len(nets)),
                               fix_id="guide:internet", plain="Some websites Mewlith uses did not answer."))
    return comp


def render_components(comp: List[Dict[str, Any]], color: bool = False) -> str:
    col = {"installed": "32", "working": "32", "missing": "31", "not_running": "33", "unreachable": "31"}
    lines = ["== What Mewlith needs " + "=" * 60]
    for c in comp:
        word = "%-12s" % c["status_text"]
        if color and c["state"] in col:
            word = "\033[%sm%s\033[0m" % (col[c["state"]], word)
        extra = (" " + c["version"]) if c["version"] else ""
        opt = " (optional)" if c["optional"] and c["state"] in ("missing", "not_running") else ""
        lines.append("%s %s%s%s" % (word, c["name"], extra, opt))
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------------- fixes (only when you press Fix)
# The default run never changes anything. Everything below runs only after a person presses "Fix it" and then "Fix" in a
# plain-English confirmation. Rules: official sources only (winget, Homebrew, apt, vendor pages, the engine registry's
# SHA-256-pinned downloads), back up before changing, log every change, offer Undo, never touch key values, never upload,
# never turn a security feature off, never delete (files are moved to a timestamped backup folder).
class FixPlan:
    def __init__(self, fix_id: str, title: str, summary: str):
        self.fix_id = fix_id
        self.title = title                       # the button / dialog title
        self.summary = summary                   # one plain sentence: what is wrong
        self.steps: List[str] = []               # plain-English steps, in order
        self.actions: List[Dict[str, Any]] = []  # machine steps (see run_plan)
        self.needs_admin = False
        self.admin_note = ""
        self.backup_note = ""
        self.undo_note = ""
        self.manual = False                      # True: Doctor can only show how, the person does it
        self.commands: List[str] = []            # copyable commands for the manual route
        self.link = ""

    def as_dict(self) -> Dict[str, Any]:
        return {"fix_id": self.fix_id, "title": self.title, "summary": self.summary, "steps": self.steps, "needs_admin": self.needs_admin,
                "admin_note": self.admin_note, "backup_note": self.backup_note, "undo_note": self.undo_note, "manual": self.manual,
                "commands": self.commands, "link": self.link}


class FixError(Exception):
    pass


def _doctor_dir(f: Facts) -> Path:
    assert f.data_dir is not None
    return f.data_dir / "doctor"


def _stamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


def _pkg_manager(ctx: Ctx) -> str:
    if ctx.os == "windows":
        return "winget" if ctx.which("winget") else ""
    if ctx.os == "macos":
        return "brew" if ctx.which("brew", ["/opt/homebrew/bin/brew", "/usr/local/bin/brew"]) else ""
    for m in ("apt-get", "dnf", "pacman", "zypper"):
        if ctx.which(m):
            return m
    return ""


def _install_argv(ctx: Ctx, pm: str, spec: Dict[str, str]) -> Tuple[List[str], bool]:
    """(argv, needs admin) for a package-manager install from the official repositories."""
    pkg = spec.get(pm, "")
    if pm == "winget":
        return ["winget", "install", "--id", pkg, "--exact", "--silent", "--accept-source-agreements", "--accept-package-agreements"], False
    if pm == "brew":
        brew = ctx.which("brew", ["/opt/homebrew/bin/brew", "/usr/local/bin/brew"]) or "brew"
        return ([brew, "install", "--cask", pkg[5:]] if pkg.startswith("cask:") else [brew, "install", pkg]), False
    admin = hasattr(os, "geteuid") and os.geteuid() != 0
    base = {"apt-get": ["apt-get", "install", "-y", pkg], "dnf": ["dnf", "install", "-y", pkg], "pacman": ["pacman", "-S", "--noconfirm", pkg],
            "zypper": ["zypper", "--non-interactive", "install", pkg]}[pm]
    return (["pkexec"] + base if admin else base), admin


INSTALLS: Dict[str, Dict[str, Any]] = {
    "install_ffmpeg": {"name": "FFmpeg", "why": "FFmpeg is the free tool Make a video uses to cut, mix and save your video.",
                       "spec": {"winget": "Gyan.FFmpeg", "brew": "ffmpeg", "apt-get": "ffmpeg", "dnf": "ffmpeg-free", "pacman": "ffmpeg", "zypper": "ffmpeg"},
                       "link": "https://ffmpeg.org/download.html"},
    "install_webview2": {"name": "Microsoft Edge WebView2", "why": "WebView2 is the free Microsoft component that draws the Mewlith window.",
                         "spec": {"winget": "Microsoft.EdgeWebView2Runtime"}, "link": "https://developer.microsoft.com/microsoft-edge/webview2/"},
    "install_ollama": {"name": "Ollama", "why": "Ollama is a free app that runs AI on this computer.",
                       "spec": {"winget": "Ollama.Ollama", "brew": "ollama"}, "link": "https://ollama.com/download"},
    "install_lmstudio": {"name": "LM Studio", "why": "LM Studio is a free app that runs AI on this computer.",
                         "spec": {"winget": "ElementLabs.LMStudio", "brew": "cask:lm-studio"}, "link": "https://lmstudio.ai/download"},
    "install_python": {"name": "Python 3.12", "why": "Python runs Mewlith's AI engine.",
                       "spec": {"winget": "Python.Python.3.12", "brew": "python@3.12", "apt-get": "python3", "dnf": "python3", "pacman": "python", "zypper": "python3"},
                       "link": "https://www.python.org/downloads/"},
}

GUIDES: Dict[str, Dict[str, Any]] = {
    "guide:app": {"summary": "Doctor could not find Mewlith on this computer.", "steps": ["Open the download page and choose your computer type.", "Install it, open it once, then run Doctor again."],
                  "link": "https://github.com/ymmiah/AutoMotoAI/releases/latest"},
    "guide:llamacpp": {"summary": "The offline AI engine is not downloaded yet.", "steps": ["Open Mewlith.", "Go to Settings, then Offline AI.", "Press Download the engine. It needs the internet once."]},
    "guide:model": {"summary": "No offline AI model is downloaded yet.", "steps": ["Open Mewlith.", "Go to Settings, then Offline AI.", "Pick a model (a 4B or 8B model is a good start) and press Download."]},
    "guide:lmstudio": {"summary": "LM Studio is installed but its server is off.", "steps": ["Open LM Studio.", "Open the Developer tab.", "Turn on Start server."]},
    "guide:comfyui": {"summary": "ComfyUI is optional and is only for advanced picture and video models.", "steps": ["Skip this unless you know you need it.", "To install it, use the official download page."],
                      "link": "https://www.comfy.org/download"},
    "guide:gpu": {"summary": "The graphics driver is missing.", "steps": ["Open the graphics card maker's driver page.", "Download the driver for your card and install it.", "Restart the computer."],
                  "link": "https://www.nvidia.com/Download/index.aspx"},
    "guide:port": {"summary": "Another program is using Mewlith's port.", "steps": ["Close the other program, or start Mewlith on another port."], "commands": ["mewlith serve --port 8800"]},
    "guide:disk": {"summary": "The disk is almost full.", "steps": ["Empty the Recycle Bin or Trash and remove files you do not need.", "AI models need about 5 to 10 GB each."]},
    "guide:internet": {"summary": "Some websites Mewlith uses did not answer.", "steps": ["Check that this computer is online.", "If you use a work or school network, a firewall may block AI websites.", "Press Check again."]},
}


def _admin_text(ctx: Ctx) -> str:
    return ("Your computer will show its own permission window. Doctor never sees or stores your password." if ctx.os != "linux"
            else "Your computer will ask for your password in its own window. Doctor never sees or stores it.")


def plan_fix(ctx: Ctx, f: Facts, fix_id: str, check: Optional[Check] = None) -> FixPlan:
    """Describe a fix in plain English and list exactly what it will do. Changes nothing."""
    base, _, arg = fix_id.partition(":")
    if base == "guide":
        g = GUIDES.get(fix_id) or {"summary": check.detail if check else "Doctor cannot do this one for you.", "steps": [check.fix if check and check.fix else "Follow the steps below."]}
        p = FixPlan(fix_id, "How to fix this", g["summary"])
        p.manual, p.steps, p.link = True, list(g["steps"]), g.get("link", "")
        p.commands = list(g.get("commands", []))
        return p
    if fix_id in INSTALLS:
        return _plan_install(ctx, f, fix_id)
    if fix_id == "keyperms":
        return _plan_keyperms(ctx, f)
    if fix_id in ("start_server", "server_local_only"):
        return _plan_server(ctx, f, fix_id)
    if fix_id == "start_ollama":
        return _plan_start_ollama(ctx, f)
    if fix_id == "start_lmstudio":
        lms = ctx.which("lms", [str(ctx.home / ".lmstudio" / "bin" / "lms"), str(ctx.home / ".lmstudio" / "bin" / "lms.exe")])
        p = FixPlan(fix_id, "Start LM Studio's server", "LM Studio is installed but its server is switched off.")
        if not lms:
            return plan_fix(ctx, f, "guide:lmstudio")
        p.steps = ["Doctor will run LM Studio's own command to start its server on this computer only."]
        p.actions = [{"op": "start", "argv": [lms, "server", "start"], "wait_tcp": 1234, "label": "Starting LM Studio's server"}]
        p.undo_note = "To switch it off again, open LM Studio and press Stop server."
        return p
    if base == "download_engine":
        return _plan_engine_download(ctx, f, arg)
    if fix_id == "clear_partial":
        return _plan_clear_partial(ctx, f)
    if fix_id == "reset_settings":
        p = FixPlan(fix_id, "Set aside the broken settings file", "Mewlith's settings file is damaged, so Mewlith cannot read your settings.")
        if f.settings_file and f.settings_file.is_file():
            p.steps = ["Doctor will move the damaged settings.json to a backup folder (it is not deleted).", "The next time Mewlith starts it makes a fresh settings file with the standard choices.",
                       "Your API keys are in a different file (.env) and are not touched."]
            p.actions = [{"op": "move", "path": str(f.settings_file), "why": "damaged settings file"}]
            p.backup_note = "The file is moved to %s." % (_doctor_dir(f) / "backups" / "<date and time>")
            p.undo_note = "Undo puts it back."
        else:
            p.manual, p.steps = True, ["There is no settings file to set aside."]
        return p
    if fix_id == "archive_logs":
        p = FixPlan(fix_id, "Move old log files aside", "Mewlith's log files contain something that looks like a key.")
        logs = [x for x in f.logs if x.is_file()]
        p.steps = ["Doctor will move %d log file(s) to a backup folder (not deleted). Mewlith starts fresh logs." % len(logs),
                   "Afterwards, replace any key that may have been in them (open your provider's website and make a new key)."]
        p.actions = [{"op": "move", "path": str(x), "why": "log with key-like text"} for x in logs]
        p.backup_note = "Moved to %s." % (_doctor_dir(f) / "backups" / "<date and time>")
        p.undo_note = "Undo puts them back."
        p.manual = not logs
        return p
    raise FixError("Doctor does not know how to do '%s'." % fix_id)


def _plan_install(ctx: Ctx, f: Facts, fix_id: str) -> FixPlan:
    spec = INSTALLS[fix_id]
    p = FixPlan(fix_id, "Install " + spec["name"], spec["why"] + " It is missing.")
    pm = _pkg_manager(ctx)
    if not pm or pm not in spec["spec"]:
        p.manual = True
        p.steps = ["Doctor cannot install %s by itself on this computer." % spec["name"], "Open the official download page, install it, then run Doctor again."]
        p.link = spec["link"]
        return p
    argv, admin = _install_argv(ctx, pm, spec["spec"])
    names = {"winget": "winget (Microsoft's own installer)", "brew": "Homebrew", "apt-get": "apt (your system's software store)", "dnf": "dnf (your system's software store)",
             "pacman": "pacman (your system's software store)", "zypper": "zypper (your system's software store)"}
    p.steps = ["Doctor will ask %s to download and install %s from its official list." % (names[pm], spec["name"]), "This can take a few minutes. You can watch the progress.",
               "Doctor will then check again."]
    p.actions = [{"op": "run", "argv": argv, "timeout": 1500, "label": "Installing " + spec["name"]}]
    p.commands = [" ".join(argv)]
    p.needs_admin = admin
    p.admin_note = _admin_text(ctx) if admin else ("Windows may show a permission window for the installer. That is Windows asking, not Doctor." if ctx.os == "windows" else "")
    p.undo_note = "Installing cannot be undone by Doctor. You can remove it later like any other app."
    p.link = spec["link"]
    return p


def _plan_keyperms(ctx: Ctx, f: Facts) -> FixPlan:
    p = FixPlan("keyperms", "Make your key file private", "Your key file can be read by other accounts on this computer.")
    files = [x for x in ((f.env_file), (f.data_dir / "mcp.json") if f.data_dir else None) if x and x.is_file() and _file_exposed(ctx, x)]
    if not files:
        p.manual, p.steps = True, ["Nothing needs changing: the key files are already private to you."]
        return p
    p.steps = ["Doctor will change who is allowed to open %s so only your account can." % ", ".join(x.name for x in files),
               "Doctor does not open the files or read any key. Only the permission changes.", "Mewlith keeps working exactly as before."]
    for x in files:
        a: Dict[str, Any] = {"op": "private", "path": str(x)}
        p.actions.append(a)
    p.backup_note = "The old permissions are saved first."
    p.undo_note = "Undo restores the old permissions."
    return p


def _plan_start_ollama(ctx: Ctx, f: Facts) -> FixPlan:
    p = FixPlan("start_ollama", "Start Ollama", "Ollama is installed but switched off.")
    exe = ctx.which("ollama", _os_pick(ctx, "%LOCALAPPDATA%\\Programs\\Ollama\\ollama.exe", "/Applications/Ollama.app/Contents/Resources/ollama", "/usr/local/bin/ollama").split("|"))
    if not exe:
        return plan_fix(ctx, f, "install_ollama")
    p.steps = ["Doctor will start Ollama in the background. It listens on this computer only.", "Doctor will wait until it answers."]
    p.actions = [{"op": "start", "argv": [exe, "serve"], "wait_tcp": 11434, "label": "Starting Ollama"}]
    p.undo_note = "To stop it, quit Ollama from its icon, or restart the computer."
    return p


def _server_python(ctx: Ctx, f: Facts) -> List[str]:
    if f.engine_python and Path(str(f.engine_python)).exists():
        return [str(f.engine_python), "-m", "mewlith"]
    import importlib.util
    if importlib.util.find_spec("mewlith") is not None:
        return [sys.executable, "-m", "mewlith"]
    exe = ctx.which("mewlith")
    return [exe] if exe else []


def _port_pid(ctx: Ctx, port: int) -> int:
    try:
        if ctx.os == "windows":
            rc, out = ctx.run(["netstat", "-ano", "-p", "tcp"], 10)
            for line in out.splitlines():
                if re.search(r":%d\s+\S+\s+LISTENING" % port, line):
                    return int(line.split()[-1])
        else:
            rc, out = ctx.run(["lsof", "-nP", "-iTCP:%d" % port, "-sTCP:LISTEN", "-t"], 10)
            if rc == 0 and out.strip().split():
                return int(out.strip().split()[0])
            rc, out = ctx.run(["ss", "-ltnpH", "sport = :%d" % port], 10)
            m = re.search(r"pid=(\d+)", out)
            if m:
                return int(m.group(1))
    except ValueError:
        pass
    return 0


def _pid_cmdline(ctx: Ctx, pid: int) -> List[str]:
    import shlex
    if ctx.os == "windows":
        rc, out = ctx.powershell('(Get-CimInstance Win32_Process -Filter "ProcessId=%d").CommandLine' % pid, 15)
        try:
            return shlex.split(out.strip(), posix=False) if rc == 0 else []
        except ValueError:
            return []
    rc, out = ctx.run(["ps", "-p", str(pid), "-o", "args="], 10)
    try:
        return shlex.split(out.strip()) if rc == 0 else []
    except ValueError:
        return []


def _plan_server(ctx: Ctx, f: Facts, fix_id: str) -> FixPlan:
    port = f.port
    env: Dict[str, str] = {}
    if f.data_dir and f.data_dir_source and "default" not in f.data_dir_source:
        env["MEWLITH_DATA_DIR"] = str(f.data_dir)
    if fix_id == "start_server":
        p = FixPlan(fix_id, "Start Mewlith", "Mewlith is not running.")
        launch = _server_python(ctx, f)
        if not launch:
            p.manual = True
            p.steps = ["Open Mewlith from your Start menu, Applications folder or app list.", "Wait about ten seconds, then press Check again."]
            return p
        argv = launch + ["serve", "--no-browser", "--host", "127.0.0.1", "--port", str(port)]
        p.steps = ["Doctor will start the Mewlith server in the background. It will listen on this computer only (127.0.0.1).", "Doctor will wait until it answers, then check again."]
        p.actions = [{"op": "start", "argv": argv, "env": env, "wait_http": "http://127.0.0.1:%d/api/health" % port, "label": "Starting Mewlith"}]
        p.undo_note = "To stop it later, close Mewlith or restart the computer."
        return p
    p = FixPlan(fix_id, "Keep Mewlith on this computer only", "Mewlith is open to other devices on your network.")
    pid = _port_pid(ctx, port)
    cmd = _pid_cmdline(ctx, pid) if pid else []
    if not pid or not any("mewlith" in c.lower() for c in cmd):
        p.manual = True
        p.steps = ["Close Mewlith completely, then open it again from the Start menu or Applications folder.", "Do not start it with --host 0.0.0.0.",
                   "If you started it from a terminal, start it again with the command below."]
        p.commands = ["mewlith serve --host 127.0.0.1"]
        return p
    argv = list(cmd)
    for i, a in enumerate(argv):
        if a == "--host" and i + 1 < len(argv):
            argv[i + 1] = "127.0.0.1"
            break
        if a.startswith("--host="):
            argv[i] = "--host=127.0.0.1"
            break
    else:
        argv += ["--host", "127.0.0.1"]
    p.steps = ["Doctor will close the Mewlith server that is running now (pid %d). Anything you were doing in Mewlith may need a refresh." % pid,
               "Doctor will start it again so that it answers this computer only (127.0.0.1), with your saved settings.", "Doctor will then check that it is no longer visible to other devices."]
    p.actions = [{"op": "stop_pid", "pid": pid, "port": port}, {"op": "start", "argv": argv, "env": env, "wait_http": "http://127.0.0.1:%d/api/health" % port, "label": "Starting Mewlith"}]
    p.undo_note = "Undo is not offered for this. To share Mewlith on purpose later, start it with --host 0.0.0.0 and a long MEWLITH_API_TOKEN."
    return p


def _engine_file_list(f: Facts, eid: str) -> Tuple[str, str, str, Dict[str, Any]]:
    """(folder id, repo, revision, files) for one pinned engine we can download ourselves (Kokoro, Whisper)."""
    assert f.package_root is not None
    eng, _ = read_json(f.package_root / "skills_bundled" / "mewlith-director" / "data" / "engines.json")
    if not isinstance(eng, dict):
        raise FixError("The engine list could not be read.")
    if eid == "kokoro" and isinstance(eng.get("kokoro"), dict):
        k = eng["kokoro"]
        return str(k["id"]), str(k["repo"]), str(k["revision"]), dict(k["files"])
    if eid == "whisper" and isinstance(eng.get("whisper"), dict):
        sizes = eng["whisper"].get("sizes") or {}
        want = str(f.settings.get("whisper_model") or f.settings.get("caption_model") or "base")
        v = sizes.get(want) or sizes.get("base") or next(iter(sizes.values()))
        return str(v["id"]), str(v["repo"]), str(v["revision"]), dict(v["files"])
    raise FixError("Doctor cannot download this engine itself.")


def _plan_engine_download(ctx: Ctx, f: Facts, eid: str) -> FixPlan:
    names = {"kokoro": "the narration voice (Kokoro)", "whisper": "the caption maker (Whisper)"}
    p = FixPlan("download_engine:" + eid, "Download " + names.get(eid, eid), "%s is not fully downloaded." % names.get(eid, eid).capitalize())
    if eid not in names or not f.package_root or not f.data_dir:
        return plan_fix(ctx, f, "guide:" + eid) if ("guide:" + eid) in GUIDES else _manual_engine(p)
    try:
        gid, repo, rev, files = _engine_file_list(f, eid)
    except FixError:
        return _manual_engine(p)
    root = f.data_dir / "director" / "models" / gid
    todo = []
    total = 0
    for rel, meta in files.items():
        dest = root / rel
        if dest.is_file() and dest.stat().st_size == int(meta["size"]):
            continue
        url = "https://huggingface.co/%s/resolve/%s/%s" % (repo, rev, urllib.parse.quote(rel))
        todo.append({"op": "download", "url": url, "dest": str(dest), "size": int(meta["size"]), "sha256": str(meta["sha256"]), "label": rel})
        total += int(meta["size"])
    if not todo:
        p.manual, p.steps = True, ["All files are already there."]
        return p
    p.steps = ["Doctor will download %d file(s), %s in total, from huggingface.co (the model's official home) at one fixed, pinned version." % (len(todo), human_bytes(total)),
               "Each file is checked against its published fingerprint (SHA-256) before it is used. A file that does not match is thrown away and never used.",
               "Nothing is sent from your computer except the download request."]
    p.actions = todo
    p.backup_note = "Existing wrong-size files are moved to a backup folder first."
    p.undo_note = "Undo moves the new files to the backup folder."
    return p


def _manual_engine(p: FixPlan) -> FixPlan:
    p.manual = True
    p.steps = ["Open Mewlith.", "Go to Make a video, then Engines.", "Press Download next to this engine. Mewlith checks every file's fingerprint."]
    return p


def _plan_clear_partial(ctx: Ctx, f: Facts) -> FixPlan:
    p = FixPlan("clear_partial", "Move broken downloads aside", "Some downloaded model files are unfinished or broken.")
    found: List[Path] = []
    if f.data_dir:
        for sub in ("models", "director/models", "llama"):
            root = f.data_dir / sub
            if root.is_dir():
                for pat in ("*.part", "*.tmp"):
                    found += [x for x in root.rglob(pat) if x.is_file()]
        gdir = f.data_dir / "models" / "gguf"
        if gdir.is_dir():
            for x in gdir.glob("*.gguf"):
                try:
                    with open(str(x), "rb") as fh:
                        bad = fh.read(4) != b"GGUF" or x.stat().st_size < 50_000_000
                except OSError:
                    bad = True
                if bad:
                    found.append(x)
    if not found:
        p.manual, p.steps = True, ["No broken download was found."]
        return p
    p.steps = ["Doctor will move %d broken or unfinished file(s) to a backup folder. Nothing is deleted:" % len(found)] + ["    " + x.name for x in found[:8]] + \
              ["Then download the model again in Settings > Offline AI (Mewlith checks its size)."]
    p.actions = [{"op": "move", "path": str(x), "why": "broken download"} for x in found]
    p.backup_note = "Moved to %s." % (_doctor_dir(f) / "backups" / "<date and time>")
    p.undo_note = "Undo puts them back."
    return p


# ---- running a plan
def _log_path(f: Facts) -> Path:
    return _doctor_dir(f) / "fix-log.jsonl"


def read_fix_log(f: Facts) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if not f.data_dir:
        return out
    try:
        lines = _log_path(f).read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    undone = set()
    for ln in lines:
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if "undo_of" in e:
            undone.add(e["undo_of"])
        else:
            out.append(e)
    for e in out:
        e["undone"] = e.get("id") in undone
    return out[-30:]


def _append_log(f: Facts, entry: Dict[str, Any]) -> None:
    d = _doctor_dir(f)
    d.mkdir(parents=True, exist_ok=True)
    with open(str(_log_path(f)), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")


def run_plan(ctx: Ctx, f: Facts, plan: FixPlan, say: Callable[[str], None]) -> Dict[str, Any]:
    """Do what a plan says, one step at a time. Records an undo for every reversible change and writes the log."""
    if plan.manual or not plan.actions:
        raise FixError("This one has to be done by hand.")
    assert f.data_dir is not None
    stamp = _stamp()
    backup = _doctor_dir(f) / "backups" / stamp
    undo: List[Dict[str, Any]] = []
    done: List[str] = []
    ok = True
    err = ""
    try:
        for a in plan.actions:
            op = a["op"]
            if op == "private":
                _do_private(ctx, a, backup, undo, say)
            elif op == "move":
                src = Path(a["path"])
                if not src.exists():
                    continue
                dst = backup / src.name
                backup.mkdir(parents=True, exist_ok=True)
                n = 1
                while dst.exists():
                    dst = backup / ("%s.%d" % (src.name, n))
                    n += 1
                say("Moving %s to the backup folder" % src.name)
                shutil.move(str(src), str(dst))
                undo.append({"op": "move_back", "from": str(dst), "to": str(src)})
            elif op == "run":
                say(a.get("label", "Working") + " ... (this can take a few minutes)")
                rc, out = ctx.run(a["argv"], a.get("timeout", 900))
                tail = redact(" ".join(out.strip().splitlines()[-3:]))[:300]
                if rc != 0:
                    raise FixError("The installer reported a problem (code %s). %s" % (rc, tail))
            elif op == "start":
                say(a.get("label", "Starting"))
                logf = _doctor_dir(f) / "last-start.log"
                logf.parent.mkdir(parents=True, exist_ok=True)
                ctx.spawn(a["argv"], a.get("env") or {}, logf)
                _wait(ctx, a, say)
            elif op == "stop_pid":
                _stop_pid(ctx, a, say)
            elif op == "download":
                dest = Path(a["dest"])
                if dest.exists():
                    backup.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(dest), str(backup / dest.name))
                    undo.append({"op": "move_back", "from": str(backup / dest.name), "to": str(dest)})
                say("Downloading %s (%s)" % (a["label"], human_bytes(a["size"])))
                label = str(a["label"])

                def _progress(done_b: int, total: int, lab: str = label) -> None:
                    say("Downloading %s: %d%%" % (lab, 100 * done_b // max(total, 1)))

                ctx.download(a["url"], dest, a["size"], a["sha256"], _progress)
                undo.append({"op": "move_aside", "path": str(dest), "backup": str(backup)})
            else:
                raise FixError("Unknown step " + op)
            done.append(a.get("label") or op)
    except (FixError, OSError, shutil.Error) as e:
        ok, err = False, redact(str(e))[:300]
    eid = "%s-%s" % (stamp, plan.fix_id.replace(":", "_"))
    _append_log(f, {"id": eid, "time": _dt.datetime.now().isoformat(timespec="seconds"), "fix": plan.fix_id, "title": plan.title, "ok": ok,
                    "error": err, "steps": done, "undo": undo, "backup": str(backup) if backup.exists() else ""})
    return {"ok": ok, "error": err, "id": eid, "undoable": bool(undo)}


def _do_private(ctx: Ctx, a: Dict[str, Any], backup: Path, undo: List[Dict[str, Any]], say: Callable[[str], None]) -> None:
    p = Path(a["path"])
    say("Making %s private to you" % p.name)
    if ctx.os == "windows":
        backup.mkdir(parents=True, exist_ok=True)
        saved = backup / (p.name + ".acl")
        rc, out = ctx.run(["icacls", str(p), "/save", str(saved)], 15)
        if rc != 0:
            raise FixError("Windows would not let Doctor read the permissions of %s." % p.name)
        user = ctx.env.get("USERNAME") or ctx.env.get("USER") or ""
        if not user:
            raise FixError("Could not tell which Windows account you are using.")
        rc, out = ctx.run(["icacls", str(p), "/inheritance:r", "/grant:r", "%s:F" % user], 15)
        if rc != 0:
            raise FixError("Windows refused the change: " + redact(out.strip())[:150])
        undo.append({"op": "icacls_restore", "dir": str(p.parent), "file": str(saved)})
    else:
        mode = p.stat().st_mode & 0o777
        os.chmod(str(p), 0o600)
        undo.append({"op": "chmod", "path": str(p), "mode": mode})


def _wait(ctx: Ctx, a: Dict[str, Any], say: Callable[[str], None]) -> None:
    end = time.time() + 45
    while time.time() < end:
        if a.get("wait_tcp") and ctx.tcp("127.0.0.1", int(a["wait_tcp"]), 1.0):
            return
        if a.get("wait_http"):
            try:
                code, _h, _b = ctx.http(a["wait_http"], loopback=True, timeout=2)
                if code == 200:
                    return
            except OSError:
                pass
        time.sleep(1.0)
    raise FixError("It was started but did not answer within 45 seconds. Details: ~/.mewlith/doctor/last-start.log")


def _stop_pid(ctx: Ctx, a: Dict[str, Any], say: Callable[[str], None]) -> None:
    pid, port = int(a["pid"]), int(a["port"])
    say("Closing the running Mewlith server")
    if ctx.os == "windows":
        ctx.run(["taskkill", "/PID", str(pid)], 15)
    else:
        ctx.run(["kill", "-TERM", str(pid)], 10)
    end = time.time() + 20
    while time.time() < end:
        if not ctx.tcp("127.0.0.1", port, 0.5):
            return
        time.sleep(0.5)
    raise FixError("The running server did not close. Close Mewlith yourself, then press Check again (Doctor never forces a program to stop).")


def undo_entry(ctx: Ctx, f: Facts, entry_id: str) -> Dict[str, Any]:
    entry = next((e for e in read_fix_log(f) if e.get("id") == entry_id), None)
    if not entry or entry.get("undone") or not entry.get("undo"):
        raise FixError("There is nothing to undo for that change.")
    problems: List[str] = []
    for u in reversed(entry["undo"]):
        try:
            if u["op"] == "chmod":
                os.chmod(u["path"], int(u["mode"]))
            elif u["op"] == "move_back":
                dst = Path(u["to"])
                if dst.exists():
                    problems.append("%s is already there again; left as it is." % dst.name)
                    continue
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(u["from"], str(dst))
            elif u["op"] == "move_aside":
                src = Path(u["path"])
                if src.exists():
                    dst = Path(u["backup"]) / (src.name + ".undone")
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(src), str(dst))
            elif u["op"] == "icacls_restore":
                rc, _o = ctx.run(["icacls", u["dir"], "/restore", u["file"]], 20)
                if rc != 0:
                    problems.append("Windows would not restore the old permissions.")
        except (OSError, shutil.Error, KeyError) as e:
            problems.append(redact(str(e))[:120])
    _append_log(f, {"undo_of": entry_id, "time": _dt.datetime.now().isoformat(timespec="seconds")})
    return {"ok": not problems, "problems": problems}


# which fix goes with which check
CHECK_FIXES: Dict[str, str] = {
    "sec.keyperms": "keyperms", "sec.exposure": "server_local_only", "server.port": "start_server", "media.ffmpeg": "install_ffmpeg",
    "media.ffprobe": "install_ffmpeg", "media.features": "install_ffmpeg", "sys.webview2": "install_webview2", "engine.kokoro": "download_engine:kokoro",
    "engine.whisper": "download_engine:whisper", "ai.models": "clear_partial", "cfg.settings": "reset_settings", "sec.logkeys": "archive_logs",
    "ai.llamacpp": "guide:llamacpp", "net.github": "guide:internet", "net.huggingface": "guide:internet", "hw.disk": "guide:disk",
}


def attach_fixes(ctx: Ctx, f: Facts, r: Report, comp: List[Dict[str, Any]]) -> None:
    """Give every WARN/FAIL a fix_id (a doing-fix where Doctor can, otherwise a how-to) and keep components in step."""
    for c in r.checks:
        if c.status not in (WARN, FAIL):
            continue
        fid = CHECK_FIXES.get(c.id, "")
        if c.id == "ai.ollama" and "not running" in c.detail:
            fid = "start_ollama"
        if c.id == "cfg.settings" and not f.settings_error:
            fid = ""
        if c.id == "ai.llamacpp" and c.status == FAIL:
            fid = "guide:llamacpp"
        c.fix_id = fid or "check:" + c.id   # a "check:" id is a how-to built from the check's own fix text


# ---------------------------------------------------------------------------------------------- plain-English wording for the page
# id -> (short title, one sentence for when it needs attention). Anything not listed falls back to the check's own title and text.
FRIENDLY: Dict[str, Tuple[str, str]] = {
    "server.port": ("Mewlith is switched off", "Mewlith is not running, so Doctor could not look at the live app."),
    "server.health": ("Mewlith is not answering properly", "Something is using Mewlith's door (port) but it is not answering like Mewlith."),
    "server.static": ("Some Mewlith screens do not load", "Part of Mewlith's own screens failed to load, so the video editor may look broken."),
    "media.ffmpeg": ("Video tool (FFmpeg) is missing", "Without FFmpeg, Make a video cannot cut, join or save your video."),
    "media.ffprobe": ("Video tool (ffprobe) is missing", "ffprobe comes with FFmpeg. Without it Mewlith cannot read your video clips."),
    "media.features": ("The video tool is missing some abilities", "Your copy of FFmpeg is too basic: fades, transitions or saving MP4 may fail."),
    "engine.kokoro": ("Narration voice is not downloaded", "The voice that reads your script aloud is not downloaded yet."),
    "engine.whisper": ("Caption maker is not downloaded", "The tool that writes captions from speech is not downloaded yet."),
    "ai.llamacpp": ("Offline AI engine is missing", "Offline AI is turned on, but the part that runs it is not downloaded."),
    "ai.models": ("An AI model file is broken", "A downloaded AI model is unfinished or damaged and will not work."),
    "ai.ollama": ("Ollama is switched off", "Ollama is installed but not running, so Mewlith cannot use it."),
    "cfg.settings": ("Your settings file is damaged", "Mewlith cannot read its settings file, so your choices may be ignored."),
    "cfg.task.chat": ("Chat has no AI to use", "There is no AI set up for chat. Add a free key or download an offline model."),
    "cfg.task.agent": ("The assistant has no AI to use", "There is no AI that can run tools. Add a free key or an offline model."),
    "cfg.task.vision": ("Reading pictures is not set up", "No AI is set up to understand pictures. Add a free Gemini or Groq key."),
    "cfg.task.director": ("Video planning has no AI to use", "No AI is set up to plan your videos. Add a free key or offline model."),
    "hw.gpu": ("No graphics card found", "Mewlith still works, just slower. AI video clips need an NVIDIA graphics card."),
    "hw.disk": ("Your disk is almost full", "AI models are large. Free some space before downloading more."),
    "hw.ram": ("Low memory (RAM)", "This computer has little memory, so big AI models may not run."),
    "sys.webview2": ("The Mewlith window needs a Microsoft part", "Microsoft's WebView2 is missing, so the Mewlith window cannot open. The browser version still works."),
    "sys.longpaths": ("Long file names are switched off", "Windows may fail to open files with long names, which Mewlith projects can have."),
    "sys.pagefile": ("Spare memory (page file) is off or small", "When memory runs out, the computer has nowhere to spill over, so apps can crash."),
    "sys.power": ("Computer is saving power", "The power setting slows the computer down, so AI and video take longer."),
    "sys.updates": ("Updates are waiting", "Your computer has updates waiting. Restart or install them to stay safe and stable."),
    "sys.time": ("The clock or time zone looks wrong", "A wrong clock can make secure websites refuse to connect."),
    "sys.os": ("Your Windows or macOS version is old", "Your system version no longer gets security updates."),
    "sys.gpudriver": ("The graphics driver is old", "A newer graphics driver makes AI faster and avoids crashes."),
    "sec.keyperms": ("Your key file can be read by others", "Other accounts on this computer could read the file that holds your AI keys."),
    "sec.exposure": ("Mewlith is open to your network", "Other devices on your Wi-Fi or network could reach Mewlith. It should answer this computer only."),
    "sec.noauth": ("Mewlith answers without a sign-in", "Something on this computer can use Mewlith without being signed in. Update Mewlith and restart it."),
    "sec.settingskeys": ("A key is saved in your settings file", "A secret key is stored in a file that is easy to share by mistake."),
    "sec.logkeys": ("Log files contain key-like text", "Old log files may contain a secret key. Do not share them."),
    "sec.version": ("A newer Mewlith is available", "You are using an older Mewlith. Newer versions fix bugs and security problems."),
    "sec.defender": ("Antivirus is switched off", "Windows' built-in virus protection is off and no other antivirus is reporting in."),
    "sec.firewall": ("The firewall is switched off", "The firewall protects this computer from other devices on the network."),
    "sec.gatekeeper": ("A Mac safety check (Gatekeeper) is off", "Your Mac is not checking apps for known malware."),
    "sec.sip": ("A Mac safety feature (SIP) is off", "A core Mac protection is switched off."),
    "sec.ffmpeg": ("The video tool is out of date", "Your FFmpeg is old and may have known security problems."),
    "sec.registry": ("A model file does not match its fingerprint", "A downloaded engine file is not the file Mewlith expects. Do not use it."),
    "sec.settings": ("Some safety settings are loose", "The assistant is allowed to act without asking, or can reach too many folders."),
}


def _ui_check(c: Check, fixable: Dict[str, str]) -> Dict[str, Any]:
    d = c.as_dict()
    t, sentence = FRIENDLY.get(c.id, (c.title, ""))
    d["plain_title"] = t
    if c.status in (WARN, FAIL):
        d["plain"] = sentence or c.detail
    else:
        d["plain"] = c.detail if c.status == INFO else "This is fine."
    fid = getattr(c, "fix_id", "")
    if fid:
        d["fix_id"] = fid
        d["fix_kind"] = "do" if fid in fixable and fixable[fid] == "do" else "guide"
    return d


def _fix_kinds(ctx: Ctx, f: Facts, ids: List[str]) -> Dict[str, str]:
    """'do' when Doctor can carry the fix out itself on this computer, otherwise 'guide'."""
    out: Dict[str, str] = {}
    for fid in set(ids):
        if not fid or fid.startswith(("guide:", "check:")):
            out[fid] = "guide"
            continue
        try:
            plan = plan_fix(ctx, f, fid)
            out[fid] = "guide" if plan.manual else "do"
        except FixError:
            out[fid] = "guide"
    return out


def build_ui_report(ctx: Ctx, only: Optional[Sequence[str]] = None) -> Tuple[Dict[str, Any], Report, Facts, List[Dict[str, Any]]]:
    report, facts = run_all(ctx, only)
    comp = build_inventory(ctx, facts, report) if not only else []
    attach_fixes(ctx, facts, report, comp)
    ids = [getattr(c, "fix_id", "") for c in report.checks] + [x["fix_id"] for x in comp]
    kinds = _fix_kinds(ctx, facts, [i for i in ids if i])
    for x in comp:
        x["fix_kind"] = kinds.get(x["fix_id"], "guide") if x["fix_id"] else ""
    data = build_json(ctx, report, facts, comp)
    data["checks"] = [_ui_check(c, kinds) for c in report.checks]
    data["history"] = read_fix_log(facts) if facts.data_dir else []
    return data, report, facts, comp


PAGE_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Mewlith Doctor</title>
<style nonce="__NONCE__">
:root{--bg:#f5f6fa;--card:#fff;--ink:#14161f;--mute:#555b6e;--line:#d9dce6;--ok:#117a3d;--okbg:#e6f6ec;--warn:#8a5a00;--warnbg:#fff3d6;--bad:#b3261e;--badbg:#fde8e6;--info:#3b4a6b;--infobg:#eceff6;--brand:#4b2fc4;--brandink:#fff}
@media (prefers-color-scheme:dark){:root{--bg:#12141b;--card:#1b1e28;--ink:#eef0f7;--mute:#a3a9bd;--line:#323648;--ok:#5ad88a;--okbg:#14301f;--warn:#ffcc66;--warnbg:#3a2d10;--bad:#ff8a80;--badbg:#3d1a18;--info:#aab6d6;--infobg:#232837;--brand:#8e7bff;--brandink:#0d0b1f}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:18px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:940px;margin:0 auto;padding:16px 16px 80px}
h1{font-size:1.1rem;margin:8px 0;color:var(--mute);font-weight:600;letter-spacing:.02em}
.demo{background:var(--warnbg);color:var(--warn);border:2px dashed var(--warn);padding:8px 12px;border-radius:10px;margin:8px 0;font-size:.9rem}
.summary{display:flex;gap:18px;align-items:center;background:var(--card);border:2px solid var(--line);border-radius:20px;padding:22px;margin:8px 0 16px}
.summary .big{font-size:2.1rem;line-height:1.15;font-weight:800;margin:0}
.summary .sub{margin:4px 0 0;color:var(--mute)}
.summary .badge{flex:none;width:76px;height:76px;border-radius:50%;display:grid;place-items:center;font-size:2.4rem;font-weight:800}
.summary.good{border-color:var(--ok)}.summary.good .badge{background:var(--okbg);color:var(--ok)}
.summary.some{border-color:var(--warn)}.summary.some .badge{background:var(--warnbg);color:var(--warn)}
.summary.bad{border-color:var(--bad)}.summary.bad .badge{background:var(--badbg);color:var(--bad)}
.summary.wait .badge{background:var(--infobg);color:var(--info)}
.summary .grow{flex:1;min-width:0}
button{font:inherit;cursor:pointer}
.btn{min-height:52px;padding:10px 22px;border-radius:14px;border:2px solid var(--brand);background:var(--brand);color:var(--brandink);font-weight:700}
.btn.second{background:transparent;color:var(--brand)}
.btn:disabled{opacity:.55;cursor:wait}
:focus-visible{outline:4px solid #ffb300;outline-offset:2px}
[role=tablist]{display:flex;gap:8px;flex-wrap:wrap;margin:6px 0 14px}
[role=tab]{flex:1;min-width:130px;min-height:54px;padding:8px 14px;border-radius:14px;border:2px solid var(--line);background:var(--card);color:var(--ink);font-weight:700}
[role=tab][aria-selected=true]{border-color:var(--brand);box-shadow:inset 0 -5px 0 var(--brand)}
.count{display:inline-block;min-width:1.6em;padding:0 .45em;margin-left:.4em;border-radius:99px;background:var(--badbg);color:var(--bad);font-size:.85rem}
.count.zero{background:var(--okbg);color:var(--ok)}
h2{font-size:1.25rem;margin:22px 0 8px}
.card{display:flex;gap:14px;background:var(--card);border:2px solid var(--line);border-left-width:10px;border-radius:16px;padding:14px 16px;margin:10px 0}
.card.bad{border-left-color:var(--bad)}.card.warn{border-left-color:var(--warn)}.card.ok{border-left-color:var(--ok)}.card.info{border-left-color:var(--info)}
.icon{flex:none;width:40px;height:40px;border-radius:50%;display:grid;place-items:center;font-weight:800;font-size:1.2rem}
.bad .icon{background:var(--badbg);color:var(--bad)}.warn .icon{background:var(--warnbg);color:var(--warn)}.ok .icon{background:var(--okbg);color:var(--ok)}.info .icon{background:var(--infobg);color:var(--info)}
.body{flex:1;min-width:0}
.card h3{margin:0 0 2px;font-size:1.1rem}
.pill{display:inline-block;font-size:.78rem;font-weight:700;padding:1px 10px;border-radius:99px;margin-left:8px;vertical-align:middle}
.bad .pill{background:var(--badbg);color:var(--bad)}.warn .pill{background:var(--warnbg);color:var(--warn)}.ok .pill{background:var(--okbg);color:var(--ok)}.info .pill{background:var(--infobg);color:var(--info)}
.card p{margin:2px 0 8px}
.actions{margin:6px 0}
details{margin-top:8px;color:var(--mute);font-size:.92rem}
summary{cursor:pointer;min-height:32px}
pre{white-space:pre-wrap;word-break:break-word;background:var(--infobg);padding:10px;border-radius:10px;margin:6px 0;font:.88rem ui-monospace,Consolas,monospace;color:var(--ink)}
.cmd{display:flex;gap:8px;align-items:flex-start}.cmd pre{flex:1;margin:6px 0}
.copy{flex:none;min-height:40px;padding:4px 14px;border-radius:10px;border:2px solid var(--brand);background:transparent;color:var(--brand);font-weight:700;margin-top:6px}
.needs{background:var(--card);border:2px solid var(--line);border-radius:16px;padding:6px 14px}
.row{display:flex;gap:12px;align-items:center;flex-wrap:wrap;padding:10px 0;border-bottom:1px solid var(--line)}
.row:last-child{border-bottom:0}
.row .name{flex:1 1 220px;min-width:0}.row .name small{display:block;color:var(--mute)}
.row .st{flex:none;font-weight:700;padding:3px 12px;border-radius:99px}
.st.installed,.st.working{background:var(--okbg);color:var(--ok)}.st.missing,.st.unreachable{background:var(--badbg);color:var(--bad)}.st.not_running{background:var(--warnbg);color:var(--warn)}.st.not_needed,.st.unchecked{background:var(--infobg);color:var(--info)}
.st.optional{background:var(--infobg);color:var(--info)}
.row .ver{flex:none;color:var(--mute);font-size:.9rem}
.row .btn{min-height:44px;padding:6px 16px}
.quiet{color:var(--mute)}
dialog{max-width:640px;width:calc(100% - 24px);border:3px solid var(--brand);border-radius:20px;background:var(--card);color:var(--ink);padding:22px}
dialog::backdrop{background:rgba(0,0,0,.55)}
dialog h2{margin-top:0}
dialog ol{padding-left:1.3em}dialog li{margin:6px 0}
.note{border-radius:12px;padding:8px 12px;margin:8px 0;background:var(--infobg);font-size:.95rem}
.note.admin{background:var(--warnbg);color:var(--warn)}
.dlgactions{display:flex;gap:10px;flex-wrap:wrap;margin-top:16px}
.progress{font-weight:600;min-height:2em}
.spin{display:inline-block;width:1em;height:1em;border:3px solid var(--line);border-top-color:var(--brand);border-radius:50%;animation:s 1s linear infinite;vertical-align:-2px;margin-right:8px}
@keyframes s{to{transform:rotate(360deg)}}
@media (prefers-reduced-motion:reduce){.spin{animation:none}}
.hist{font-size:.95rem}
.sr{position:absolute;left:-9999px}
@media (max-width:560px){body{font-size:17px}.summary{flex-direction:column;align-items:flex-start;padding:16px}.summary .big{font-size:1.7rem}.card{padding:12px}.btn{width:100%}.row .btn{width:100%}.cmd{flex-direction:column}.copy{width:100%}[role=tab]{min-width:0;flex:1 1 30%;padding:6px}}
</style>
</head>
<body>
<main>
<h1>Mewlith Doctor</h1>
<div id="demo" class="demo" hidden>Demo with sample data. Nothing on your computer is read or changed.</div>
<section id="summary" class="summary wait" aria-live="polite"><div class="badge" aria-hidden="true">…</div><div class="grow"><p class="big" id="sumbig">Checking your computer…</p><p class="sub" id="sumsub">This takes a few seconds. Nothing is changed.</p></div><button class="btn second" id="recheck" type="button">Check again</button></section>
<div role="tablist" aria-label="Doctor sections" id="tabs"></div>
<div id="panel" role="tabpanel" tabindex="-1"></div>
</main>
<dialog id="dlg" aria-labelledby="dlgt"><h2 id="dlgt"></h2><div id="dlgb"></div><div class="dlgactions" id="dlga"></div></dialog>
<script nonce="__NONCE__">
"use strict";
var CSRF="__CSRF__", DEMO=__DEMO__;
var TABS=[["health","Health"],["security","Security"],["settings","Settings"]];
var SECTION_TAB={"Security":"security","System settings":"settings"};
var tab="health", data=null, busy=false;
function el(tag,props){var e=document.createElement(tag);props=props||{};for(var k in props){if(k==="text")e.textContent=props[k];else if(k==="class")e.className=props[k];else if(k.slice(0,2)==="on")e.addEventListener(k.slice(2),props[k]);else e.setAttribute(k,props[k]);}
 for(var i=2;i<arguments.length;i++){var c=arguments[i];if(c==null)continue;e.appendChild(typeof c==="string"?document.createTextNode(c):c);}return e;}
function api(path,body){var o={method:body===undefined?"GET":"POST",credentials:"same-origin",headers:{"X-CSRF":CSRF}};if(body!==undefined){o.headers["Content-Type"]="application/json";o.body=JSON.stringify(body);}
 return fetch(path,o).then(function(r){return r.json().then(function(j){if(!r.ok)throw new Error(j.error||("Error "+r.status));return j;});});}
function copyText(t,btn){function done(){var o=btn.textContent;btn.textContent="Copied";setTimeout(function(){btn.textContent=o;},1500);}
 if(navigator.clipboard&&window.isSecureContext){navigator.clipboard.writeText(t).then(done,fallback);}else fallback();
 function fallback(){var ta=el("textarea",{"aria-hidden":"true"});ta.value=t;ta.style.position="fixed";ta.style.opacity="0";document.body.appendChild(ta);ta.select();try{document.execCommand("copy");done();}catch(e){btn.textContent="Press Ctrl+C";}ta.remove();}}
function cmdBox(text){return el("div",{class:"cmd"},el("pre",{text:text}),el("button",{class:"copy",type:"button","aria-label":"Copy this command",onclick:function(ev){copyText(text,ev.currentTarget);}},"Copy"));}
var LOOK={PASS:["ok","✓","Good"],INFO:["info","i","For your information"],WARN:["warn","!","Worth fixing"],FAIL:["bad","✕","Needs fixing"]};
function checkCard(c){
 var look=LOOK[c.status]||LOOK.INFO, sev=c.severity&&(c.status==="WARN"||c.status==="FAIL")?(" · "+c.severity+" risk"):"";
 var card=el("article",{class:"card "+look[0]});
 var body=el("div",{class:"body"},el("h3",null,c.plain_title||c.title,el("span",{class:"pill",text:look[2]+sev})),el("p",{text:c.plain||c.detail}));
 if((c.status==="WARN"||c.status==="FAIL")&&c.fix_id){body.appendChild(el("div",{class:"actions"},el("button",{class:"btn",type:"button","aria-label":"Fix it: "+(c.plain_title||c.title),onclick:function(){startFix(c.fix_id,c.id);}},"Fix it")));}
 var det=el("details",null,el("summary",null,"Show technical details"));
 det.appendChild(el("pre",{text:c.detail||"(no extra detail)"}));
 if(c.fix)det.appendChild(el("p",{text:"What to do: "+c.fix}));
 if(c.command)det.appendChild(cmdBox(c.command));
 det.appendChild(el("p",{class:"quiet",text:"Check: "+c.id+(c.severity?" · severity "+c.severity:"")}));
 body.appendChild(det);card.appendChild(el("div",{class:"icon","aria-hidden":"true",text:look[1]}));card.appendChild(body);return card;}
function compRow(x){
 var st=x.state,txt=x.status_text;if(x.optional&&(st==="missing")){txt="Missing (optional)";st="not_needed";}
 var row=el("div",{class:"row"},el("div",{class:"name"},x.name,el("small",{text:x.note||x.plain||""})),
  el("span",{class:"st "+st,text:txt}),x.version?el("span",{class:"ver",text:x.version}):null);
 if(x.fix_id&&(x.state==="missing"||x.state==="not_running"||x.state==="unreachable")){row.appendChild(el("button",{class:"btn"+(x.optional?" second":""),type:"button","aria-label":"Fix it: "+x.name,onclick:function(){startFix(x.fix_id,x.id);}},"Fix it"));}
 return row;}
var SEV={critical:0,high:1,medium:2,low:3,"":4};
function problems(list){return list.filter(function(c){return c.status==="WARN"||c.status==="FAIL";}).sort(function(a,b){return (SEV[a.severity||""]-SEV[b.severity||""])||(a.status==="FAIL"?-1:1)-(b.status==="FAIL"?-1:1);});}
function tabOf(c){return SECTION_TAB[c.section]||"health";}
function render(){
 var s=data.summary,all=data.checks,bad=problems(all);
 var box=document.getElementById("summary");box.className="summary "+(bad.length===0?"good":(s.fail>0||s.security_issues.critical>0?"bad":"some"));
 box.querySelector(".badge").textContent=bad.length===0?"✓":"!";
 document.getElementById("sumbig").textContent=bad.length===0?"All good":(bad.length===1?"1 thing needs attention":bad.length+" things need attention");
 var sc=s.security_issues,secN=sc.critical+sc.high+sc.medium+sc.low;
 document.getElementById("sumsub").textContent=bad.length===0?"Mewlith and your computer look healthy. Nothing was changed.":(secN?secN+" of them "+(secN===1?"is":"are")+" about safety. ":"")+"Open a card and press Fix it. Doctor always explains first and asks before it changes anything.";
 document.getElementById("demo").hidden=!DEMO;
 var tabs=document.getElementById("tabs");tabs.textContent="";
 TABS.forEach(function(t,i){var n=problems(all.filter(function(c){return tabOf(c)===t[0];})).length+(t[0]==="health"?data.components.filter(function(x){return !x.optional&&(x.state==="missing"||x.state==="not_running"||x.state==="unreachable");}).length*0:0);
  var b=el("button",{role:"tab",type:"button",id:"tab-"+t[0],"aria-selected":String(tab===t[0]),"aria-controls":"panel",tabindex:tab===t[0]?"0":"-1",onclick:function(){tab=t[0];render();},onkeydown:function(ev){var d=ev.key==="ArrowRight"?1:ev.key==="ArrowLeft"?-1:0;if(d){tab=TABS[(i+d+TABS.length)%TABS.length][0];render();document.getElementById("tab-"+tab).focus();}}},t[1],el("span",{class:"count"+(n?"":" zero"),text:n?String(n):"✓","aria-label":n?(n+" to fix"):"all good"}));tabs.appendChild(b);});
 var panel=document.getElementById("panel");panel.textContent="";panel.setAttribute("aria-labelledby","tab-"+tab);
 var mine=all.filter(function(c){return tabOf(c)===tab;});
 if(tab==="health"){panel.appendChild(el("h2",{text:"What Mewlith needs"}));var nd=el("div",{class:"needs"});data.components.forEach(function(x){nd.appendChild(compRow(x));});panel.appendChild(nd);}
 if(tab==="security"){panel.appendChild(el("p",{class:"quiet",text:"These checks look for ways someone else could get into Mewlith or your keys. Doctor only looks. It never turns a protection off."}));}
 if(tab==="settings"){panel.appendChild(el("p",{class:"quiet",text:"These are your computer's own settings that matter to Mewlith. Doctor only reads them."}));}
 var pr=problems(mine);
 panel.appendChild(el("h2",{text:pr.length?"Needs your attention ("+pr.length+")":"Nothing needs fixing here"}));
 pr.forEach(function(c){panel.appendChild(checkCard(c));});
 var okc=mine.filter(function(c){return c.status==="PASS"||c.status==="INFO";});
 if(okc.length){var d=el("details",{class:"hist"},el("summary",{text:"Everything else ("+okc.length+" fine or for information)"}));okc.forEach(function(c){d.appendChild(checkCard(c));});panel.appendChild(d);}
 if(tab==="health"&&data.history&&data.history.length){panel.appendChild(el("h2",{text:"What Doctor changed"}));data.history.slice().reverse().forEach(function(h){
   var r=el("div",{class:"row"},el("div",{class:"name"},h.title,el("small",{text:h.time+(h.ok?"":" · did not finish: "+(h.error||""))+(h.undone?" · undone":"")})));
   if(h.undo&&h.undo.length&&!h.undone&&h.ok)r.appendChild(el("button",{class:"btn second",type:"button",onclick:function(){undo(h.id);}},"Undo"));panel.appendChild(r);});}
 var tail=el("p",{class:"quiet"},"To keep a copy of this check or send it to someone who helps you, ask for the command that saves a report (--json). It hides your keys.");panel.appendChild(tail);}
function setBusy(b){busy=b;document.getElementById("recheck").disabled=b;}
function load(){setBusy(true);var box=document.getElementById("summary");box.className="summary wait";box.querySelector(".badge").textContent="…";document.getElementById("sumbig").textContent="Checking your computer…";document.getElementById("sumsub").textContent="This takes a few seconds. Nothing is changed.";
 return poll();}
function poll(){return api("/api/report").then(function(j){if(j.scanning){return new Promise(function(res){setTimeout(function(){res(poll());},800);});}data=j.report;DEMO=!!j.demo;setBusy(false);render();}).catch(function(e){setBusy(false);document.getElementById("sumbig").textContent="Doctor lost touch with this page";document.getElementById("sumsub").textContent=e.message+" Close this tab and open Mewlith Doctor again.";});}
function rescan(){return api("/api/scan",{}).then(load);}
document.getElementById("recheck").addEventListener("click",rescan);
var dlg=document.getElementById("dlg");
function closeDlg(){if(dlg.open)dlg.close();}
dlg.addEventListener("cancel",function(ev){if(dlg.dataset.locked==="1")ev.preventDefault();});
function startFix(fixId,checkId){dlg.dataset.locked="0";document.getElementById("dlgt").textContent="One moment…";var b=document.getElementById("dlgb");b.textContent="";var a=document.getElementById("dlga");a.textContent="";if(!dlg.open)dlg.showModal();
 api("/api/fix/plan",{fix_id:fixId,check_id:checkId||""}).then(showPlan).catch(function(e){document.getElementById("dlgt").textContent="Doctor could not prepare this";b.textContent=e.message;a.appendChild(el("button",{class:"btn",type:"button",onclick:closeDlg},"Close"));});}
function showPlan(p){var t=document.getElementById("dlgt"),b=document.getElementById("dlgb"),a=document.getElementById("dlga");t.textContent=p.title;b.textContent="";a.textContent="";
 b.appendChild(el("p",{text:p.summary}));
 if(p.steps.length){b.appendChild(el("p",{class:"quiet"},p.manual?"Here is how:":"Here is exactly what will happen:"));var ol=el("ol");p.steps.forEach(function(s){ol.appendChild(el("li",{text:s}));});b.appendChild(ol);}
 if(p.needs_admin)b.appendChild(el("div",{class:"note admin",text:"Permission needed. "+p.admin_note}));
 else if(p.admin_note)b.appendChild(el("div",{class:"note",text:p.admin_note}));
 if(p.backup_note)b.appendChild(el("div",{class:"note",text:"Backup: "+p.backup_note}));
 if(p.undo_note)b.appendChild(el("div",{class:"note",text:"Undo: "+p.undo_note}));
 if(!p.manual)b.appendChild(el("div",{class:"note",text:"Doctor will not touch your API keys, will not send anything anywhere, and will not turn any protection off."}));
 (p.commands||[]).forEach(function(c){b.appendChild(cmdBox(c));});
 if(p.link)b.appendChild(el("p",null,el("a",{href:p.link,target:"_blank",rel:"noopener noreferrer",text:"Open the official page"})));
 if(p.manual){a.appendChild(el("button",{class:"btn",type:"button",onclick:closeDlg},"Got it"));}
 else{var go=el("button",{class:"btn",type:"button",onclick:function(){apply(p);}},"Fix");a.appendChild(go);a.appendChild(el("button",{class:"btn second",type:"button",onclick:closeDlg},"Not now"));go.focus();}}
function apply(p){dlg.dataset.locked="1";var b=document.getElementById("dlgb"),a=document.getElementById("dlga"),t=document.getElementById("dlgt");t.textContent=p.title;a.textContent="";b.textContent="";
 var prog=el("p",{class:"progress","aria-live":"polite"},el("span",{class:"spin","aria-hidden":"true"}),"Starting…");b.appendChild(prog);
 api("/api/fix/apply",{plan_id:p.plan_id}).then(function(j){return watch(j.job,prog);}).then(function(res){finish(res);}).catch(function(e){dlg.dataset.locked="0";prog.textContent=e.message;a.appendChild(el("button",{class:"btn",type:"button",onclick:closeDlg},"Close"));});}
function watch(id,prog){return new Promise(function(resolve,reject){(function tick(){api("/api/job?id="+encodeURIComponent(id)).then(function(j){var last=j.lines.length?j.lines[j.lines.length-1]:"Working…";prog.textContent="";prog.appendChild(el("span",{class:"spin","aria-hidden":"true"}));prog.appendChild(document.createTextNode(last));
  if(j.state==="running")setTimeout(tick,900);else resolve(j);}).catch(reject);})();});}
function finish(j){dlg.dataset.locked="0";var t=document.getElementById("dlgt"),b=document.getElementById("dlgb"),a=document.getElementById("dlga");b.textContent="";a.textContent="";var r=j.result||{};
 t.textContent=r.ok?"Done":"This did not finish";b.appendChild(el("p",{text:r.ok?(r.message||"The fix finished. Doctor is checking again now."):(r.error||"Something went wrong.")}));
 if(r.ok&&r.undoable)b.appendChild(el("p",{class:"quiet",text:"You can undo this from “What Doctor changed” on the Health tab."}));
 a.appendChild(el("button",{class:"btn",type:"button",onclick:function(){closeDlg();rescan();}},"Check again"));a.firstChild.focus();}
function undo(id){api("/api/undo",{id:id}).then(function(j){alert(j.ok?"Undone.":"Undone, but: "+j.problems.join(" "));rescan();}).catch(function(e){alert(e.message);});}
setInterval(function(){fetch("/api/ping",{method:"POST",credentials:"same-origin",headers:{"X-CSRF":CSRF,"Content-Type":"application/json"},body:"{}"}).catch(function(){});},10000);
window.addEventListener("pagehide",function(){fetch("/api/bye",{method:"POST",credentials:"same-origin",keepalive:true,headers:{"X-CSRF":CSRF,"Content-Type":"application/json"},body:"{}"}).catch(function(){});});
load();
</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------------------------- the double-click page (127.0.0.1 only)
class DoctorUI:
    """A tiny local web page. Listens on 127.0.0.1 on a random port. The first visit needs a one-time token that is swapped for a
    cookie; every POST needs the page's CSRF token, a matching Origin and JSON content. It shuts itself down when the page
    closes, when the page stops answering, or after 30 minutes with nobody using it."""

    IDLE_SECONDS = 30 * 60
    SILENCE_SECONDS = 150          # background tabs slow their timers a lot, so be patient with the heartbeat
    BYE_GRACE = 6                  # a reload also says goodbye; wait a moment for the page to come back

    def __init__(self, ctx: Ctx, args: argparse.Namespace, scan_fn: Optional[Callable[[], Dict[str, Any]]] = None, demo: bool = False,
                 idle_seconds: Optional[float] = None):
        import secrets
        import threading
        self.threading = threading
        self.ctx, self.args, self.demo = ctx, args, demo
        self.token = secrets.token_urlsafe(24)
        self.token_used = False
        self.session = secrets.token_urlsafe(24)
        self.csrf = secrets.token_urlsafe(24)
        self.nonce = secrets.token_urlsafe(12)
        self.lock = threading.Lock()
        self.report: Optional[Dict[str, Any]] = None
        self.facts: Optional[Facts] = None
        self.checks: Dict[str, Check] = {}
        self.scanning = False
        self.scan_fn = scan_fn
        self.plans: Dict[str, Tuple[FixPlan, float]] = {}
        self.jobs: Dict[str, Dict[str, Any]] = {}
        self.busy = False
        self.started = time.time()
        self.last_ping = time.time()
        self.last_activity = time.time()
        self.bye_at = 0.0
        self.opened = False
        self.idle_seconds = idle_seconds if idle_seconds is not None else self.IDLE_SECONDS
        self.httpd: Any = None
        self.port = 0
        self.stopped = False

    # -- scanning
    def start_scan(self) -> None:
        with self.lock:
            if self.scanning:
                return
            self.scanning = True
        self.threading.Thread(target=self._scan, daemon=True).start()

    def _scan(self) -> None:
        try:
            if self.scan_fn:
                data = self.scan_fn()
                facts = None
                checks: Dict[str, Check] = {}
            else:
                data, report, facts, _comp = build_ui_report(self.ctx, self.args.only)
                checks = {c.id: c for c in report.checks}
            with self.lock:
                self.report, self.facts, self.checks = data, facts, checks
        except Exception as e:  # noqa: BLE001 - a crashed scan must show as a message, not hang the page
            with self.lock:
                self.report = {"error": e.__class__.__name__}
        finally:
            with self.lock:
                self.scanning = False

    # -- fixes
    def plan(self, fix_id: str, check_id: str) -> Dict[str, Any]:
        if self.demo or self.facts is None:
            p = demo_plan(fix_id)
        else:
            if fix_id.startswith("check:"):
                c = self.checks.get(fix_id[6:])
                p = FixPlan(fix_id, "How to fix this", (FRIENDLY.get(c.id, ("", ""))[1] or c.detail) if c else "Doctor cannot do this one for you.")
                p.manual = True
                p.steps = [c.fix] if c and c.fix else ["Follow the advice under Show technical details."]
                p.commands = [c.command] if c and c.command else []
            else:
                p = plan_fix(self.ctx, self.facts, fix_id, self.checks.get(check_id))
        import secrets
        pid = secrets.token_urlsafe(10)
        with self.lock:
            now = time.time()
            self.plans = {k: v for k, v in self.plans.items() if now - v[1] < 900}
            self.plans[pid] = (p, now)
        d = p.as_dict()
        d["plan_id"] = pid
        return d

    def apply(self, plan_id: str) -> str:
        import secrets
        with self.lock:
            item = self.plans.pop(plan_id, None)
            if not item:
                raise FixError("That fix expired. Press Fix it again.")
            if self.busy:
                self.plans[plan_id] = item
                raise FixError("Another fix is still running.")
            self.busy = True
        job_id = secrets.token_urlsafe(8)
        job: Dict[str, Any] = {"state": "running", "lines": [], "result": None}
        self.jobs[job_id] = job
        plan = item[0]

        def say(msg: str) -> None:
            job["lines"].append(redact(msg))

        def work() -> None:
            try:
                if self.demo or self.facts is None:
                    for m in ("Checking…", "Pretending to fix…"):
                        say(m)
                        time.sleep(0.6)
                    job["result"] = {"ok": True, "message": "Demo only. Nothing was changed.", "undoable": False}
                else:
                    res = run_plan(self.ctx, self.facts, plan, say)
                    if res["ok"]:
                        res["message"] = "The fix finished. Doctor is checking again now."
                    job["result"] = res
            except (FixError, OSError) as e:
                job["result"] = {"ok": False, "error": redact(str(e))[:300]}
            finally:
                job["state"] = "done"
                with self.lock:
                    self.busy = False
                self.start_scan()

        self.threading.Thread(target=work, daemon=True).start()
        return job_id

    def undo(self, entry_id: str) -> Dict[str, Any]:
        if self.demo or self.facts is None:
            return {"ok": True, "problems": []}
        res = undo_entry(self.ctx, self.facts, entry_id)
        self.start_scan()
        return res

    # -- lifecycle
    def watchdog(self) -> None:
        while not self.stopped:
            time.sleep(0.5)
            now = time.time()
            if self.bye_at and now >= self.bye_at:
                return self.stop("page closed")
            if self.opened and now - self.last_ping > self.SILENCE_SECONDS:
                return self.stop("page stopped answering")
            if now - self.last_activity > self.idle_seconds:
                return self.stop("idle")
            if not self.opened and now - self.started > 600:
                return self.stop("never opened")

    def stop(self, why: str) -> None:
        if self.stopped:
            return
        self.stopped = True
        self.stop_reason = why
        if self.httpd is not None:
            self.threading.Thread(target=self.httpd.shutdown, daemon=True).start()

    def make_server(self) -> Any:
        import http.server
        import secrets
        ui = self

        class Handler(http.server.BaseHTTPRequestHandler):
            server_version = "MewlithDoctor"
            sys_version = ""

            def log_message(self, *a: Any) -> None:  # quiet
                return

            # -- helpers
            def _hdrs(self, code: int, ctype: str, extra: Optional[Dict[str, str]] = None, length: int = 0) -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(length))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Cross-Origin-Resource-Policy", "same-origin")
                self.send_header("X-Frame-Options", "DENY")
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()

            def _json(self, code: int, obj: Any) -> None:
                b = json.dumps(obj).encode("utf-8")
                self._hdrs(code, "application/json; charset=utf-8", None, len(b))
                self.wfile.write(b)

            def _html(self, code: int, text: str, csp: bool = False) -> None:
                b = text.encode("utf-8")
                extra = {"Content-Security-Policy": "default-src 'none'; script-src 'nonce-%s'; style-src 'nonce-%s'; connect-src 'self'; base-uri 'none'; "
                                                    "form-action 'none'; frame-ancestors 'none'" % (ui.nonce, ui.nonce)} if csp else {}
                self._hdrs(code, "text/html; charset=utf-8", extra, len(b))
                self.wfile.write(b)

            def _host_ok(self) -> bool:
                host = (self.headers.get("Host") or "").lower()
                return host in ("127.0.0.1:%d" % ui.port, "localhost:%d" % ui.port)

            def _cookie_ok(self) -> bool:
                for part in (self.headers.get("Cookie") or "").split(";"):
                    k, _, v = part.strip().partition("=")
                    if k == "mdsess" and secrets.compare_digest(v, ui.session):
                        return True
                return False

            def _post_ok(self) -> bool:
                origin = self.headers.get("Origin")
                if origin and origin not in ("http://127.0.0.1:%d" % ui.port, "http://localhost:%d" % ui.port):
                    return False
                if not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
                    return False
                return secrets.compare_digest(self.headers.get("X-CSRF") or "", ui.csrf)

            def _body(self) -> Dict[str, Any]:
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    n = 0
                if n < 0 or n > 20000:
                    return {}
                try:
                    j = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                except ValueError:
                    return {}
                return j if isinstance(j, dict) else {}

            # -- routes
            def do_GET(self) -> None:  # noqa: N802
                if not self._host_ok():
                    return self._html(403, "<p>Not allowed.</p>")
                u = urllib.parse.urlparse(self.path)
                q = urllib.parse.parse_qs(u.query)
                if u.path == "/":
                    t = (q.get("t") or [""])[0]
                    if t:
                        if not ui.token_used and secrets.compare_digest(t, ui.token):
                            ui.token_used = True
                            ui.opened = True
                            ui.last_ping = ui.last_activity = time.time()
                            self._hdrs(302, "text/plain", {"Location": "/", "Set-Cookie": "mdsess=%s; HttpOnly; SameSite=Strict; Path=/" % ui.session})
                            return
                        return self._html(403, "<p style='font:18px system-ui;max-width:32em;margin:3em auto'>This link was already used. "
                                               "Close this tab and open Mewlith Doctor again from its icon.</p>")
                    if not self._cookie_ok():
                        return self._html(403, "<p style='font:18px system-ui;max-width:32em;margin:3em auto'>Please open Mewlith Doctor from its icon. "
                                               "This page only works from the link Doctor opens for you.</p>")
                    ui.last_activity = time.time()
                    if ui.report is None and not ui.scanning:
                        ui.start_scan()
                    page = PAGE_HTML.replace("__NONCE__", ui.nonce).replace("__CSRF__", ui.csrf).replace("__DEMO__", "true" if ui.demo else "false")
                    return self._html(200, page, csp=True)
                if not self._cookie_ok():
                    return self._json(403, {"error": "Please open Doctor from its icon."})
                if u.path == "/api/report":
                    ui.last_activity = time.time()
                    with ui.lock:
                        if ui.scanning or ui.report is None:
                            return self._json(200, {"scanning": True})
                        if "error" in ui.report and "checks" not in ui.report:
                            return self._json(500, {"error": "The check stopped early (%s). Press Check again." % ui.report["error"]})
                        return self._json(200, {"scanning": False, "report": ui.report, "demo": ui.demo})
                if u.path == "/api/job":
                    job = ui.jobs.get((q.get("id") or [""])[0])
                    if not job:
                        return self._json(404, {"error": "Unknown job."})
                    return self._json(200, {"state": job["state"], "lines": job["lines"][-20:], "result": job["result"]})
                return self._json(404, {"error": "Not found."})

            def do_POST(self) -> None:  # noqa: N802
                if not self._host_ok() or not self._cookie_ok() or not self._post_ok():
                    return self._json(403, {"error": "That request was not allowed."})
                path = urllib.parse.urlparse(self.path).path
                body = self._body()
                now = time.time()
                if path == "/api/ping":
                    ui.last_ping = now
                    ui.bye_at = 0.0
                    return self._json(200, {"ok": True})
                if path == "/api/bye":
                    ui.bye_at = now + ui.BYE_GRACE
                    return self._json(200, {"ok": True})
                ui.last_activity = now
                ui.last_ping = now
                ui.bye_at = 0.0
                try:
                    if path == "/api/scan":
                        ui.start_scan()
                        return self._json(200, {"ok": True})
                    if path == "/api/fix/plan":
                        return self._json(200, ui.plan(str(body.get("fix_id") or "")[:80], str(body.get("check_id") or "")[:80]))
                    if path == "/api/fix/apply":
                        return self._json(200, {"job": ui.apply(str(body.get("plan_id") or ""))})
                    if path == "/api/undo":
                        return self._json(200, ui.undo(str(body.get("id") or "")[:120]))
                except FixError as e:
                    return self._json(400, {"error": str(e)})
                return self._json(404, {"error": "Not found."})

        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd = httpd
        self.port = httpd.server_address[1]
        return httpd

    def url(self) -> str:
        return "http://127.0.0.1:%d/?t=%s" % (self.port, self.token)

    def serve(self, open_browser: bool = True, say: Callable[[str], None] = print) -> str:
        httpd = self.make_server()
        self.stop_reason = ""
        self.threading.Thread(target=self.watchdog, daemon=True).start()
        say("Mewlith Doctor is open in your browser. Keep this window open while you use it.")
        say("If nothing opens, copy this link into your browser:  " + self.url())
        if open_browser:
            import webbrowser
            try:
                webbrowser.open(self.url())
            except Exception:  # noqa: BLE001 - no browser available; the link above still works
                pass
        try:
            httpd.serve_forever(poll_interval=0.3)
        except KeyboardInterrupt:
            self.stop("closed from the keyboard")
        finally:
            httpd.server_close()
        say("Mewlith Doctor closed (%s)." % (self.stop_reason or "done"))
        return self.stop_reason


class _DemoCtx(Ctx):
    """Pretends to be a Windows PC with winget, so the demo page can show realistic fix plans. Touches nothing."""

    def __init__(self) -> None:
        super().__init__(argparse.Namespace(no_network=True), env={}, home=Path("C:/Users/demo"), system="Windows")

    def which(self, name: str, extra: Sequence[str] = ()) -> Optional[str]:
        return "C:\\Windows\\winget.exe" if name == "winget" else None


def demo_plan(fix_id: str) -> FixPlan:
    """Plans shown by the demo page. Pressing Fix on the demo page changes nothing."""
    if fix_id in INSTALLS:
        p = _plan_install(_DemoCtx(), Facts(), fix_id)
    elif fix_id == "keyperms":
        p = FixPlan(fix_id, "Make your key file private", "Your key file can be read by other accounts on this computer.")
        p.steps = ["Doctor will change who is allowed to open .env so only your account can.", "Doctor does not open the file or read any key. Only the permission changes.",
                   "Mewlith keeps working exactly as before."]
        p.backup_note = "The old permissions are saved first."
        p.undo_note = "Undo restores the old permissions."
    elif fix_id == "server_local_only":
        p = FixPlan(fix_id, "Keep Mewlith on this computer only", "Mewlith is open to other devices on your network.")
        p.steps = ["Doctor will close the Mewlith server that is running now. Anything you were doing in Mewlith may need a refresh.",
                   "Doctor will start it again so that it answers this computer only (127.0.0.1), with your saved settings.",
                   "Doctor will then check that it is no longer visible to other devices."]
        p.undo_note = "Undo is not offered for this."
    elif fix_id == "start_ollama":
        p = FixPlan(fix_id, "Start Ollama", "Ollama is installed but switched off.")
        p.steps = ["Doctor will start Ollama in the background. It listens on this computer only.", "Doctor will wait until it answers."]
        p.undo_note = "To stop it, quit Ollama from its icon, or restart the computer."
    elif fix_id.startswith("download_engine:"):
        p = FixPlan(fix_id, "Download the narration voice (Kokoro)", "The narration voice (Kokoro) is not fully downloaded.")
        p.steps = ["Doctor will download 2 file(s), 327.0 MB in total, from huggingface.co (the model's official home) at one fixed, pinned version.",
                   "Each file is checked against its published fingerprint (SHA-256) before it is used. A file that does not match is thrown away and never used.",
                   "Nothing is sent from your computer except the download request."]
        p.undo_note = "Undo moves the new files to the backup folder."
    else:
        p = FixPlan(fix_id, "How to fix this", "This one has to be done by hand.")
        p.manual = True
        p.steps = ["Open Settings and follow the advice under Show technical details."]
        return p
    p.actions = [{"op": "demo"}]
    return p


def demo_scan(path: Path) -> Callable[[], Dict[str, Any]]:
    def scan() -> Dict[str, Any]:
        time.sleep(0.4)
        return json.loads(path.read_text(encoding="utf-8"))
    return scan


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="mewlith-doctor", description="Read-only health, system and security check for an installed Mewlith. Changes nothing, uploads nothing.")
    ap.add_argument("--json", metavar="FILE", help="also write a shareable JSON report to FILE (keys redacted)")
    ap.add_argument("--report", metavar="FILE", help="also write the plain-text report (redacted) to FILE")
    ap.add_argument("--ui", action="store_true", help="open the simple page in your browser (127.0.0.1 only) where problems can be fixed with one click")
    ap.add_argument("--no-open", action="store_true", help="with --ui: do not open a browser, just print the link")
    ap.add_argument("--from-report", metavar="FILE", help="with --ui: show a saved report as a demo (nothing is read or changed)")
    ap.add_argument("--no-network", action="store_true", help="make no network requests (skips provider reachability and the latest-release check)")
    ap.add_argument("--check-updates", action="store_true", help="also ask the OS what updates are waiting (this contacts Windows Update / Apple)")
    ap.add_argument("--deep", action="store_true", help="SHA-256 every downloaded engine file, however big (slow)")
    ap.add_argument("--only", metavar="SECTION", action="append", help="run just some groups, e.g. --only Security or --only Hardware,Security")
    ap.add_argument("--quiet", action="store_true", help="show only WARN and FAIL rows")
    ap.add_argument("--no-color", action="store_true")
    ap.add_argument("--port", type=int, help="Mewlith server port (default 8765)")
    ap.add_argument("--data-dir", help="Mewlith data folder (default ~/.mewlith or MEWLITH_DATA_DIR)")
    ap.add_argument("--package-dir", help="folder holding Mewlith's code (the one with skills_bundled), for unusual installs")
    ap.add_argument("--log-lines", type=int, default=300, help="how many recent log lines to scan per file (default 300)")
    ap.add_argument("--timeout", type=float, default=4.0, help="network timeout in seconds (default 4)")
    ap.add_argument("--version", action="version", version="mewlith-doctor " + DOCTOR_VERSION)
    return ap.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    ctx = Ctx(args)
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except (OSError, ValueError):
        pass
    if args.ui:
        demo = Path(os.path.expanduser(args.from_report)) if args.from_report else None
        ui = DoctorUI(ctx, args, scan_fn=demo_scan(demo) if demo else None, demo=bool(demo))
        ui.serve(open_browser=not args.no_open)
        return 0
    report, facts = run_all(ctx, args.only)
    comp = build_inventory(ctx, facts, report) if not args.only else []
    attach_fixes(ctx, facts, report, comp)
    color = sys.stdout.isatty() and not args.no_color and not os.environ.get("NO_COLOR")
    if os.name == "nt" and color:
        os.system("")  # nosec B605 B607 - enables ANSI colours in the Windows console; no user input involved
    text = render(ctx, report, facts, color=color, quiet=args.quiet)
    if comp and not args.quiet:
        head, _, rest = text.partition("\n\n")
        text = head + "\n\n" + render_components(comp, color) + "\n\n" + rest
    print(text)
    if args.json:
        data = build_json(ctx, report, facts, comp)
        out = report.scrub(json.dumps(data, indent=2, ensure_ascii=False))
        try:
            json.loads(out)
        except ValueError:  # a redaction ate a quote; fall back to scrubbing values one by one
            out = json.dumps(json.loads(json.dumps(data)), indent=2)
        _write_report(report, Path(os.path.expanduser(args.json)), out)
    if args.report:
        plain = render(ctx, report, facts, color=False)
        if comp:
            head, _, rest = plain.partition("\n\n")
            plain = head + "\n\n" + render_components(comp, False) + "\n\n" + rest
        _write_report(report, Path(os.path.expanduser(args.report)), report.scrub(plain) + "\n")
    return 1 if report.summary()["fail"] else 0


def _write_report(report: Report, path: Path, text: str) -> None:
    try:
        path.write_text(text, encoding="utf-8")
        print("Report saved to %s (safe to share: keys are redacted)." % report.scrub(str(path)))
    except OSError as e:
        print("Could not save the report: %s" % e.__class__.__name__, file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
