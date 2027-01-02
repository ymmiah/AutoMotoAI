"""Bounded read-only Git fixture inspection. No Git process or external program.

Only a separately enabled, trusted synthetic repository is supported. Read
the exact SHA-1 v2 index and compare tracked regular-file bytes to index blob
IDs. HEAD/ref metadata is reported, but staged changes versus HEAD, untracked
files, mode changes, remotes and full git status are deliberately not assessed.
"""
from __future__ import annotations

import configparser
import hashlib
import os
import re
import stat
import struct
from pathlib import Path

from mewlith.artifact_producers import _open_output
from mewlith.artifact_catalog import CatalogError
from mewlith.mewpilot_broker import PilotDenied, _identity, _plain, _relative

MAX_TRACKED=16
MAX_FILE=64*1024
MAX_INDEX=64*1024
FIXTURE_ROOT="git-fixture"
_HASH=re.compile(r"[0-9a-f]{40}\Z")
_BRANCH=re.compile(r"[A-Za-z0-9_-]{1,48}(?:/[A-Za-z0-9_-]{1,48}){0,3}\Z")
_CORE={"repositoryformatversion","filemode","bare","logallrefupdates","ignorecase","symlinks"}


def _sha1(raw):
    # Git SHA-1 object compatibility only. Not used for permission authentication.
    return hashlib.sha1(raw,usedforsecurity=False).hexdigest()


def _path_state(root,relative,*,required=True):
    current=root
    for i,part in enumerate(relative.parts):
        current=current/part
        try:current.lstat()
        except FileNotFoundError:
            if not required:return None
            raise PilotDenied("Required repository resource is missing.") from None
        _plain(current,directory=i<len(relative.parts)-1)
    return _identity(_plain(current,directory=False))


def _read(root,relative,limit,expected=None):
    before=_path_state(root,relative)
    if expected is not None and before!=expected:
        raise PilotDenied("Repository resource changed.")
    if before[3]>limit:
        raise PilotDenied("Repository resource exceeds inspection bound.")
    try:
        with _open_output(root,relative) as stream:
            if _identity(os.fstat(stream.fileno()))!=before:
                raise PilotDenied("Held repository resource changed.")
            raw=stream.read(limit+1)
            if len(raw)>limit or len(raw)!=before[3] or _identity(os.fstat(stream.fileno()))!=before:
                raise PilotDenied("Repository bytes changed or exceed bound.")
        if _path_state(root,relative)!=before:
            raise PilotDenied("Repository resource changed.")
        return raw,before
    except (OSError,CatalogError,ValueError):
        raise PilotDenied("Cannot safely verify repository resource.") from None


def _parse_config(raw):
    try:
        conf=configparser.ConfigParser(interpolation=None,strict=True)
        conf.read_string(raw.decode("utf-8","strict"))
        if conf.sections()!=["core"] or conf.defaults() or set(conf["core"])-_CORE:
            raise ValueError()
        if conf["core"].get("repositoryformatversion")!="0" or conf["core"].get("bare","false")!="false":
            raise ValueError()
        for key,val in conf["core"].items():
            if key!="repositoryformatversion" and val.lower() not in {"true","false"}:
                raise ValueError()
    except (configparser.Error,UnicodeError,ValueError):
        raise PilotDenied("Unsupported or unsafe repository configuration.") from None


def _parse_index(raw):
    if len(raw)<32 or raw[:4]!=b"DIRC" or _sha1(raw[:-20])!=raw[-20:].hex():
        raise PilotDenied("Index signature or checksum invalid.")
    version,count=struct.unpack_from("!II",raw,4)
    if version!=2 or count>MAX_TRACKED:
        raise PilotDenied("Unsupported Git index version or size.")
    entries=[]
    offset=12
    end=len(raw)-20
    seen=set()
    for _ in range(count):
        start=offset
        if offset+62>end:
            raise PilotDenied("Truncated Git index entry.")
        mode=struct.unpack_from("!I",raw,offset+24)[0]
        oid=raw[offset+40:offset+60].hex()
        flags=struct.unpack_from("!H",raw,offset+60)[0]
        offset+=62
        pos=raw.find(b"\x00",offset,min(offset+121,end))
        if pos<0 or flags&0xf000 or mode not in {0o100644,0o100755} or pos-offset!=flags&0xfff:
            raise PilotDenied("Unsupported Git index entry.")
        try:
            name=raw[offset:pos].decode("ascii","strict")
            parts=_relative(name)
        except (UnicodeError,PilotDenied):
            raise PilotDenied("Unsafe or unsupported tracked filename.") from None
        if not parts or len(name)>100 or name.casefold() in seen:
            raise PilotDenied("Invalid or duplicate tracked filename.")
        seen.add(name.casefold())
        offset=start+((pos+1-start+7)//8)*8
        if offset>end or any(raw[pos+1:offset]):
            raise PilotDenied("Invalid index entry padding.")
        entries.append((name,oid))
    while offset<end:
        if offset+8>end:
            raise PilotDenied("Truncated Git index extension.")
        kind=raw[offset:offset+4]
        size=struct.unpack_from("!I",raw,offset+4)[0]
        offset+=8
        # TREE is a cache-tree hint, never executed or interpreted.
        if kind!=b"TREE" or size>end-offset:
            raise PilotDenied("Unsupported Git index extension.")
        offset+=size
    return entries


def snapshot(root):
    """Read only bounded known Git metadata and stat exact tracked files."""
    if os.name=="nt":
        import ctypes
        from ctypes import wintypes
        getdrive=ctypes.WinDLL("kernel32",use_last_error=True).GetDriveTypeW
        getdrive.argtypes=[wintypes.LPCWSTR]
        getdrive.restype=wintypes.UINT
        if getdrive(root.anchor)!=3:
            raise PilotDenied("Only fixed local repository fixtures are supported.")
    dot=root/".git"
    identity=_identity(_plain(dot,directory=True),root=True)
    _plain(dot/"objects",directory=True)
    if os.path.lexists(dot/"objects"/"info"):
        _plain(dot/"objects"/"info",directory=True)
    for relative in (".git/config.worktree",".git/commondir",".git/packed-refs",
                     ".git/objects/info/alternates",".git/index.lock",".git/modules",
                     ".gitmodules",".gitattributes"):
        if os.path.lexists(root/relative):
            raise PilotDenied("Unsupported Git repository layout or active lock.")
    conf,cs=_read(root,Path(".git/config"),8192)
    _parse_config(conf)
    head,hs=_read(root,Path(".git/HEAD"),256)
    try:
        text=head.decode("ascii","strict").strip()
        branch=None
        refstate=None
        if text.startswith("ref: refs/heads/"):
            branch=text.removeprefix("ref: refs/heads/")
            if not _BRANCH.fullmatch(branch):
                raise PilotDenied("Unsupported branch reference.")
            ref,refstate=_read(root,Path(".git/refs/heads")/Path(branch),128)
            commit=ref.decode("ascii","strict").strip()
        else:commit=text
        if not _HASH.fullmatch(commit):
            raise PilotDenied("Unsupported or unborn HEAD.")
    except UnicodeError:
        raise PilotDenied("Malformed Git reference.") from None
    raw,indexstate=_read(root,Path(".git/index"),MAX_INDEX)
    entries=[]
    for name,oid in _parse_index(raw):
        relative=Path(name)
        state=_path_state(root,relative,required=False)
        if state is not None and state[3]>MAX_FILE:
            raise PilotDenied("Tracked file exceeds inspection bound.")
        entries.append((name,oid,state))
    if _identity(_plain(dot,directory=True),root=True)!=identity:
        raise PilotDenied("Repository metadata directory changed.")
    fingerprint=(identity,hashlib.sha256(conf).hexdigest(),cs,hashlib.sha256(head).hexdigest(),
                 hs,branch,commit,refstate,hashlib.sha256(raw).hexdigest(),indexstate,tuple(entries))
    return fingerprint,branch,commit,entries


def resource_identity(root,action):
    if action.kind!="git_status" or action.root_id!=FIXTURE_ROOT or action.relative_path!=".":
        raise PilotDenied("Only the selected Git fixture is supported.")
    return snapshot(root)[0]


def inspect(lease):
    lease.checkpoint()
    root=lease._broker._root(lease.action.root_id)
    identity,branch,commit,entries=snapshot(root)
    if identity!=lease.identity:
        raise PilotDenied("Approved repository changed.")
    results=[]
    for name,oid,state in entries:
        lease.checkpoint()
        if state is None:
            status="missing"
        else:
            raw,_=_read(root,Path(name),MAX_FILE,expected=state)
            object_id=_sha1(b"blob "+str(len(raw)).encode("ascii")+b"\x00"+raw)
            status="unchanged" if object_id==oid else "modified"
        results.append({"path":name,"status":status})
    lease.checkpoint()
    return {"kind":"git_status","inspection":"tracked_bytes_vs_index_only","branch":branch,
            "head_ref":commit,"tracked_files":results,"tracked_content_changed":any(x["status"]!="unchanged" for x in results),
            "staged_vs_head":"not_assessed","untracked":"not_assessed","mode_changes":"not_assessed",
            "full_git_status":False,"git_process_executed":False}
