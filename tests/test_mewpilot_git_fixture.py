"""Real format-compatible miniature Git repository; no stage/commit commands.

The worker never invokes Git. A separately pinned optional Git executable is
used only as a read-only oracle for the disposable fixture, never user repos.
"""
import hashlib
import os
import struct
import subprocess
import zlib
from pathlib import Path

import pytest

from mewlith.mewpilot_host_harness import HostHarness
from mewlith.mewpilot_ipc import ProtocolError


def sha1(raw):
    return hashlib.sha1(raw,usedforsecurity=False).digest()


def make_object(dot,kind,data):
    raw=kind+b" "+str(len(data)).encode()+b"\x00"+data
    digest=sha1(raw).hex()
    directory=dot/"objects"/digest[:2]
    directory.mkdir(parents=True,exist_ok=True)
    (directory/digest[2:]).write_bytes(zlib.compress(raw))
    return digest


def make_repo(root):
    dot=root/".git"
    (dot/"refs"/"heads").mkdir(parents=True)
    (dot/"objects").mkdir()
    (dot/"config").write_bytes(b"[core]\nrepositoryformatversion = 0\nfilemode = false\nbare = false\nlogallrefupdates = true\n")
    (dot/"HEAD").write_bytes(b"ref: refs/heads/main\n")
    note=root/"note.txt"
    note.write_bytes(b"synthetic fixture\n")
    blob=make_object(dot,b"blob",note.read_bytes())
    tree=make_object(dot,b"tree",b"100644 note.txt\x00"+bytes.fromhex(blob))
    commit=make_object(dot,b"commit",b"tree "+tree.encode()+b"\nauthor Fixture <fixture@example.invalid> 0 +0000\ncommitter Fixture <fixture@example.invalid> 0 +0000\n\nSynthetic fixture\n")
    (dot/"refs"/"heads"/"main").write_text(commit+"\n",encoding="ascii")
    st=note.stat()
    parts=[st.st_ctime_ns//10**9,st.st_ctime_ns%10**9,st.st_mtime_ns//10**9,st.st_mtime_ns%10**9,
           st.st_dev,st.st_ino,0o100644,0,0,st.st_size]
    entry=struct.pack("!10I",*(x&0xffffffff for x in parts))+bytes.fromhex(blob)+struct.pack("!H",8)+b"note.txt\x00"
    entry+=b"\x00"*((-len(entry))%8)
    raw=b"DIRC"+struct.pack("!II",2,1)+entry
    (dot/"index").write_bytes(raw+sha1(raw))
    return commit


@pytest.fixture
def repo(tmp_path,monkeypatch):
    monkeypatch.setenv("MEWLITH_PILOT_EXPERIMENTAL","1")
    root=tmp_path/"repo";root.mkdir()
    audit=tmp_path/"audit";audit.mkdir()
    commit=make_repo(root)
    guard=Path(__file__).resolve().parents[1] / "scripts" / "artifact_ui_fixture" / "guard"
    assert (guard/"sitecustomize.py").is_file()
    return root,audit,guard,commit


def files_hash(root):
    return {p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


def approve(host,root="git-fixture"):
    planner=host.planner()
    consent=host.consent(lambda _:True)
    sid=consent.review(planner.propose_session(actions=["git_status"],roots=[root],windows=[],duration=30,max_actions=3))
    rid=planner.propose_action(sid,{"kind":"git_status","root_id":root,"relative_path":".","window_id":None,"element_id":None})
    assert consent.review(rid)==rid
    worker=host.dispatch()
    return sid,worker,worker.claim(rid)["lease_id"]


@pytest.mark.parametrize("modified",[False,True])
def test_real_index_and_read_only_git_oracle(repo,modified):
    root,audit,guard,commit=repo
    if modified:(root/"note.txt").write_bytes(b"changed synthetic bytes\n")
    before=files_hash(root)
    with HostHarness({"git-fixture":root},(),audit,readonly=True,test_guard=guard,git_fixture=True) as host:
        _,worker,lease=approve(host)
        result=worker.read(lease)["result"]
        assert result["head_ref"]==commit and result["branch"]=="main"
        assert result["tracked_content_changed"] is modified
        assert result["tracked_files"]==[{"path":"note.txt","status":"modified" if modified else "unchanged"}]
        assert result["full_git_status"] is False and result["git_process_executed"] is False
        assert result["staged_vs_head"]=="not_assessed" and result["untracked"]=="not_assessed"
        with pytest.raises(ProtocolError):worker.read(lease)
    assert files_hash(root)==before
    binary=Path("C:/Program Files/Git/cmd/git.exe") if os.name=="nt" else Path("/usr/bin/git")
    if binary.is_file():
        env={k:v for k,v in os.environ.items() if k.upper() in {"SYSTEMROOT","WINDIR","PATH","TEMP","TMP"}}
        env.update({"HOME":str(audit),"USERPROFILE":str(audit),"GIT_CONFIG_NOSYSTEM":"1",
            "GIT_CONFIG_GLOBAL":os.devnull,"GIT_OPTIONAL_LOCKS":"0","GIT_TERMINAL_PROMPT":"0",
            "GIT_DIR":str(root/".git"),"GIT_WORK_TREE":str(root)})
        status=subprocess.run([str(binary),"--no-optional-locks","-c","core.fsmonitor=false",
            "-c","core.hooksPath="+os.devnull,"-c","protocol.allow=never","status","--porcelain",
            "--untracked-files=no","--ignore-submodules=all"],cwd=root,env=env,capture_output=True,
            shell=False,timeout=10,check=True)
        assert status.stdout.strip()==(b"M note.txt" if modified else b"")
        assert files_hash(root)==before


@pytest.mark.parametrize("mode",["config","index","alternates","worktree","ref-changed","file-changed","revoked"])
def test_unsafe_and_stale_repo_denied(repo,mode):
    root,audit,guard,_=repo
    if mode=="config":(root/".git"/"config").write_bytes(b"[core]\nrepositoryformatversion=0\nbare=false\n[filter \"bad\"]\nprocess=untrusted\n")
    if mode=="index":(root/".git"/"index").write_bytes(b"corrupt")
    if mode=="alternates":
        (root/".git"/"objects"/"info").mkdir()
        (root/".git"/"objects"/"info"/"alternates").write_text("outside")
    if mode=="worktree":(root/".git"/"commondir").write_text("outside")
    with HostHarness({"git-fixture":root},(),audit,readonly=True,test_guard=guard,git_fixture=True) as host:
        if mode in {"config","index","alternates","worktree"}:
            with pytest.raises(ProtocolError):approve(host)
            return
        sid,worker,lease=approve(host)
        if mode=="ref-changed":(root/".git"/"refs"/"heads"/"main").write_text("2"*40+"\n")
        if mode=="file-changed":(root/"note.txt").write_bytes(b"changed after approval")
        if mode=="revoked":host.consent(lambda _:True).revoke(sid)
        with pytest.raises(ProtocolError):worker.read(lease)


def test_opt_in_required(repo):
    root,audit,guard,_=repo
    with pytest.raises(ProtocolError):
        HostHarness({"git-fixture":root},(),audit,test_guard=guard,git_fixture=True)
    with HostHarness({"git-fixture":root},(),audit,readonly=True,test_guard=guard) as host:
        _,worker,lease=approve(host)
        with pytest.raises(ProtocolError):worker.read(lease)


def test_missing_tracked_file(repo):
    root,audit,guard,_=repo
    (root/"note.txt").unlink()
    before=files_hash(root)
    with HostHarness({"git-fixture":root},(),audit,readonly=True,test_guard=guard,git_fixture=True) as host:
        _,worker,lease=approve(host)
        assert worker.read(lease)["result"]["tracked_files"]==[{"path":"note.txt","status":"missing"}]
    assert files_hash(root)==before


def test_hardlinked_tracked_file_refused(repo):
    root,audit,guard,_=repo
    os.link(root/"note.txt",root/"hardlink.txt")
    with HostHarness({"git-fixture":root},(),audit,readonly=True,test_guard=guard,git_fixture=True) as host:
        with pytest.raises(ProtocolError):approve(host)
