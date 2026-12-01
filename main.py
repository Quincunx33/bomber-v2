import importlib.util
import os
import sys
from pathlib import Path


def _run_web_server(argv: list[str]) -> None:
    web_path = Path(__file__).resolve().parent / "web-limbo.py"
    spec = importlib.util.spec_from_file_location("web_limbo", str(web_path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load web server module at {web_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    orig_argv = sys.argv
    try:
        has_host = any(a == "--host" or a.startswith("--host=") for a in argv)
        has_port = any(a == "--port" or a.startswith("--port=") for a in argv)
        forwarded = [str(web_path), *argv]
        if not has_host:
            forwarded.extend(["--host", os.environ.get("HOST", "0.0.0.0")])
        if not has_port:
            forwarded.extend(["--port", os.environ.get("PORT", "3000")])
        sys.argv = forwarded
        module.main()
    finally:
        sys.argv = orig_argv


def main() -> None:
    args = sys.argv[1:]
    web_path = Path(__file__).resolve().parent / "web-limbo.py"
    if "--cli" in args or not web_path.exists():
        from bomber.menu import main_entry

        main_entry()
        return
    _run_web_server([a for a in args if a != "--web"])


if __name__ == "__main__":
    main()

