"""ASK-6960: destructive SQL sent through an MCP execute_sql tool is denied.

THE DEFECT, measured on main 40945d01: the MCP half of destructive-op-deny reads
tool NAMES only, so mcp__supabase__execute_sql carrying DROP TABLE was allowed.
The Supabase MCP is connected and no settings.json has a rule on execute_sql.

Drives the repo hook under a fake HOME (no audit log, no capability token). The
hook only decides; no SQL runs anywhere. The allow cases are the negative
controls: reads, scoped writes, and the word 'drop' inside a string literal.
"""
import json
import os
import pathlib
import subprocess
import tempfile

import pytest

HOOK = pathlib.Path(__file__).resolve().parents[1] / "hooks" / "destructive-op-deny.sh"


def decide(tool, sql, key="query"):
    # The hook only reads this HOME; removing it on return keeps a run from
    # leaving one folder per case in the temp folder (3,074 mcpsql-* on 2026-12-22).
    with tempfile.TemporaryDirectory(prefix="mcpsql-") as home:
        os.makedirs(os.path.join(home, ".claude", "audit"), exist_ok=True)
        env = dict(os.environ, HOME=home)
        env.pop("ALLOW_DESTRUCTIVE", None)
        payload = {"tool_name": tool, "tool_input": {"project_id": "p", key: sql}, "cwd": "/tmp"}
        proc = subprocess.run(["bash", str(HOOK)], input=json.dumps(payload),
                              capture_output=True, text=True, env=env, timeout=30)
        out = proc.stdout.strip()
        if not out:
            return "allow"
        return json.loads(out)["hookSpecificOutput"].get("permissionDecision", "allow")


TOOLS = ["mcp__supabase__execute_sql", "mcp__claude_ai_Supabase__execute_sql"]

DENY = [
    "DROP TABLE users",
    "drop table if exists public.users;",
    "DELETE FROM users",
    "SELECT 1; DELETE FROM users; SELECT * FROM t WHERE id = 1",
    "TRUNCATE users",
    "UPDATE users SET email = null",
    "ALTER TABLE users DROP COLUMN email",
    # PR #1111 review r1, major 2: a leading line comment must not hide the rest
    "-- cleanup\nDROP TABLE users",
    "-- note\nDELETE FROM users",
    "SELECT 1 -- x\n; TRUNCATE users",
    "DELETE FROM users /* WHERE id = 1 */",
    # minor 3: alias and ONLY
    "UPDATE users AS u SET email = null",
    "UPDATE ONLY users SET email = null",
    # PR #1111 review r2 minors
    "/* note\n-- x */ DROP TABLE users",
    "WITH x AS (SELECT 1) UPDATE users SET email = null",
    # PR #1111 review r3 minors (ASK-6986, sp-da2ae808): a /* inside a line
    # comment, and a WHERE inside a CTE scoping the write after it
    "-- a /* x\nDROP TABLE users\n-- */",
    "WITH x AS (SELECT 1 WHERE true) UPDATE users SET email = null",
    "WITH x AS (SELECT id FROM t WHERE id > 0) DELETE FROM users",
    # a WHERE in a subquery does not scope the outer write, nor the reverse
    "UPDATE users SET email = (SELECT e FROM t WHERE t.id = 1)",
    "WITH d AS (DELETE FROM users RETURNING id) SELECT * FROM d WHERE id > 0",
    "DELETE/**/FROM users",
    "SELECT ';'; DROP TABLE t",
    # lexed as Postgres: E-strings escape, $$ quotes, block comments nest
    "SELECT E'a\\''; DROP TABLE t; SELECT 'x'",
    "SELECT $$'$$; DROP TABLE t; SELECT $$'$$",
    "/* a /* b */ x */ DROP TABLE t",
    "SELECT 1 --x\nDROP TABLE t",
    # a dollar body is SQL again: DO and function bodies run
    "DO $$ BEGIN DELETE FROM users; END $$",
    "CREATE FUNCTION f() RETURNS void AS $f$ DELETE FROM users $f$ LANGUAGE sql",
    # PR #1121 r1: a WHERE inside a dollar string does not scope the write
    "DELETE FROM t RETURNING $$ WHERE $$",
    # the batch can turn backslash escapes on for itself
    "SET standard_conforming_strings = off; SELECT 'a\\''; DROP TABLE t; SELECT 'x'",
    "CREATE RULE r AS ON UPDATE TO t DO ALSO UPDATE users SET email = null",
]

ALLOW = [
    "SELECT * FROM users",
    "DELETE FROM users WHERE id = 42",
    "UPDATE users SET email = 'a' WHERE id = 1",
    "SELECT * FROM logs WHERE msg = 'drop table users'",
    "SELECT dropped_at, updated_by FROM audit",
    "UPDATE users SET email = 'a' -- note\nWHERE id = 1",
    "INSERT INTO t (id, v) VALUES (1, 2) ON CONFLICT (id) DO UPDATE SET v = 2",
    'SELECT "drop" FROM t',
    "SELECT * FROM t FOR UPDATE",
    "ALTER TABLE a ADD CONSTRAINT f FOREIGN KEY (b) REFERENCES c(id) ON UPDATE SET NULL ON DELETE CASCADE",
    "UPDATE t SET a = 1 FROM (SELECT id FROM u) s WHERE t.id = s.id",
    "SELECT 1 /* drop table */",
    "-- delete from users\nSELECT 1",
    "GRANT UPDATE, DELETE ON t TO r",
    "CREATE TRIGGER g BEFORE UPDATE ON t FOR EACH ROW EXECUTE FUNCTION f()",
    "SELECT 'it''s; drop table x'",
    # Postgres nests block comments, so nothing here runs
    "/* a /* b */ DROP TABLE t */",
    # PR #1121 review r1, major: scoped writes a MySQL or backslash reading
    # called unscoped. `#-` and `#` are operators, `--x` is a comment to the
    # end of the line, and 'c:\' is closed under standard strings.
    "UPDATE profiles SET meta = meta #- '{old}' WHERE id = 1",
    "UPDATE t SET flags = flags # 2 WHERE id = 1",
    "UPDATE t SET a = 1 --Bob's fix\nWHERE id = 1",
    "UPDATE t SET p = 'c:\\' WHERE id = 1",
    'UPDATE t SET a=1 --fix "x\nWHERE id=1',
    "UPDATE t SET a=1 --ASK-123 (urgent\nWHERE id=1",
    "DELETE FROM t --Bob's rows\nWHERE id=1",
]


@pytest.mark.parametrize("tool", TOOLS)
@pytest.mark.parametrize("sql", DENY)
def test_destructive_sql_is_denied(tool, sql):
    assert decide(tool, sql) == "deny", sql


@pytest.mark.parametrize("tool", TOOLS)
@pytest.mark.parametrize("sql", ALLOW)
def test_read_and_scoped_sql_still_pass(tool, sql):
    assert decide(tool, sql) == "allow", sql


def test_apply_migration_drop_is_denied():
    assert decide("mcp__supabase__apply_migration", "DROP TABLE users") == "deny"


def test_deep_nesting_decides_inside_the_hook_timeout():
    # PR #1121 review r1, minor: a rescan per `)` made 144 KB of nesting take
    # 6s, past the wired 5s timeout, and a killed hook is an allow.
    import time
    sql = "(delete from a " * 9000 + ")" * 9000
    t0 = time.monotonic()
    assert decide(TOOLS[0], sql) == "deny"
    assert time.monotonic() - t0 < 4.0
