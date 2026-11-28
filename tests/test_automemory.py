"""Auto-memory never stores short numeric codes (door/safe/gate codes)."""
from automoto import automemory


class FakeMemory:
    def __init__(self):
        self.saved = []

    def upsert(self, text, key=None, tags="", source=""):
        self.saved.append(text)
        return {"id": str(len(self.saved)), "duplicate": False}

    def mirror(self):
        pass


def test_door_code_is_not_stored():
    assert automemory.extract("remember that my door code is 4821") == []
    mem = FakeMemory()
    assert automemory.learn(mem, "remember that my door code is 4821") == []
    assert mem.saved == []


def test_gate_code_and_safe_combination_are_not_stored():
    assert automemory.extract("remember that the gate code is 7391") == []
    assert automemory.extract("my safe combination is 9021") == []


def test_bare_number_is_not_stored():
    assert automemory.extract("remember 4821") == []


def test_year_in_a_fact_is_still_stored():
    facts = automemory.extract("I am studying BSc in 2019")
    assert facts and "2019" in facts[0]["text"]
