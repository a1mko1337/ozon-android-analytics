import os, sys, runpy, traceback, base64
def start(root, ctx):
    os.environ["OZON_ROOT"] = root
    for sub in ("ozon_data", "labels", "reports"):
        try:
            os.makedirs(os.path.join(root, sub), exist_ok=True)
        except Exception:
            pass
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, here)
    import web_assets
    for name, b64 in web_assets.FILES.items():
        data = base64.b64decode(b64)
        targets = [os.path.join(here, name)]
        if name.endswith(".js"):
            targets.append(os.path.join(root, name))
        for t in targets:
            try:
                with open(t, "wb") as f:
                    f.write(data)
            except Exception:
                pass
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
