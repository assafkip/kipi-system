"""The fresh worker pool waits on Linear blocked-by, but rework and --issue do not.

The two pure decisions are cut out of linear-worker.sh itself, the way the
worker's other text-extraction tests read the functions they pin.
"""
import os
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKER = Path(os.environ.get("WORKER_UNDER_TEST") or HERE.parent / "scripts" / "linear-worker.sh")
SRC = WORKER.read_text()


def load_blocker_functions():
    start = SRC.index("def open_blockers(nodes):")
    end = SRC.index("\nBLOCKED_Q =", start)
    namespace = {}
    exec(compile(SRC[start:end], str(WORKER), "exec"), namespace)
    return namespace


NS = load_blocker_functions()


def relation(kind, identifier, state):
    return {"type": kind, "issue": {"identifier": identifier, "state": {"type": state}}}


def ticket(identifier, *relations):
    return {"identifier": identifier, "inverseRelations": {"nodes": list(relations)}}


def passed_over(identifier, blocked_by):
    return bool(blocked_by.get(identifier)) and not NS["in_blocker_cycle"](identifier, blocked_by)


class OpenBlockers(unittest.TestCase):
    def test_an_open_blocker_passes_the_ticket_over(self):
        blocked_by = NS["open_blockers"]([ticket("ASK-B", relation("blocks", "ASK-A", "started"))])
        self.assertEqual(blocked_by, {"ASK-B": ["ASK-A"]})
        self.assertTrue(passed_over("ASK-B", blocked_by))

    def test_completed_or_canceled_blockers_do_not_pass_it_over(self):
        for state in ("completed", "canceled"):
            blocked_by = NS["open_blockers"]([ticket("ASK-B", relation("blocks", "ASK-A", state))])
            self.assertEqual(blocked_by, {})
            self.assertFalse(passed_over("ASK-B", blocked_by))

    def test_related_and_duplicate_relations_are_not_blockers(self):
        for kind in ("related", "duplicate"):
            blocked_by = NS["open_blockers"]([ticket("ASK-B", relation(kind, "ASK-A", "started"))])
            self.assertEqual(blocked_by, {})
            self.assertFalse(passed_over("ASK-B", blocked_by))

    def test_a_cycle_of_two_is_not_passed_over(self):
        blocked_by = {"ASK-A": ["ASK-B"], "ASK-B": ["ASK-A"]}
        for identifier in blocked_by:
            self.assertTrue(NS["in_blocker_cycle"](identifier, blocked_by))
            self.assertFalse(passed_over(identifier, blocked_by))

    def test_a_cycle_of_three_is_not_passed_over(self):
        blocked_by = {"ASK-A": ["ASK-B"], "ASK-B": ["ASK-C"], "ASK-C": ["ASK-A"]}
        for identifier in blocked_by:
            self.assertTrue(NS["in_blocker_cycle"](identifier, blocked_by))
            self.assertFalse(passed_over(identifier, blocked_by))

    def test_a_ticket_hanging_on_a_cycle_is_passed_over(self):
        blocked_by = {"ASK-C": ["ASK-A"], "ASK-A": ["ASK-B"], "ASK-B": ["ASK-A"]}
        self.assertFalse(NS["in_blocker_cycle"]("ASK-C", blocked_by))
        self.assertTrue(passed_over("ASK-C", blocked_by))

    def test_the_filter_is_on_the_fresh_pool_and_not_ready(self):
        ready_start = SRC.index("def ready(i):")
        ready_end = SRC.index("\ndef ready_ignoring_project", ready_start)
        self.assertNotIn("BLOCKED_BY", SRC[ready_start:ready_end])
        pool_at = SRC.index("pool = [i for i in issues if ready(i)]")
        filter_at = SRC.index("BLOCKED_BY.get(ident)", pool_at)
        only_at = SRC.index("if only:", pool_at)
        self.assertLess(pool_at, filter_at)
        self.assertLess(filter_at, only_at)
        self.assertIn("in_blocker_cycle(ident, BLOCKED_BY)", SRC[pool_at:only_at])

    def test_the_extra_read_is_paged_and_fails_open(self):
        query_at = SRC.index("BLOCKED_Q =")
        read_at = SRC.index("BLOCKED_BY = open_blockers(blocked_nodes)", query_at)
        block = SRC[query_at:read_at]
        self.assertIn("hasBlockedByRelations:{eq:true}", block)
        self.assertIn("first:50", block)
        self.assertIn('state:{type:{in:["backlog","unstarted","started"]}}', block)
        self.assertIn("pageInfo{hasNextPage endCursor}", block)
        self.assertIn("except Exception as exc:", SRC[read_at:read_at + 300])
        self.assertIn("BLOCKED_BY = {}", SRC[read_at:read_at + 300])


if __name__ == "__main__":
    unittest.main(verbosity=2)