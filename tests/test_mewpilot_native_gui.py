"""Optional actual native UI test on an isolated virtual display only.

Programmatic widget invocations are test-only; never counted as human consent.
"""
import os
import time
from pathlib import Path

import pytest

from mewlith.mewpilot_consent_controller import DemoController
from mewlith.mewpilot_consent_demo import ConsentWindow
from mewlith.mewpilot_host_harness import HostHarness

pytestmark=pytest.mark.skipif(os.name=="nt" or os.environ.get("MEWLITH_PILOT_TK_TEST")!="1",
                              reason="Requires explicit isolated Linux virtual display")


def test_native_widgets_roundtrip(tmp_path,monkeypatch):
    import tkinter as tk
    from PIL import ImageGrab

    monkeypatch.setenv("MEWLITH_PILOT_EXPERIMENTAL","1")
    project=tmp_path/"demo-project";project.mkdir()
    audit=tmp_path/"audit";audit.mkdir()
    (project/"fixture.txt").write_bytes(b"Synthetic test note only.")
    guard=Path(__file__).resolve().parents[1] / "scripts" / "artifact_ui_fixture" / "guard"
    with HostHarness({"demo-project":project},(),audit,readonly=True,test_guard=guard) as host:
        root=tk.Tk()
        centre=ConsentWindow(root,DemoController(host))
        def wait_for(predicate):
            until=time.monotonic()+8
            while time.monotonic()<until:
                root.update()
                if predicate():return
                time.sleep(0.035)
            pytest.fail("Expected native widget state was not reached.")
        def press(button):
            wait_for(lambda:not centre._busy and not button.instate(["disabled"]))
            button.invoke()
        def capture(name):
            directory=os.environ.get("MEWLITH_PILOT_TK_SCREENSHOT_DIR")
            if directory:
                root.update_idletasks()
                x,y=root.winfo_rootx(),root.winfo_rooty()
                ImageGrab.grab(bbox=(x,y,x+root.winfo_width(),y+root.winfo_height())).save(Path(directory)/name)
        try:
            press(centre.grant)
            wait_for(lambda:centre._pending is not None and not centre._busy)
            assert "Selected roots" in centre.review.get("1.0","end")
            capture("mewpilot-native-session-review.png")
            press(centre.approve)
            wait_for(lambda:"Session:" in centre.indicator.get() and not centre._busy)
            press(centre.read)
            wait_for(lambda:centre._pending is not None and "fixture.txt" in centre.review.get("1.0","end"))
            capture("mewpilot-native-read-review.png")
            press(centre.approve)
            wait_for(lambda:"Fixture read verified: 25 bytes" in centre.message.get())
            capture("mewpilot-native-read-result.png")
            press(centre.revoke)
            wait_for(lambda:"Session revoked" in centre.message.get())
            assert centre.read.instate(["disabled"])
            centre.stop_button.invoke()
            wait_for(lambda:"Worker terminated" in centre.message.get())
            assert host._process.poll() is not None
            capture("mewpilot-native-stopped.png")
        finally:
            centre.controller.stop()
            root.destroy()
