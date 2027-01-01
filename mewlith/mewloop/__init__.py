"""MewLoop: Mewlith's local self-learning memory map.

A linked map of events, decisions, predictions, actions, outcomes,
mistakes and lessons (the Hindsight Memory Map), plus a gated
self-learning loop: activity is recorded only from sources the user
switches on (TraceGate), candidates wait in the Lesson Well, lessons are
served to the model only after the user approves them and the mode is
Active, inside a per-task character budget (Portions) with a receipt.

Everything is local SQLite, deterministic, and works with no model.
Nothing here trains a shared model, and no prototype auth ships with it:
the HTTP routes sit behind Mewlith's existing sign-in, and the store
lives in the signed-in user's own data folder.
"""

from mewlith.mewloop.learnloop import LearnLoopMap

__all__ = ["LearnLoopMap"]
