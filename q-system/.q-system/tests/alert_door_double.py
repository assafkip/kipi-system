"""One stand-in for the suites that test what happens AFTER an alert is admitted.

Since RULE-2026-12-23-ALERTLOG an alert opens no ticket, and only security, data loss, a
red main and a standing ticket still do. The budget, repeat, race, recovery and label
suites drive older lines through that same create path, so here every alert is admitted.
The narrower refusals (disk, usage limit, a report) stay real. The real decision is
tested in test_alert_opens_no_ticket.py, on real lines and through every door.
"""


def every_alert_files(monkeypatch, alerts=None, gate=None):
    gate = gate or alerts._gate()
    monkeypatch.setattr(gate, "ticket_decision",
                        lambda *a, **k: {"verdict": "file", "class": "test", "cause": ""})
    if alerts is not None:
        monkeypatch.setattr(alerts, "_gate", lambda: gate)
    return gate
