"""RULE-2026-12-03-A-SAL-THINK and RULE-2026-12-03-A-SAL-FOR.

rule_gate reads this file as the enforcer of the rules named above, so the names stay
here. The check itself is loaded from the store (_store_checks.py).
"""
import _store_checks

_store_checks.load(__file__, globals())
