"""Trusted local test host and consent-controller harness. No production binding.

The Tauri shell must later own equivalent private pipes and native consent.
The planner facade cannot approve or dispatch; this Python harness does not
claim security against arbitrary code sharing the trusted host process.
"""
from __future__ import annotations

import os
import queue
import secrets
import subprocess
import sys
import sysconfig
import threading
from pathlib import Path
from typing import Callable

from mewlith.mewpilot_ipc import (
    OPS, ROLES, VERSION, ProtocolError, read_frame, request_frame, verify, write_frame,
)


class HostHarness:
    """Experimental synthetic host only; never registered as a web/agent tool."""
    def __init__(self, roots: dict[str, Path], windows: tuple[str, ...], audit_dir: Path,
                 *, test_guard: Path | None = None, timeout: float = 5.0, readonly: bool = False, window_fixture: bool = False, git_fixture: bool = False, input_fixture: bool = False):
        if os.environ.get("MEWLITH_PILOT_EXPERIMENTAL")!="1":
            raise ProtocolError("Pilot disabled.")
        if not 0.1<=timeout<=10:
            raise ProtocolError("Invalid channel timeout.")
        if window_fixture is True and (readonly is not True or windows!=("fixture-window",)):
            raise ProtocolError("Hidden fixture requires explicit read-only scope.")
        if git_fixture is True and (readonly is not True or set(roots)!={"git-fixture"} or windows):
            raise ProtocolError("Git fixture requires isolated read-only scope.")
        if input_fixture is True and (readonly is not True or window_fixture is not True or roots or windows!=("fixture-window",) or git_fixture):
            raise ProtocolError("Input fixture requires isolated hidden-window scope.")
        self.timeout=timeout
        self.channel=secrets.token_hex(16)
        self._keys={role:secrets.token_bytes(32) for role in ROLES}
        self._seq={role:0 for role in ROLES}
        self._lock=threading.RLock()
        self._closed=False
        source=Path(__file__).resolve().parents[1]
        # Deliberately drop inherited keys, provider settings and launch credentials.
        env={k:v for k,v in os.environ.items() if k.upper() in {
            "PATH","SYSTEMROOT","WINDIR","TEMP","TMP","LANG","LC_ALL","LD_LIBRARY_PATH"}}
        env["MEWLITH_PILOT_EXPERIMENTAL"]="1"
        if readonly is True:
            env["MEWLITH_PILOT_READONLY_EXPERIMENTAL"]="1"
        if window_fixture is True:
            env["MEWLITH_PILOT_HIDDEN_WINDOW_FIXTURE"]="1"
        if git_fixture is True:
            env["MEWLITH_PILOT_GIT_FIXTURE"]="1"
        if input_fixture is True:
            env["MEWLITH_PILOT_INPUT_FIXTURE"]="1"
        env["HOME"]=str(audit_dir.parent)
        env["USERPROFILE"]=str(audit_dir.parent)
        env["PYTHONPATH"]=str(source) if test_guard is None else str(test_guard.resolve(strict=True))+os.pathsep+str(source)
        if test_guard is not None:
            # Explicit, isolated guard inputs. CI may not export PYTHONPATH or
            # fixture variables; inheriting them could also target a real file.
            guard = test_guard.resolve(strict=True) / "sitecustomize.py"
            if not guard.is_file() or guard.is_symlink():
                raise ProtocolError("Native test guard unavailable.")
            env["MEWLITH_PILOT_TEST_GUARD"]="1"
            env["FIXTURE_PORT"]="0"
            env["FIXTURE_NETWORK_LOG"]=str((audit_dir / "network-blocked.log").resolve())
        # On Windows a venv python.exe may be a redirector that creates a
        # second process. Launch the actual base interpreter so stop/timeout
        # targets the worker, not merely the redirector. Retain only the
        # trusted runtime's installed dependency path; no caller paths.
        executable=sys.executable
        if os.name=="nt":
            base=Path(getattr(sys,"_base_executable",sys.executable))
            if not base.is_absolute() or not base.is_file():
                raise ProtocolError("Verified native interpreter unavailable.")
            executable=str(base)
        purelib=Path(sysconfig.get_path("purelib"))
        if not purelib.is_absolute() or not purelib.is_dir():
            raise ProtocolError("Trusted runtime dependencies unavailable.")
        env["PYTHONPATH"]+=os.pathsep+str(purelib)
        # Import the explicit synthetic guard before IPC. Python auto-import
        # of sitecustomize can continue after errors, which is not acceptable.
        if test_guard is not None:
            code = ("import os, sitecustomize, runpy\n"
                    "if os.path.normcase(os.path.realpath(sitecustomize.__file__)) != os.path.normcase(os.path.realpath(os.environ['MEWLITH_TEST_GUARD_PATH'])):\n"
                    "    raise RuntimeError('Unexpected native test guard')\n"
                    "runpy.run_module('mewlith.mewpilot_ipc', run_name='__main__')")
            env["MEWLITH_TEST_GUARD_PATH"]=str(guard)
        else:
            code="import runpy; runpy.run_module('mewlith.mewpilot_ipc', run_name='__main__')"
        # Fixed interpreter/module, no caller-provided command, args or executable.
        self._process=subprocess.Popen([executable,"-S","-B","-c",code],
            cwd=audit_dir.parent,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            close_fds=True,shell=False,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0) if os.name=="nt" else 0)
        try:
            hello=self._roundtrip({"version":VERSION,"channel":self.channel,
                   "keys":{r:key.hex() for r,key in self._keys.items()},
                   "roots":{k:str(v) for k,v in roots.items()},"windows":list(windows),
                   "audit_dir":str(audit_dir)})
            self._verify_response(hello,"consent",0)
            if hello["result"]!={"state":"ready","execution":"fixture_input" if input_fixture is True else "readonly" if readonly is True else "disabled"}:
                raise ProtocolError("Unexpected sidecar greeting.")
        except BaseException:
            self.emergency_stop()
            raise

    @property
    def pid(self):
        return self._process.pid

    def _roundtrip(self,body):
        if self._closed or self._process.poll() is not None:
            raise ProtocolError("Local sidecar is disconnected.")
        result=queue.Queue(maxsize=1)
        def io():
            try:
                write_frame(self._process.stdin,body)
                received=read_frame(self._process.stdout)
                if received is None:
                    raise ProtocolError("Local sidecar disconnected.")
                result.put((True,received))
            except Exception:
                result.put((False,None))
        worker=threading.Thread(target=io,daemon=True)
        worker.start()
        try:
            ok,value=result.get(timeout=self.timeout)
        except queue.Empty:
            self.emergency_stop()
            raise ProtocolError("Local sidecar timed out and was stopped.") from None
        if not ok:
            self.emergency_stop()
            raise ProtocolError("Local sidecar failed closed.")
        return value

    def _verify_response(self,frame,role,seq):
        if type(frame) is not dict or set(frame)!={"version","channel","role","seq","ok","result","mac"}:
            raise ProtocolError("Invalid local response.")
        body=verify(frame,self._keys[role],"response")
        if type(body["version"]) is not int or body["version"]!=VERSION or body["channel"]!=self.channel or body["role"]!=role or type(body["seq"]) is not int or body["seq"]!=seq or type(body["ok"]) is not bool or type(body["result"]) is not dict:
            raise ProtocolError("Unmatched local response.")
        return body

    def _request(self,role,op,payload):
        if role not in ROLES or op not in OPS[role]:
            raise ProtocolError("Operation not permitted for this facade.")
        with self._lock:
            if self._closed:
                raise ProtocolError("Local sidecar is disconnected.")
            self._seq[role]+=1
            seq=self._seq[role]
            try:
                response=self._roundtrip(request_frame(self._keys[role],self.channel,role,seq,op,payload))
                body=self._verify_response(response,role,seq)
            except BaseException:
                self.emergency_stop()
                raise
            if not body["ok"]:
                raise ProtocolError("Local permission broker denied the operation.")
            return body["result"]

    def planner(self):
        return PlannerFacade(lambda op,payload:self._request("planner",op,payload))

    def consent(self,prompt: Callable[[str],bool]):
        return NativeConsentController(lambda op,payload:self._request("consent",op,payload),prompt)

    def dispatch(self):
        return DispatchFacade(lambda op,payload:self._request("dispatch",op,payload))

    def emergency_stop(self):
        """Stop even if the request lock is held. No live native worker exists yet."""
        self._closed=True
        p=self._process
        if p.poll() is None:
            try:
                p.terminate()
            except OSError:
                if p.poll() is None:
                    raise ProtocolError("Unable to stop sidecar.") from None
            try:
                p.wait(timeout=1)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(timeout=2)
        # Only close descriptors after the child is known to be dead.
        for stream in (p.stdin,p.stdout):
            try:
                if stream is not None:
                    stream.close()
            except OSError:
                pass

    def close(self):
        if self._closed:
            return
        with self._lock:
            try:
                # Closing inherited input causes the sidecar finally block to revoke.
                self._process.stdin.close()
                self._process.wait(timeout=2)
                self._closed=True
            except (OSError,subprocess.TimeoutExpired):
                self.emergency_stop()
            finally:
                if self._process.stdout:
                    self._process.stdout.close()

    def __enter__(self):
        return self

    def __exit__(self,*_):
        self.close()


class PlannerFacade:
    """Only proposal/revoke/stop operations are offered to a future planner bridge."""
    def __init__(self,send):
        self._send=send

    def propose_session(self,*,actions:list[str],roots:list[str],windows:list[str],duration:int,max_actions:int):
        return self._send("session.propose",{"actions":actions,"roots":roots,"windows":windows,
            "duration":duration,"max_actions":max_actions})["review_id"]

    def propose_action(self,session:str,action:dict):
        return self._send("action.propose",{"session":session,"action":action})["review_id"]

    def revoke(self,session:str):
        return self._send("session.revoke",{"session":session})

    def stop(self):
        return self._send("stop",{})


def review_message(details:dict) -> str:
    """Exact reviewed scope, no model-supplied approval text or command."""
    roots=details.get("root_labels",{})
    remaining=details["remaining_ms"]
    if remaining<=0:
        raise ProtocolError("Review expired.")
    lines=["MewPilot local permission request","Review before granting this session or action.",
           f"Approval expires in {remaining//1000} seconds."]
    plan=details.get("plan")
    action=details.get("action")
    if plan:
        lines.extend(["Allowed actions: "+", ".join(plan["actions"]),
            "Selected roots: "+(", ".join(f"{key}: {value}" for key,value in roots.items()) or "None"),
            "Selected windows (opaque IDs): "+(", ".join(plan["windows"]) or "None"),
            f"Session duration: {plan['duration']} seconds.",f"Maximum actions: {plan['max_actions']}.",
            "Every action still requires a separate approval."])
    elif action:
        lines.append("Exact action: "+action["kind"])
        if action["root_id"]:
            lines.append("Selected root: "+roots[action["root_id"]])
            lines.append("Relative resource: "+action["relative_path"])
        if action["window_id"]:
            lines.append("Window identity: "+action["window_id"])
        if action["element_id"]:
            lines.append("Element identity: "+action["element_id"])
    else:
        raise ProtocolError("No reviewable request.")
    lines+=["Only the displayed scope is approved. Stop/revoke cancels future claims.",
            "EXPERIMENTAL: one separately approved native click on the sidecar-owned hidden test button only. No global mouse or keyboard input."
            if details.get("input_fixture") is True else
            "EXPERIMENTAL: bounded selected-file reads are enabled; keyboard and mouse are disabled. Git and window metadata are limited to explicitly enabled, separately approved synthetic fixtures."
            if details.get("readonly_enabled") is True else "EXPERIMENTAL: actual computer control is disabled."]
    return "\n".join(lines)


class NativeConsentController:
    """Kept by the trusted native host, never exposed to model/webview.

    A real Tauri native dialog must supply the confirmation callback; a
    programmatic yes is not human consent. Tests inject an explicit mock.
    """
    def __init__(self,send,prompt:Callable[[str],bool]):
        self._send,self._prompt=send,prompt

    def review(self,review_id):
        details=self._send("review.details",{"review_id":review_id})
        message=review_message(details)
        if self._prompt(message) is not True:
            self._send("review.reject",{"review_id":details["id"],"digest":details["digest"]})
            return None
        # Server validates exact digest, deadline and bound resource again.
        return self._send("review.approve",{"review_id":details["id"],"digest":details["digest"]})["approved_id"]

    def status(self):
        return self._send("status",{})

    def revoke(self,session):
        return self._send("session.revoke",{"session":session})

    def stop(self):
        return self._send("stop",{})


class DispatchFacade:
    """Trusted worker: can request bounded read-only execution if separately enabled."""
    def __init__(self,send):
        self._send=send

    def claim(self,review_id):
        return self._send("action.claim",{"review_id":review_id})

    def checkpoint(self,lease_id):
        return self._send("lease.checkpoint",{"lease_id":lease_id})

    def read(self,lease_id):
        return self._send("lease.read",{"lease_id":lease_id})

    def fixture_click(self,lease_id):
        return self._send("lease.fixture_click",{"lease_id":lease_id})

    def acknowledge(self,lease_id,success:bool):
        return self._send("lease.finish",{"lease_id":lease_id,"success":success})


def native_prompt(message: str) -> bool:
    """Optional manual Tk consent prototype, no OS control, not Tauri integration.

    Only run explicitly by a local human from the trusted harness. No caller
    from the chat/web server is registered. Toolkit approval UI unavailable
    means denial. This does not prove cross-platform native acceptance.
    """
    try:
        import tkinter
        from tkinter import messagebox
        root=tkinter.Tk()
        root.withdraw()
        try:
            return messagebox.askyesno("MewPilot — permission review",message,parent=root,default="no") is True
        finally:
            root.destroy()
    except Exception:
        return False
