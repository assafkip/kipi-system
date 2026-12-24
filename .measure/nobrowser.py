"""Which tests change their answer when the machine has no browser and no pillow. Run once without, once with."""
import json
import re
import subprocess
import sys
from pathlib import Path

R, out, before = Path(sys.argv[1]), sys.argv[2], sys.argv[3:]
SAYS = re.compile(r'playwright|chromium|\bPIL\b|DC_REQUIRE_REAL_PRODUCERS')
USES = re.compile(r'\b(?:import|from)\s+(?:playwright|PIL)\b|-m[\s"\',]+playwright')
files = subprocess.run(['git', '-C', str(R), 'ls-files', '-z', '*.py', '*.sh'], capture_output=True, text=True).stdout.split('\0')
text = {f: (R / f).read_text(errors='replace') for f in files if f and (R / f).is_file()}


def is_test(f):
    return re.match(r'test[-_]', Path(f).name)


scripts = {Path(f).stem if re.search('[-_]', Path(f).stem) else Path(f).name
           for f, t in text.items() if not is_test(f) and USES.search(t)}
names = re.compile('|'.join(sorted(map(re.escape, scripts))))
need = sorted(f for f, t in text.items() if is_test(f) and (SAYS.search(t) or names.search(t)))
sys.path.insert(0, str(R / 'q-system/.q-system/scripts'))
import capability_manifest  # noqa: E402
runner = {e['path']: e['runner'] for e in capability_manifest.load(R.resolve(), [])['expected_tests']}
rows = {}
for f in need:
    if f not in runner:
        continue
    cmd = {'pytest': ['python3', '-m', 'pytest', '-q', '-rs', '-p', 'no:cacheprovider', f], 'python3': ['python3', f]}.get(runner[f], ['bash', f])
    try:
        p = subprocess.run(cmd, cwd=R, capture_output=True, text=True, timeout=400)
        said = p.stdout + p.stderr
        rows[f] = [p.returncode, len(re.findall(r'(?i)\bskip', said)), len(re.findall(r'(?i)playwright|browser|PIL\b|pillow', said))]
    except subprocess.TimeoutExpired:
        rows[f] = ['timeout', 0, 0]
json.dump(rows, open(out, 'w'))
if before:
    old = json.load(open(before[0]))
    same = [f for f in rows if rows[f][:2] == old[f][:2]]
    for f in rows:
        if f not in same:
            print('CHANGES', f, 'without:', old[f], 'with:', rows[f])
    print(len(same), 'the same with and without:', ' '.join(Path(f).name for f in same))
