"""Read-set recorder for one declared test (ASK-6651).

Python's `site` module imports this file only when this directory is on
PYTHONPATH. capability-gate.py puts it there, for a test that has an entry in
the read-set map (readsets.json), and readset_map.py does the same for
`refresh`. With the three KIPI_READSET_* variables unset it does nothing.

The idea is from google/abfs (Apache-2.0), doc/ARCHITECTURE.md, "Tapping and
Tap": record every file and directory a step reads, and rerun the step only
when one of them changed. Only the idea is used; no abfs code is copied.

What it appends, one JSON line per new item, to $KIPI_READSET_DIR/<pid>.jsonl:
  f <path>  a file opened under the repo root (a failed open counts: a PR
            that creates that file changes what the test sees)
  s <path>  an existing path stat()ed (exists, is_file, resolve); an existing
            DIRECTORY that is not an ancestor of the test is recorded as d
  m <path>  a MISSING path stat()ed; anything a PR adds at or under it is new
  i <dir>   a sys.path directory the import system listed for module names
  n <name>  a module name this process imported (with i, what touches() uses
            for the imports/names rule: only a new module of that name can
            resolve differently)
  d <path>  a directory listed (glob, iterdir, listdir, scandir, walk)
  c <path>  a path this run CREATED (an open with O_CREAT of a missing file,
            a mkdir). What the run made is not an input; readset_map drops it
            and everything under it. pytest's cold-cache dir is created, filled
            and renamed away inside one run (PR #1062 review, major 2).
  x <why>   something this hook cannot see into. One x makes the test OPAQUE,
            and an opaque test keeps the always-run rule.

Why os.stat is wrapped and not only audited: Python raises no audit event
for stat, and `if path.exists()` is an input as real as an open. A test that
only checks that a file exists would otherwise read nothing and leave the
floor while a PR deletes that file.

Why the pyc cache is redirected (PYTHONPYCACHEPREFIX, set by the caller):
measured 2026-12-08, an import served from a valid __pycache__ file opens the
.pyc and never the .py, so a test that imports a repo module recorded no read
of it. An empty cache prefix forces every import to open its source.

Why the hook never raises: an audit hook that raises aborts the operation it
audits, so a recorder bug would fail the test it is watching.
"""
import json
import os
import stat as _stat_mod
import sys

_DIR = os.environ.get("KIPI_READSET_DIR")
_TEST = os.environ.get("KIPI_READSET_TEST")
_ROOT = os.environ.get("KIPI_READSET_ROOT")
_HERE = os.path.dirname(os.path.abspath(__file__))
_RECORDER_VARS = ("KIPI_READSET_DIR", "KIPI_READSET_TEST", "KIPI_READSET_ROOT")
_SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "fish"}


def _chain():
    """Run the sitecustomize this file shadows. Homebrew's Python adds its
    site-packages from its own sitecustomize; shadowing it made `python3 -m
    pytest` fail with "No module named pytest" on the first try (2026-12-08)."""
    try:
        import importlib.machinery
        import importlib.util
        spec = importlib.machinery.PathFinder.find_spec(
            "sitecustomize", [p for p in sys.path if os.path.abspath(p or ".") != _HERE])
        if spec is not None and spec.loader is not None:
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
    except Exception:  # noqa: BLE001
        pass


_chain()

if _DIR and _TEST and _ROOT:
    import threading

    _roots = tuple({os.path.realpath(_ROOT) + os.sep, os.path.abspath(_ROOT) + os.sep})
    _seen = set()
    _fh = None
    _tl = threading.local()
    _real_stat, _real_lstat = os.stat, os.lstat

    def _rel(p):
        """Repo-relative path, or None when outside the repo or not a path."""
        try:
            if isinstance(p, int):
                return None
            p = os.fsdecode(p)
            if not os.path.isabs(p):
                p = os.path.join(os.getcwd(), p)
            # realpath calls os.lstat, which is wrapped below; _tl.busy stops
            # that from recording (and recursing into) the resolver's own stats.
            _tl.busy = True
            try:
                full = os.path.realpath(p)
            finally:
                _tl.busy = False
        except Exception:  # noqa: BLE001
            return None
        for r in _roots:
            if (full + os.sep).startswith(r):
                rel = full[len(r):]
                break
        else:
            return None
        if rel == ".git" or rel.startswith(".git" + os.sep) or "__pycache__" in rel:
            return None
        # The recorder's own directory, which holds the map, is never an input:
        # the map is written AFTER the runs it records, so a tree walker's entry
        # could never hold it and went stale on every gate run (PR #1062 review,
        # major 1). readset_map.inputs() drops it too, for logs from elsewhere.
        # By its repo path as well as by where this file sits, so a copy run
        # against another tree still drops that tree's map.
        if any(d and (rel == d or rel.startswith(d + os.sep)) for d in (_HERE_REL, _MAP_DIR)):
            return None
        return rel or "."

    # The recorder's own directory is listed once because PYTHONPATH puts it
    # on sys.path. That is the caller's doing, not the test's.
    _HERE_REL = None
    _MAP_DIR = os.path.join("q-system", ".q-system", "scripts", "readset")
    _HERE_REL = _rel(_HERE)

    def _exists(p):
        try:
            _real_lstat(p)
            return True
        except Exception:  # noqa: BLE001
            return False

    def _emit(kind, val):
        global _fh
        key = (kind, val)
        if key in _seen:
            return
        _seen.add(key)
        try:
            if _fh is None:
                _fh = open(os.path.join(_DIR, f"{os.getpid()}.jsonl"), "a", encoding="utf-8")
            _fh.write(json.dumps({"t": _TEST, "k": kind, "p": val}) + "\n")
            _fh.flush()
        except Exception:  # noqa: BLE001
            pass

    def _mentions_repo(s):
        return any(r.rstrip(os.sep) in s for r in _roots)

    def _python_child_blind(argv, env):
        """True when a Python child will NOT load this recorder: an explicit env
        that drops the recorder variables or this directory, or -I / -E / -S."""
        if env is not None:
            def get(k):
                for ek, ev in env.items():
                    if os.fsdecode(ek) == k:
                        return os.fsdecode(ev)
                return None
            # Equal, not merely set: a child pointed at ANOTHER log or test
            # records there, and this test never sees what it read.
            if any(get(k) != os.environ.get(k) for k in _RECORDER_VARS):
                return True
            if _HERE not in (get("PYTHONPATH") or "").split(os.pathsep):
                return True
        args = [os.fsdecode(a) for a in (argv or [])[1:]]
        i = 0
        while i < len(args):
            a = args[i]
            if not a.startswith("-") or a in ("-c", "-m", "-"):
                break
            if a in ("-W", "-X"):
                i += 2
                continue
            if a[1:2] != "-" and set("IES") & set(a[1:]):
                return True
            i += 1
        return False

    def _child(exe, argv, cwd, env):
        prog = os.path.basename(os.fsdecode(exe or (argv[0] if argv else "")))
        if prog.startswith("python"):
            if _python_child_blind(argv, env):
                _emit("x", f"{prog} child that does not load the recorder")
            return
        # A non-Python child reads what it likes. It stays visible-safe only
        # when nothing points it at the repo: not its cwd, not an argument,
        # and, for a shell or a script, not an environment value either
        # (the gate exports QROOT, and a kipi shell script reads through it).
        if _rel(cwd if cwd is not None else os.getcwd()) is not None:
            _emit("x", f"{prog} runs with its cwd in the repo")
            return
        for a in (argv or [])[1:]:
            try:
                s = os.fsdecode(a)
            except Exception:  # noqa: BLE001
                continue
            if _mentions_repo(s):
                _emit("x", f"{prog} is given a repo path")
                return
        exe_rel = _rel(exe or (argv[0] if argv else "")) if os.sep in prog or exe else None
        if prog in _SHELLS or exe_rel is not None or prog.endswith((".sh", ".py")):
            e = env if env is not None else os.environ
            for k, v in e.items():
                if os.fsdecode(k) in _RECORDER_VARS:
                    continue
                if _mentions_repo(os.fsdecode(v)):
                    _emit("x", f"{prog} inherits a repo path in ${os.fsdecode(k)}")
                    return

    # TOP: the process the caller started, not one of its children. Set in
    # os.environ here so every child inherits the marker and knows it is not.
    _TOP = not os.environ.get("KIPI_READSET_CHILD")
    os.environ["KIPI_READSET_CHILD"] = "1"
    _test_dirs = set()
    _d = os.path.dirname(_TEST)
    while True:
        _test_dirs.add(_d or ".")
        if not _d:
            break
        _d = os.path.dirname(_d)
    _pytest_listed = set()
    _LIB = (os.sep + "pathlib" + os.sep, os.sep + "os.py", os.sep + "posixpath.py",
            os.sep + "genericpath.py", os.sep + "glob.py", os.sep + "fnmatch.py",
            os.sep + "shutil.py", os.sep + "pathlib.py")

    # Python 3.11+ freezes these stdlib modules, so their frames carry a
    # "<frozen ...>" name, not a path _LIB matches. Measured 2026-12-09:
    # pytest's pyvenv.cfg probe reported lister "<frozen genericpath>".
    _FROZEN_WALKERS = ("<frozen genericpath>", "<frozen posixpath>", "<frozen os>")

    def _lister():
        """The file of the first frame above the stdlib walkers that did the
        listing: the code that ASKED for it."""
        f = sys._getframe(1)
        while f is not None:
            fn = f.f_code.co_filename
            if (fn != __file__ and not fn.endswith(_LIB) and fn not in _FROZEN_WALKERS
                    and (os.sep + "pathlib" + os.sep) not in fn):
                return fn
            f = f.f_back
        return ""

    def _listing_is_input(rel):
        """Two listings are not inputs to the test, and counting them put the
        repo root in every pytest entry, which touches every PR (measured on
        test_work_item_age.py, 2026-12-08: '.', 'plugins', 'plugins/kipi-dsse'):
          * importlib.metadata walks each sys.path directory for *.dist-info
            and *.egg-info names. The repo tracks none.
          * the gate's own `pytest <file>` collects from the rootdir down to
            the file, listing each ancestor once, and keeps only the entry on
            the file's path. What else it acts on there is conftest.py (an
            escalator: change-size runs the full suite) and __init__.py and
            the ini candidates, which it stat()s, so they are recorded as s/m.
        The pytest skip holds only in the top process, only for an ancestor
        of this test, and only the FIRST time: a test that runs pytest itself
        lists that directory again, and that listing is recorded."""
        fn = _lister()
        if os.sep + "importlib" + os.sep + "metadata" in fn:
            return False
        if _TOP and (os.sep + "_pytest" + os.sep) in fn and rel in _test_dirs and rel not in _pytest_listed:
            _pytest_listed.add(rel)
            return False
        return True

    def _hook(event, args):
        try:
            if event == "open":
                rel = _rel(args[0])
                if rel is not None:
                    flags = args[2] if len(args) > 2 and isinstance(args[2], int) else 0
                    if flags & os.O_CREAT and not _exists(args[0]):
                        _emit("c", rel)
                    else:
                        _emit("f", rel)
            elif event == "os.mkdir":
                rel = _rel(args[0])
                if rel is not None and not _exists(args[0]):
                    _emit("c", rel)
            elif event in ("os.listdir", "os.scandir"):
                target = args[0] if args and args[0] is not None else "."
                if isinstance(target, int):
                    _emit("x", "directory listed by file descriptor")
                    return
                rel = _rel(target)
                if rel is None:
                    return
                if "importlib._bootstrap_external" in _lister():
                    # The import system lists a sys.path directory to find
                    # module NAMES. Only names this process imported can
                    # resolve differently, so this listing is kind i and the
                    # names are kind n (see readset_map.touches).
                    _emit("i", rel)
                elif _listing_is_input(rel):
                    _emit("d", rel)
            elif event == "import":
                for part in str(args[0]).split("."):
                    _emit("n", part)
            elif event == "subprocess.Popen":
                _child(args[0], args[1], args[2], args[3] if len(args) > 3 else None)
            elif event in ("os.posix_spawn", "os.exec", "os.spawn"):
                _child(args[0], args[1], None, args[2] if len(args) > 2 else None)
            elif event == "os.system":
                _emit("x", "os.system runs a shell")
            elif event == "sqlite3.connect":
                rel = _rel(args[0])
                if rel is not None:
                    _emit("f", rel)
        except Exception:  # noqa: BLE001
            pass

    _SIBLING_PROBES = ("pyvenv.cfg", "conda-meta/history", "__init__.py")

    def _pytest_sibling_probe(rel, is_dir):
        """True for what pytest stat()s while it walks the test's ancestor
        directories: each SIBLING directory itself, and its pyvenv.cfg,
        conda-meta/history (_in_venv) and __init__.py (package check). Same non-input as the ancestor listing
        that _listing_is_input drops. Recording these made 14 of 26 entries go
        stale whenever ANY file was added beside the test, while touches() said
        the addition did not reach the entry, so no PR run checked it and the
        full-suite nightly went red (PR #1070 review round 1, major).
        Only the top process and only frames inside _pytest: a test that
        stats the same path itself is still recorded."""
        if not _TOP:
            return False
        parts = rel.split("/")
        shapes = []
        if is_dir:
            shapes.append(len(parts) - 1)            # the sibling dir itself
        for tail in _SIBLING_PROBES:
            t = tail.split("/")
            if parts[-len(t):] == t and len(parts) > len(t):
                shapes.append(len(parts) - len(t) - 1)  # index of the sibling
        for i in shapes:
            sib = "/".join(parts[:i + 1])
            parent = "/".join(parts[:i]) or "."
            if parent in _test_dirs and sib not in _test_dirs:
                return (os.sep + "_pytest" + os.sep) in _lister()
        return False

    _RESOLVERS = ("_joinrealpath", "realpath", "resolve", "_resolve")

    def _stdlib_frame(fn):
        return (fn.endswith(_LIB) or fn in _FROZEN_WALKERS
                or (os.sep + "pathlib" + os.sep) in fn)

    def _resolving():
        """True when a STDLIB path-resolution routine is on the stack: the stat
        is the resolver walking a path's components, not a question asked of
        the directory. The frame's FILE must be the stdlib's, not only its name:
        a repo helper called `resolve` or `realpath` that runs isdir() is a real
        listing, and matching by name alone turned it into an exact-match file
        (PR #1070 round 3, minor)."""
        f = sys._getframe(2)
        for _ in range(8):
            if f is None:
                break
            if f.f_code.co_name in _RESOLVERS and _stdlib_frame(f.f_code.co_filename):
                return True
            f = f.f_back
        return False

    def _wrap(real):
        def stat(path, *a, **kw):
            if getattr(_tl, "busy", False):
                return real(path, *a, **kw)
            rel = None
            try:
                if kw.get("dir_fd") is not None:
                    _emit("x", "stat relative to a directory descriptor")
                else:
                    rel = _rel(path)
            except Exception:  # noqa: BLE001
                pass
            try:
                out = real(path, *a, **kw)
            except OSError:
                if rel is not None and not _pytest_sibling_probe(rel, False):
                    _emit("m", rel)
                raise
            if rel is not None:
                is_dir = _stat_mod.S_ISDIR(out.st_mode)
                if _pytest_sibling_probe(rel, is_dir):
                    pass
                elif is_dir and rel not in _test_dirs and not _resolving():
                    # (Path.resolve and os.path.realpath lstat every component
                    # of a path the test opens. That is not an existence
                    # check, and recording it as a listing kept 8 of 24
                    # scanners on every edit under scripts/, because
                    # `Path(__file__).resolve()` stats scripts/. Measured
                    # 2026-12-09.)
                    # An existing directory's existence changes when its last
                    # tracked file is added or removed, a change `s` (exact
                    # match) never sees. Record it as a listing: any path at or
                    # under it touches. The test's own ancestors cannot vanish
                    # while the test file exists, so they stay `s` (PR #1070
                    # review round 2, minor).
                    _emit("d", rel)
                else:
                    _emit("s", rel)
            return out
        stat.__wrapped__ = real
        return stat

    os.stat = _wrap(_real_stat)
    os.lstat = _wrap(_real_lstat)
    sys.addaudithook(_hook)
