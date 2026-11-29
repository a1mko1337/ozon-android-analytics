
import os, sys, threading, runpy, traceback
def start(root, ctx):
    os.environ["OZON_ROOT"] = root
    os.environ["OZON_CTX"] = "1"
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import mobile_compat
    mobile_compat.install(ctx)
    try:
        runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "main_web.py"), run_name="__main__")
    except SystemExit:
        pass
    except Exception:
        err = traceback.format_exc()
        try:
            from com.ozonanalytics.app import DownloadsBridge
            DownloadsBridge.save(ctx, "log.txt", err.encode("utf-8"))
        except Exception:
            pass
        raise
