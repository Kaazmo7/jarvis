import sys

if __name__ == "__main__":
    if sys.argv[1:2] == ["--radicale"]:
        import runpy

        sys.argv.pop(1)
        runpy.run_module("radicale", run_name="__main__", alter_sys=True)
        raise SystemExit(0)

    # Milestone AT — with --supervise this same entry point becomes the process
    # supervisor (which relaunches this exe, no args, as the backend worker). The
    # heavy app is imported only on the default branch, so the supervisor stays
    # lightweight. Default (no args) is unchanged: a plain localhost-only backend.
    if "--supervise" in sys.argv:
        import supervisor
        raise SystemExit(supervisor.main(["watch"]))

    import uvicorn
    from config import get_settings
    from main import app

    # localhost-only, permanently — the cloudflared tunnel is the sole ingress.
    uvicorn.run(app, host="127.0.0.1", port=get_settings().app_port)
