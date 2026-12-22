"""One shared stand-in for suites that test what happens AFTER a line is admitted.

The budget, repeat, recovery and label suites drive synthetic or old lines that the
rule now logs, so here every line the door judges by family files. The machine
conditions with no consumer (disk, usage limit) and the non-failure shapes are
judged elsewhere in the gate and stay real. The real decision is tested in
test_ticket_decision.py and test_no_unbuildable_tickets.py (ASK-7789).
"""


def every_line_files(monkeypatch, alerts):
    gate = alerts._gate()
    monkeypatch.setattr(gate, "ticket_decision", lambda *a, **k: {"verdict": "file"})
    monkeypatch.setattr(alerts, "_gate", lambda: gate)
