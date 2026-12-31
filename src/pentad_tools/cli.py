"""Shell-neutral launch and discovery. Import Qt only for a GUI user."""

import os
import sys
from . import __version__


def runner_argv(protocol=None):
    # The explicit CLI protocol is validated by the isolated runner. Defer the
    # registry import to discovery or callers asking for the default version.
    if protocol is None:
        from .catalog import PROTOCOL

        protocol = PROTOCOL
    return [
        sys.executable,
        "-I",
        os.path.join(os.path.dirname(__file__), "runner.py"),
        "--protocol",
        str(protocol),
    ]


def qr_argv():
    return [sys.executable, "-I", os.path.join(os.path.dirname(__file__), "engine", "pentad_qr.py"),
            "--protocol", "1"]


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(
        prog="pentad-tools", description="Local file tools for Linux"
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command")
    ui = sub.add_parser("gui", help="Open the desktop application")
    ui.add_argument("files", nargs="*")
    sub.add_parser(
        "list", help="Print the v1 operations and runtime availability as JSON"
    )
    job = sub.add_parser("run", help="Read one file.run payload from stdin")
    job.add_argument("--protocol", type=int, required=True)
    qr = sub.add_parser("qr", help="Render or save a local QR code from stdin")
    qr.add_argument("--protocol", type=int, required=True)
    args = parser.parse_args(argv)
    if args.command == "list":
        import json
        from .catalog import discovery

        print(json.dumps(discovery()))
        return 0
    if args.command == "qr":
        from .engine.pentad_qr import main as qr_main

        return qr_main(["--protocol", str(args.protocol)])
    if args.command == "run":
        cmd = runner_argv(args.protocol)
        os.execv(cmd[0], cmd)
    try:
        from .gui import launch
    except ModuleNotFoundError as e:
        if e.name != "PySide6":
            raise
        print(
            "Desktop UI requires PySide6 (install pentad-tools[gui]). The CLI works without Qt.",
            file=sys.stderr,
        )
        return 2
    return launch(getattr(args, "files", []))
