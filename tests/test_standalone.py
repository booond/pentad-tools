import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
import zlib

from pentad_tools.cli import runner_argv
from pentad_tools.catalog import TOOLS


def png_bytes(width=4, height=3):
    def part(tag, data):
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data))
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + part(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + part(b"IDAT", zlib.compress((b"\0" + b"\x21\x64\x90" * width) * height))
        + part(b"IEND", b"")
    )


def pdf_bytes(word):
    stream = f"BT /F1 14 Tf 50 100 Td ({word}) Tj ET".encode()
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Count 1/Kids[3 0 R]>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 150]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
        f"<</Length {len(stream)}>>\nstream\n".encode() + stream + b"\nendstream",
    ]
    data = b"%PDF-1.4\n"
    offsets = [0]
    for i, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    pos = len(data)
    data += b"xref\n0 6\n0000000000 65535 f \n"
    for off in offsets[1:]:
        data += f"{off:010d} 00000 n \n".encode()
    return data + f"trailer\n<</Size 6/Root 1 0 R>>\nstartxref\n{pos}\n%%EOF\n".encode()


class Contract(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("PENTAD_", "HYPRLAND", "SWAY", "NIRI", "QT_", "QML"))
            and k not in ("DISPLAY", "WAYLAND_DISPLAY", "XDG_CURRENT_DESKTOP")
        }
        for k in (
            "HOME",
            "XDG_CONFIG_HOME",
            "XDG_CACHE_HOME",
            "XDG_DATA_HOME",
            "XDG_RUNTIME_DIR",
        ):
            p = self.root / k
            p.mkdir(mode=0o700)
            self.env[k] = str(p)

    def run_raw(self, raw, ver="1"):
        cmd = runner_argv()
        cmd[-1] = ver
        cp = subprocess.run(
            cmd, input=raw, cwd=self.root, env=self.env, capture_output=True, timeout=60
        )
        self.assertEqual(cp.stderr, b"")
        self.assertEqual(len(cp.stdout.splitlines()), 1)
        result = json.loads(cp.stdout)
        self.assertEqual(cp.returncode, 0 if result["ok"] else 1)
        return result

    def job(self, op, files, **opts):
        return self.run_raw(
            json.dumps(
                dict(operation=op, inputs=[p.as_uri() for p in files], options=opts)
            ).encode()
        )

    def test_bad_request_no_side_effect(self):
        for raw in [
            b"{}",
            b"{not JSON",
            b"[]",
            b"x" * (1024 * 1024 + 1),
            b'{"operation":"image.convert","inputs":["https://example.invalid/a.png"]}',
            b'{"operation":"text.translate","inputs":[]}',
        ]:
            with self.subTest(case=raw[:45]):
                self.assertFalse(self.run_raw(raw)["ok"])
        self.assertFalse(self.run_raw(b"{}", "2")["ok"])
        self.assertListEqual(list(self.root.glob(".pentad-tool-*")), [])

    def test_discovery_no_gui_or_desktop(self):
        cmd = [sys.executable, "-m", "pentad_tools", "list"]
        cp = subprocess.run(cmd, capture_output=True, check=True, env=self.env)
        data = json.loads(cp.stdout)
        self.assertEqual(data["protocol"], 1)
        self.assertSetEqual(set(TOOLS), {s["id"] for s in data["operations"]})

    def test_exact_unicode_paths_and_checksum(self):
        src = self.root / "зразок #1%.bin"
        src.write_bytes(b"abc")
        r = self.job("checksum", [src])
        self.assertTrue(r["ok"], r)
        self.assertIn(hashlib.sha256(b"abc").hexdigest(), r["text"])
        self.assertFalse(self.job("checksum", [src], algorithm="bad")["ok"])
        self.assertEqual(src.read_bytes(), b"abc")
        self.assertFalse(any(self.root.glob(".pentad-tool-*")))

    @unittest.skipUnless(shutil.which("magick"), "Requires ImageMagick 7")
    def test_image_convert_resize_rotate_and_collision(self):
        src = self.root / "photo.png"
        initial = png_bytes(10, 4)
        src.write_bytes(initial)
        occupied = self.root / "photo.jpg"
        occupied.write_bytes(b"keep")
        r = self.job("image.convert", [src], format="jpg")
        self.assertTrue(r["ok"], r)
        jpeg = self.root / r["outputs"][0]["name"]
        self.assertNotEqual(jpeg, occupied)
        self.assertTrue(jpeg.read_bytes().startswith(b"\xff\xd8"))
        self.assertEqual(occupied.read_bytes(), b"keep")
        for op, opts, size in [
            ("image.resize", {"size": "50%"}, (5, 2)),
            ("image.rotate", {"transform": "90"}, (4, 10)),
        ]:
            r = self.job(op, [src], **opts)
            self.assertTrue(r["ok"], r)
            out = self.root / r["outputs"][0]["name"]
            self.assertEqual(struct.unpack(">II", out.read_bytes()[16:24]), size)
        self.assertEqual(src.read_bytes(), initial)
        self.assertFalse(any(self.root.glob(".pentad-tool-*")))

    @unittest.skipUnless(
        shutil.which("tesseract") and shutil.which("magick"),
        "Requires installed OCR and image fixture producer",
    )
    def test_reads_real_text_for_capture_without_creating_export(self):
        src = self.root / "words.png"
        subprocess.run(
            [
                "magick",
                "-size",
                "700x160",
                "xc:white",
                "-font",
                "DejaVu-Sans",
                "-pointsize",
                "56",
                "-fill",
                "black",
                "-gravity",
                "center",
                "-annotate",
                "0",
                "DESKTOP TOOLS",
                str(src),
            ],
            check=True,
        )
        r = self.job("image.ocr", [src])
        self.assertTrue(r["ok"], r)
        self.assertIn("DESKTOP TOOLS", r["text"].upper())
        self.assertEqual(r.get("outputs"), [])

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe"),
        "Requires ffmpeg and ffprobe",
    )
    def test_media_exports(self):
        src = self.root / "test.mkv"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=red:s=64x64:r=5:d=0.4",
                "-c:v",
                "ffv1",
                str(src),
            ],
            check=True,
        )
        r = self.job("media.gif", [src])
        self.assertTrue(r["ok"], r)
        self.assertTrue(
            (self.root / r["outputs"][0]["name"]).read_bytes().startswith(b"GIF8")
        )
        snd = self.root / "silence.wav"
        with wave.open(str(snd), "wb") as f:
            f.setparams((1, 2, 8000, 0, "NONE", ""))
            f.writeframes(bytes(3200))
        r = self.job("media.audio", [snd], format="flac")
        self.assertTrue(r["ok"], r)
        self.assertTrue(
            (self.root / r["outputs"][0]["name"]).read_bytes().startswith(b"fLaC")
        )

    @unittest.skipUnless(
        shutil.which("qpdf") and shutil.which("pdftotext"), "Requires qpdf and Poppler"
    )
    def test_pdf_order_and_text(self):
        first = self.root / "A.pdf"
        first.write_bytes(pdf_bytes("ONE"))
        second = self.root / "B.pdf"
        second.write_bytes(pdf_bytes("TWO"))
        r = self.job("pdf.merge", [second, first])
        self.assertTrue(r["ok"], r)
        merged = self.root / r["outputs"][0]["name"]
        count = subprocess.check_output(["qpdf", "--show-npages", str(merged)]).strip()
        self.assertEqual(count, b"2")
        r = self.job("pdf.text", [merged])
        self.assertTrue(r["ok"], r)
        self.assertLess(r["text"].index("TWO"), r["text"].index("ONE"))

    def test_expanded_catalog_matches_real_engine_counts_and_option_contract(self):
        from pentad_tools.engine.pentad_file_tool import OPERATIONS
        from pentad_tools.runner import validate

        added = {
            "image.strip",
            "image.compress",
            "image.pdf",
            "image.barcode",
            "pdf.compress",
            "pdf.split",
            "pdf.rotate",
            "pdf.images",
        }
        self.assertTrue(added <= set(TOOLS))
        self.assertEqual(len(TOOLS), 17)
        for op, spec in TOOLS.items():
            with self.subTest(op=op):
                _, engine_min, engine_max = OPERATIONS[op]
                self.assertGreaterEqual(spec.minimum, engine_min)
                self.assertLessEqual(spec.maximum, engine_max)
                inputs = ["file:///fixture"] * spec.minimum
                valid = validate(dict(operation=op, inputs=inputs, options={}))
                if spec.option:
                    self.assertEqual(valid["options"], {spec.option: spec.choices[0]})
                with self.assertRaises(ValueError):
                    validate(
                        dict(
                            operation=op, inputs=inputs, options={"not_an_option": "x"}
                        )
                    )
        self.assertTrue(TOOLS["image.barcode"].read_only)
        self.assertTrue(TOOLS["image.ocr"].read_only)
        self.assertFalse(TOOLS["image.strip"].read_only)
        self.assertEqual(TOOLS["image.compress"].choices[0], "75")
        self.assertEqual(TOOLS["pdf.compress"].choices[0], "ebook")

    @unittest.skipUnless(
        shutil.which("qrencode") and shutil.which("zbarimg"),
        "Requires native QR encoder and reader",
    )
    def test_barcode_real_qr_and_no_output(self):
        first = self.root / "зразок QR.png"
        second = self.root / "QR2.png"
        for p, text in [
            (first, "https://example.com/qr-style"),
            (second, "Привіт Пентад"),
        ]:
            subprocess.run(
                ["qrencode", "-o", str(p), "-s", "8"],
                input=text.encode(),
                check=True,
                env=self.env,
            )
        before = [p.read_bytes() for p in (first, second)]
        result = self.job("image.barcode", [first, second])
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["text"].splitlines(),
            ["https://example.com/qr-style", "Привіт Пентад"],
        )
        self.assertEqual(result["outputs"], [])
        self.assertEqual(before, [p.read_bytes() for p in (first, second)])
        self.assertFalse(self.job("image.barcode", [first], unknown="x")["ok"])
        blank = self.root / "blank.png"
        blank.write_bytes(png_bytes(100, 100))
        result = self.job("image.barcode", [blank])
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["text"], "")
        self.assertEqual(result["outputs"], [])

    @unittest.skipUnless(shutil.which("magick"), "Requires ImageMagick 7")
    def test_image_metadata_and_compression_preserve_originals(self):
        src = self.root / "metadata.png"
        subprocess.run(
            [
                "magick",
                "-size",
                "100x100",
                "xc:blue",
                "-set",
                "comment",
                "synthetic-private-fixture",
                "-define",
                "png:compression-level=0",
                str(src),
            ],
            check=True,
            env=self.env,
        )
        before = src.read_bytes()
        self.assertIn(b"synthetic-private-fixture", before)
        r = self.job("image.strip", [src])
        self.assertTrue(r["ok"], r)
        out = self.root / r["outputs"][0]["name"]
        self.assertNotIn(b"synthetic-private-fixture", out.read_bytes())
        self.assertEqual(src.read_bytes(), before)
        r = self.job("image.compress", [src], quality="75")
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["outputs"], r)
        small = self.root / r["outputs"][0]["name"]
        self.assertLess(small.stat().st_size, len(before))
        self.assertEqual(src.read_bytes(), before)
        r = self.job("image.compress", [small])
        self.assertTrue(r["ok"], r)
        for item in r["outputs"]:
            self.assertLess(
                (self.root / item["name"]).stat().st_size, small.stat().st_size
            )
        self.assertEqual(src.read_bytes(), before)

    @unittest.skipUnless(
        shutil.which("magick") and shutil.which("qpdf"),
        "Requires ImageMagick and qpdf fixture inspection",
    )
    def test_images_to_pdf_preserves_input_order_and_count(self):
        a = self.root / "first.png"
        b = self.root / "second.png"
        a.write_bytes(png_bytes(13, 9))
        b.write_bytes(png_bytes(21, 7))
        before = [a.read_bytes(), b.read_bytes()]
        result = self.job("image.pdf", [a, b])
        # ImageMagick policy may deliberately disable PDF writing. A refusal must publish nothing.
        if not result["ok"]:
            self.assertRegex(
                result["reason"].lower(),
                r"policy|not authorized|no encode delegate|not allowed",
            )
            self.assertEqual([a.read_bytes(), b.read_bytes()], before)
            self.assertFalse(any(self.root.glob("*.pdf")))
            return
        out = self.root / result["outputs"][0]["name"]
        self.assertEqual(
            subprocess.check_output(
                ["qpdf", "--show-npages", str(out)], env=self.env
            ).strip(),
            b"2",
        )
        self.assertEqual([a.read_bytes(), b.read_bytes()], before)

    @unittest.skipUnless(shutil.which("qpdf"), "Requires qpdf")
    def test_pdf_split_and_all_page_rotation(self):
        a = self.root / "first.pdf"
        b = self.root / "second.pdf"
        a.write_bytes(pdf_bytes("FIRST"))
        b.write_bytes(pdf_bytes("SECOND"))
        combined = self.job("pdf.merge", [a, b])
        self.assertTrue(combined["ok"], combined)
        merged = self.root / combined["outputs"][0]["name"]
        original = merged.read_bytes()
        split = self.job("pdf.split", [merged], every="1")
        self.assertTrue(split["ok"], split)
        folder = self.root / split["outputs"][0]["name"]
        parts = sorted(folder.glob("*.pdf"))
        self.assertEqual(len(parts), 2)
        for part in parts:
            self.assertEqual(
                subprocess.check_output(
                    ["qpdf", "--show-npages", str(part)], env=self.env
                ).strip(),
                b"1",
            )
        turned = self.job("pdf.rotate", [merged], angle="90")
        self.assertTrue(turned["ok"], turned)
        rotated = self.root / turned["outputs"][0]["name"]
        structure = json.loads(
            subprocess.check_output(["qpdf", "--json", str(rotated)], env=self.env)
        )
        pages = structure["pages"]
        objects = structure["qpdf"][1]
        self.assertEqual(len(pages), 2)
        for page in pages:
            self.assertEqual(objects["obj:" + page["object"]]["value"]["/Rotate"], 90)
        self.assertEqual(merged.read_bytes(), original)
        self.assertFalse(self.job("pdf.rotate", [merged], angle="90", pages="1")["ok"])

    @unittest.skipUnless(
        shutil.which("qpdf") and shutil.which("gs"), "Requires qpdf and Ghostscript"
    )
    def test_pdf_compression_only_publishes_smaller(self):
        a = self.root / "uncompressed.pdf"
        a.write_bytes(pdf_bytes("FIXTURE") + b"\n" + b"% padding\n" * 5000)
        before = a.read_bytes()
        result = self.job("pdf.compress", [a], level="ebook")
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["outputs"], result)
        p = self.root / result["outputs"][0]["name"]
        self.assertLess(p.stat().st_size, len(before))
        self.assertEqual(
            subprocess.check_output(
                ["qpdf", "--show-npages", str(p)], env=self.env
            ).strip(),
            b"1",
        )
        self.assertEqual(a.read_bytes(), before)

    @unittest.skipUnless(
        shutil.which("qpdf") and shutil.which("pdftoppm"), "Requires qpdf and Poppler"
    )
    def test_pdf_render_fixed_150dpi(self):
        src = self.root / "source.pdf"
        src.write_bytes(pdf_bytes("PAGE"))
        before = src.read_bytes()
        result = self.job("pdf.images", [src], format="png")
        self.assertTrue(result["ok"], result)
        folder = self.root / result["outputs"][0]["name"]
        pages = list(folder.glob("*.png"))
        self.assertEqual(len(pages), 1)
        # 300 x 150 points at 150 DPI; fixed rendering preset, not arbitrary resolution.
        self.assertEqual(struct.unpack(">II", pages[0].read_bytes()[16:24]), (625, 313))
        self.assertEqual(src.read_bytes(), before)
        self.assertFalse(self.job("pdf.images", [src], format="png", dpi="300")["ok"])


if __name__ == "__main__":
    unittest.main()
