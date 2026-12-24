"""What putting the undeclared tests in the picker adds, per change, over the last N merges to main."""
import importlib.util
import json
import statistics as st
import subprocess
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
n = int(sys.argv[2])
sys.path.insert(0, str(root / 'q-system/.q-system/scripts'))
import capability_manifest  # noqa: E402
import gate_parts  # noqa: E402

s = importlib.util.spec_from_file_location('cs', root / 'q-system/.q-system/scripts/change-size.py')
cs = importlib.util.module_from_spec(s)
s.loader.exec_module(cs)
declared, frags, covers = cs.read_declared(root)
texts, _ = cs.read_code(root)
have = {json.loads(p.read_text())['path'] for p in (root / capability_manifest.FRAGMENT_DIR / 'expected_tests').glob('*.json')}
old = {k: v for k, v in declared.items() if k in have}
print('in the picker: old', len(old), 'new', len(declared))


def pick(changed, d):
    v = cs.plan(changed, d, texts, fragments=frags, covers=covers)
    return None if v['full_suite'] else set(v['selected_tests'])


J = 'q-system/.q-system/scripts/disk_janitor.py'
a, b = pick([(J, 5)], old), pick([(J, 5)], declared)
naming = {p for p, t in declared.items() if 'disk_janitor' in t}
print('disk_janitor.py: name it', len(naming), '| picked old', len(naming & a), 'new', len(naming & b))
print('  not picked by the new one:', sorted(naming - b))
print('  test_memory_cause.py old/new:', [any(x.endswith('test_memory_cause.py') for x in y) for y in (a, b)])

secs = gate_parts.read_seconds(root)
rows, full = [], 0
for sha in subprocess.run(['git', '-C', str(root), 'log', '--first-parent', '--format=%H', f'-{n}', 'origin/main'],
                          capture_output=True, text=True, check=True).stdout.split():
    ch = [(p, 1) for p in subprocess.run(['git', '-C', str(root), 'diff', '--name-only', f'{sha}^', sha],
                                         capture_output=True, text=True, check=True).stdout.splitlines()]
    a, b = pick(ch, old), pick(ch, declared)
    if a is None or b is None:
        full += 1
        continue
    cost = lambda q: sum(secs.get(t, gate_parts.UNKNOWN_S) for t in q)
    rows.append((len(a), len(b), cost(a), cost(b)))
print('changes', len(rows), 'full-suite changes left out', full)
med = lambda i: round(st.median(r[i] for r in rows))
print('median tests old', med(0), 'new', med(1), '| median test-seconds old', med(2), 'new', med(3))
add = sorted(r[3] - r[2] for r in rows)
print('added test-seconds: median', round(st.median(add)), 'p90', round(add[int(len(add) * .9)]), 'max', round(add[-1]))
