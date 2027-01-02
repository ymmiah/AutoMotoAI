"""Local, explicit review tickets for managed copies of already deleted chats.

Not an agent tool; never operates on original workspace files. A local browser
session is not a native human-presence boundary. The optional feature stays off
until enabled experimentally.
"""
from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass

from mewlith.artifact_catalog import ArtifactCatalog, CatalogError
from mewlith.conversations import Conversations

_TTL = 300
_MAX_REVIEWS = 64
_LOCK = threading.Lock()

@dataclass(frozen=True)
class Review:
    scope: str
    digest: str
    expires: float

_REVIEWS: dict[str, Review] = {}


def inventory(catalog: ArtifactCatalog) -> dict:
    candidates=set(catalog.retention_scopes())
    deleted=sorted(candidates-Conversations().existing_scope_ids(candidates))
    return {"scopes":deleted[:100],"total":len(deleted),"truncated":len(deleted)>100}


def review(catalog: ArtifactCatalog, scope: str, *, active_check) -> dict:
    plan=catalog.retention_plan(scope)
    if plan["blocked"] or active_check(scope):
        return {**plan,"blocked":True,"review_token":None}
    if not plan["records"] and not plan["pending"]:
        raise CatalogError("No managed copies remain for this deleted conversation.")
    with _LOCK:
        now=time.monotonic()
        for key in [k for k,v in _REVIEWS.items() if v.expires<=now]:
            _REVIEWS.pop(key)
        if len(_REVIEWS)>=_MAX_REVIEWS:
            raise CatalogError("Too many outstanding retention reviews. Try again later.")
        token=secrets.token_hex(32)
        _REVIEWS[token]=Review(scope,plan["review_digest"],now+_TTL)
    return {**plan,"review_token":token,"expires_in_seconds":_TTL}


def remove(catalog: ArtifactCatalog, scope: str, token: str, *, active_check) -> dict:
    with _LOCK:
        ticket=_REVIEWS.pop(token,None)
    if ticket is None or ticket.expires<=time.monotonic() or ticket.scope!=scope:
        raise CatalogError("Retention review expired or unmatched.")
    # The exact review is consumed even on failure. A fresh review is required.
    return catalog.retire_managed_scope(scope,ticket.digest,active_check=active_check)
