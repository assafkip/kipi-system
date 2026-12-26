"""RULE-2026-12-10-PRESS-AMBER and RULE-2026-10-16-D-SAL-TARGET.

rule_gate reads this file as the enforcer of the rules named above, so the names stay
here. The check itself is loaded from the store (_store_checks.py).
"""
import _store_checks

_store_checks.load(__file__, globals())
