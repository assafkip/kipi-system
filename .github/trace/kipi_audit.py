"""Loaded by a .pth: logs directory listings Python code asks for, never the import system's own."""
import os, sys
_busy = [False]
def _hook(ev, args):
    if ev not in ("os.listdir", "os.scandir") or _busy[0]:
        return
    f = sys._getframe(1)
    if "importlib" in f.f_code.co_filename:
        return
    _busy[0] = True
    try:
        p = os.path.abspath(os.fsdecode(args[0]) if args[0] is not None else ".") if not isinstance(args[0], int) else "fd"
        fd = os.open("/tmp/pylist.log", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o666)
        os.write(fd, (p + "\n").encode()); os.close(fd)
    except Exception:
        pass
    finally:
        _busy[0] = False
sys.addaudithook(_hook)
