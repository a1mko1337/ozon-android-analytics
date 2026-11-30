import os, sys, runpy, traceback
def start(root, ctx):
    os.environ["OZON_ROOT"] = root
    for sub in ("ozon_data", "labels", "reports"):
        try:
            os.makedirs(os.path.join(root, sub), exist_ok=True)
        except Exception:
            pass
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import mobile_compat
    mobile_compat.install(ctx)
    try:
        runpy.run_module("main_web", run_name="__main__", alter_sys=True)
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
