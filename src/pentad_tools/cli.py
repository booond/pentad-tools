"""Shell-neutral launch and discovery. Import Qt only for a GUI user."""

import argparse
import json
import os
import sys
from pathlib import Path
from .catalog import PROTOCOL, TOOLS
from . import __version__


def runner_argv():
    return [
        sys.executable,
        "-I",
        str(Path(__file__).with_name("runner.py")),
        "--protocol",
        str(PROTOCOL),
    ]


def main(argv=None):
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
    args = parser.parse_args(argv)
    if args.command == "list":
        print(
            json.dumps(
                {
                    "protocol": PROTOCOL,
                    "operations": [
                        {
                            "id": x.id,
                            "label": x.label,
                            "minimum": x.minimum,
                            "maximum": x.maximum,
                            "requires": x.requires,
                            "missing": x.missing(),
                            "options": ({x.option: x.choices} if x.option else {}),
                            "optionFields": [field.describe() for field in x.fields],
                            "readOnly": x.read_only,
                            "gui": x.gui,
                            "extensions": x.extensions,
                        }
                        for x in TOOLS.values()
                    ],
                }
            )
        )
        return 0
    if args.command == "run":
        cmd = runner_argv()
        cmd[-1] = str(args.protocol)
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
