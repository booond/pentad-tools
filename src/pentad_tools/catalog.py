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

    def missing(self):
        return [cmd for cmd in self.requires if which(cmd) is None]


IMAGES = ("png", "jpg", "jpeg", "webp", "avif", "heic", "bmp", "tiff", "ppm", "gif")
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
        Tool("image.ocr", "Read text from image", IMAGES, ("tesseract",), maximum=20),
        Tool("pdf.merge", "Merge PDFs", ("pdf",), ("qpdf",), minimum=2),
        Tool("pdf.text", "PDF to text", ("pdf",), ("qpdf", "pdftotext"), maximum=1),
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
        ),
    )
}
