"""Trusted native synthetic approval demo, never registered as a model tool."""
from __future__ import annotations

import hashlib
import base64
import secrets
import time
from dataclasses import dataclass

from mewlith.mewpilot_host_harness import review_message
from mewlith.mewpilot_ipc import ProtocolError


@dataclass(frozen=True)
class PendingReview:
    token: str
    text: str
    deadline: float
    kind: str


class DemoController:
    """Manually controlled fixture; only this trusted native host sees consent role.

    No model callback, webview approval route, arbitrary path or command is
    accepted. Only the fixed, synthetic fixture may actually be read.
    """
    def __init__(self,host,clock=time.monotonic):
        self.host=host
        self._clock=clock
        self._planner=host.planner()
        self._worker=host.dispatch()
        self._session=None
        self._pending=None
        self._proof=None
        self.stopped=False
        self.message="Review a local read-only session to begin."

    def _send(self,op,payload):
        if self.stopped:
            raise ProtocolError("Native demo stopped.")
        return self.host._request("consent",op,payload)

    def _prepare(self,rid,kind):
        details=self._send("review.details",{"review_id":rid})
        now=self._clock()
        review=PendingReview(secrets.token_hex(16),review_message(details),
                             now+details["remaining_ms"]/1000,kind)
        self._pending=review
        self._proof=(details["id"],details["digest"])
        self.message="Review the exact scope. Nothing runs until you approve."
        return review

    def request_session(self):
        if self.stopped or self._pending or self._session:
            raise ProtocolError("Finish or revoke existing permission first.")
        rid=self._planner.propose_session(actions=["read_file"],roots=["demo-project"],
                                          windows=[],duration=120,max_actions=3)
        return self._prepare(rid,"session")

    def request_read(self):
        if self.stopped or self._pending or not self._session:
            raise ProtocolError("No active permission or pending review.")
        rid=self._planner.propose_action(self._session,{"kind":"read_file","root_id":"demo-project",
              "relative_path":"fixture.txt","window_id":None,"element_id":None})
        return self._prepare(rid,"action")

    def decide(self,token,approved):
        review=self._pending
        if self.stopped or review is None or token!=review.token or type(approved) is not bool:
            raise ProtocolError("Missing, wrong or consumed native review.")
        rid,digest=self._proof
        self._pending=self._proof=None
        if self._clock()>=review.deadline:
            self.message="Review expired; request a new one."
            raise ProtocolError("Review expired.")
        if not approved:
            self._send("review.reject",{"review_id":rid,"digest":digest})
            self.message="Permission declined. Nothing was read."
            return
        result=self._send("review.approve",{"review_id":rid,"digest":digest})
        if review.kind=="session":
            self._session=result["approved_id"]
            self.message="Session granted. Every read still needs its own approval."
            return
        if self.stopped:
            raise ProtocolError("Native demo stopped.")
        lease=self._worker.claim(result["approved_id"])
        if self.stopped:
            raise ProtocolError("Native demo stopped.")
        output=self._worker.read(lease["lease_id"])
        payload=output["result"]
        data=base64.b64decode(payload["data"],validate=True)
        if (output["execution"]!="readonly" or payload["kind"]!="read_file" or
                payload["bytes"]!=len(data) or len(data)>4096 or
                hashlib.sha256(data).hexdigest()!=payload["sha256"]):
            self.stop()
            raise ProtocolError("Native result could not be verified.")
        # No file contents in the UI or audit. Only evidence of the known fixture.
        self.message=f"Fixture read verified: {len(data)} bytes. SHA-256 {payload['sha256'][:16]}…"

    def revoke(self):
        if self._pending:
            try:
                self.decide(self._pending.token,False)
            except ProtocolError:
                # An expired pending review must not prevent session revocation.
                self._pending=self._proof=None
        if self._session:
            self._send("session.revoke",{"session":self._session})
            self._session=None
        self.message="Session revoked. Further reads are unavailable."

    def status(self):
        if self.stopped:
            return {"stopped":True,"active":[],"pending":None,"message":"Stopped. Local channel terminated."}
        response=self._send("status",{})
        if not response["active"]:
            self._session=None
        if self._pending and self._clock()>=self._pending.deadline:
            self._pending=self._proof=None
            self.message="Review expired. Nothing was approved."
        return {"stopped":response["stopped"],"active":response["active"],
                "pending":self._pending,"message":self.message}

    def stop(self):
        # Does not wait behind the serial request lock.
        self.stopped=True
        self._session=self._pending=self._proof=None
        self.host.emergency_stop()
