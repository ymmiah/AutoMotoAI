"""Manual native MewPilot permission centre: isolated synthetic file only.

Explicit local invocation with MEWLITH_PILOT_EXPERIMENTAL=1. Never invoked by
a model, webview, production app or background service. Tauri integration pending.
"""
from __future__ import annotations

import os
import queue
import tempfile
import threading
import time
from pathlib import Path

from mewlith.mewpilot_consent_controller import DemoController
from mewlith.mewpilot_host_harness import HostHarness


def countdown(ms):
    seconds=max(0,(int(ms)+999)//1000)
    return f"{seconds//60:02d}:{seconds%60:02d}"


def describe_status(status):
    if status.get("stopped"):
        return "Stopped — no further actions"
    active=status.get("active",[])
    if not active:
        return "No active permission"
    return f"Session: {countdown(active[0]['remaining_ms'])} remaining · {active[0]['actions_left']} reads left"


class ConsentWindow:
    """Native Tk surface; its decision buttons are the only human UI entry."""
    def __init__(self,root,controller):
        import tkinter as tk
        from tkinter import ttk
        self.root,self.controller=root,controller
        self._queue=queue.Queue()
        self._busy=False
        self._stopped=False
        self._closing=False
        self._pending=None
        self._last_status=0.0
        root.title("MewPilot | Local permissions")
        root.geometry("650x600")
        root.minsize(620,560)
        root.configure(bg="#101923")
        style=ttk.Style(root)
        style.theme_use("clam")
        style.configure("Pilot.TButton",padding=8,font=("TkDefaultFont",11))
        header=tk.Frame(root,bg="#101923",padx=24,pady=16)
        header.pack(fill="x")
        tk.Label(header,text="MewPilot",font=("TkDefaultFont",22,"bold"),bg="#101923",fg="#f1f5f9").pack(anchor="w")
        tk.Label(header,text="Local permission centre  ·  TEST FIXTURE ONLY",font=("TkDefaultFont",10),bg="#101923",fg="#70d6c7").pack(anchor="w")
        panel=tk.Frame(root,bg="#192633",padx=18,pady=14)
        panel.pack(fill="both",expand=True,padx=24,pady=(0,12))
        self.indicator=tk.StringVar(value="No active permission")
        self.message=tk.StringVar(value="Review a local read-only session to begin.")
        self.timer=tk.StringVar(value="No pending approval")
        tk.Label(panel,textvariable=self.indicator,bg="#192633",fg="#f1f5f9",font=("TkDefaultFont",14,"bold")).pack(anchor="w")
        tk.Label(panel,textvariable=self.message,bg="#192633",fg="#d5e0eb",wraplength=555,justify="left").pack(anchor="w",pady=(8,14))
        tk.Label(panel,text="EXACT REQUEST",bg="#192633",fg="#70d6c7",font=("TkDefaultFont",10,"bold")).pack(anchor="w")
        self.review=tk.Text(panel,height=9,wrap="word",bg="#101923",fg="#f1f5f9",insertbackground="#f1f5f9",relief="flat",padx=10,pady=8,font=("TkDefaultFont",10))
        self.review.pack(fill="both",expand=True,pady=(6,6))
        self.review.configure(state="disabled")
        tk.Label(panel,textvariable=self.timer,bg="#192633",fg="#f0c674").pack(anchor="w")
        row=tk.Frame(panel,bg="#192633")
        row.pack(fill="x",pady=(9,0))
        self.decline=ttk.Button(row,text="Decline",command=lambda:self._decision(False),style="Pilot.TButton")
        self.approve=ttk.Button(row,text="Approve exact request",command=lambda:self._decision(True),style="Pilot.TButton")
        self.decline.pack(side="left",fill="x",expand=True,padx=(0,5))
        self.approve.pack(side="left",fill="x",expand=True,padx=(5,0))
        controls=tk.Frame(root,bg="#101923")
        controls.pack(fill="x",padx=24,pady=(0,8))
        self.grant=ttk.Button(controls,text="Review session",command=lambda:self._start(controller.request_session),style="Pilot.TButton")
        self.read=ttk.Button(controls,text="Review fixture read",command=lambda:self._start(controller.request_read),style="Pilot.TButton")
        self.revoke=ttk.Button(controls,text="Revoke",command=lambda:self._start(controller.revoke),style="Pilot.TButton")
        for btn in (self.grant,self.read,self.revoke):btn.pack(side="left",fill="x",expand=True,padx=3)
        self.stop_button=tk.Button(root,text="EMERGENCY STOP",command=self.stop,bg="#b42336",fg="white",activebackground="#8d1527",activeforeground="white",relief="flat",font=("TkDefaultFont",11,"bold"),pady=10)
        self.stop_button.pack(fill="x",padx=24,pady=(0,16))
        self._render({"active":[],"pending":None,"message":self.message.get()})
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.after(50,self._tick)

    def _start(self,operation,quiet=False):
        if self._busy or self._stopped:return
        self._busy=True
        if not quiet:
            for b in (self.grant,self.read,self.revoke,self.approve,self.decline):b.state(["disabled"])
        def run():
            try:
                operation()
                self._queue.put((True,self.controller.status()))
            except Exception:
                try:self._queue.put((False,self.controller.status()))
                except Exception:self._queue.put((False,None))
        threading.Thread(target=run,daemon=True).start()

    def _decision(self,approved):
        review=self._pending
        if not review or time.monotonic()>=review.deadline or self._busy:return
        self._start(lambda:self.controller.decide(review.token,approved))

    def _render(self,data):
        active=data.get("active",[])
        self._pending=data.get("pending")
        self.indicator.set(describe_status(data))
        self.message.set(data.get("message",""))
        self.review.configure(state="normal")
        self.review.delete("1.0","end")
        self.review.insert("1.0",self._pending.text if self._pending else "No request awaiting approval.\n\nEvery actual read needs a separate explicit decision.")
        self.review.configure(state="disabled")
        available=self._pending is not None and self._pending.deadline>time.monotonic()
        for b,enabled in ((self.grant,not active and not self._pending),(self.read,bool(active) and not self._pending),
                          (self.revoke,bool(active) or bool(self._pending)),(self.approve,available),(self.decline,available)):
            b.state(["!disabled"] if enabled else ["disabled"])

    def _tick(self):
        if self._stopped:return
        try:
            ok,data=self._queue.get_nowait()
            self._busy=False
            if data is None or data.get("stopped"):
                self.stop();return
            self._render(data)
            if not ok:self.message.set("Request refused or expired. No new authority granted.")
        except queue.Empty:
            pass
        if self._pending:
            remaining=self._pending.deadline-time.monotonic()
            self.timer.set(f"Review expires in {countdown(remaining*1000)}")
            if remaining<=0:
                self.approve.state(["disabled"]);self.decline.state(["disabled"])
        else:self.timer.set("No pending approval")
        if not self._busy and time.monotonic()-self._last_status>=0.5:
            self._last_status=time.monotonic()
            self._start(lambda:None,quiet=True)
        self.root.after(100,self._tick)

    def stop(self):
        if self._stopped:return
        self._stopped=True
        for b in (self.grant,self.read,self.revoke,self.approve,self.decline):b.state(["disabled"])
        self.stop_button.configure(state="disabled")
        self.indicator.set("Stopped  ·  permission disabled")
        self.message.set("Stopping the isolated worker. Further requests are unavailable.")
        self.timer.set("No active approval")
        def terminate():
            try:self.controller.stop();self._queue.put((True,None))
            except Exception:self._queue.put((False,None))
        threading.Thread(target=terminate,daemon=True).start()
        self._stop_deadline=time.monotonic()+5
        self.root.after(100,self._poll_stop)

    def _poll_stop(self):
        if not self.controller.stopped or self.controller.host._process.poll() is None:
            if time.monotonic()>=self._stop_deadline:
                self.message.set("Stop not confirmed. Worker status must be checked; no new requests allowed.")
                return
            self.root.after(100,self._poll_stop);return
        self.message.set("Worker terminated. No further operations possible.")
        if self._closing:self.root.destroy()

    def close(self):
        self._closing=True
        if self._stopped:
            if self.controller.host._process.poll() is not None:self.root.destroy()
            else:self.root.after(100,self._poll_stop)
        else:self.stop()


def run_demo():
    if os.environ.get("MEWLITH_PILOT_EXPERIMENTAL")!="1":
        raise SystemExit("MewPilot prototype is disabled.")
    import tkinter as tk
    with tempfile.TemporaryDirectory(prefix="mewpilot-native-demo-") as temp:
        base=Path(temp).resolve()
        project=base/"demo-project";audit=base/"audit"
        project.mkdir();audit.mkdir()
        (project/"fixture.txt").write_text("Synthetic test note only.",encoding="utf-8")
        with HostHarness({"demo-project":project},(),audit,readonly=True) as host:
            root=tk.Tk()
            ConsentWindow(root,DemoController(host))
            root.mainloop()


if __name__=="__main__":
    run_demo()
