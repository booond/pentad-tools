"""Structured local decoder regression and actual native test fixtures."""

import base64
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock

# Import dispatcher first: the inherited engine modules share its sibling path.
from pentad_tools.engine import pentad_file_tool
from pentad_tools.engine.pentad_tool_core import ToolError, run
from pentad_tools.engine.pentad_tool_barcode import (
    parse_zbar_xml,
    verify_raw,
    public_code,
    decode_image,
    MAX_CODE_BYTES,
    MAX_XML_BYTES,
)
from pentad_tools.cli import runner_argv


def xml(symbols):
    return (
        b'<barcodes xmlns="urn:test"><source><index>'
        + b"".join(symbols)
        + b"</index></source></barcodes>"
    )


def symbol(text, kind=b"QR-Code", bounds=b"+3,+5 +8,+5 +8,+9 +3,+9", encoded=False):
    payload = (
        (
            b'<data format="base64" length="'
            + str(len(text)).encode()
            + b'"><![CDATA['
            + base64.b64encode(text)
            + b"]]></data>"
        )
        if encoded
        else b"<data><![CDATA[" + text + b"]]></data>"
    )
    return (
        b'<symbol type="'
        + kind
        + b'"><polygon points="'
        + bounds
        + b'"/>'
        + payload
        + b"</symbol>"
    )


class ParserTests(unittest.TestCase):
    def test_exact_whitespace_entities_cr_and_bounds(self):
        data = b"  A\r\nB\rC\n\t<!DOCTYPE harmless> & example  "
        records = parse_zbar_xml(
            xml([symbol(data), symbol(b"12345", kind=b"CODE-128", bounds=b"garbage")])
        )
        self.assertEqual(records[0]["data"], data)
        self.assertEqual(records[0]["bounds"], [3, 5, 8, 9])
        self.assertEqual(records[1]["type"], "CODE-128")
        self.assertIsNone(records[1]["bounds"])
        self.assertEqual(public_code(records[0], 0)["text"], data.decode())

    def test_raw_recovery_uses_byte_lengths_not_line_split(self):
        # Simulates signed-byte base64 corruption: XML length still describes original bytes.
        original = "Привіт 🌍\nnext".encode()
        corrupt = b"\xff" * len(original)
        plain = b"  ASCII\nwith newline  "
        records = parse_zbar_xml(xml([symbol(corrupt, encoded=True), symbol(plain)]))
        verified = verify_raw(records, original + b"\n" + plain + b"\n")
        self.assertEqual(verified[0]["data"], original)
        self.assertIsNone(
            verified[0]["bounds"]
        )  # no unverified association across scans
        self.assertEqual(verified[1]["bounds"], [3, 5, 8, 9])
        for malformed in (
            original + b"\n" + plain,
            original + b"\n" + b"X" * len(plain) + b"\n",
            original + b"\n" + plain + b"\nextra",
        ):
            with self.assertRaises(ToolError):
                verify_raw(records, malformed)
        self.assertEqual(
            verify_raw(records[:1], original + b"\n")[0]["bounds"], [3, 5, 8, 9]
        )

    def test_binary_is_not_silently_replaced(self):
        record = parse_zbar_xml(xml([symbol(b"\x00\xff\x80", encoded=True)]))[0]
        result = public_code(record, 0)
        self.assertIsNone(result["text"])
        self.assertEqual(base64.b64decode(result["dataBase64"]), b"\x00\xff\x80")

    def test_malformed_and_bounds_limits(self):
        for raw in (
            b'<!DOCTYPE barcodes [<!ENTITY x "no">]><barcodes/>',
            b"<bad/>",
            b"x" * (MAX_XML_BYTES + 1),
            xml([symbol(b"X" * (MAX_CODE_BYTES + 1))]),
            xml([symbol(b"x")] * 65),
            xml([symbol(b"x", encoded=True).replace(b'length="1"', b'length="99"')]),
        ):
            with self.subTest(length=len(raw)), self.assertRaises(ToolError):
                parse_zbar_xml(raw)

    def test_one_scan_plain_and_only_verified_retry_for_base64(self):
        plain = xml([symbol(b"line\nline")])
        runner = Mock(return_value=(0, plain, b""))
        result = decode_image("in.png", "/fixture", True, runner)
        self.assertEqual(result[0]["data"], b"line\nline")
        self.assertEqual(runner.call_count, 1)
        self.assertEqual(
            runner.call_args.args[0],
            [
                "zbarimg",
                "--quiet",
                "--nodbus",
                "--set",
                "qrcode.binary=1",
                "--set",
                "*.enable=0",
                "--set",
                "qrcode.enable=1",
                "--xml",
                "in.png",
            ],
        )
        self.assertEqual(runner.call_args.kwargs["max_output"], MAX_XML_BYTES)
        raw = b"hello]]>test"
        runner = Mock(
            side_effect=[
                (0, xml([symbol(raw, encoded=True)]), b""),
                (0, raw + b"\n", b""),
            ]
        )
        self.assertEqual(
            decode_image("in.png", "/fixture", runner=runner)[0]["data"], raw
        )
        self.assertEqual(runner.call_count, 2)
        self.assertEqual(runner.call_args.args[0][-2:], ["--raw", "in.png"])
        runner = Mock(side_effect=ToolError("sensitive raw code", reason="io"))
        with self.assertRaisesRegex(ToolError, "not return a valid result") as ctx:
            decode_image("in.png", "/fixture", runner=runner)
        self.assertNotIn("sensitive", str(ctx.exception))

    def test_native_stdout_and_stderr_limits_and_followup(self):
        for fd in ("stdout", "stderr"):
            with (
                self.subTest(fd=fd),
                self.assertRaisesRegex(ToolError, "output is too large"),
            ):
                run(
                    [sys.executable, "-c", f'import sys; sys.{fd}.write("x"*4096)'],
                    None,
                    5,
                    max_output=1024,
                )
        _, out, err = run(
            [sys.executable, "-c", 'print("ok")'], None, 5, max_output=1024
        )
        self.assertEqual(out, b"ok\n")
        self.assertEqual(err, b"")


@unittest.skipUnless(
    shutil.which("qrencode") and shutil.which("zbarimg"), "Optional native QR tools"
)
class NativeTests(unittest.TestCase):
    def call(self, paths, qr_only=True):
        request = dict(
            operation="image.barcode",
            inputs=[p.as_uri() for p in paths],
            options=dict(qrOnly=qr_only),
        )
        result = subprocess.run(
            runner_argv(),
            input=json.dumps(request).encode(),
            capture_output=True,
            timeout=20,
            check=True,
        )
        self.assertFalse(result.stderr)
        return json.loads(result.stdout)

    def test_exact_native_text_unicode_whitespace_cr_cdata_and_binary(self):
        values = [
            "  leading\nline\t尾  ",
            "A\r\nB\rC",
            "A]]>B",
            "  ",
            "Привіт 🌍",
            "https://example.test/a?x=1&y=2",
        ]
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            paths = []
            for i, text in enumerate(values):
                path = root / f"QR {i}.png"
                subprocess.run(
                    ["qrencode", "-s", "5", "-o", str(path)],
                    input=text.encode(),
                    check=True,
                    timeout=5,
                )
                paths.append(path)
            before = {p: p.read_bytes() for p in paths}
            result = self.call(paths)
            self.assertEqual(result["summary"], "6 codes found")
            self.assertEqual(result["text"], "\n".join(values))
            self.assertEqual([x["text"] for x in result["codes"]], values)
            self.assertTrue(all(x["bounds"] for x in result["codes"]))
            self.assertEqual([x["inputIndex"] for x in result["codes"]], list(range(6)))
            self.assertEqual(result["outputs"], [])
            self.assertEqual({p: p.read_bytes() for p in paths}, before)
            binary = root / "binary.png"
            raw = bytes((0, 255, 128, 65, 10, 66))
            subprocess.run(
                ["qrencode", "-8", "-s", "5", "-o", str(binary)],
                input=raw,
                check=True,
                timeout=5,
            )
            decoded = self.call([binary])
            self.assertEqual(decoded["text"], "")
            self.assertIsNone(decoded["codes"][0]["text"])
            self.assertEqual(base64.b64decode(decoded["codes"][0]["dataBase64"]), raw)

    @unittest.skipUnless(shutil.which("magick"), "Requires ImageMagick montage")
    def test_multi_symbol_same_image_and_blank(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            texts = ["Привіт 🌍\nline", "  ASCII\nline  ", "A]]>B"]
            codes = []
            for i, text in enumerate(texts):
                p = root / f"{i}.png"
                subprocess.run(
                    ["qrencode", "-s", "6", "-o", str(p)],
                    input=text.encode(),
                    check=True,
                    timeout=5,
                )
                codes.append(p)
            collage = root / "multi.png"
            subprocess.run(
                [
                    "magick",
                    "montage",
                    *[str(p) for p in codes],
                    "-tile",
                    "3x1",
                    "-geometry",
                    "180x180+24+24",
                    "-background",
                    "white",
                    str(collage),
                ],
                check=True,
                timeout=10,
            )
            result = self.call([collage])
            self.assertEqual({x["text"] for x in result["codes"]}, set(texts))
            self.assertEqual(result["summary"], "3 codes found")
            self.assertEqual(result["outputs"], [])
            blank = root / "blank.png"
            subprocess.run(
                ["magick", "-size", "200x200", "xc:white", str(blank)],
                check=True,
                timeout=5,
            )
            result = self.call([blank])
            self.assertEqual(result["codes"], [])
            self.assertEqual(result["summary"], "No QR code or barcode found")
