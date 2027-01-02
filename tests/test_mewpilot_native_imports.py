"""The native read adapter must not load the normal application config."""
import os
import subprocess
import sys
from pathlib import Path

def test_standalone_read_adapter_never_loads_dotenv(tmp_path):
    (tmp_path / ".env").write_text("MEWPILOT_TEST_SENTINEL=forbidden\n", encoding="utf-8")
    root = Path(__file__).resolve().parents[1]
    env = {k:v for k,v in os.environ.items() if k in ("SYSTEMROOT","WINDIR","LANG","LC_ALL")}
    env.update(PYTHONPATH=str(root), HOME=str(tmp_path), USERPROFILE=str(tmp_path))
    r = subprocess.run([sys._base_executable, "-S", "-B", "-c",
        "import mewlith.mewpilot_readonly,sys,os; "
        "assert 'MEWPILOT_TEST_SENTINEL' not in os.environ; "
        "assert not any(x in sys.modules for x in ('mewlith.config','mewlith.sandbox','mewlith.artifact_catalog','mewlith.artifact_producers','dotenv'))"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=10)
    assert r.returncode == 0, r.stderr
