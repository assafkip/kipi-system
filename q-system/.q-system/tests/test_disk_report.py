"""ASK-5451 review regressions. All OS measurements are fixtures.

One carve-out, deliberate: FINDING A is a claim about what real `du` does when a
subtree cannot be read, so those cases build a real tree under pytest's tmp_path
and run the real binary. A fixture would just restate the assumption under test.
Every such case restores permissions in a finally block, or tmp_path teardown
fails and takes the whole session with it.
"""
import importlib.util
import io
import pathlib
import plistlib
import subprocess
import sys
from unittest import mock

import pytest

SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import disk_report as report
import disk_janitor as janitor

REAL_DF_FIELDS = report._df_fields
# Captured at import, before the autouse fixture below replaces subprocess.run
# on the module object every test shares.
REAL_SUBPROCESS_RUN = subprocess.run

spec = importlib.util.spec_from_file_location('disk_alert_router', SCRIPTS / 'alert-to-linear.py')
router = importlib.util.module_from_spec(spec)
spec.loader.exec_module(router)


@pytest.fixture(autouse=True)
def measurements(monkeypatch):
    monkeypatch.setattr(report, '_df_fields', lambda mount: (239362496, 186136088, 8979484))
    with mock.patch.object(report.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, plistlib.dumps({}), b'')) as run:
        yield run


@pytest.fixture
def real_du(monkeypatch):
    """Hand the real subprocess back for the FINDING A cases only."""
    monkeypatch.setattr(subprocess, 'run', REAL_SUBPROCESS_RUN)


def _blob(path, kib):
    """Write a file of `kib` KiB, creating its parents."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'\0' * kib * 1024)


def CONTENT_GB(kib):
    """`kib` KiB of written content, in the decimal GB disk_report reports."""
    return kib * 1024 / 1e9


def test_container_gap_is_unknown_not_purgeable():
    assert report.volume_space()[3] is None
    assert report.purgeable_note() == ''


@pytest.mark.parametrize('value', [0, 8 * 10**9])
def test_explicit_purgeable_bytes(measurements, value):
    measurements.return_value.stdout = plistlib.dumps({'APFSPurgeableSpaceSize': value})
    assert report.volume_space()[3] == value / 10**9
    note = report.purgeable_note()
    assert ('8.0 GB' in note) == bool(value)
    assert 'thinlocalsnapshots' not in note


@pytest.mark.parametrize('raw', [b'garbage', plistlib.dumps({'APFSSnapshotSpaceSize': 42 * 2**30}), plistlib.dumps({'APFSPurgeableSpaceSize': -1}), plistlib.dumps({'APFSPurgeableSpaceSize': True})])
def test_unknown_is_not_zero_or_snapshot_bytes(measurements, raw):
    measurements.return_value.stdout = raw
    assert report.volume_space()[3] is None


def test_balanced_df_does_not_invent_pool(monkeypatch):
    monkeypatch.setattr(report, '_df_fields', lambda mount: (100, 60, 40))
    assert report.purgeable_note() == ''


def test_measurement_failure_stays_soft(measurements):
    measurements.side_effect = OSError('unavailable')
    assert report.purgeable_note() == ''
    assert 'real data' not in janitor.floor_alert_line(8, 20)


def test_cli_prints_same_measured_note(tmp_path, capsys, measurements):
    measurements.return_value.stdout = plistlib.dumps({'APFSPurgeableSpaceSize': 8 * 10**9})
    with mock.patch.object(report, 'free_gb', return_value=9):
        assert report.main([str(tmp_path)]) == 0
    assert report.purgeable_note() in capsys.readouterr().out


def test_cli_names_unknown(tmp_path, capsys):
    with mock.patch.object(report, 'free_gb', return_value=9):
        report.main([str(tmp_path)])
    assert 'purgeable space: unknown' in capsys.readouterr().out


def test_daily_alert_reaches_metadata(measurements):
    measurements.return_value.stdout = plistlib.dumps({'APFSPurgeableSpaceSize': 8 * 10**9})
    assert report.purgeable_note() in janitor.floor_alert_line(8, 20)


@pytest.mark.parametrize("prefix, expected", [("", "19a300931b3f1ed4"), ("[kipi-system] ", "0a173142ab9ef900")])
def test_floor_fingerprint_keeps_predecessor(prefix, expected):
    old = 'disk-janitor: internal disk still at 7.9 GB free after cleanup (floor 20 GB); junk rules are exhausted, the rest is real data'
    old = prefix + old
    assert router.fingerprint(old) == expected
    for clause in ['', '. 8.0 GB explicitly reported purgeable', '. purgeable space unknown']:
        changed = old.split(', the rest')[0] + clause
        assert router.fingerprint(changed) == router.fingerprint(old)
    assert router.fingerprint('disk-janitor: PAGE internal disk at 1 GB free') != router.fingerprint(old)


def test_docstrings_describe_return_and_blocks():
    assert 'allocated' in report.size_gb.__doc__.lower()
    assert 'list' in report.measure.__doc__.lower()


def test_hard_page_keeps_signal_and_same_metadata(measurements):
    measurements.return_value.stdout = plistlib.dumps({'APFSPurgeableSpaceSize': 8 * 10**9})
    ctx = mock.Mock(home='/fixture', now=1700000000, run_id='fixture')
    with mock.patch.object(janitor, 'load_floor_state', return_value={}), \
         mock.patch.object(janitor, 'save_floor_state'), \
         mock.patch.object(janitor, 'notify') as notify:
        assert janitor.hard_floor(ctx, 1, True)
    line = notify.call_args.args[1]
    assert 'PAGE' in line
    assert report.purgeable_note() in line
    assert 'thinlocalsnapshots' not in line


def test_soft_import_failure_preserves_alert():
    with mock.patch.dict(sys.modules, {'disk_report': None}):
        assert 'disk_report unavailable' in janitor.purgeable_clause()
        assert 'internal disk still at 8.0 GB' in janitor.floor_alert_line(8, 20)


def test_diskutil_nonzero_and_timeout(measurements):
    measurements.return_value.returncode = 1
    assert report.volume_space()[3] is None
    measurements.side_effect = subprocess.TimeoutExpired('diskutil', 10)
    assert report.volume_space()[3] is None


def test_note_labels_decimal_units():
    """FINDING B: the note rides on a line whose other numbers are decimal GB."""
    note = report.purgeable_note(space=(228, 177, 9, 8))
    assert '8.0 GB' in note
    assert 'GiB' not in note


def test_df_ignores_environment_override(monkeypatch, measurements):
    monkeypatch.setenv('DISK_REPORT_DF', 'Filesystem size used avail\nfake 1000 1 1\n')
    measurements.return_value.stdout = 'Filesystem size used avail\nreal 100 60 40\n'
    assert REAL_DF_FIELDS('/fixture') == (100, 60, 40)
    assert measurements.call_args.args[0] == ['df', '-k', '/fixture']


def test_missing_module_is_visible_on_daily_alert():
    with mock.patch.dict(sys.modules, {'disk_report': None}):
        line = janitor.floor_alert_line(8, 20)
    assert 'disk_report unavailable' in line
    assert 'real data' not in line


def test_missing_module_is_visible_on_hard_page():
    ctx = mock.Mock(home='/fixture', now=1700000000, run_id='fixture')
    with mock.patch.dict(sys.modules, {'disk_report': None}), \
         mock.patch.object(janitor, 'load_floor_state', return_value={}), \
         mock.patch.object(janitor, 'save_floor_state'), \
         mock.patch.object(janitor, 'notify') as notify:
        assert janitor.hard_floor(ctx, 1, True)
    assert 'disk_report unavailable' in notify.call_args.args[1]


# --- FINDING A: du's exit status is information, and it is thrown away ---------
#
# Measured 2026-11-28, darwin 25.6.0, BSD du, real tmp dirs:
#   mode-000 directory itself       : stdout ''              exit 1
#   mode-0444 dir, 900 KiB inside   : stdout '0\t<path>'     exit 1
#   mode-000 child, walkable parent : stdout '400\t<path>'   exit 1  (true 1000)
#   same tree all readable          : stdout '1000\t<path>'  exit 0
# So the failures are NOT one case. BSD du prints no total at all for a mode-000
# root, which the IndexError branch already turns into None by accident. The
# mode-0444 root is the live defect: a real 0 on stdout with exit 1, so today the
# biggest consumer on the volume ranks at 0.00. And the partial total is genuine
# information, so the contract keeps that number and marks it instead of blanking
# it -- most of ~/Library/Caches has at least one unreadable child.


def test_unreadable_directory_itself_reports_unknown(tmp_path, real_du):
    """du prints no total and exits 1; size_gb must honour its own docstring.

    Passes today, by accident: the empty stdout raises IndexError. Pinned so the
    exit-status fix cannot regress it.
    """
    locked = tmp_path / 'locked'
    _blob(locked / 'blob', 200)
    locked.chmod(0o000)
    try:
        assert report.size_gb(str(locked)) is None
    finally:
        locked.chmod(0o755)


def test_untraversable_directory_is_not_ranked_at_zero(tmp_path, real_du):
    """The finding's own case: 900 KiB present, du prints '0' and exits 1.

    Parse-only code reports 0.00 and the top consumer sorts last.
    """
    d = tmp_path / 'noexec'
    _blob(d / 'sub' / 'blob', 900)
    d.chmod(0o444)
    try:
        assert report.size_gb(str(d)) is None
    finally:
        d.chmod(0o755)


def test_untraversable_directory_detail_is_incomplete(tmp_path, real_du):
    """Same tree through the detail helper: a 0 that is not a measured 0."""
    d = tmp_path / 'noexec'
    _blob(d / 'sub' / 'blob', 900)
    d.chmod(0o444)
    try:
        gb, complete = report.size_gb_detail(str(d))
    finally:
        d.chmod(0o755)
    assert complete is False
    # PLATFORM-INDEPENDENT INVARIANT, and the reason this is not `== 0.0`.
    # The first revision asserted the BSD number and went red on CI: GNU du on
    # ext4 charges the directory's own 4 KiB block here (4.096e-06 GB) where BSD
    # du prints a bare 0. Neither number is the 900 KiB inside, which is the
    # whole defect, so that is what gets asserted.
    assert gb is None or gb < CONTENT_GB(900) / 2


def test_partial_total_keeps_its_number_and_is_marked_incomplete(tmp_path, real_du):
    """A partial total is genuine information. Keep the gb, flag complete=False."""
    root = tmp_path / 'tree'
    _blob(root / 'readable' / 'blob', 400)
    _blob(root / 'locked' / 'blob', 600)
    whole_gb, whole_complete = report.size_gb_detail(str(root))
    assert whole_complete is True
    assert whole_gb is not None and whole_gb > 0
    (root / 'locked').chmod(0o000)
    try:
        part_gb, part_complete = report.size_gb_detail(str(root))
    finally:
        (root / 'locked').chmod(0o755)
    assert part_complete is False
    assert part_gb is not None
    assert 0 < part_gb < whole_gb


def test_size_gb_detail_reports_no_usable_size_for_an_unreadable_root(tmp_path, real_du):
    """A root du cannot enter yields no usable size, however the OS says so.

    BSD du prints nothing (so the parse fails and gb is None); GNU du prints the
    directory's own block. Both exit 1, so `complete` is the portable signal and
    the number is never the 200 KiB inside. Asserting `gb is None` here is a
    BSD-only assertion and went red on CI once already.
    """
    locked = tmp_path / 'locked'
    _blob(locked / 'blob', 200)
    locked.chmod(0o000)
    try:
        gb, complete = report.size_gb_detail(str(locked))
        strict = report.size_gb(str(locked))
    finally:
        locked.chmod(0o755)
    assert complete is False
    assert gb is None or gb < CONTENT_GB(200) / 2
    assert strict is None


def test_measure_rows_carry_the_completeness_flag(tmp_path, real_du):
    """The flag has to survive into the rows, or the ranking cannot show it."""
    root = tmp_path / 'roots'
    _blob(root / 'partial' / 'readable' / 'blob', 400)
    _blob(root / 'partial' / 'locked' / 'blob', 600)
    _blob(root / 'whole' / 'blob', 300)
    (root / 'partial' / 'locked').chmod(0o000)
    try:
        rows = report.measure([str(root)], stream=io.StringIO())
    finally:
        (root / 'partial' / 'locked').chmod(0o755)
    assert rows and all(len(row) == 3 for row in rows), rows
    flags = {row[1]: row[2] for row in rows}
    assert sorted(flags) == sorted([str(root / 'partial'), str(root / 'whole')])
    assert flags[str(root / 'partial')] is False
    assert flags[str(root / 'whole')] is True


def test_main_marks_a_partial_row_in_the_ranking(tmp_path, real_du):
    """The top consumer is where this matters, so the ranking says PARTIAL."""
    root = tmp_path / 'roots'
    _blob(root / 'partial' / 'readable' / 'blob', 400)
    _blob(root / 'partial' / 'locked' / 'blob', 600)
    _blob(root / 'whole' / 'blob', 100)
    (root / 'partial' / 'locked').chmod(0o000)
    buf = io.StringIO()
    try:
        with mock.patch.object(report, 'free_gb', return_value=9), \
             mock.patch.object(report, 'volume_space', return_value=(228, 177, 9, 8)):
            assert report.main([str(root)], stream=buf) == 0
    finally:
        (root / 'partial' / 'locked').chmod(0o755)
    out = buf.getvalue()
    assert '=== TOP' in out, out
    ranking = out.split('=== TOP')[1]
    assert 'PARTIAL' in ranking, ranking
    partial_line = [ln for ln in ranking.splitlines() if str(root / 'partial') in ln]
    assert partial_line and 'PARTIAL' in partial_line[0], ranking
    whole_line = [ln for ln in ranking.splitlines() if str(root / 'whole') in ln]
    assert whole_line and 'PARTIAL' not in whole_line[0], ranking


# --- FINDING B: one line, one unit -------------------------------------------


def test_floor_alert_line_carries_one_unit(measurements):
    """janitor.free_gb is bytes/1e9 and FLOOR_GB is decimal GB, so the purgeable
    clause sharing that sentence cannot be GiB wearing a GB label."""
    measurements.return_value.stdout = plistlib.dumps({'APFSPurgeableSpaceSize': 8 * 10**9})
    line = janitor.floor_alert_line(8.4, 20)
    assert 'GiB' not in line, line
    assert '8.0 GB' in line, line


# --- FINDING C: a shebang and a CLI, shipped non-executable ------------------


def test_script_ships_executable_with_its_shebang():
    path = SCRIPTS / 'disk_report.py'
    assert path.read_text().startswith('#!')
    mode = path.stat().st_mode
    assert mode & 0o111, 'shebang + argparse CLI but mode %o' % (mode & 0o777)


# --- The emitted strings, not hand-written ones ------------------------------
#
# test_floor_fingerprint_keeps_predecessor pins clause strings a human typed.
# That leaves the real gap open: if a REWORDED clause the code actually emits
# falls outside the daily_floor regex at alert-to-linear.py:208, the fleet gains
# a SECOND permanent Linear issue beside the still-open predecessor, and
# title_for truncates at 110 chars so the two read identically on the board.
# So these two cases drive janitor.floor_alert_line itself and fingerprint what
# comes back. floor_alert_line has exactly three branches; all three are here.

PREDECESSOR_FLOOR_LINE = ('disk-janitor: internal disk still at 8.0 GB free after cleanup '
                          '(floor 20 GB); junk rules are exhausted, the rest is real data')


def _emitted_lines(measurements):
    """The three real branch outputs of floor_alert_line(8, 20), as emitted."""
    measurements.return_value.stdout = plistlib.dumps({'APFSPurgeableSpaceSize': 8 * 10**9})
    measured = janitor.floor_alert_line(8, 20)
    # Below PURGEABLE_FLOOR_GB, so purgeable_note returns '' and the janitor
    # falls through to its own unknown/below-threshold sentence.
    measurements.return_value.stdout = plistlib.dumps({'APFSPurgeableSpaceSize': 1 * 10**9})
    below_threshold = janitor.floor_alert_line(8, 20)
    with mock.patch.dict(sys.modules, {'disk_report': None}):
        unavailable = janitor.floor_alert_line(8, 20)
    return {'measured': measured, 'below_threshold': below_threshold, 'unavailable': unavailable}


def test_every_emitted_branch_keeps_the_predecessor_ticket(measurements):
    """One ticket across every branch: a new fingerprint is a duplicate issue."""
    want = router.fingerprint(PREDECESSOR_FLOOR_LINE)
    for branch, line in _emitted_lines(measurements).items():
        assert router.fingerprint(line) == want, (
            'branch %r fingerprints %s, predecessor is %s -- this opens a SECOND '
            'daily-floor ticket. Emitted line: %r' % (branch, router.fingerprint(line), want, line))


def test_every_emitted_branch_is_distinguishable_to_a_reader(measurements):
    """One ticket, but a reader must still see WHICH branch fired."""
    lines = _emitted_lines(measurements)
    assert len(set(lines.values())) == 3, lines
    assert '8.0 GB' in lines['measured'], lines['measured']
    assert 'below the reporting threshold' in lines['below_threshold'], lines['below_threshold']
    assert 'disk_report unavailable' in lines['unavailable'], lines['unavailable']
    for branch, line in lines.items():
        assert 'real data' not in line, (branch, line)
        assert 'GiB' not in line, (branch, line)
