"""What one tree's picker picks for each of the last N merges to main."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

root, n, out = Path(sys.argv[1]).resolve(), int(sys.argv[2]), sys.argv[3]
sys.path.insert(0, str(root / 'q-system/.q-system/scripts'))
s = importlib.util.spec_from_file_location('cs', root / 'q-system/.q-system/scripts/change-size.py')
cs = importlib.util.module_from_spec(s)
s.loader.exec_module(cs)
declared, frags, covers = cs.read_declared(root)
texts, _ = cs.read_code(root)
git = lambda *a: subprocess.run(['git', '-C', str(root), *a], capture_output=True, text=True, check=True).stdout
rows = {}
for sha in git('log', '--first-parent', '--format=%H', f'-{n}', 'origin/main').split():
    changed = [(p, 1) for p in git('diff', '--name-only', f'{sha}^', sha).splitlines()]
    v = cs.plan(changed, declared, texts, fragments=frags, covers=covers)
    rows[sha] = {'changed': [p for p, _ in changed], 'full': bool(v['full_suite']),
                 'picked': sorted(v['selected_tests'] or [])}
    print(sha[:9], len(changed), 'full' if v['full_suite'] else len(rows[sha]['picked']), flush=True)
frag = {}
for d in (root / 'q-system/.q-system/capability/expected_tests').glob('*.json'):
    e = json.loads(d.read_text())
    frag[e['path']] = {k: e.get(k) for k in ('serial', 'os')}
json.dump({'declared': sorted(declared), 'entry': frag, 'rows': rows}, open(out, 'w'))
