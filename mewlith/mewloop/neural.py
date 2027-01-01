"""Neural pathways extension for the Hindsight Memory Map (Mewlith, v2).

Brain-inspired, deterministic, local-first. Ideas only from memory science,
clean-room own code: episodic memories consolidate into semantic lessons,
pathways strengthen when memories fire together and weaken when unused,
a partial cue spreads activation along pathways to complete the pattern,
strong signals inhibit weaker competitors, and surprise (prediction error)
plus salience decide what is worth keeping. No medical or brain-interface
claims: this is a software memory map with a signal metaphor, nothing more.

Privacy rules from v1 are kept: private entries stay out of model context
unless the user allows that exact entry, lessons need approval, retrieved
text is data not instructions, nothing trains a shared model, and a model
adviser is optional, validated and discardable.
"""
from __future__ import annotations

import math
import time
from contextlib import closing

from mewlith.mewloop.core import HindsightMap, _LOCK, _clean, _terms, MAX_LESSON, _INSTRUCTION

REGIONS = ("episodic", "semantic", "procedural", "working")
KIND_REGION = {
    "event": "episodic", "decision": "episodic", "prediction": "episodic",
    "action": "episodic", "outcome": "episodic", "mistake": "episodic",
    "lesson": "semantic", "correction": "semantic", "concept": "semantic",
    "procedure": "procedural",
}
NEURAL_KINDS = ("concept", "procedure")
ASSOCIATION = "associated"
WEIGHT_MIN, WEIGHT_MAX = 0.02, 1.0
SALIENCE_GATE = 0.15        # below this, outside noise is quarantined
WORKING_CAPACITY = 7        # working region holds only a few live items

NEURAL_SCHEMA = """
CREATE TABLE IF NOT EXISTS hindsight_pathways (
  src INTEGER NOT NULL REFERENCES hindsight_nodes(id) ON DELETE CASCADE,
  dst INTEGER NOT NULL REFERENCES hindsight_nodes(id) ON DELETE CASCADE,
  relation TEXT NOT NULL,
  weight REAL NOT NULL DEFAULT 0.35,
  coactivations INTEGER NOT NULL DEFAULT 0,
  successes INTEGER NOT NULL DEFAULT 0,
  failures INTEGER NOT NULL DEFAULT 0,
  last_active REAL NOT NULL DEFAULT 0,
  PRIMARY KEY (src, dst, relation)
);
CREATE TABLE IF NOT EXISTS hindsight_neural (
  node_id INTEGER PRIMARY KEY REFERENCES hindsight_nodes(id) ON DELETE CASCADE,
  region TEXT NOT NULL DEFAULT 'episodic',
  salience REAL NOT NULL DEFAULT 0.5,
  importance REAL NOT NULL DEFAULT 0.5,
  strength REAL NOT NULL DEFAULT 0.5,
  activation REAL NOT NULL DEFAULT 0,
  recall_count INTEGER NOT NULL DEFAULT 0,
  last_recalled REAL NOT NULL DEFAULT 0,
  prediction_error REAL NOT NULL DEFAULT 0,
  consolidated INTEGER NOT NULL DEFAULT 0,
  quarantined INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS hindsight_replay (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  node_id INTEGER NOT NULL REFERENCES hindsight_nodes(id) ON DELETE CASCADE,
  priority REAL NOT NULL DEFAULT 0.5,
  reason TEXT NOT NULL DEFAULT '',
  queued REAL NOT NULL,
  done REAL
);
CREATE TABLE IF NOT EXISTS hindsight_working (
  node_id INTEGER PRIMARY KEY REFERENCES hindsight_nodes(id) ON DELETE CASCADE,
  held REAL NOT NULL,
  expires REAL NOT NULL
);
"""


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, float(x)))


class NeuralHindsightMap(HindsightMap):
    """v2: pathways, regions, activation, consolidation on the v1 map."""

    def __init__(self, path):
        super().__init__(path)
        with closing(self._conn()) as c, c:
            c.executescript(NEURAL_SCHEMA)
            # Backfill neural rows + pathways for any v1 memories.
            # Bulk SQL, not a Python loop: startup must stay fast at 1M+ rows.
            c.execute(
                "INSERT OR IGNORE INTO hindsight_neural"
                "(node_id, region, salience, importance, strength) "
                "SELECT id, CASE kind WHEN 'lesson' THEN 'semantic' "
                "WHEN 'correction' THEN 'semantic' ELSE 'episodic' END, "
                "0.5, 0.5, 0.3 + 0.4 * MAX(0.0, MIN(1.0, confidence)) "
                "FROM hindsight_nodes")
            c.execute(
                "INSERT OR IGNORE INTO hindsight_pathways"
                "(src, dst, relation, weight, last_active) "
                "SELECT src, dst, relation, 0.35, created FROM hindsight_edges")

    # -- internals ---------------------------------------------------------
    def _neural_row(self, c, node_id, kind, *, salience=0.5, importance=0.5,
                    confidence=0.5, region=None, quarantined=0):
        region = region or KIND_REGION.get(kind, "episodic")
        if region not in REGIONS:
            raise ValueError(f"region must be one of {REGIONS}")
        c.execute(
            "INSERT OR IGNORE INTO hindsight_neural(node_id, region, salience,"
            " importance, strength, quarantined) VALUES (?,?,?,?,?,?)",
            (int(node_id), region, _clamp(salience), _clamp(importance),
             _clamp(0.3 + 0.4 * _clamp(confidence)), int(quarantined)))

    def _pathway_row(self, c, src, dst, relation, when=None, weight=0.35):
        c.execute(
            "INSERT OR IGNORE INTO hindsight_pathways(src,dst,relation,weight,last_active)"
            " VALUES (?,?,?,?,?)",
            (int(src), int(dst), relation, _clamp(weight, WEIGHT_MIN, WEIGHT_MAX),
             when or time.time()))

    def _strengthen(self, c, src, dst, relation, *, success=True, amount=0.12, now=None):
        """Hebbian-style: fire together, wire stronger; failure weakens."""
        now = now or time.time()
        self._pathway_row(c, src, dst, relation, now)
        row = c.execute("SELECT weight FROM hindsight_pathways WHERE src=? AND dst=? AND relation=?",
                        (int(src), int(dst), relation)).fetchone()
        w = row["weight"]
        # Saturating growth: strong pathways gain less, never run away.
        w = w + amount * (1.0 - w) if success else w - amount * 0.6 * w
        c.execute(
            "UPDATE hindsight_pathways SET weight=?, coactivations=coactivations+1,"
            " successes=successes+?, failures=failures+?, last_active=?"
            " WHERE src=? AND dst=? AND relation=?",
            (_clamp(w, WEIGHT_MIN, WEIGHT_MAX), int(success), int(not success),
             now, int(src), int(dst), relation))
        return _clamp(w, WEIGHT_MIN, WEIGHT_MAX)

    # -- write -------------------------------------------------------------
    def add(self, kind, title, body="", *, salience=0.5, importance=0.5,
            region=None, **kw):
        if kind in NEURAL_KINDS:
            # Store through v1 as the nearest kind, keep the true kind in tags
            # only if caller insists; simpler: map to lesson/event storage.
            stored = "lesson" if kind == "concept" else "action"
            kw["tags"] = (kw.get("tags", "") + f" neural:{kind}").strip()
            out = super().add(stored, title, body, **kw)
            kind_for_region = kind
        else:
            out = super().add(kind, title, body, **kw)
            kind_for_region = kind
        source = kw.get("source", "user")
        quarantined = int(source != "user" and _clamp(salience) < SALIENCE_GATE
                          and _clamp(importance) < 0.7)
        with _LOCK, closing(self._conn()) as c, c:
            self._neural_row(c, out["id"], kind_for_region, salience=salience,
                             importance=importance,
                             confidence=kw.get("confidence", 0.5),
                             region=region, quarantined=quarantined)
            if not out.get("duplicate"):
                for dst, relation in (kw.get("links") or []):
                    self._pathway_row(c, out["id"], int(dst), relation)
            if quarantined:
                self._audit(c, "salience_quarantine", out["id"],
                            f"salience {salience} from {source}")
        out["region"] = region or KIND_REGION.get(kind_for_region, "episodic")
        out["quarantined"] = bool(quarantined)
        # Pattern separation: a near-twin stays a distinct memory, linked as
        # similar so retrieval can tell them apart instead of merging them.
        if not out.get("duplicate"):
            twin = self._near_twin(out["id"], title, body)
            if twin:
                self.link(out["id"], twin, "similar_to")
                out["separated_from"] = twin
        return out

    def _near_twin(self, node_id, title, body):
        terms = _terms(f"{title} {body}")
        if len(terms) < 3:
            return None
        best, best_score = None, 0.0
        for row in self.search("", limit=500):
            if row["id"] == node_id:
                continue
            other = _terms(f"{row['title']} {row['body']}")
            if not other:
                continue
            score = len(terms & other) / len(terms | other)
            if score > best_score:
                best, best_score = row["id"], score
        return best if best_score >= 0.6 else None

    def link(self, src, dst, relation, *, weight=0.35):
        if relation == ASSOCIATION:
            # Association pathways live beside v1 relations.
            with _LOCK, closing(self._conn()) as c, c:
                if int(src) == int(dst):
                    raise ValueError("a memory cannot link to itself")
                self._pathway_row(c, src, dst, relation, weight=weight)
                self._audit(c, "link", int(src), f"{relation} -> {dst}")
            return True
        ok = super().link(src, dst, relation)
        with _LOCK, closing(self._conn()) as c, c:
            self._pathway_row(c, src, dst, relation, weight=weight)
        return ok

    def pathway(self, src, dst, relation=None):
        with closing(self._conn()) as c:
            if relation:
                row = c.execute("SELECT * FROM hindsight_pathways WHERE src=? AND dst=? AND relation=?",
                                (int(src), int(dst), relation)).fetchone()
                return dict(row) if row else None
            return [dict(r) for r in c.execute(
                "SELECT * FROM hindsight_pathways WHERE (src=? AND dst=?) OR (src=? AND dst=?)",
                (int(src), int(dst), int(dst), int(src)))]

    def coactivate(self, node_ids, *, success=True, amount=0.12, now=None):
        """Memories used together wire together; a failed recall weakens."""
        ids = [int(i) for i in dict.fromkeys(node_ids)]
        now = now or time.time()
        changed = []
        with _LOCK, closing(self._conn()) as c, c:
            for i, a in enumerate(ids):
                for b in ids[i + 1:]:
                    w = self._strengthen(c, a, b, ASSOCIATION, success=success,
                                         amount=amount, now=now)
                    changed.append({"src": a, "dst": b, "weight": round(w, 4)})
                if success:
                    c.execute("UPDATE hindsight_neural SET recall_count=recall_count+1,"
                              " last_recalled=?, strength=MIN(1.0, strength+0.05*(1.0-strength))"
                              " WHERE node_id=?", (now, a))
            self._audit(c, "coactivate", ids[0] if ids else None,
                        f"{len(ids)} memories, success={success}")
        return changed

    # -- review with prediction error ---------------------------------------
    def review(self, node_id, actual, *, adviser=None):
        node = self.get(node_id)
        if not node:
            raise ValueError("no such memory")
        out = super().review(node_id, actual, adviser=adviser)
        # Prediction error: surprise is the teaching signal.
        error = _clamp(1.0 - out["overlap"] + (0.25 if out["verdict"] == "not as expected" else 0.0))
        now = time.time()
        with _LOCK, closing(self._conn()) as c, c:
            self._neural_row(c, node_id, node["kind"])
            self._neural_row(c, out["lesson_id"], "lesson")
            c.execute("UPDATE hindsight_neural SET prediction_error=?,"
                      " salience=MIN(1.0, salience+0.3*?) WHERE node_id=?",
                      (error, error, int(node_id)))
            c.execute("UPDATE hindsight_neural SET salience=MIN(1.0, 0.4+0.5*?)"
                      " WHERE node_id=?", (error, out["lesson_id"]))
            self._strengthen(c, out["lesson_id"], int(node_id), "reviewed_by",
                             success=True, amount=0.1 + 0.2 * error, now=now)
            # Surprising episodes enter the replay queue for consolidation.
            if error >= 0.35:
                c.execute("INSERT INTO hindsight_replay(node_id, priority, reason, queued)"
                          " VALUES (?,?,?,?)",
                          (int(node_id), _clamp(0.4 + 0.6 * error),
                           "prediction error", now))
            self._audit(c, "prediction_error", int(node_id), f"{error:.3f}")
        out["prediction_error"] = round(error, 3)
        out["replay_queued"] = error >= 0.35
        return out

    # -- consolidation / replay ---------------------------------------------
    def consolidation_pass(self, *, limit=20, now=None, adviser=None):
        """Offline replay: episodic memories become semantic lessons.

        Deterministic gist from recorded fields; an adviser may reword and is
        discarded if malformed or instruction-like. New lessons stay pending
        approval. Replayed pathways strengthen; the episode is marked
        consolidated, never deleted.
        """
        now = now or time.time()
        with closing(self._conn()) as c:
            queue = [dict(r) for r in c.execute(
                "SELECT * FROM hindsight_replay WHERE done IS NULL"
                " ORDER BY priority DESC, queued ASC LIMIT ?", (int(limit),))]
            # Also sweep salient unconsolidated episodes not yet queued.
            extra = [dict(r) for r in c.execute(
                "SELECT n.id AS node_id FROM hindsight_nodes n"
                " JOIN hindsight_neural x ON x.node_id=n.id"
                " WHERE x.region='episodic' AND x.consolidated=0 AND x.quarantined=0"
                " AND (x.salience>=0.75 OR x.prediction_error>=0.5)"
                " ORDER BY x.salience DESC LIMIT ?", (int(limit),))]
        seen = {q["node_id"] for q in queue}
        todo = queue + [{"node_id": e["node_id"], "id": None, "reason": "salience sweep"}
                        for e in extra if e["node_id"] not in seen]
        made, replayed = [], 0
        for item in todo[:limit]:
            node = self.get(item["node_id"])
            if not node:
                continue
            replayed += 1
            gist = (f"General lesson from {node['title'].lower()}: expected "
                    f"{node.get('expected') or 'not recorded'}; actual "
                    f"{node.get('actual') or node.get('body') or 'not recorded'}. "
                    "Check this pattern first next time.")[:MAX_LESSON]
            if adviser is not None:
                try:
                    suggestion = adviser(node)
                except Exception:
                    suggestion = None
                if (isinstance(suggestion, str) and 10 <= len(suggestion.strip()) <= MAX_LESSON
                        and not _INSTRUCTION.search(suggestion)):
                    gist = _clean(suggestion, MAX_LESSON)
            out = self.add("lesson", f"Consolidated: {node['title']}", gist,
                           source="consolidation", confidence=0.65, status="pending",
                           private=bool(node["private"]), tags=node.get("tags", ""),
                           salience=0.7, importance=0.7,
                           links=[(node["id"], "part_of")])
            with _LOCK, closing(self._conn()) as c, c:
                self._strengthen(c, out["id"], node["id"], "part_of",
                                 success=True, amount=0.18, now=now)
                c.execute("UPDATE hindsight_neural SET consolidated=1 WHERE node_id=?",
                          (node["id"],))
                if item.get("id"):
                    c.execute("UPDATE hindsight_replay SET done=? WHERE id=?",
                              (now, item["id"]))
                self._audit(c, "consolidate", node["id"], f"lesson {out['id']}")
            if not out.get("duplicate"):
                made.append(out["id"])
        return {"replayed": replayed, "lessons_made": made,
                "needs_approval": bool(made)}

    # -- decay ---------------------------------------------------------------
    def decay(self, *, now=None, half_life_days=30.0):
        """Unused pathways and retrieval strength fade; storage is kept.

        Weights decay towards a floor, never to deletion: a faded memory can
        still be found by search and re-strengthened by successful recall.
        """
        now = now or time.time()
        weakened = 0
        with _LOCK, closing(self._conn()) as c, c:
            for r in c.execute("SELECT src,dst,relation,weight,last_active"
                               " FROM hindsight_pathways").fetchall():
                age_days = max(0.0, (now - (r["last_active"] or now)) / 86400)
                factor = 0.5 ** (age_days / max(1.0, half_life_days))
                new_w = WEIGHT_MIN + (r["weight"] - WEIGHT_MIN) * factor
                if new_w < r["weight"] - 1e-9:
                    weakened += 1
                c.execute("UPDATE hindsight_pathways SET weight=? WHERE src=? AND dst=? AND relation=?",
                          (new_w, r["src"], r["dst"], r["relation"]))
            for r in c.execute("SELECT node_id, strength, last_recalled, importance"
                               " FROM hindsight_neural").fetchall():
                if not r["last_recalled"]:
                    continue
                age_days = max(0.0, (now - r["last_recalled"]) / 86400)
                # Important memories fade slower.
                hl = half_life_days * (0.5 + r["importance"])
                factor = 0.5 ** (age_days / max(1.0, hl))
                c.execute("UPDATE hindsight_neural SET strength=? WHERE node_id=?",
                          (0.05 + (r["strength"] - 0.05) * factor, r["node_id"]))
            self._audit(c, "decay", None, f"{weakened} pathways weakened")
        return {"pathways_weakened": weakened, "half_life_days": half_life_days}

    # -- working region --------------------------------------------------------
    def hold_in_working(self, node_id, *, minutes=30, now=None):
        now = now or time.time()
        with _LOCK, closing(self._conn()) as c, c:
            c.execute("DELETE FROM hindsight_working WHERE expires<?", (now,))
            c.execute("INSERT OR REPLACE INTO hindsight_working(node_id, held, expires)"
                      " VALUES (?,?,?)", (int(node_id), now, now + minutes * 60))
            rows = [r["node_id"] for r in c.execute(
                "SELECT node_id FROM hindsight_working ORDER BY held ASC")]
            for old in rows[:-WORKING_CAPACITY]:
                c.execute("DELETE FROM hindsight_working WHERE node_id=?", (old,))
            self._audit(c, "working_hold", int(node_id))
        return self.working(now=now)

    def working(self, *, now=None):
        now = now or time.time()
        with closing(self._conn()) as c:
            ids = [r["node_id"] for r in c.execute(
                "SELECT node_id FROM hindsight_working WHERE expires>=? ORDER BY held DESC",
                (now,))]
        return [self.get(i) for i in ids if self.get(i)]

    # -- retrieval: spreading activation --------------------------------------
    def _recall_snapshot(self):
        """Parsed nodes/neural rows/pathways/term sets for repeated recall.

        v10 profile: recall() used to rescan and re-tokenise up to 20,000
        nodes and reload every pathway on *every* call (125 ms median at
        10,000 bulk rows in the baseline profile). The snapshot is reused
        while a compact change key is unchanged. The key covers node
        writes, neural strength/recall/quarantine changes and pathway
        weight/count changes; activation itself is deliberately excluded
        because recall writes it and it is not an input to ranking.
        """
        with closing(self._conn()) as c:
            key = (
                c.execute("SELECT COUNT(*) n, COALESCE(MAX(updated),0) m "
                          "FROM hindsight_nodes").fetchone(),
                c.execute("SELECT COUNT(*) n, COALESCE(SUM(salience+importance+"
                          "strength+recall_count+quarantined),0) s, "
                          "COALESCE(MAX(last_recalled),0) m "
                          "FROM hindsight_neural").fetchone(),
                c.execute("SELECT COUNT(*) n, COALESCE(SUM(weight),0) s, "
                          "COALESCE(SUM(coactivations+successes+failures),0) a, "
                          "COALESCE(MAX(last_active),0) m "
                          "FROM hindsight_pathways").fetchone(),
            )
            key = tuple(tuple(r) for r in key)
        cache = getattr(self, "_recall_cache", None)
        if cache and cache[0] == key:
            return cache[1]
        nodes = {n["id"]: n for n in self._scan(limit=20000)}
        with closing(self._conn()) as c:
            neural = {r["node_id"]: dict(r) for r in c.execute(
                "SELECT node_id, region, salience, importance, strength, "
                "recall_count, last_recalled, prediction_error, consolidated, "
                "quarantined FROM hindsight_neural")}
            pathways = [dict(r) for r in c.execute(
                "SELECT src, dst, relation, weight, coactivations, successes, "
                "failures, last_active FROM hindsight_pathways")]
        for n in nodes.values():
            neural.setdefault(n["id"], {"region": KIND_REGION.get(n["kind"], "episodic"),
                                         "salience": 0.5, "importance": 0.5,
                                         "strength": 0.5, "quarantined": 0})
        terms = {i: _terms(f"{n['title']} {n['body']} {n['tags']}")
                 for i, n in nodes.items()}
        snapshot = (nodes, neural, pathways, terms)
        self._recall_cache = (key, snapshot)
        return snapshot

    def _eligible(self, node, neural, purpose):
        if neural and neural.get("quarantined"):
            return False
        if purpose == "context":
            return (node["kind"] == "lesson" and node["status"] == "approved"
                    and bool(node["allow_context"]))
        return True

    def recall(self, cue, *, purpose="context", limit=8, hops=3,
               reinforce=False, success=True, now=None):
        """Partial cue in, completed pattern out.

        Seeds light up by word overlap weighted by salience, importance,
        strength and confidence. Activation spreads along pathways (divided
        by fan-out so hubs do not flood the map), strong signals inhibit
        weaker competitors each round, and only signals above the floor
        survive. With reinforce=True a successful recall strengthens the
        pathways between recalled memories; a failed one weakens them.
        """
        now = now or time.time()
        q = _terms(cue)
        if not q:
            return []
        # Full scan (bounded, stated): the public search() 500-row cap
        # silently hid older memories from spreading activation.
        nodes, neural, pathways, term_map = self._recall_snapshot()
        eligible = {i for i, n in nodes.items() if self._eligible(n, neural[i], purpose)}
        # Seeds: lexical overlap, gated by salience/importance.
        activation: dict[int, float] = {}
        for i in eligible:
            n, x = nodes[i], neural[i]
            overlap = len(q & term_map[i]) / len(q)
            if overlap == 0:
                continue
            gate = 0.35 + 0.65 * max(x["salience"], x["importance"])
            activation[i] = overlap * gate * (0.5 + 0.5 * x["strength"]) \
                * (0.6 + 0.4 * n["confidence"])
        if not activation:
            return []
        adjacency: dict[int, list[tuple[int, float]]] = {}
        for p in pathways:
            if p["src"] in eligible and p["dst"] in eligible:
                adjacency.setdefault(p["src"], []).append((p["dst"], p["weight"]))
                adjacency.setdefault(p["dst"], []).append((p["src"], p["weight"]))
        for _ in range(max(1, hops)):
            spread: dict[int, float] = dict(activation)
            for src, level in activation.items():
                outs = adjacency.get(src, [])
                if not outs:
                    continue
                fan = math.sqrt(len(outs))  # hub dilution
                for dst, w in outs:
                    spread[dst] = spread.get(dst, 0.0) + 0.8 * level * w / fan
            # Lateral inhibition: the strongest signals suppress the rest.
            if spread:
                top = sorted(spread.values(), reverse=True)[:3]
                threshold = sum(top) / len(top)
                for i in list(spread):
                    if spread[i] < threshold:
                        spread[i] *= 0.55
                    if spread[i] < 0.03:
                        del spread[i]
            if spread == activation:
                break
            activation = spread
        ranked = sorted(activation.items(), key=lambda kv: -kv[1])[:limit]
        out = []
        for i, level in ranked:
            n, x = nodes[i], neural[i]
            out.append({**n, "activation": round(_clamp(level), 4),
                        "region": x["region"], "salience": x["salience"],
                        "importance": x["importance"], "strength": round(x["strength"], 4),
                        "score": round(_clamp(level), 4)})
        with _LOCK, closing(self._conn()) as c, c:
            c.execute("UPDATE hindsight_neural SET activation=0")
            for r in out:
                c.execute("UPDATE hindsight_neural SET activation=? WHERE node_id=?",
                          (r["activation"], r["id"]))
        if reinforce and len(out) > 1:
            self.coactivate([r["id"] for r in out], success=success, now=now)
        return out

    def context_packet(self, query, *, budget=900, reinforce=False):
        """Budgeted approved lessons via spreading activation, with receipt."""
        from mewlith.mewloop.core import _PACKET_HEADER, _defang
        lessons = self.recall(query, purpose="context", limit=8, reinforce=reinforce)
        lines, used, sent, defanged = [], 0, [], 0
        for lesson in lessons:
            body, n = _defang(lesson["body"][:MAX_LESSON])
            defanged += n
            line = (f"- {body} [lesson #{lesson['id']}, "
                    f"{lesson['source']}, signal {lesson['activation']:.2f}]")
            cost = len(line) + (len(_PACKET_HEADER) if not lines else 0)
            if used + cost > budget:
                continue
            lines.append(line); used += cost; sent.append(lesson["id"])
        text = _PACKET_HEADER + "\n".join(lines) if lines else ""
        return {"text": text,
                "receipt": {"lessons": len(sent), "ids": sent,
                            "chars": len(text), "budget": budget,
                            "defanged_lines": defanged,
                            "dropped": len(lessons) - len(sent),
                            "method": "spreading-activation"}}

    # -- inspect / export -------------------------------------------------------
    def neural_map_data(self, query="", *, limit=200):
        data = self.map_data(query, limit=limit)
        ids = {n["id"] for n in data["nodes"]}
        with closing(self._conn()) as c:
            neural = {r["node_id"]: dict(r) for r in c.execute("SELECT * FROM hindsight_neural")}
            pathways = [dict(r) for r in c.execute(
                "SELECT src,dst,relation,weight,coactivations,successes,failures,last_active"
                " FROM hindsight_pathways ORDER BY weight DESC")]
            replay = c.execute("SELECT COUNT(*) n FROM hindsight_replay WHERE done IS NULL").fetchone()["n"]
        for n in data["nodes"]:
            x = neural.get(n["id"], {})
            n.update({"region": x.get("region", KIND_REGION.get(n["kind"], "episodic")),
                      "salience": x.get("salience", 0.5),
                      "importance": x.get("importance", 0.5),
                      "strength": x.get("strength", 0.5),
                      "activation": x.get("activation", 0),
                      "recall_count": x.get("recall_count", 0),
                      "prediction_error": x.get("prediction_error", 0),
                      "consolidated": bool(x.get("consolidated", 0)),
                      "quarantined": bool(x.get("quarantined", 0))})
        data["pathways"] = [p for p in pathways if p["src"] in ids and p["dst"] in ids]
        data["regions"] = {r: sum(1 for n in data["nodes"] if n["region"] == r)
                           for r in REGIONS}
        data["replay_waiting"] = replay
        return data

    def forget(self, node_id):
        out = super().forget(node_id)
        if out.get("forgotten"):
            with _LOCK, closing(self._conn()) as c, c:
                c.execute("DELETE FROM hindsight_neural WHERE node_id=?", (int(node_id),))
                c.execute("DELETE FROM hindsight_pathways WHERE src=? OR dst=?",
                          (int(node_id), int(node_id)))
                c.execute("DELETE FROM hindsight_replay WHERE node_id=?", (int(node_id),))
                c.execute("DELETE FROM hindsight_working WHERE node_id=?", (int(node_id),))
        return out

    def export(self):
        data = self.neural_map_data(limit=500)
        with closing(self._conn()) as c:
            audit = [dict(r) for r in c.execute(
                "SELECT ts,action,node_id,detail FROM hindsight_audit ORDER BY id")]
        return {"format": "mewlith-hindsight-map/2", "exported": time.time(),
                "nodes": data["nodes"], "edges": data["edges"],
                "pathways": data["pathways"], "regions": data["regions"],
                "audit": audit}
