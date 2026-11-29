
import os, sys, types, asyncio, subprocess, threading, queue, runpy

def install(ctx):
    root = os.environ.get("OZON_ROOT", ".")
    # заглушки Windows-модулей
    for name in ("win32print", "win32api", "win32con", "win32gui", "pythoncom", "pywintypes"):
        m = types.ModuleType(name)
        m.__getattr__ = lambda n: (lambda *a, **k: None)
        sys.modules.setdefault(name, m)
    # мобильный рендер этикеток вместо WinAPI
    import label_mobile
    sys.modules["label_render"] = label_mobile
    lpw = types.ModuleType("label_print_win")
    for fn in ("c128", "_txt", "_fit"):
        setattr(lpw, fn, lambda *a, **k: None)
    lpw.W_MM, lpw.H_MM = 43.0, 25.0
    sys.modules["label_print_win"] = lpw
    sys.modules["label_print"] = types.ModuleType("label_print")
    # перехват asyncio.create_subprocess_exec -> запуск скриптов в потоке
    class FakeProc:
        def __init__(self, script, args, cwd):
            self.pid = 1
            self.returncode = None
            self._q = queue.Queue()
            self.stdout = self
            self._cwd = cwd
            self._script = script
            self._args = args
            self._t = threading.Thread(target=self._run, daemon=True)
            self._t.start()
        def _run(self):
            import io, contextlib
            buf = io.StringIO()
            old_argv, old_cwd = sys.argv, os.getcwd()
            try:
                os.chdir(self._cwd or root)
                sys.argv = [self._script] + list(self._args)
                with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                    try:
                        runpy.run_path(self._script, run_name="__main__")
                        self.returncode = 0
                    except SystemExit as e:
                        self.returncode = int(e.code or 0)
                    except Exception:
                        import traceback; traceback.print_exc()
                        self.returncode = 1
            finally:
                sys.argv, _ = old_argv, None
                os.chdir(old_cwd)
                for line in buf.getvalue().splitlines():
                    self._q.put(line.encode("utf-8") + b"\n")
                self._q.put(b"")
        async def readline(self):
            while True:
                try:
                    return self._q.get_nowait()
                except queue.Empty:
                    await asyncio.sleep(0.1)
        async def wait(self):
            while self.returncode is None:
                await asyncio.sleep(0.1)
            return self.returncode
        def kill(self):
            self.returncode = self.returncode or 1
    async def fake_exec(prog, *args, **kw):
        script = args[1] if args and args[0] == "-u" else (args[0] if args else "")
        rest = args[2:] if args and args[0] == "-u" else args[1:]
        return FakeProc(script, rest, kw.get("cwd"))
    asyncio.create_subprocess_exec = fake_exec
    # перехват Windows-команд subprocess
    real_run = subprocess.run
    def fake_run(cmd, *a, **k):
        c = cmd if isinstance(cmd, str) else " ".join(map(str, cmd))
        if any(x in c.lower() for x in ("schtasks", "explorer", "taskkill")):
            return subprocess.CompletedProcess(cmd, 1, "", "")
        return real_run(cmd, *a, **k)
    subprocess.run = fake_run
