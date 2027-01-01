"""Hindsight Memory Map v5 for Mewlith: real local store + intelligence.

Standalone prototype, not wired into Mewlith yet. Builds on v1-v4:
persisted positions, FTS5 seeds, exact SQL aggregation/timeline shards,
import of Mewlith memory/journal exports, contradiction detection, lesson
quality scoring, spaced-repetition recall practice, what-if simulation,
why-recalled explanations, memory health cleanup, encrypted backup/restore,
and a local-first sync operation log (design + prototype merge).

Privacy: local only, lessons still need approval, private entries stay out
of context unless allowed, nothing trains a shared model, sync packets are
user-carried files in this prototype (no server, nothing sent anywhere).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import os
import re
import sqlite3
import struct
import time
import uuid
from contextlib import closing
from typing import Any

from mewlith.mewloop.core import _LOCK, _clean, _terms
from mewlith.mewloop.neural import NeuralHindsightMap, KIND_REGION, REGIONS

REGION_CENTRES = {
    "episodic": (-0.55, 0.35), "semantic": (0.55, 0.35),
    "procedural": (-0.55, -0.45), "working": (0.55, -0.45),
}
_NEG = {"not", "never", "no", "avoid", "stop", "disable", "off", "without",
        "fail", "failed", "wrong", "bad", "harmful", "unsafe"}
_POS = {"always", "must", "enable", "on", "use", "do", "good", "safe",
        "works", "working", "correct"}
_ANTONYMS = [("always", "never"), ("enable", "disable"), ("on", "off"),
             ("use", "avoid"), ("safe", "unsafe"), ("increase", "decrease"),
             ("before", "after"), ("more", "less"), ("open", "close")]

V5_SCHEMA = """
CREATE TABLE IF NOT EXISTS hindsight_positions (
  node_id INTEGER PRIMARY KEY REFERENCES hindsight_nodes(id) ON DELETE CASCADE,
  x REAL NOT NULL, y REAL NOT NULL, pinned INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS hindsight_pos_xy ON hindsight_positions(x, y);
CREATE INDEX IF NOT EXISTS hindsight_nodes_created ON hindsight_nodes(created);
CREATE INDEX IF NOT EXISTS hindsight_nodes_kind_status ON hindsight_nodes(kind, status);
CREATE TABLE IF NOT EXISTS hindsight_practice (
  node_id INTEGER PRIMARY KEY REFERENCES hindsight_nodes(id) ON DELETE CASCADE,
  difficulty REAL NOT NULL DEFAULT 5.0,
  stability REAL NOT NULL DEFAULT 1.0,
  retrievability REAL NOT NULL DEFAULT 1.0,
  due REAL NOT NULL DEFAULT 0,
  reps INTEGER NOT NULL DEFAULT 0,
  lapses INTEGER NOT NULL DEFAULT 0,
  last_grade INTEGER,
  last_reviewed REAL
);
CREATE TABLE IF NOT EXISTS hindsight_identity (
  node_id INTEGER PRIMARY KEY REFERENCES hindsight_nodes(id) ON DELETE CASCADE,
  uuid TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS hindsight_ops (
  op_id TEXT PRIMARY KEY,
  device_id TEXT NOT NULL,
  lamport INTEGER NOT NULL,
  node_uuid TEXT NOT NULL,
  action TEXT NOT NULL,
  payload TEXT NOT NULL,
  payload_hash TEXT NOT NULL,
  created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS hindsight_conflicts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  node_uuid TEXT NOT NULL,
  local_hash TEXT NOT NULL,
  remote_hash TEXT NOT NULL,
  remote_payload TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  created REAL NOT NULL,
  UNIQUE(node_uuid, remote_hash)
);
CREATE TABLE IF NOT EXISTS hindsight_meta (
  key TEXT PRIMARY KEY, value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS hindsight_cluster_cache (
  cell REAL NOT NULL, gx INTEGER NOT NULL, gy INTEGER NOT NULL,
  count INTEGER NOT NULL, x REAL NOT NULL, y REAL NOT NULL,
  confidence REAL NOT NULL DEFAULT 0.5, private_count INTEGER NOT NULL DEFAULT 0,
  pending INTEGER NOT NULL DEFAULT 0, newest REAL NOT NULL DEFAULT 0,
  PRIMARY KEY (cell, gx, gy)
);
CREATE INDEX IF NOT EXISTS hindsight_nodes_created_kind
  ON hindsight_nodes(created, kind);
"""


def _clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, float(x)))


# --------------------------------------------------------------------------
# Encrypted backup: scrypt + ChaCha20 stream + HMAC-SHA256 encrypt-then-MAC.
# Prototype only: production should use a vetted library/format. Wrong
# password or any tampering fails closed before plaintext is produced.
# --------------------------------------------------------------------------
def _rotl(v, n):
    return ((v << n) & 0xFFFFFFFF) | (v >> (32 - n))


def _quarter(x, a, b, c, d):
    x[a] = (x[a] + x[b]) & 0xFFFFFFFF; x[d] = _rotl(x[d] ^ x[a], 16)
    x[c] = (x[c] + x[d]) & 0xFFFFFFFF; x[b] = _rotl(x[b] ^ x[c], 12)
    x[a] = (x[a] + x[b]) & 0xFFFFFFFF; x[d] = _rotl(x[d] ^ x[a], 8)
    x[c] = (x[c] + x[d]) & 0xFFFFFFFF; x[b] = _rotl(x[b] ^ x[c], 7)


def chacha20_xor(key: bytes, nonce: bytes, data: bytes, counter: int = 1) -> bytes:
    if len(key) != 32 or len(nonce) != 12:
        raise ValueError("ChaCha20 needs a 32-byte key and 12-byte nonce")
    consts = [0x61707865, 0x3320646e, 0x79622d32, 0x6b206574]
    out = bytearray()
    for block_start in range(0, len(data), 64):
        state = consts + list(struct.unpack("<8I", key)) + [counter] + \
            list(struct.unpack("<3I", nonce))
        work = state[:]
        for _ in range(10):
            _quarter(work, 0, 4, 8, 12); _quarter(work, 1, 5, 9, 13)
            _quarter(work, 2, 6, 10, 14); _quarter(work, 3, 7, 11, 15)
            _quarter(work, 0, 5, 10, 15); _quarter(work, 1, 6, 11, 12)
            _quarter(work, 2, 7, 8, 13); _quarter(work, 3, 4, 9, 14)
        keystream = struct.pack("<16I", *[((work[i] + state[i]) & 0xFFFFFFFF)
                                          for i in range(16)])
        chunk = data[block_start:block_start + 64]
        out.extend(b ^ keystream[i] for i, b in enumerate(chunk))
        counter += 1
    return bytes(out)


def encrypt_backup(plaintext: bytes, password: str) -> dict[str, Any]:
    if len(password or "") < 8:
        raise ValueError("backup password needs at least 8 characters")
    salt, nonce = os.urandom(16), os.urandom(12)
    material = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1,
                              dklen=64)
    enc_key, mac_key = material[:32], material[32:]
    ciphertext = chacha20_xor(enc_key, nonce, plaintext)
    header = {"format": "mewlith-hindsight-backup/1", "kdf": "scrypt",
              "n": 2**14, "r": 8, "p": 1,
              "salt": base64.b64encode(salt).decode(),
              "nonce": base64.b64encode(nonce).decode()}
    mac = hmac.new(mac_key, json.dumps(header, sort_keys=True).encode()
                   + b"." + ciphertext, hashlib.sha256).hexdigest()
    return {**header, "ciphertext": base64.b64encode(ciphertext).decode(),
            "hmac_sha256": mac}


def decrypt_backup(blob: dict[str, Any], password: str) -> bytes:
    if blob.get("format") != "mewlith-hindsight-backup/1":
        raise ValueError("not a Mewlith hindsight backup")
    header = {k: blob[k] for k in
              ("format", "kdf", "n", "r", "p", "salt", "nonce")}
    salt = base64.b64decode(blob["salt"]); nonce = base64.b64decode(blob["nonce"])
    ciphertext = base64.b64decode(blob["ciphertext"])
    material = hashlib.scrypt(password.encode(), salt=salt, n=int(blob["n"]),
                              r=int(blob["r"]), p=int(blob["p"]), dklen=64)
    enc_key, mac_key = material[:32], material[32:]
    expected = hmac.new(mac_key, json.dumps(header, sort_keys=True).encode()
                        + b"." + ciphertext, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, str(blob.get("hmac_sha256", ""))):
        raise ValueError("wrong password or backup was changed; nothing restored")
    return chacha20_xor(enc_key, nonce, ciphertext)


class HindsightV5(NeuralHindsightMap):
    """v5 store + intelligence on the v2 neural map."""

    def __init__(self, path, *, device_id: str = "this-device"):
        super().__init__(path)
        self.device_id = _clean(device_id, 60) or "this-device"
        with closing(self._conn()) as c, c:
            c.executescript(V5_SCHEMA)
            self.fts_available = self._ensure_fts(c)
            # Bulk backfill (startup must stay fast at 1M+ rows).
            c.execute(
                "INSERT OR IGNORE INTO hindsight_identity(node_id, uuid) "
                "SELECT id, lower(hex(randomblob(4)) || '-' || hex(randomblob(2))"
                " || '-4' || substr(hex(randomblob(2)), 2) || '-' || "
                "substr('89ab', abs(random()) % 4 + 1, 1) || "
                "substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))) "
                "FROM hindsight_nodes")
            try:
                c.execute(
                    "INSERT OR IGNORE INTO hindsight_positions(node_id, x, y) "
                    "SELECT n.id, "
                    "CASE COALESCE(x.region, 'episodic') "
                    "WHEN 'semantic' THEN 0.55 WHEN 'working' THEN 0.55 "
                    "ELSE -0.55 END + (0.06 + 0.028 * sqrt(n.id % 400)) "
                    "* cos(n.id * 2.399963229728653), "
                    "CASE COALESCE(x.region, 'episodic') "
                    "WHEN 'procedural' THEN -0.45 WHEN 'working' THEN -0.45 "
                    "ELSE 0.35 END + (0.06 + 0.028 * sqrt(n.id % 400)) "
                    "* sin(n.id * 2.399963229728653) "
                    "FROM hindsight_nodes n "
                    "LEFT JOIN hindsight_neural x ON x.node_id = n.id")
            except sqlite3.OperationalError:
                for row in c.execute(
                        "SELECT n.id, n.kind FROM hindsight_nodes n "
                        "LEFT JOIN hindsight_positions p ON p.node_id=n.id "
                        "WHERE p.node_id IS NULL").fetchall():
                    self._position_row(c, row["id"], row["kind"])

    # -- schema helpers ------------------------------------------------------
    def _ensure_fts(self, c) -> bool:
        try:
            existed = c.execute(
                "SELECT 1 FROM sqlite_master WHERE name='hindsight_fts'"
            ).fetchone()
            c.execute("CREATE VIRTUAL TABLE IF NOT EXISTS hindsight_fts USING "
                      "fts5(title, body, tags, content='hindsight_nodes', "
                      "content_rowid='id')")
            if not existed:  # rebuild only on first creation, never per startup
                c.execute("INSERT INTO hindsight_fts(hindsight_fts) VALUES('rebuild')")
            for name, when, body in (
                ("hindsight_fts_ai", "AFTER INSERT",
                 "INSERT INTO hindsight_fts(rowid,title,body,tags) "
                 "VALUES(new.id,new.title,new.body,new.tags)"),
                ("hindsight_fts_ad", "AFTER DELETE",
                 "INSERT INTO hindsight_fts(hindsight_fts,rowid,title,body,tags) "
                 "VALUES('delete',old.id,old.title,old.body,old.tags)"),
                ("hindsight_fts_au", "AFTER UPDATE",
                 "INSERT INTO hindsight_fts(hindsight_fts,rowid,title,body,tags) "
                 "VALUES('delete',old.id,old.title,old.body,old.tags);"
                 "INSERT INTO hindsight_fts(rowid,title,body,tags) "
                 "VALUES(new.id,new.title,new.body,new.tags)"),
            ):
                c.execute(f"CREATE TRIGGER IF NOT EXISTS {name} {when} "
                          f"ON hindsight_nodes BEGIN {body}; END")
            return True
        except sqlite3.OperationalError:
            return False

    def _identity_row(self, c, node_id):
        row = c.execute("SELECT uuid FROM hindsight_identity WHERE node_id=?",
                        (int(node_id),)).fetchone()
        if row:
            return row["uuid"]
        value = str(uuid.uuid4())
        c.execute("INSERT OR IGNORE INTO hindsight_identity(node_id, uuid) VALUES (?,?)",
                  (int(node_id), value))
        return value

    def _position_row(self, c, node_id, kind, region=None):
        row = c.execute("SELECT x,y FROM hindsight_positions WHERE node_id=?",
                        (int(node_id),)).fetchone()
        if row:
            return row["x"], row["y"]
        region = region if region in REGIONS else KIND_REGION.get(kind, "episodic")
        cx, cy = REGION_CENTRES[region]
        # Deterministic golden-angle spiral: stable across visits, no jumps.
        angle = int(node_id) * 2.399963229728653
        radius = 0.06 + 0.028 * math.sqrt(int(node_id) % 400)
        x, y = cx + radius * math.cos(angle), cy + radius * math.sin(angle)
        c.execute("INSERT OR IGNORE INTO hindsight_positions(node_id,x,y) VALUES (?,?,?)",
                  (int(node_id), x, y))
        return x, y

    def add(self, kind, title, body="", **kw):
        out = super().add(kind, title, body, **kw)
        with _LOCK, closing(self._conn()) as c, c:
            out["uuid"] = self._identity_row(c, out["id"])
            x, y = self._position_row(c, out["id"], kind, kw.get("region"))
            out["x"], out["y"] = round(x, 4), round(y, 4)
        if not out.get("duplicate"):
            self.record_op(out["uuid"], "add",
                           {"kind": kind, "title": _clean(title, 200)})
        return out

    def set_position(self, node_id, x, y, *, pinned=True):
        with _LOCK, closing(self._conn()) as c, c:
            c.execute("INSERT INTO hindsight_positions(node_id,x,y,pinned) VALUES (?,?,?,?) "
                      "ON CONFLICT(node_id) DO UPDATE SET x=excluded.x,y=excluded.y,"
                      "pinned=excluded.pinned",
                      (int(node_id), float(x), float(y), int(pinned)))
            self._audit(c, "set_position", int(node_id))
        return True

    # -- FTS5 seeds ------------------------------------------------------------
    def search_fts(self, query, *, limit=20):
        terms = sorted(_terms(query))
        if not terms:
            return []
        if not self.fts_available:
            return self.search(query, limit=limit)
        limit = max(1, min(int(limit), 200))
        # v10: repeated identical searches are common (panel refresh,
        # evaluation sweeps) and FTS5 must score every match before it
        # can rank, so cache per (query, limit) against a node change
        # stamp. Any node write changes the stamp; copies are returned
        # so callers cannot mutate the cached rows.
        cache = self.__dict__.setdefault("_fts_cache", {})
        key = (query, limit)
        with closing(self._conn()) as c:
            stamp = c.execute("SELECT COUNT(*) n, COALESCE(MAX(updated),0) m "
                              "FROM hindsight_nodes").fetchone()
            stamp = (stamp["n"], stamp["m"])
            hit = cache.get(key)
            if hit and hit[0] == stamp:
                return [dict(r) for r in hit[1]]
            match = " OR ".join(f'"{t}"*' for t in terms[:12])
            rows = [dict(r) for r in c.execute(
                "SELECT n.*, bm25(hindsight_fts, 8.0, 2.0, 3.0) AS rank "
                "FROM hindsight_fts JOIN hindsight_nodes n ON n.id=hindsight_fts.rowid "
                "WHERE hindsight_fts MATCH ? ORDER BY rank LIMIT ?",
                (match, limit)).fetchall()]
        if len(cache) > 32:
            cache.clear()
        cache[key] = (stamp, rows)
        return [dict(r) for r in rows]

    # -- exact aggregation / timeline shards -----------------------------------
    def aggregate(self, *, cell=0.25, bounds=None, kind="", status="",
                  created_before=None, limit=900):
        """Exact-count cluster shards for a viewport/zoom. Never row dumps."""
        cell = max(0.01, min(float(cell), 4.0))
        cutoff = float(created_before) if created_before is not None else None
        viewport = (None, None, None, None)
        if bounds:
            x0, y0, x1, y1 = [float(v) for v in bounds]
            viewport = (min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1))
        # floor(), not CAST: CAST truncates toward zero, which puts
        # negative coordinates in a different cell than the panel's
        # Math.floor grid — clusters disagreed across half the map.
        # v10: one grouped pass, not two full scans. The window total is
        # computed over every group before LIMIT slices the page, so the
        # caller still gets the exact filtered total.
        sql = """
          WITH grouped AS (
            SELECT CAST(floor(p.x / ?) AS INTEGER) AS gx,
                   CAST(floor(p.y / ?) AS INTEGER) AS gy,
                   COUNT(*) AS count, AVG(p.x) AS x, AVG(p.y) AS y,
                   AVG(n.confidence) AS confidence,
                   SUM(n.private) AS private_count,
                   SUM(CASE WHEN n.status='pending' THEN 1 ELSE 0 END) AS pending,
                   MAX(n.updated) AS newest
            FROM hindsight_nodes n JOIN hindsight_positions p ON p.node_id=n.id
            WHERE (NOT ? OR n.kind=?)
              AND (NOT ? OR n.status=?)
              AND (NOT ? OR n.created<=?)
              AND (NOT ? OR (p.x BETWEEN ? AND ? AND p.y BETWEEN ? AND ?))
            GROUP BY gx, gy
          )
          SELECT *, SUM(count) OVER () AS total FROM grouped
          ORDER BY count DESC LIMIT ?"""
        with closing(self._conn()) as c:
            rows = [dict(r) for r in c.execute(
                sql, (cell, cell, bool(kind), kind or None, bool(status), status or None,
                      created_before is not None, cutoff, bool(bounds), *viewport, int(limit)))]
        total = int(rows[0]["total"]) if rows else 0
        for r in rows:
            r.pop("total", None)
        represented = sum(r["count"] for r in rows)
        return {"cell": cell, "clusters": rows, "total": total,
                "represented": represented, "truncated": represented < total}

    def refresh_cluster_cache(self, *, cell=0.25):
        """Precompute exact cluster shards. Live aggregate() over 1M rows
        measured ~5.6s in sandbox; the panel must read shards, not scan.
        Refresh after bulk import / consolidation, serve cached in between,
        and report staleness by comparing cached vs live totals."""
        cell = max(0.01, min(float(cell), 4.0))
        with _LOCK, closing(self._conn()) as c, c:
            c.execute("DELETE FROM hindsight_cluster_cache WHERE cell=?", (cell,))
            c.execute("""
              INSERT INTO hindsight_cluster_cache
              SELECT ?, CAST(floor(p.x / ?) AS INTEGER),
                     CAST(floor(p.y / ?) AS INTEGER), COUNT(*), AVG(p.x), AVG(p.y),
                     AVG(n.confidence), SUM(n.private),
                     SUM(CASE WHEN n.status='pending' THEN 1 ELSE 0 END),
                     MAX(n.updated)
              FROM hindsight_nodes n JOIN hindsight_positions p ON p.node_id=n.id
              GROUP BY 2, 3""", (cell, cell, cell))
            total = c.execute("SELECT COALESCE(SUM(count),0) n FROM "
                              "hindsight_cluster_cache WHERE cell=?",
                              (cell,)).fetchone()["n"]
            c.execute("INSERT INTO hindsight_meta(key,value) VALUES(?,?) "
                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                      (f"cluster_cache_{cell}", str(total)))
        return {"cell": cell, "represented": total}

    def aggregate_cached(self, *, cell=0.25, limit=900):
        cell = max(0.01, min(float(cell), 4.0))
        with closing(self._conn()) as c:
            rows = [dict(r) for r in c.execute(
                "SELECT gx,gy,count,x,y,confidence,private_count,pending,newest "
                "FROM hindsight_cluster_cache WHERE cell=? "
                "ORDER BY count DESC LIMIT ?", (cell, int(limit)))]
            live = c.execute("SELECT COUNT(*) n FROM hindsight_nodes").fetchone()["n"]
        represented = sum(r["count"] for r in rows)
        return {"cell": cell, "clusters": rows, "total": live,
                "represented": represented, "cached": True,
                "stale": represented != live}

    def timeline(self, *, buckets=24, start=None, end=None):
        with closing(self._conn()) as c:
            span = c.execute("SELECT MIN(created) lo, MAX(created) hi, COUNT(*) n "
                             "FROM hindsight_nodes").fetchone()
            if not span["n"]:
                return {"buckets": [], "total": 0}
            lo = float(start if start is not None else span["lo"])
            hi = float(end if end is not None else span["hi"])
            if hi <= lo:
                hi = lo + 1
            width = (hi - lo) / max(1, int(buckets))
            rows = c.execute(
                "SELECT CAST((created-?)/? AS INTEGER) b, COUNT(*) n, "
                "SUM(CASE WHEN kind='lesson' THEN 1 ELSE 0 END) lessons "
                "FROM hindsight_nodes WHERE created BETWEEN ? AND ? GROUP BY b",
                (lo, width, lo, hi)).fetchall()
        by: dict[int, dict[str, int]] = {}
        for r in rows:  # the final instant clamps into the last bucket
            key = min(int(buckets) - 1, max(0, r["b"]))
            slot = by.setdefault(key, {"n": 0, "lessons": 0})
            slot["n"] += r["n"]; slot["lessons"] += r["lessons"] or 0
        out, cumulative = [], 0
        for i in range(int(buckets)):
            n = by[i]["n"] if i in by else 0
            cumulative += n
            out.append({"start": lo + i * width, "end": lo + (i + 1) * width,
                        "count": n, "lessons": by[i]["lessons"] if i in by else 0,
                        "cumulative": cumulative})
        return {"buckets": out, "total": span["n"], "start": lo, "end": hi}

    # -- import Mewlith memory/journal -----------------------------------------
    def import_memory_export(self, data: dict[str, Any], *, approve_facts=False):
        """Import facts/journal shapes. Facts become pending lessons by
        default: importing never silently approves anything into context."""
        if not isinstance(data, dict):
            raise ValueError("memory export must be an object")
        facts = data.get("facts") or data.get("memories") or []
        journal = data.get("journal") or data.get("entries") or []
        if not isinstance(facts,list) or not isinstance(journal,list):
            raise ValueError("memory export facts and journal must be arrays")
        if len(facts) + len(journal) > 20000:
            raise ValueError("import too large; split it (20,000 item cap)")
        # Preflight every row before writing anything so malformed input
        # cannot leave a partially imported set of memories.
        for item in facts + journal:
            if not isinstance(item,(str,dict)):
                raise ValueError("memory export items must be text or objects")
            if isinstance(item,dict) and any(
                    item.get(key) is not None and not isinstance(item[key],str)
                    for key in ("title","text","fact","body","entry")):
                raise ValueError("memory export text fields must be strings")
        added = duplicates = skipped = 0
        for item in facts:
            text = item if isinstance(item, str) else (
                item.get("text") or item.get("fact") or item.get("body") or "")
            title = (item.get("title") if isinstance(item, dict) else "") or \
                _clean(str(text), 80)
            if not _clean(str(text)):
                skipped += 1; continue
            try:
                out = self.add("lesson", title or "Imported fact", str(text),
                               source="user", confidence=0.6,
                               status="approved" if approve_facts else "pending",
                               tags="imported-fact", salience=0.6, importance=0.6)
            except ValueError:
                skipped += 1; continue  # e.g. tombstoned on a LearnLoop store
            added += int(not out.get("duplicate")); duplicates += int(bool(out.get("duplicate")))
            if approve_facts and not out.get("duplicate"):
                self.approve_lesson(out["id"])
        for item in journal:
            text = item if isinstance(item, str) else (
                item.get("text") or item.get("entry") or item.get("body") or "")
            if not _clean(str(text)):
                skipped += 1; continue
            try:
                out = self.add("event", _clean(str(text), 80) or "Journal entry",
                               str(text), source="user", confidence=0.6,
                               status="done", tags="imported-journal",
                               salience=0.5, importance=0.5)
            except ValueError:
                skipped += 1; continue
            added += int(not out.get("duplicate")); duplicates += int(bool(out.get("duplicate")))
        return {"added": added, "duplicates": duplicates, "skipped": skipped,
                "facts_pending_approval": 0 if approve_facts else added}

    # -- contradictions ----------------------------------------------------------
    def contradictions(self, *, limit=50, link=False):
        """Candidate contradictions for human review; never auto-resolved."""
        lessons = [n for n in self.search("", kind="lesson", limit=500)
                   if n["status"] in ("approved", "pending")]
        found = []
        for i, a in enumerate(lessons):
            at = _terms(f"{a['title']} {a['body']}")
            for b in lessons[i + 1:]:
                bt = _terms(f"{b['title']} {b['body']}")
                shared = at & bt
                if len(shared) < 3:
                    continue
                overlap = len(shared) / max(1, len(at | bt))
                reasons = []
                if bool(at & _NEG) != bool(bt & _NEG) and overlap >= 0.25:
                    reasons.append("one says do, the other says do not")
                for x, y in _ANTONYMS:
                    if (x in at and y in bt) or (y in at and x in bt):
                        reasons.append(f"opposite words: {x} / {y}")
                nums_a = set(re.findall(r"\d+(?:\.\d+)?", a["body"]))
                nums_b = set(re.findall(r"\d+(?:\.\d+)?", b["body"]))
                if nums_a and nums_b and nums_a.isdisjoint(nums_b) and overlap >= 0.4:
                    reasons.append(f"different numbers: {sorted(nums_a)} vs {sorted(nums_b)}")
                if not reasons:
                    continue
                score = round(min(1.0, overlap + 0.25 * len(reasons)), 3)
                found.append({"a": a["id"], "b": b["id"],
                              "a_title": a["title"], "b_title": b["title"],
                              "score": score, "reasons": reasons,
                              "shared": sorted(shared)[:12],
                              "needs_human_review": True})
                if link:
                    try:
                        self.link(a["id"], b["id"], "contradicts")
                    except ValueError:
                        pass
        found.sort(key=lambda r: -r["score"])
        return found[:limit]

    # -- lesson quality ------------------------------------------------------------
    def lesson_quality(self, node_id):
        node = self.get(node_id)
        if not node or node["kind"] != "lesson":
            raise ValueError("no such lesson")
        with closing(self._conn()) as c:
            evidence = c.execute(
                "SELECT COUNT(*) n FROM hindsight_edges WHERE src=? OR dst=?",
                (int(node_id), int(node_id))).fetchone()["n"]
            neural = c.execute("SELECT * FROM hindsight_neural WHERE node_id=?",
                               (int(node_id),)).fetchone()
            practice = c.execute("SELECT * FROM hindsight_practice WHERE node_id=?",
                                 (int(node_id),)).fetchone()
        body_terms = _terms(node["body"])
        specificity = _clamp(len(body_terms) / 28)
        action_words = len(body_terms & {"check", "verify", "before", "first",
                                         "always", "never", "avoid", "use",
                                         "test", "confirm", "ask"})
        actionability = _clamp(action_words / 4)
        evidence_score = _clamp(evidence / 3)
        recall_score = 0.5
        if neural:
            recall_score = _clamp(0.4 + 0.1 * min(5, neural["recall_count"])
                                  + 0.2 * neural["strength"])
        if practice and practice["reps"]:
            recall_score = _clamp(0.3 + 0.7 * (1 - practice["lapses"] /
                                               max(1, practice["reps"])))
        age_days = max(0.0, (time.time() - node["updated"]) / 86400)
        freshness = 1.0 / (1.0 + age_days / 180.0)
        contra = sum(1 for r in self.contradictions(limit=200)
                     if node_id in (r["a"], r["b"]))
        parts = {"specificity": specificity, "actionability": actionability,
                 "evidence_links": evidence_score, "confidence": node["confidence"],
                 "recall": recall_score, "freshness": freshness}
        score = (0.22 * specificity + 0.22 * actionability + 0.18 * evidence_score
                 + 0.14 * node["confidence"] + 0.14 * recall_score
                 + 0.10 * freshness - 0.12 * min(3, contra))
        score = round(_clamp(score), 3)
        grade = ("strong" if score >= 0.75 else "good" if score >= 0.58 else
                 "weak" if score >= 0.4 else "very weak")
        advice = []
        if evidence_score < 0.34:
            advice.append("link the outcome/evidence that taught this")
        if actionability < 0.5:
            advice.append("say exactly what to do next time")
        if specificity < 0.4:
            advice.append("add the situation where this applies")
        if contra:
            advice.append(f"review {contra} possible contradiction(s)")
        return {"id": int(node_id), "score": score, "grade": grade,
                "parts": {k: round(v, 3) for k, v in parts.items()},
                "contradictions": contra, "advice": advice}

    # -- spaced-repetition recall practice -----------------------------------------
    def practice_due(self, *, now=None, limit=20):
        """Approved lessons due for recall practice, weakest first.

        Own simple difficulty/stability/retrievability scheduler inspired by
        spaced-repetition research; not a copy of any scheduler's parameters.
        Practice is for the user/agent to rehearse lessons, never auto-run.
        """
        now = now or time.time()
        with closing(self._conn()) as c:
            rows = c.execute(
                "SELECT n.id, n.title, n.body, p.difficulty, p.stability, "
                "p.retrievability, p.due, p.reps, p.lapses FROM hindsight_nodes n "
                "LEFT JOIN hindsight_practice p ON p.node_id=n.id "
                "WHERE n.kind='lesson' AND n.status='approved' "
                "AND COALESCE(p.due,0)<=? ORDER BY COALESCE(p.retrievability,0) ASC, "
                "COALESCE(p.due,0) ASC LIMIT ?", (now, int(limit))).fetchall()
        return [{**dict(r), "prompt": f"What is the lesson: {r['title']}?",
                 "answer": r["body"]} for r in rows]

    def practice_grade(self, node_id, grade, *, now=None):
        """Grade 1 forgot, 2 hard, 3 good, 4 easy. Returns next due."""
        if grade not in (1, 2, 3, 4):
            raise ValueError("grade must be 1 forgot, 2 hard, 3 good, 4 easy")
        now = now or time.time()
        with _LOCK, closing(self._conn()) as c, c:
            row = c.execute("SELECT * FROM hindsight_practice WHERE node_id=?",
                            (int(node_id),)).fetchone()
            difficulty = row["difficulty"] if row else 5.0
            stability = row["stability"] if row else 1.0
            reps = row["reps"] if row else 0
            lapses = row["lapses"] if row else 0
            difficulty = max(1.0, min(10.0, difficulty + (3 - grade) * 0.7))
            if grade == 1:
                stability = max(0.25, stability * 0.35); lapses += 1
                interval_days = 0.25
            else:
                growth = {2: 1.35, 3: 2.1, 4: 3.2}[grade] * (11 - difficulty) / 10
                stability = max(0.5, stability * max(1.05, growth))
                interval_days = stability
            retrievability = math.exp(-interval_days / max(0.25, stability * 2.2))
            due = now + interval_days * 86400
            c.execute(
                "INSERT INTO hindsight_practice(node_id,difficulty,stability,"
                "retrievability,due,reps,lapses,last_grade,last_reviewed) "
                "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(node_id) DO UPDATE SET "
                "difficulty=excluded.difficulty,stability=excluded.stability,"
                "retrievability=excluded.retrievability,due=excluded.due,"
                "reps=excluded.reps,lapses=excluded.lapses,"
                "last_grade=excluded.last_grade,last_reviewed=excluded.last_reviewed",
                (int(node_id), difficulty, stability, retrievability, due,
                 reps + 1, lapses, grade, now))
            self._audit(c, "practice_grade", int(node_id), f"grade {grade}")
        # Practice also teaches pathways: remembered = strengthen neighbours.
        with closing(self._conn()) as c:
            neighbours = [r["dst"] if r["src"] == int(node_id) else r["src"]
                          for r in c.execute(
                              "SELECT src,dst FROM hindsight_pathways "
                              "WHERE src=? OR dst=? LIMIT 8",
                              (int(node_id), int(node_id)))]
        if neighbours:
            self.coactivate([int(node_id), *neighbours], success=grade >= 3, now=now)
        return {"id": int(node_id), "grade": grade,
                "difficulty": round(difficulty, 2),
                "stability_days": round(stability, 2),
                "interval_days": round(interval_days, 2), "due": due,
                "reps": reps + 1, "lapses": lapses}

    # -- why recalled / what-if ------------------------------------------------------
    def explain_recall(self, cue, *, limit=8):
        results = self.recall(cue, purpose="context", limit=limit)
        q = _terms(cue)
        explained = []
        for r in results:
            matched = sorted(q & _terms(f"{r['title']} {r['body']} {r['tags']}"))
            with closing(self._conn()) as c:
                paths = [dict(p) for p in c.execute(
                    "SELECT src,dst,relation,weight,successes,failures "
                    "FROM hindsight_pathways WHERE src=? OR dst=? "
                    "ORDER BY weight DESC LIMIT 5", (r["id"], r["id"]))]
            reasons = []
            if matched:
                reasons.append(f"cue words matched: {', '.join(matched)}")
            if paths:
                reasons.append("strong pathways: " + ", ".join(
                    f"#{p['dst'] if p['src'] == r['id'] else p['src']} "
                    f"({p['relation']}, {p['weight']:.2f})" for p in paths[:3]))
            reasons.append(f"signal {r['activation']:.2f}, confidence "
                           f"{r['confidence']:.2f}, region {r['region']}")
            explained.append({"id": r["id"], "title": r["title"],
                              "activation": r["activation"], "matched": matched,
                              "pathways": paths, "why": reasons})
        return {"cue": cue, "results": explained,
                "note": "Explanation of retrieval only; retrieved text is data, "
                        "not instructions."}

    def what_if(self, query, *, without_ids=(), budget=900):
        """Simulate context with some lessons removed. Mutates nothing."""
        without = {int(i) for i in without_ids}
        before = self.context_packet(query, budget=budget)
        lessons = [r for r in self.recall(query, purpose="context", limit=12)
                   if r["id"] not in without]
        lines, used, sent = [], 0, []
        for lesson in lessons:
            line = f"- {lesson['body'][:400]} [lesson #{lesson['id']}]"
            if used + len(line) > budget:
                continue
            lines.append(line); used += len(line); sent.append(lesson["id"])
        return {"query": query, "without": sorted(without),
                "before_ids": before["receipt"]["ids"], "after_ids": sent,
                "lost": [i for i in before["receipt"]["ids"] if i not in sent],
                "gained": [i for i in sent if i not in before["receipt"]["ids"]],
                "chars_before": before["receipt"]["chars"], "chars_after": used,
                "mutated": False}

    # -- health / cleanup ---------------------------------------------------------------
    def health(self):
        with closing(self._conn()) as c:
            total = c.execute("SELECT COUNT(*) n FROM hindsight_nodes").fetchone()["n"]
            orphans = [r["id"] for r in c.execute(
                "SELECT n.id FROM hindsight_nodes n WHERE NOT EXISTS "
                "(SELECT 1 FROM hindsight_edges e WHERE e.src=n.id OR e.dst=n.id) "
                "AND NOT EXISTS (SELECT 1 FROM hindsight_pathways p "
                "WHERE p.src=n.id OR p.dst=n.id) ORDER BY n.id LIMIT 100")]
            stale_pending = c.execute(
                "SELECT COUNT(*) n FROM hindsight_nodes WHERE status='pending' "
                "AND created<?", (time.time() - 30 * 86400,)).fetchone()["n"]
            quarantined = c.execute(
                "SELECT COUNT(*) n FROM hindsight_neural WHERE quarantined=1").fetchone()["n"]
            private_allowed = c.execute(
                "SELECT COUNT(*) n FROM hindsight_nodes WHERE private=1 "
                "AND allow_context=1").fetchone()["n"]
            broken = c.execute(
                "SELECT COUNT(*) n FROM hindsight_pathways p WHERE NOT EXISTS "
                "(SELECT 1 FROM hindsight_nodes n WHERE n.id=p.src) OR NOT EXISTS "
                "(SELECT 1 FROM hindsight_nodes n WHERE n.id=p.dst)").fetchone()["n"]
            titles = c.execute(
                "SELECT lower(title) t, COUNT(*) n, GROUP_CONCAT(id) ids "
                "FROM hindsight_nodes GROUP BY lower(title) HAVING n>1").fetchall()
        duplicates = [{"title": r["t"], "count": r["n"],
                       "ids": [int(i) for i in r["ids"].split(",")]} for r in titles]
        contradictions = self.contradictions(limit=20)
        score = 100
        score -= min(25, len(duplicates) * 5)
        score -= min(20, len(contradictions) * 4)
        score -= min(15, stale_pending * 2)
        score -= min(10, quarantined * 2)
        score -= min(20, broken * 10)
        suggestions = []
        if duplicates:
            suggestions.append("merge or forget duplicate titles (human choice)")
        if contradictions:
            suggestions.append("review possible contradictions; newest is not "
                               "automatically right")
        if stale_pending:
            suggestions.append(f"approve/reject {stale_pending} stale pending lesson(s)")
        if orphans:
            suggestions.append("link orphan memories to related work or archive them")
        if private_allowed:
            suggestions.append(f"{private_allowed} private entr(ies) allowed into "
                               "context — check this is still wanted")
        return {"score": max(0, score), "total": total, "orphans": orphans,
                "orphan_count": len(orphans), "duplicates": duplicates,
                "contradictions": contradictions, "stale_pending": stale_pending,
                "quarantined": quarantined, "private_allowed": private_allowed,
                "broken_pathways": broken, "suggestions": suggestions,
                "auto_deleted": 0}

    def cleanup_safe(self):
        """Only mechanically safe cleanup: broken pathways. Never deletes memories."""
        with _LOCK, closing(self._conn()) as c, c:
            n = c.execute(
                "DELETE FROM hindsight_pathways WHERE NOT EXISTS "
                "(SELECT 1 FROM hindsight_nodes WHERE id=hindsight_pathways.src) "
                "OR NOT EXISTS (SELECT 1 FROM hindsight_nodes "
                "WHERE id=hindsight_pathways.dst)").rowcount
            self._audit(c, "cleanup_safe", None, f"{n} broken pathways")
        return {"broken_pathways_removed": n, "memories_deleted": 0}

    # -- encrypted backup / restore -------------------------------------------------------
    def backup_encrypted(self, password):
        payload = json.dumps(self.export(), ensure_ascii=False).encode()
        return encrypt_backup(payload, password)

    def restore_encrypted(self, blob, password, *, approve_lessons=False):
        data = json.loads(decrypt_backup(blob, password).decode())
        if not str(data.get("format", "")).startswith("mewlith-hindsight-map/"):
            raise ValueError("backup content is not a hindsight map")
        added = duplicates = skipped = 0
        id_map = {}
        for node in data.get("nodes", [])[:20000]:
            status = node.get("status", "open")
            if node.get("kind") == "lesson" and not approve_lessons:
                status = "pending"  # restored lessons re-approve, always
            try:
                out = self.add(node["kind"], node["title"], node.get("body", ""),
                               expected=node.get("expected", ""),
                               actual=node.get("actual", ""), source="user",
                               confidence=node.get("confidence", 0.5), status=status,
                               private=bool(node.get("private")),
                               tags=node.get("tags", ""))
            except ValueError:
                skipped += 1  # e.g. tombstoned on a LearnLoop store: stays forgotten
                continue
            id_map[node["id"]] = out["id"]
            added += int(not out.get("duplicate"))
            duplicates += int(bool(out.get("duplicate")))
        links = 0
        for e in data.get("edges", []):
            if e["src"] in id_map and e["dst"] in id_map:
                try:
                    self.link(id_map[e["src"]], id_map[e["dst"]], e["relation"])
                    links += 1
                except ValueError:
                    pass
        return {"added": added, "duplicates": duplicates, "skipped": skipped,
                "links": links, "lessons_reapprove": not approve_lessons}

    # -- local-first sync op log (prototype) ------------------------------------------------
    def _lamport(self, c):
        row = c.execute("SELECT value FROM hindsight_meta WHERE key='lamport'").fetchone()
        value = int(row["value"]) + 1 if row else 1
        c.execute("INSERT INTO hindsight_meta(key,value) VALUES('lamport',?) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(value),))
        return value

    def record_op(self, node_uuid, action, payload):
        payload_json = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        with _LOCK, closing(self._conn()) as c, c:
            lamport = self._lamport(c)
            op_id = hashlib.sha256(
                f"{self.device_id}|{lamport}|{node_uuid}|{action}|{payload_json}"
                .encode()).hexdigest()[:32]
            c.execute("INSERT OR IGNORE INTO hindsight_ops VALUES (?,?,?,?,?,?,?,?)",
                      (op_id, self.device_id, lamport, node_uuid, action,
                       payload_json,
                       hashlib.sha256(payload_json.encode()).hexdigest(),
                       time.time()))
        return op_id

    def export_sync_packet(self, *, since_lamport=0):
        with closing(self._conn()) as c:
            ops = [dict(r) for r in c.execute(
                "SELECT * FROM hindsight_ops WHERE lamport>? ORDER BY lamport",
                (int(since_lamport),))]
        return {"format": "mewlith-hindsight-sync/1", "device_id": self.device_id,
                "ops": ops, "note": "User-carried packet. Encrypt before any "
                                    "transport; safety fields never auto-merge."}

    def import_sync_packet(self, packet):
        """Idempotent merge. Divergent content for a known uuid becomes a
        pending conflict for a human; approval/private flags never merge
        automatically, and nothing is overwritten silently."""
        if packet.get("format") != "mewlith-hindsight-sync/1":
            raise ValueError("not a hindsight sync packet")
        applied = duplicates = conflicts = 0
        for op in packet.get("ops", [])[:20000]:
            with _LOCK, closing(self._conn()) as c, c:
                seen = c.execute("SELECT 1 FROM hindsight_ops WHERE op_id=?",
                                 (op["op_id"],)).fetchone()
                if seen:
                    duplicates += 1; continue
                c.execute("INSERT INTO hindsight_ops VALUES (?,?,?,?,?,?,?,?)",
                          (op["op_id"], op["device_id"], op["lamport"],
                           op["node_uuid"], op["action"], op["payload"],
                           op["payload_hash"], op["created"]))
                local = c.execute(
                    "SELECT n.title FROM hindsight_identity i JOIN hindsight_nodes n "
                    "ON n.id=i.node_id WHERE i.uuid=?", (op["node_uuid"],)).fetchone()
            payload = json.loads(op["payload"])
            if local and payload.get("title") and \
                    payload["title"].lower() != local["title"].lower():
                with _LOCK, closing(self._conn()) as c, c:
                    cur = c.execute(
                        "INSERT OR IGNORE INTO hindsight_conflicts"
                        "(node_uuid,local_hash,remote_hash,remote_payload,created) "
                        "VALUES (?,?,?,?,?)",
                        (op["node_uuid"],
                         hashlib.sha256(local["title"].lower().encode()).hexdigest(),
                         op["payload_hash"], op["payload"], time.time()))
                    conflicts += cur.rowcount
            elif not local and op["action"] == "add" and payload.get("title"):
                out = self.add(payload.get("kind", "event"), payload["title"],
                               source="user", status="pending"
                               if payload.get("kind") == "lesson" else "open",
                               tags="sync-import")
                with _LOCK, closing(self._conn()) as c, c:
                    c.execute("UPDATE hindsight_identity SET uuid=? WHERE node_id=?",
                              (op["node_uuid"], out["id"]))
                applied += 1
            else:
                applied += 1
        return {"applied": applied, "duplicates": duplicates,
                "conflicts_pending": conflicts, "overwritten": 0}
