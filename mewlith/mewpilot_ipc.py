"""Experimental MewPilot private stdio protocol.

No TCP listener, web route, shell, desktop driver or credential access.
Native read-only effects are separately opt-in and bound to a consumed lease. A trusted native parent owns the private inherited pipes and separate
role credentials. The normal Python engine/model never launches this module.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import struct
import sys
import time
from pathlib import Path
from typing import BinaryIO

from mewlith.mewpilot_broker import Action, LocalAudit, PilotDenied, SessionPlan, create_broker

VERSION = 1
MAX_FRAME = 16384
MAX_SEQ = 4096
ROLES = frozenset({"planner", "consent", "dispatch"})
OPS = {
    "planner": frozenset({"session.propose", "action.propose", "session.revoke", "stop"}),
    "consent": frozenset({"review.details", "review.approve", "review.reject", "session.revoke", "stop", "status"}),
    "dispatch": frozenset({"action.claim", "lease.checkpoint", "lease.finish", "lease.read", "lease.fixture_click", "stop"}),
}
_HEX32 = re.compile(r"[0-9a-f]{32}\Z")
_HEX64 = re.compile(r"[0-9a-f]{64}\Z")


class ProtocolError(RuntimeError):
    """Fixed protocol error, never includes rejected frame content."""


def canonical(value) -> bytes:
    try:
        raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")
    except (TypeError, ValueError, RecursionError):
        raise ProtocolError("Invalid JSON value.") from None
    if len(raw) > MAX_FRAME:
        raise ProtocolError("Frame exceeds size limit.")
    return raw


def _pairs(entries):
    out = {}
    for key, value in entries:
        if key in out:
            raise ProtocolError("Duplicate field.")
        out[key] = value
    return out


def _constant(_):
    raise ProtocolError("Invalid numeric constant.")


def _read(stream: BinaryIO, size: int, *, eof_ok: bool = False) -> bytes | None:
    data = bytearray()
    while len(data) < size:
        block = stream.read(size-len(data))
        if not block:
            if eof_ok and not data:
                return None
            raise ProtocolError("Incomplete frame.")
        data.extend(block)
    return bytes(data)


def read_frame(stream: BinaryIO) -> dict | None:
    header = _read(stream,4,eof_ok=True)
    if header is None:
        return None
    size = struct.unpack("!I",header)[0]
    if not 1 <= size <= MAX_FRAME:
        raise ProtocolError("Invalid frame size.")
    raw = _read(stream,size)
    try:
        value = json.loads(raw.decode("utf-8","strict"),object_pairs_hook=_pairs,parse_constant=_constant)
    except (ValueError,UnicodeError,RecursionError):
        raise ProtocolError("Invalid frame.") from None
    if type(value) is not dict:
        raise ProtocolError("Object frame required.")
    return value


def write_frame(stream: BinaryIO,value: dict):
    raw = canonical(value)
    for span in (struct.pack("!I",len(raw)),raw):
        sent = 0
        while sent < len(span):
            n = stream.write(span[sent:])
            if not isinstance(n,int) or n <= 0:
                raise ProtocolError("Frame write failed.")
            sent += n
    stream.flush()


def _fields(value,expected):
    if type(value) is not dict or set(value)!=set(expected):
        raise ProtocolError("Unexpected fields.")


def _hex(value,pattern=_HEX32):
    if type(value) is not str or not pattern.fullmatch(value):
        raise ProtocolError("Invalid identifier.")
    return value


def sign(key: bytes,body: dict,direction: str) -> dict:
    if direction not in {"request","response"} or len(key)!=32:
        raise ProtocolError("Invalid authentication context.")
    tag=hmac.new(key,b"MewPilot-IPC-v1/"+direction.encode()+b"\x00"+canonical(body),hashlib.sha256).hexdigest()
    return {**body,"mac":tag}


def verify(frame: dict,key: bytes,direction: str) -> dict:
    if "mac" not in frame:
        raise ProtocolError("Missing authentication.")
    supplied=_hex(frame["mac"],_HEX64)
    body={k:v for k,v in frame.items() if k!="mac"}
    if not hmac.compare_digest(supplied,sign(key,body,direction)["mac"]):
        raise ProtocolError("Authentication failed.")
    return body


def request_frame(key: bytes,channel: str,role: str,seq: int,op: str,payload: dict) -> dict:
    return sign(key,{"version":VERSION,"channel":channel,"role":role,"seq":seq,"op":op,"payload":payload},"request")


def _bounded_list(value,limit):
    if type(value) is not list or len(value)>limit or any(type(x) is not str or not 1<=len(x)<=64 for x in value):
        raise ProtocolError("Invalid resource list.")
    return tuple(value)


def _integer(value,minimum,maximum):
    if type(value) is not int or not minimum<=value<=maximum:
        raise ProtocolError("Invalid integer.")
    return value


class Sidecar:
    """Authenticated role protocol over already-private local streams.

    Bootstrap is received once from the trusted OS parent via inherited pipe.
    The channel keys do not enter model context, environment, argv or logs.
    This does not defend against malicious same-user code reading process memory.
    """
    def __init__(self,bootstrap: dict):
        _fields(bootstrap,{"version","channel","keys","roots","windows","audit_dir"})
        if bootstrap["version"]!=VERSION or type(bootstrap["version"]) is not int:
            raise ProtocolError("Unsupported protocol.")
        self.channel=_hex(bootstrap["channel"])
        _fields(bootstrap["keys"],ROLES)
        self.keys={r:bytes.fromhex(_hex(v,_HEX64)) for r,v in bootstrap["keys"].items()}
        if len(set(self.keys.values()))!=len(ROLES):
            raise ProtocolError("Distinct role credentials required.")
        roots=bootstrap["roots"]
        if type(roots) is not dict or len(roots)>8 or any(type(k) is not str or len(k)>64 or type(v) is not str or len(v)>1024 for k,v in roots.items()):
            raise ProtocolError("Invalid registered roots.")
        audit_dir=bootstrap["audit_dir"]
        if type(audit_dir) is not str or len(audit_dir)>1024:
            raise ProtocolError("Invalid audit directory.")
        if os.environ.get("MEWLITH_PILOT_EXPERIMENTAL")!="1":
            raise ProtocolError("Pilot disabled.")
        self.readonly_enabled=os.environ.get("MEWLITH_PILOT_READONLY_EXPERIMENTAL")=="1"
        windows=_bounded_list(bootstrap["windows"],8)
        self.window_fixture=None
        self.input_fixture=os.environ.get("MEWLITH_PILOT_INPUT_FIXTURE")=="1"
        if self.input_fixture and (not self.readonly_enabled or roots or windows!=("fixture-window",)
                or os.environ.get("MEWLITH_PILOT_HIDDEN_WINDOW_FIXTURE")!="1"):
            raise PilotDenied("Input fixture requires isolated hidden-window scope.")
        self.git_fixture=os.environ.get("MEWLITH_PILOT_GIT_FIXTURE")=="1"
        git_identity=None
        if self.git_fixture:
            from mewlith.mewpilot_git_fixture import FIXTURE_ROOT, resource_identity
            if not self.readonly_enabled or set(roots)!={FIXTURE_ROOT} or windows:
                raise PilotDenied("Git fixture requires explicit isolated read-only scope.")
            git_identity=resource_identity
        self.audit=LocalAudit(Path(audit_dir))
        try:
            if os.environ.get("MEWLITH_PILOT_HIDDEN_WINDOW_FIXTURE")=="1":
                from mewlith.mewpilot_window_fixture import FIXTURE_ID, HiddenWindowFixture
                if not self.readonly_enabled or windows!=(FIXTURE_ID,):
                    raise PilotDenied("Fixture requires explicit read-only scope.")
                if self.input_fixture:
                    from mewlith.mewpilot_input_fixture import HiddenButtonFixture
                    self.window_fixture=HiddenButtonFixture()
                else:self.window_fixture=HiddenWindowFixture()
            self.broker,self.consent,self.dispatch=create_broker(roots={k:Path(v) for k,v in roots.items()},
                windows=windows,audit=self.audit,
                window_identity=self.window_fixture.resource_identity if self.window_fixture else None,git_identity=git_identity)
        except BaseException:
            if self.window_fixture:
                self.window_fixture.close()
            self.audit.close()
            raise
        self.seq={r:0 for r in ROLES}
        self.leases={}
        self.closed=False

    def hello(self):
        return self._response("consent",0,True,{"state":"ready","execution":"fixture_input" if self.input_fixture else "readonly" if self.readonly_enabled else "disabled"})

    def _response(self,role,seq,ok,result):
        return sign(self.keys[role],{"version":VERSION,"channel":self.channel,"role":role,
            "seq":seq,"ok":ok,"result":result},"response")

    def close(self):
        if self.closed:
            return
        self.closed=True
        try:
            self.broker.stop()
        except PilotDenied:
            pass
        finally:
            self.leases.clear()
            if self.window_fixture:
                self.window_fixture.close()
            self.audit.close()

    def process(self,frame):
        if self.closed:
            raise ProtocolError("Channel closed.")
        try:
            _fields(frame,{"version","channel","role","seq","op","payload","mac"})
            role=frame["role"]
            if type(role) is not str or role not in ROLES:
                raise ProtocolError("Invalid role.")
            body=verify(frame,self.keys[role],"request")
            if type(body["version"]) is not int or body["version"]!=VERSION or body["channel"]!=self.channel:
                raise ProtocolError("Channel mismatch.")
            seq=_integer(body["seq"],1,MAX_SEQ)
            if seq!=self.seq[role]+1:
                raise ProtocolError("Out-of-order or replayed frame.")
            op=body["op"]
            if type(op) is not str or op not in OPS[role]:
                raise ProtocolError("Operation not permitted for role.")
            if type(body["payload"]) is not dict:
                raise ProtocolError("Object payload required.")
            self.seq[role]=seq
            try:
                result=self._operate(op,body["payload"])
                return self._response(role,seq,True,result)
            except PilotDenied:
                return self._response(role,seq,False,{"error":"Operation denied by local permission broker."})
        except (ProtocolError,TypeError,ValueError,KeyError,RecursionError):
            self.close()
            raise ProtocolError("Protocol violation; channel closed.") from None

    def _operate(self,op,p):
        if op=="session.propose":
            _fields(p,{"actions","roots","windows","duration","max_actions"})
            plan=SessionPlan(_bounded_list(p["actions"],8),_bounded_list(p["roots"],8),
                             _bounded_list(p["windows"],8),_integer(p["duration"],1,900),
                             _integer(p["max_actions"],1,100))
            r=self.broker.propose_session(plan)
            return {"review_id":r.id}
        if op=="action.propose":
            _fields(p,{"session","action"})
            _fields(p["action"],{"kind","root_id","relative_path","window_id","element_id"})
            a=Action(**p["action"])
            r=self.broker.propose_action(_hex(p["session"]),a)
            return {"review_id":r.id}
        if op=="review.details":
            _fields(p,{"review_id"})
            result=self.consent.review_details(_hex(p["review_id"]))
            result["readonly_enabled"]=self.readonly_enabled
            result["hidden_window_fixture"]=self.window_fixture is not None
            result["git_fixture"]=self.git_fixture
            result["input_fixture"]=self.input_fixture
            result["remaining_ms"]=max(0,int((result.pop("expires_at")-time.monotonic())*1000))
            return result
        if op=="review.approve":
            _fields(p,{"review_id","digest"})
            return {"approved_id":self.consent.approve(_hex(p["review_id"]),_hex(p["digest"],_HEX64))}
        if op=="review.reject":
            _fields(p,{"review_id","digest"})
            self.consent.reject(_hex(p["review_id"]),_hex(p["digest"],_HEX64))
            return {"declined":True}
        if op=="session.revoke":
            _fields(p,{"session"})
            self.broker.revoke(_hex(p["session"]))
            return {"revoked":True}
        if op=="action.claim":
            _fields(p,{"review_id"})
            if len(self.leases)>=4:
                raise PilotDenied("Worker capacity reached.")
            lease=self.dispatch.claim(_hex(p["review_id"]))
            self.leases[lease.id]=lease
            return {"lease_id":lease.id,"action":lease.action.review(),"remaining_ms":max(0,int((lease.deadline-time.monotonic())*1000)),"execution":"disabled"}
        if op=="lease.checkpoint":
            _fields(p,{"lease_id"})
            lease=self.leases.get(_hex(p["lease_id"]))
            if not lease:
                raise PilotDenied("Unknown lease.")
            lease.checkpoint()
            return {"valid":True,"execution":"disabled"}
        if op=="lease.read":
            _fields(p,{"lease_id"})
            if not self.readonly_enabled:
                raise PilotDenied("Native read-only execution is disabled.")
            lease=self.leases.pop(_hex(p["lease_id"]),None)
            if not lease:
                raise PilotDenied("Unknown or already consumed lease.")
            from mewlith.mewpilot_readonly import execute_readonly
            try:
                if lease.action.kind=="git_status" and self.git_fixture:
                    from mewlith.mewpilot_git_fixture import inspect
                    result=inspect(lease)
                elif lease.action.kind=="inspect_window" and self.window_fixture:
                    result=self.window_fixture.inspect(lease)
                else:
                    result=execute_readonly(lease)
                canonical(result)  # Validate the bounded result before recording success.
            except BaseException:
                lease.finish(success=False)
                raise
            if not lease.finish(success=True):
                raise PilotDenied("Action stopped before completion.")
            return {"execution":"readonly","result":result}
        if op=="lease.fixture_click":
            _fields(p,{"lease_id"})
            if not self.input_fixture or not self.window_fixture:
                raise PilotDenied("Native input fixture is disabled.")
            lease=self.leases.pop(_hex(p["lease_id"]),None)
            if not lease:
                raise PilotDenied("Unknown or consumed fixture lease.")
            try:
                result=self.window_fixture.click(lease)
                canonical(result)
            except BaseException:
                lease.finish(success=False)
                raise
            if not lease.finish(success=True):
                raise PilotDenied("Fixture action stopped before completion.")
            return {"execution":"fixture_input","result":result}
        if op=="lease.finish":
            _fields(p,{"lease_id","success"})
            if type(p["success"]) is not bool:
                raise ProtocolError("Invalid result.")
            lease=self.leases.pop(_hex(p["lease_id"]),None)
            if not lease:
                raise PilotDenied("Unknown lease.")
            # Synthetic acknowledgement only, never claims a native action ran.
            if self.readonly_enabled and p["success"]:
                lease.finish(success=False)
                raise PilotDenied("Use native execution, not synthetic acknowledgement.")
            lease.finish(success=p["success"])
            return {"acknowledged":True,"execution":"disabled"}
        if op=="status":
            _fields(p,set())
            # Counts are bounded, and no pending resource contents are returned.
            with self.broker._lock:
                if not self.broker._stopped:
                    self.broker._check()
                active=[{"session_id":sid,"remaining_ms":max(0,int((session.deadline-time.monotonic())*1000)),
                         "actions_left":session.remaining}
                        for sid,session in self.broker._sessions.items() if not session.revoked]
                return {"stopped":self.broker._stopped,"sessions":len(active),"active":active,
                        "leases":len(self.leases),"execution":"fixture_input" if self.input_fixture else "readonly" if self.readonly_enabled else "disabled"}
        if op=="stop":
            _fields(p,set())
            self.broker.stop()
            return {"stopped":True}
        raise ProtocolError("Unknown operation.")


def serve(source: BinaryIO,sink: BinaryIO) -> int:
    """OS parent must own both streams; EOF and protocol failure revoke authority."""
    sidecar=None
    try:
        bootstrap=read_frame(source)
        if bootstrap is None:
            return 1
        sidecar=Sidecar(bootstrap)
        write_frame(sink,sidecar.hello())
        while True:
            frame=read_frame(source)
            if frame is None:
                return 0
            response=sidecar.process(frame)
            write_frame(sink,response)
    except (ProtocolError,PilotDenied,OSError,ValueError):
        return 2
    finally:
        if sidecar:
            sidecar.close()


if __name__=="__main__":
    # Launch only by the isolated trusted host fixture. No arguments accepted.
    if len(sys.argv)!=1 or os.environ.get("MEWLITH_PILOT_EXPERIMENTAL")!="1":
        raise SystemExit(2)
    if os.environ.get("MEWLITH_PILOT_TEST_GUARD")=="1":
        import socket
        if socket.socket.connect.__module__!="sitecustomize":
            raise SystemExit(2)
    raise SystemExit(serve(sys.stdin.buffer,sys.stdout.buffer))
