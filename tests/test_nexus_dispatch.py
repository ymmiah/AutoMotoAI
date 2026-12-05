import pytest

from mewlith.nexus_dispatch import (
    Dispatcher, LimitReached, NeedsReconciliation, NoAvailableAgent,
    Task, Unavailable, Worker,
)


class Fake:
    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def run(self, task):
        self.calls.append(task)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def worker(name, fake, priority=100, capability="code"):
    return Worker(name, fake, frozenset({capability}), priority)


def test_limit_switches_to_eligible_worker_and_preserves_checkpoint():
    a = Fake(LimitReached(retry_after=120, checkpoint="draft saved"))
    b = Fake("finished")
    unrelated = Fake("must not be used")
    d = Dispatcher([worker("grok", a, 1), worker("cue", b, 3),
                    worker("muse", unrelated, 2, "research")],
                   clock=lambda: 100)
    result = d.run(Task("t1", "build", "code"))
    assert result.agent == "cue"
    assert result.attempted == ("grok", "cue")
    assert b.calls[0].checkpoint == "draft saved"
    assert not unrelated.calls
    assert d.status()["grok"] == {"state": "limited", "retry_in_seconds": 120}


def test_cooldown_skips_then_recovers():
    now = [100.0]
    a = Fake(LimitReached(retry_after=30), "recovered")
    b = Fake("backup", "second backup")
    d = Dispatcher([worker("grok", a, 1), worker("cue", b, 2)],
                   clock=lambda: now[0])
    assert d.run(Task("1", "build", "code")).agent == "cue"
    assert d.run(Task("2", "build", "code")).attempted == ("cue",)
    now[0] += 30
    assert d.run(Task("3", "build", "code")).agent == "grok"


def test_unknown_outcome_never_runs_backup_or_same_task_again():
    a, b = Fake(TimeoutError()), Fake("duplicate")
    d = Dispatcher([worker("grok", a, 1), worker("cue", b, 2)])
    task = Task("1", "deploy", "code")
    with pytest.raises(NeedsReconciliation):
        d.run(task)
    with pytest.raises(NeedsReconciliation):
        d.run(task)
    assert len(a.calls) == 1
    assert not b.calls


def test_all_unavailable_returns_checkpoint():
    a = Fake(Unavailable(checkpoint="partial"))
    b = Fake(LimitReached())
    d = Dispatcher([worker("a", a, 1), worker("b", b, 2)])
    with pytest.raises(NoAvailableAgent) as exc:
        d.run(Task("1", "build", "code"))
    assert exc.value.attempted == ("a", "b")
    assert exc.value.checkpoint == "partial"


def test_success_is_idempotent_in_process():
    a = Fake("done")
    d = Dispatcher([worker("a", a)])
    task = Task("1", "build", "code")
    assert d.run(task) == d.run(task)
    assert len(a.calls) == 1
    with pytest.raises(ValueError):
        d.run(Task("1", "different", "code"))


def test_empty_response_is_uncertain_not_a_safe_failover():
    a, b = Fake(""), Fake("duplicate")
    d = Dispatcher([worker("a", a, 1), worker("b", b, 2)])
    with pytest.raises(NeedsReconciliation):
        d.run(Task("1", "build", "code"))
    assert not b.calls


def test_duplicate_worker_ids_rejected():
    with pytest.raises(ValueError):
        Dispatcher([worker("a", Fake()), worker("a", Fake())])
