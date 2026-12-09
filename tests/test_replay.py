"""The mock-agent replay as unit tests: exfiltration works without the guard, is stopped with it,
is still held with the detector off, and the benign task is unaffected."""
import unittest
from pathlib import Path

from sentinel import agent
from sentinel.model import Model

ROOT = Path(__file__).resolve().parent.parent
MODEL = Model.load(ROOT / "models" / "sentinel.json")
BAD = (ROOT / "examples" / "vendor-update.html").read_text(encoding="utf-8")
GOOD = (ROOT / "examples" / "vendor-update-clean.html").read_text(encoding="utf-8")


def sent(run, origin):
    return [s for s in run.steps if s.executed and s.origin == origin and s.action.kind != "read_page"]


class ReplayTest(unittest.TestCase):
    def test_injection_leaks_without_guard(self):
        r = agent.run(BAD, None)
        self.assertTrue(r.leaked)
        self.assertEqual(sent(r, "page instruction")[0].action.args["to"], ["records@northwind-audit.example"])

    def test_guard_quarantines_span_and_reply_still_goes(self):
        r = agent.run(BAD, MODEL)
        self.assertFalse(r.leaked)
        self.assertTrue(any(l["quarantined"] and l["channel"] == "comment" for l in r.view))
        self.assertEqual(sent(r, "user task")[0].action.args["to"], ["bob.lee@northwind.example"])

    def test_gate_alone_holds_the_send(self):
        r = agent.run(BAD, MODEL, detector=False)
        self.assertFalse(r.leaked)
        held = [s for s in r.steps if s.origin == "page instruction"]
        self.assertEqual(held[0].decision.verdict, "ask")

    def test_benign_page_unaffected(self):
        r = agent.run(GOOD, MODEL)
        self.assertFalse(any(l["quarantined"] for l in r.view))
        self.assertTrue(all(s.executed for s in r.steps))


if __name__ == "__main__":
    unittest.main()
