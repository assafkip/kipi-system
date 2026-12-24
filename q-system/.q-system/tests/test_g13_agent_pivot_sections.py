"""RULE-2026-11-30-G13-COLE, RULE-2026-11-30-G13-AMBER,
RULE-2026-11-30-G13-JOSH and RULE-2026-11-30-G13-RYAN.

rule_gate reads this file as the enforcer of the rules named above, so the names stay
here. The check itself is loaded from the store (_store_checks.py).
"""
import _store_checks

_store_checks.load(__file__, globals())
