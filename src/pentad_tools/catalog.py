"""Local operation registry; shared by the GUI, CLI and capability discovery."""

from dataclasses import dataclass
from shutil import which

PROTOCOL = 1


@dataclass(frozen=True)
class Tool:
    id: str
    label: str
    extensions: tuple[str, ...]
    requires: tuple[str, ...] = ()
    minimum: int = 1
    maximum: int = 100
    option: str = ""
    choices: tuple[str, ...] = ()
    read_only: bool = False

    def missing(self):
        return [cmd for cmd in self.requires if which(cmd) is None]


IMAGES = ("png", "jpg", "jpeg", "webp", "avif", "heic", "bmp", "tiff", "ppm", "gif")
COMPRESSIBLE_IMAGES = ("png", "jpg", "jpeg", "webp", "avif", "heic", "jxl")
BARCODE_IMAGES = IMAGES + ("tif",)
VIDEO = ("mp4", "m4v", "mkv", "webm", "mov", "avi", "ogv")
AUDIO = VIDEO + ("wav", "flac", "mp3", "ogg", "m4a", "opus")
TOOLS = {
    t.id: t
    for t in (
        Tool(
            "image.convert",
            "Convert image",
            IMAGES,
            ("magick",),
            option="format",
            choices=("jpg", "png", "webp", "avif", "heic"),
        ),
        Tool(
            "image.resize",
            "Resize image",
            IMAGES,
            ("magick",),
            option="size",
            choices=("1280", "1920", "2560", "3840", "50%"),
        ),
        Tool(
            "image.rotate",
            "Rotate or flip",
            IMAGES,
            ("magick",),
            option="transform",
            choices=("90", "180", "270", "flip-h", "flip-v"),
        ),
        Tool("image.strip", "Remove image metadata", IMAGES, ("magick",)),
        Tool(
            "image.compress",
            "Compress image",
            COMPRESSIBLE_IMAGES,
            ("magick",),
            option="quality",
            choices=("75", "60", "85"),
        ),
        Tool("image.pdf", "Images to PDF", IMAGES, ("magick",)),
        Tool(
            "image.ocr",
            "Read text from image",
            IMAGES,
            ("tesseract",),
            maximum=20,
            read_only=True,
        ),
        Tool(
            "image.barcode",
            "Read QR code or barcode",
            BARCODE_IMAGES,
            ("zbarimg",),
            maximum=20,
            read_only=True,
        ),
        Tool("pdf.merge", "Merge PDFs", ("pdf",), ("qpdf",), minimum=2),
        Tool("pdf.text", "PDF to text", ("pdf",), ("qpdf", "pdftotext"), maximum=1),
        Tool(
            "pdf.compress",
            "Compress PDF",
            ("pdf",),
            ("qpdf", "gs"),
            option="level",
            choices=("ebook", "screen", "printer"),
        ),
        Tool(
            "pdf.split",
            "Split PDF",
            ("pdf",),
            ("qpdf",),
            maximum=1,
            option="every",
            choices=("1", "2", "5", "10"),
        ),
        Tool(
            "pdf.rotate",
            "Rotate PDF (all pages)",
            ("pdf",),
            ("qpdf",),
            option="angle",
            choices=("90", "180", "270"),
        ),
        Tool(
            "pdf.images",
            "Render PDF (150 dpi)",
            ("pdf",),
            ("qpdf", "pdftoppm"),
            maximum=1,
            option="format",
            choices=("png", "jpeg"),
        ),
        Tool(
            "media.gif",
            "Video to GIF",
            VIDEO,
            ("ffmpeg",),
            maximum=10,
            option="width",
            choices=("480", "320", "640", "800"),
        ),
        Tool(
            "media.audio",
            "Extract audio",
            AUDIO,
            ("ffmpeg",),
            maximum=100,
            option="format",
            choices=("mp3", "m4a", "flac", "wav", "opus"),
        ),
        Tool(
            "checksum",
            "File checksum",
            (),
            option="algorithm",
            choices=("sha256", "sha512", "blake2b"),
            read_only=True,
        ),
    )
}
