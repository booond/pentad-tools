"""One local barcode decoder for file tools and other Pentad clients.

XML conveys one symbol per record, type and polygon. ZBar releases with the
signed-byte base64 bug require a second raw read for base64 records; byte
lengths and the unaffected XML payloads must agree before accepting it.
"""

import base64
import re
import time
import xml.etree.ElementTree as ET

from .pentad_tool_core import ToolError, check_cancelled, run

MAX_XML_BYTES = 2 * 1024 * 1024
MAX_CODES = 64
MAX_CODE_BYTES = 8192
MAX_TOTAL_BYTES = 128 * 1024
CDATA = re.compile(rb"<!\[CDATA\[(.*?)\]\]>", re.S)


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _invalid():
    return ToolError(
        "Invalid or excessively large barcode decoder result", reason="invalid-input"
    )


def _bounds(symbol):
    polygon = next((child for child in symbol if _local(child.tag) == "polygon"), None)
    if polygon is None:
        return None
    tokens = polygon.get("points", "").split()
    if not 3 <= len(tokens) <= 128 or not all(
        re.fullmatch(r"[+-]?[0-9]{1,6},[+-]?[0-9]{1,6}", token) for token in tokens
    ):
        return None
    points = [tuple(map(int, token.split(","))) for token in tokens]
    xs, ys = zip(*points)
    return (
        [min(xs), min(ys), max(xs), max(ys)]
        if min(xs) < max(xs) and min(ys) < max(ys)
        else None
    )


def parse_zbar_xml(raw):
    """Return bounded symbol records, preserving literal CR inside CDATA.

    Never interpret markup in decoded content. Reject DTDs/entities outside
    CDATA and non-UTF-8 XML; no external entity resolution is needed.
    """
    if not isinstance(raw, bytes) or len(raw) > MAX_XML_BYTES or b"\x00" in raw:
        raise _invalid()
    try:
        raw.decode("utf-8", "strict")
        markup = CDATA.sub(b"", raw).upper()
        if b"<!DOCTYPE" in markup or b"<!ENTITY" in markup:
            raise _invalid()
        # XML parsers normalize raw CR and CRLF, including CDATA. Encode those
        # exact CR bytes as character references outside CDATA before parsing.
        preserved = CDATA.sub(
            lambda m: b"<![CDATA[" + m[1].replace(b"\r", b"]]>&#13;<![CDATA[") + b"]]>",
            raw,
        )
        if len(preserved) > 4 * MAX_XML_BYTES:
            raise _invalid()
        root = ET.fromstring(preserved)
    except (UnicodeError, ET.ParseError, RecursionError):
        raise _invalid() from None
    if _local(root.tag) != "barcodes":
        raise _invalid()
    records = []
    for source in root:
        if _local(source.tag) != "source":
            continue
        for index in source:
            if _local(index.tag) != "index":
                continue
            for symbol in index:
                check_cancelled()
                if _local(symbol.tag) != "symbol":
                    continue
                if len(records) >= MAX_CODES:
                    raise ToolError(
                        "Too many codes in one image; scan a smaller region",
                        reason="invalid-input",
                    )
                kind = symbol.get("type", "")
                if not re.fullmatch(r"[A-Za-z0-9+ _-]{1,64}", kind):
                    raise _invalid()
                data = [child for child in symbol if _local(child.tag) == "data"]
                if len(data) != 1 or list(data[0]):
                    raise _invalid()
                content = data[0].text or ""
                encoding = data[0].get("format", "")
                if encoding not in ("", "base64"):
                    raise _invalid()
                if encoding == "base64":
                    try:
                        value = base64.b64decode(
                            "".join(content.split()), validate=True
                        )
                    except ValueError:
                        raise _invalid() from None
                    length = data[0].get("length")
                    if length is not None and (
                        not re.fullmatch(r"[0-9]{1,6}", length)
                        or int(length) != len(value)
                    ):
                        raise _invalid()
                else:
                    value = content.encode("utf-8")
                if len(value) > MAX_CODE_BYTES:
                    raise ToolError(
                        "One code is too large to display safely",
                        reason="invalid-input",
                    )
                records.append(
                    {
                        "type": kind,
                        "data": value,
                        "base64": encoding == "base64",
                        "bounds": _bounds(symbol),
                    }
                )
    return records


def verify_raw(records, raw):
    """Separate raw records using byte lengths, never by splitting on newlines.

    Plain XML payloads act as witnesses. If metadata/order and raw output disagree,
    fail rather than associate the wrong content with a bounding box. On legacy
    base64 corruption, recovered record bounds in multi-symbol images are not
    asserted (a same-length symbol could have reordered in the second pass).
    """
    if not isinstance(raw, bytes) or len(raw) > MAX_XML_BYTES:
        raise _invalid()
    cursor = 0
    verified = []
    for record in records:
        check_cancelled()
        end = cursor + len(record["data"])
        if end >= len(raw) or raw[end : end + 1] != b"\n":
            raise ToolError(
                "Could not verify barcode boundaries; scan a smaller region",
                reason="invalid-input",
            )
        value = raw[cursor:end]
        if not record["base64"] and value != record["data"]:
            raise ToolError(
                "Could not verify barcode boundaries; scan a smaller region",
                reason="invalid-input",
            )
        # Multiple unknown binary records could reorder across scans. Do not
        # claim a corrected record's positional metadata in that case.
        bounds = (
            record["bounds"]
            if len(records) == 1 or not record["base64"] or value == record["data"]
            else None
        )
        verified.append(dict(record, data=value, bounds=bounds))
        cursor = end + 1
    if cursor != len(raw):
        raise ToolError(
            "Could not verify barcode boundaries; scan a smaller region",
            reason="invalid-input",
        )
    return verified


def decode_image(name, cwd, qr_only=False, runner=run):
    """Read an explicitly selected, neutrally named local image; never execute QR text."""
    flags = ["zbarimg", "--quiet", "--nodbus", "--set", "qrcode.binary=1"]
    if qr_only:
        flags += ["--set", "*.enable=0", "--set", "qrcode.enable=1"]
    deadline = time.monotonic() + 60

    def scan(fmt):
        check_cancelled()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ToolError("Barcode scan timed out", reason="timeout")
        try:
            return runner(
                [*flags, fmt, name],
                cwd,
                remaining,
                ok_codes=(0, 4),
                max_output=MAX_XML_BYTES,
            )
        except ToolError as error:
            # Native diagnostics may include scanned content; never relay them.
            if error.reason == "unavailable":
                raise ToolError(
                    "zbarimg is not installed", reason="unavailable"
                ) from None
            if error.reason == "timeout":
                raise ToolError("Barcode scan timed out", reason="timeout") from None
            raise ToolError(
                "Barcode scanner did not return a valid result", reason=error.reason
            ) from None

    code, xml, _ = scan("--xml")
    if code == 4:
        return []
    records = parse_zbar_xml(xml)
    if qr_only and any(record["type"] != "QR-Code" for record in records):
        raise _invalid()
    if any(record["base64"] for record in records):
        code, raw, _ = scan("--raw")
        if code != 0:
            raise _invalid()
        records = verify_raw(records, raw)
    return records


def public_code(record, input_index):
    value = record["data"]
    result = {
        "type": record["type"],
        "bounds": record["bounds"],
        "inputIndex": input_index,
    }
    try:
        result["text"] = value.decode("utf-8", "strict")
    except UnicodeError:
        result.update(
            text=None,
            encoding="base64",
            dataBase64=base64.b64encode(value).decode("ascii"),
        )
    return result
