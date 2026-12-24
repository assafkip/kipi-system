"""Seconds per line of a shell test, and per program it starts: bash -x with a clock in PS4."""
import collections
import os
import re
import subprocess
import sys
import time

test = sys.argv[1]
src = open(test, errors='replace').read().splitlines()
log = '/tmp/x.log'
r, w = None, os.open(log, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
os.set_inheritable(w, True)
env = dict(os.environ, BASH_XTRACEFD=str(w), PS4='\x01$EPOCHREALTIME \x02${BASH_SOURCE##*/}\x02$LINENO\x02$BASHPID\x02 ', SHELLOPTS='xtrace')
t = time.monotonic()
p = subprocess.run(['bash', test], env=env, pass_fds=(w,), capture_output=True, text=True, timeout=1500)
print(test.split('/')[-1], 'rc', p.returncode, 'wall', round(time.monotonic() - t), 's')
print(p.stdout[-300:] if p.returncode else '')
rec = re.compile('\x01+([\\d.]+) \x02([^\x02]*)\x02(\\d+)\x02(\\d+)\x02 (.*)')
name = test.split('/')[-1]
rows = [m.groups() for m in map(rec.match, open(log, errors='replace')) if m]
main = rows[0][3]
top = [(float(a), int(c), e) for a, b, c, d, e in rows if d == main]
own, n = collections.Counter(), collections.Counter()
for (a, line, cmd), nxt in zip(top, top[1:]):
    own[line, cmd[:110]] += nxt[0] - a
    n[line, cmd[:110]] += 1
print('main shell: slowest commands')
for (line, cmd), s in own.most_common(25):
    print(f'  {s:6.1f} s  n={n[line, cmd]:4}  line {line}: {cmd}')
by = collections.Counter()
for (line, cmd), s in own.items():
    by[cmd.split()[0] if cmd.split() else ''] += s
print('main shell by program', [(k, round(v, 1)) for k, v in by.most_common(10)])
starts = collections.Counter(re.sub(r'.*/', '', (e.split() or [''])[0]) for a, b, c, d, e in rows)
print('commands started, all shells', starts.most_common(14))
every = [(float(a), b, int(c), d, e) for a, b, c, d, e in rows]
last, inner = {}, collections.Counter()
for a, b, c, d, e in every:
    if d in last:
        pa, pb, pc, pe = last[d]
        inner[pb, pc, pe[:80]] += a - pa
    last[d] = (a, b, c, e)
print('any shell: slowest lines')
for (b, c, e), s in inner.most_common(25):
    print(f'  {s:6.1f} s  {b}:{c}: {e}')
