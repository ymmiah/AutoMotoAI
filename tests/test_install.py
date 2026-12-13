"""Install / run helpers: .env discovery, the port-in-use message, `mewlith open --print`, 7-Zip on Windows."""
from __future__ import annotations

import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _env_probe(cwd: Path, data: Path, extra: dict[str, str] | None = None) -> list[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("AM_TEST_", "MEWLITH_"))}
    env.update({"MEWLITH_DATA_DIR": str(data), "PYTHONPATH": str(ROOT)})
    env.update(extra or {})
    code = ("import os; from mewlith import config; "
            "print(os.environ.get('AM_TEST_A')); print(os.environ.get('AM_TEST_B')); print(os.environ.get('AM_TEST_C'))")
    out = subprocess.run([sys.executable, "-c", code], cwd=cwd, env=env, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return out.stdout.split()


def test_env_files_order(tmp_path):
    work, data = tmp_path / "work", tmp_path / "data"
    work.mkdir(), data.mkdir()
    (work / ".env").write_text("AM_TEST_A=from-cwd\nAM_TEST_B=from-cwd\n", encoding="utf-8")
    (data / ".env").write_text("AM_TEST_B=from-data\nAM_TEST_C=from-data\n", encoding="utf-8")
    # cwd .env wins over the data-folder .env; the data-folder .env fills in the rest
    assert _env_probe(work, data) == ["from-cwd", "from-cwd", "from-data"]
    # a real environment variable beats both files
    assert _env_probe(work, data, {"AM_TEST_C": "from-env"})[2] == "from-env"


def test_data_dir_env_alone(tmp_path):
    # pip / pipx installs: no .env next to the code, only ~/.mewlith/.env
    data, work = tmp_path / "d", tmp_path / "w"
    data.mkdir(), work.mkdir()
    (data / ".env").write_text("AM_TEST_A=only-data\n", encoding="utf-8")
    assert _env_probe(work, data)[0] == "only-data"


def test_port_in_use_message():
    from mewlith import server
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(1)
    port = s.getsockname()[1]
    try:
        with pytest.raises(SystemExit) as e:
            server.check_port("127.0.0.1", port)
        assert "already in use" in str(e.value) and f"--port {port + 1}" in str(e.value)
    finally:
        s.close()
    server.check_port("127.0.0.1", port)  # free again: no error


def test_open_print_without_server(capsys):
    from mewlith import cli
    assert cli.main(["open", "--print"]) == 1
    assert "No running Mewlith server" in capsys.readouterr().out


def test_seven_zip_found_in_program_files_on_windows(monkeypatch, tmp_path):
    from mewlith import archives
    exe = tmp_path / "7-Zip" / "7z.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"")
    monkeypatch.setattr(archives.shutil, "which", lambda name: None)
    monkeypatch.setattr(archives.os, "name", "nt")
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    assert archives._seven_cli() == os.path.join(str(tmp_path), "7-Zip", "7z.exe")


def test_install_scripts_pin_the_release_checksum():
    sh = (ROOT / "scripts" / "install.sh").read_text(encoding="utf-8")
    ps = (ROOT / "scripts" / "install.ps1").read_text(encoding="utf-8")
    pin = "755bc31b8f8b6f1ed5330c5356b05e9509f94f0eafc3b6e9aa7eab443f223107"  # mewlith-5.5.0 wheel
    assert pin in sh and pin in ps
    beta = "0c9529605b3d18e9739f408da745074a48dd77408fdc4526e241938955a13b22"  # mewlith-5.6.0b1 wheel
    assert beta in sh and beta in ps and "-beta." in sh and "-beta." in ps  # beta wheels live under v5.6.0-beta.1
    beta2 = "f4c1ab42003f2cf8964dfec783e005fa847a38831d5f22385b119d27922f68c5"  # mewlith-5.6.0b2 wheel
    assert beta2 in sh and beta2 in ps
    beta3 = "48dbf3a3f08c95781221fef287b8377f80a7caecba79e9b07a15a04a6f488216"  # mewlith-5.6.0b3 wheel
    assert beta3 in sh and beta3 in ps
    for text in (sh, ps):  # never pipe downloads into a shell
        low = text.lower()
        assert "| bash" not in text and "| sh" not in text
        assert "| iex" not in low and "invoke-expression" not in low


def test_install_scripts_pin_the_5_6_0_wheel():
    # The GitHub 5.6.0 app runs install.ps1 -Version 5.6.0; without this pin local mode can't install.
    pin = "f95bad6d29346839382a4e770e539e800109bc3ab28d91b9c99b48f7f7dc633e"  # automoto_ai-5.6.0 wheel
    for name in ("install.sh", "install.ps1"):
        assert pin in (ROOT / "scripts" / name).read_text(encoding="utf-8"), name


def test_install_scripts_pin_the_5_6_1_wheel():
    # The GitHub 5.6.1 app runs install.ps1 -Version 5.6.1; without this pin local mode can't install.
    pin = "05c912fb57f3499d7a62c566e4c29f9937f93e09e09d2e47979b2b73d3301be3"  # mewlith-5.6.1 wheel
    for name in ("install.sh", "install.ps1"):
        assert pin in (ROOT / "scripts" / name).read_text(encoding="utf-8"), name


def test_install_scripts_name_the_5_6_1_wheel_mewlith():
    # 5.6.1 is the first pinned release published as mewlith-*.whl. Treating every pin as
    # automoto_ai-*.whl 404s on the v5.6.1 asset (mewlith-5.6.1-py3-none-any.whl).
    sh = (ROOT / "scripts" / "install.sh").read_text(encoding="utf-8")
    ps = (ROOT / "scripts" / "install.ps1").read_text(encoding="utf-8")
    assert '5.5.0|5.6.0b1|5.6.0b2|5.6.0b3|5.6.0)' in sh
    assert '@("5.5.0", "5.6.0b1", "5.6.0b2", "5.6.0b3", "5.6.0")' in ps
    assert "mewlith-" in sh and "automoto_ai-" in sh
    assert "mewlith-" in ps and "automoto_ai-" in ps
    assert "5.6.1" not in sh[sh.index("wheel_name_for"):sh.index("mewlith-$1-py3-none-any.whl")]
    assert "5.6.1" not in ps[ps.index('$PreRename = @("5.5.0"'):ps.index(") -contains $Version")]


def test_install_sh_is_executable():
    # Check the mode git stores, not the local checkout (Windows has no exec bit).
    out = subprocess.check_output(["git", "ls-files", "-s", "--", "scripts/install.sh"], cwd=ROOT, text=True)
    assert out.startswith("100755 ")


def test_windows_installer_can_install_python_safely():
    ps = (ROOT / "scripts" / "install.ps1").read_text(encoding="utf-8")
    assert 'Url     = "https://www.python.org/ftp/python/3.13.17/python-3.13.17-amd64.exe"' in ps
    assert 'Sha256  = "5da012101ba2e17113a9a1cd901e9ce1441086f2b7ecb5de06ec94163899a190"' in ps
    assert "Get-AuthenticodeSignature" in ps and "Python Software Foundation" in ps
    assert "Checksum mismatch for the Python installer" in ps
    # Per-user, quiet, PATH untouched, and only after the person agrees.
    for arg in ('"/quiet"', '"InstallAllUsers=0"', '"PrependPath=0"'):
        assert arg in ps
    assert 'Confirm-Step "Install Python $($PythonInstaller.Version) now?"' in ps
    assert "-CheckPythonDownload" in (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")


def test_installers_require_the_python_the_engine_supports():
    import tomllib

    need = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["requires-python"]
    assert need == ">=3.11"
    assert "sys.version_info >= (3, 11)" in (ROOT / "scripts" / "install.ps1").read_text(encoding="utf-8")
    assert "sys.version_info >= (3, 11)" in (ROOT / "scripts" / "install.sh").read_text(encoding="utf-8")


def test_sign_in_page_no_longer_says_offline_ai_needs_ollama():
    page = (ROOT / "apps" / "desktop" / "dist" / "index.html").read_text(encoding="utf-8")
    assert "Offline AI also needs Ollama" not in page
    assert "you don't need Ollama" in page



def test_install_scripts_pin_the_5_7_0_wheel():
    # 5.7.0 is the default release of the installers; the pin is the wheel's line in the v5.7.0 SHA256SUMS.txt.
    pin = "35c23116a50ae827921f24588163fce4c1e11602e621763bbb9dd735f4420566"  # mewlith-5.7.0 wheel
    sh = (ROOT / "scripts" / "install.sh").read_text(encoding="utf-8")
    ps = (ROOT / "scripts" / "install.ps1").read_text(encoding="utf-8")
    assert pin in sh and pin in ps
    assert 'VERSION="5.7.0"' in sh
    assert '[string]$Version = "5.7.0"' in ps
