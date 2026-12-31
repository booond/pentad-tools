#!/usr/bin/env python3
"""Local QR rendering: native encoder, bounded matrix, shared SVG/PNG geometry.

One request and one result on stdin/stdout. Text is never a command argument.
Preview returns an owned matrix for re-styling or exporting without encoding again.
"""
import json
import math
import os
import re
import signal
import struct
import sys
import tempfile
import zlib
from pathlib import Path

if not __package__:
    # qr_argv launches this absolute installed file in isolated mode.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pentad_tools.engine.pentad_tool_core import Cancelled, ToolError, _cancel, run

MAX_BYTES = 4096
MAX_REQUEST = 65536
MAX_MODULES = 177
QUIET = 4
SCALE = 8
SHAPES = ('square', 'rounded', 'dots')
EYES = ('square', 'rounded', 'ring', 'duotone')
GRADIENT_BANDS = 32
FRAMES = ('none', 'outline', 'corners')
FRAME_MARGIN = 3
PNG_SCALES = (8, 16)
HEX = re.compile(r'[0-9A-Fa-f]{6}\Z')


def matrix_valid(matrix):
    if not isinstance(matrix, list):
        return False
    side = len(matrix)
    return (21 <= side <= MAX_MODULES and (side - 21) % 4 == 0
            and all(isinstance(row, str) and len(row) == side and set(row) <= {'0', '1'} for row in matrix))


def encode_matrix(text, runner=run):
    if not isinstance(text, str) or not text.strip() or '\0' in text or len(text.encode('utf-8')) > MAX_BYTES:
        raise ValueError('input')
    _, output, _ = runner(['qrencode', '-t', 'ASCII', '-m', '0', '-s', '1', '-o', '-'], None, 4,
                         stdin=text.encode('utf-8'), max_output=MAX_MODULES * (2 * MAX_MODULES + 2))
    if len(output) > MAX_MODULES * (2 * MAX_MODULES + 2):
        raise ValueError('matrix')
    lines = output.decode('ascii').splitlines()
    if not 21 <= len(lines) <= MAX_MODULES or any(len(row) != 2 * len(lines) for row in lines):
        raise ValueError('matrix')
    matrix = []
    for row in lines:
        cells = [row[i:i + 2] for i in range(0, len(row), 2)]
        if any(cell not in ('##', '  ') for cell in cells):
            raise ValueError('matrix')
        matrix.append(''.join('1' if cell == '##' else '0' for cell in cells))
    if not matrix_valid(matrix):
        raise ValueError('matrix')
    return matrix


def palette(foreground, background):
    if not isinstance(foreground, str) or not HEX.fullmatch(foreground) or not isinstance(background, str) or not HEX.fullmatch(background):
        raise ValueError('palette')
    fg, bg = bytes.fromhex(foreground), bytes.fromhex(background)

    def luminance(rgb):
        values = [v / 255 for v in rgb]
        linear = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in values]
        return sum(a * b for a, b in zip(linear, (.2126, .7152, .0722)))

    dark, light = luminance(fg), luminance(bg)
    if light < .65 or (light + .05) / (dark + .05) < 7:
        raise ValueError('palette')
    return fg, bg


def function_mask(matrix):
    """Protect finder/format, timing and version cells; conservatively keep every
    exact alignment-like 5×5 pattern square, including accidental data matches.
    No QR encoding tables or untrusted SVG parsing are needed.
    """
    n = len(matrix)
    mask = [bytearray(n) for _ in range(n)]

    def rect(x, y, w, h):
        for row in range(y, y + h):
            mask[row][x:x + w] = b'\1' * w

    rect(0, 0, 9, 9)
    rect(n - 8, 0, 8, 9)
    rect(0, n - 8, 9, 8)
    rect(0, 6, n, 1)
    rect(6, 0, 1, n)
    if n >= 45:  # Version information exists from version 7.
        rect(n - 11, 0, 3, 6)
        rect(0, n - 11, 6, 3)
    pattern = ('11111', '10001', '10101', '10001', '11111')
    for y in range(n - 4):
        for x in range(n - 4):
            if matrix[y][x:x + 5] == pattern[0] and all(matrix[y + i][x:x + 5] == pattern[i] for i in range(1, 5)):
                rect(x, y, 5, 5)
    return mask


def geometry(matrix, shape):
    if not matrix_valid(matrix) or shape not in SHAPES:
        raise ValueError('geometry')
    protected = function_mask(matrix) if shape != 'square' else None
    # 0 = light, 1 = square, 2 = rounded, 3 = dot. Both output formats use these cells.
    return [bytes(0 if cell == '0' else 1 if protected is None or protected[y][x] else 2 if shape == 'rounded' else 3
                  for x, cell in enumerate(row)) for y, row in enumerate(matrix)]


def gradient_inks(fg, bg, end=None):
    if end is None or end == '':
        return (fg,)
    last, _ = palette(end, bg.hex())
    if last == fg:
        return (fg,)
    # Quantized in module coordinates, so both renderers use exactly the same colors.
    maximum = GRADIENT_BANDS - 1
    inks = tuple(bytes((a * (maximum - i) + b * i + maximum // 2) // maximum
                       for a, b in zip(fg, last)) for i in range(GRADIENT_BANDS))
    for ink in inks:
        palette(ink.hex(), bg.hex())
    return inks


def styled_geometry(matrix, shape, fg, bg, gradient=None, eye='square', eye_outer=None, eye_center=None):
    """One module/color plan plus optional finder rectangles, reused by PNG/SVG.

    We never decorate non-finder function patterns. For a styled eye, only a
    verified 7x7 finder is replaced; the separator and every other bit remain.
    """
    if eye not in EYES:
        raise ValueError('eye')
    cells = geometry(matrix, shape)
    n = len(matrix)
    inks = gradient_inks(fg, bg, gradient)
    custom = eye != 'square' or gradient not in (None, '') or eye_outer not in (None, '') or eye_center not in (None, '')
    outer = fg if eye_outer in (None, '') else palette(eye_outer, bg.hex())[0]
    center = fg if eye_center in (None, '') else palette(eye_center, bg.hex())[0]
    if not custom:
        return cells, inks, []
    expected = ('1111111', '1000001', '1011101', '1011101', '1011101', '1000001', '1111111')
    positions = ((0, 0), (n - 7, 0), (0, n - 7))
    for x, y in positions:
        if any(matrix[y + i][x:x + 7] != row for i, row in enumerate(expected)):
            raise ValueError('finder')
    cells = [bytearray(row) for row in cells]
    if len(inks) > 1:
        end = len(inks) - 1
        denominator = 2 * (n - 1)
        for y, row in enumerate(cells):
            for x, kind in enumerate(row):
                if kind:
                    band = ((x + y) * end + denominator // 2) // denominator
                    row[x] = 4 * band + kind
    rectangles = []
    radii = {'square': (0, 0, 0), 'rounded': (1.35, .65, .65),
             'ring': (3.5, 2.5, 1.5), 'duotone': (1.35, .65, 1.5)}[eye]
    for x, y in positions:
        for yy in range(y, y + 7):
            cells[yy][x:x + 7] = b'\0' * 7
        for inset, (radius, color) in enumerate(zip(radii, (outer, bg, center))):
            width = 7 - 2 * inset
            rectangles.append((x + inset, y + inset, width, width, radius, color))
    return cells, inks, rectangles


def frame_layout(n, frame):
    """Frame geometry in module units, shared by both renderers.

    All ink stays outside the four-module quiet zone. A framed image gains
    three extra modules on each side; the QR itself is never rescaled.
    Rectangle tuples: x, y, width, height, radius, foreground.
    """
    if frame not in FRAMES:
        raise ValueError('frame')
    offset = QUIET + (FRAME_MARGIN if frame != 'none' else 0)
    side = n + 2 * offset
    if frame == 'outline':
        rectangles = [(.5, .5, side - 1, side - 1, 2, True),
                      (1, 1, side - 2, side - 2, 1.5, False)]
    elif frame == 'corners':
        arm = min(8, side // 4)
        rectangles = []
        for right, bottom in ((False, False), (True, False), (False, True), (True, True)):
            for w, h in ((arm, .75), (.75, arm)):
                x = side - .75 - w if right else .75
                y = side - .75 - h if bottom else .75
                rectangles.append((x, y, w, h, .375, True))
    else:
        rectangles = []
    return side, offset, rectangles


def _rect_color(ink, fg, bg):
    return (fg if ink else bg) if isinstance(ink, bool) else ink


def _svg_rectangles(rectangles, fg, bg):
    return [f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="{radius:g}" fill="#{_rect_color(ink, fg, bg).hex()}"/>'
            for x, y, w, h, radius, ink in rectangles]


def svg_image(cells, fg, bg, frame='none', inks=None, eyes=()):
    n = len(cells)
    inks = inks or (fg,)
    side, offset, rectangles = frame_layout(n, frame)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {side} {side}" width="{side * SCALE}" height="{side * SCALE}">',
             f'<rect width="{side}" height="{side}" fill="#{bg.hex()}"/>']
    parts.extend(_svg_rectangles(rectangles, fg, bg))
    if len(inks) == 1:
        parts.append(f'<g fill="#{fg.hex()}" transform="translate({offset},{offset})">')
    else:
        parts.append(f'<g transform="translate({offset},{offset})">')
    # One shared traversal. Each band retains compact horizontal runs, not a
    # separate color attribute on every module. Default SVG bytes stay stable.
    groups = [[] for _ in inks]
    square_paths = [[] for _ in inks]
    for y, row in enumerate(cells):
        x = 0
        while x < n:
            value = row[x]
            if not value:
                x += 1
                continue
            band, kind = value >> 2, value & 3
            if kind == 1:
                end = x + 1
                while end < n and row[end] == value:
                    end += 1
                width = end - x
                square_paths[band].append(f'M{x} {y}h{width}v1h-{width}z')
                x = end
                continue
            if kind == 2:
                groups[band].append(f'<rect x="{x}" y="{y}" width="1" height="1" rx=".22"/>')
            elif kind == 3:
                groups[band].append(f'<circle cx="{x}.5" cy="{y}.5" r=".49"/>')
            x += 1
    for band, items in enumerate(groups):
        paths = square_paths[band]
        if not items and not paths:
            continue
        if len(inks) > 1:
            parts.append(f'<g fill="#{inks[band].hex()}">')
        parts.extend(items)
        if paths:
            parts.append('<path d="' + ''.join(paths) + '"/>')
        if len(inks) > 1:
            parts.append('</g>')
    parts.extend(_svg_rectangles(eyes, fg, bg))
    parts.append('</g></svg>')
    return ''.join(parts)


def tile(kind, fg, bg, scale=SCALE):
    rows = []
    for py in range(scale):
        pixels = []
        for px in range(scale):
            x, y = (px + .5) / scale, (py + .5) / scale
            if kind == 2:
                dx, dy = max(0, .22 - x, x - .78), max(0, .22 - y, y - .78)
                active = dx * dx + dy * dy <= .22 ** 2
            elif kind == 3:
                active = (x - .5) ** 2 + (y - .5) ** 2 <= .49 ** 2
            else:
                active = kind == 1
            pixels.append(fg if active else bg)
        rows.append(b''.join(pixels))
    return rows


def _paint_rectangles(row, py, side, rectangles, fg, bg, scale):
    """Rasterize only horizontal spans of shared rounded rectangles."""
    y = (py + .5) / scale
    for x0, y0, w, h, radius, ink in rectangles:
        if not y0 <= y < y0 + h:
            continue
        radius = min(radius, w / 2, h / 2)
        dy = max(0, y0 + radius - y, y - (y0 + h - radius))
        inset = radius - math.sqrt(max(0, radius * radius - dy * dy)) if radius else 0
        left = max(0, math.ceil((x0 + inset) * scale - .5))
        right = min(side, math.ceil((x0 + w - inset) * scale - .5))
        if right > left:
            row[left * 3:right * 3] = _rect_color(ink, fg, bg) * (right - left)
    return row


def frame_row(py, side, rectangles, fg, bg, scale):
    return _paint_rectangles(bytearray(bg * side), py, side, rectangles, fg, bg, scale)


def colored_tiles(inks, bg, scale):
    # Geometry masks are computed once for the 32 bands, not once per color.
    if len(inks) == 1:
        return [tile(kind, inks[0], bg, scale) for kind in range(4)]
    masks = [tile(kind, b'\1', b'\0', scale) for kind in range(4)]
    return [[b''.join(ink if bit else bg for bit in row) for row in mask]
            for ink in inks for mask in masks]


def png_image(cells, fg, bg, frame='none', scale=SCALE, inks=None, eyes=()):
    if type(scale) is not int or scale not in PNG_SCALES:
        raise ValueError('scale')
    n = len(cells)
    modules, offset, rectangles = frame_layout(n, frame)
    side = modules * scale
    code_start, code_end = offset * scale, (offset + n) * scale
    tiles = colored_tiles(inks or (fg,), bg, scale)
    eye_rectangles = [(x + offset, y + offset, w, h, radius, color) for x, y, w, h, radius, color in eyes]
    blank = bg * side
    margin = bg * code_start
    compressor = zlib.compressobj(6)
    compressed = []
    for py in range(side):
        row = frame_row(py, side, rectangles, fg, bg, scale) if rectangles else blank
        if code_start <= py < code_end:
            cy, y = divmod(py - code_start, scale)
            pixels = b''.join(tiles[kind][y] for kind in cells[cy])
            if rectangles:
                row[code_start * 3:code_end * 3] = pixels
            else:
                row = margin + pixels + margin
        if eye_rectangles and (code_start <= py < code_start + 7 * scale or code_end - 7 * scale <= py < code_end):
            row = _paint_rectangles(bytearray(row), py, side, eye_rectangles, fg, bg, scale)
        compressed.append(compressor.compress(b'\0' + row))
    compressed.append(compressor.flush())

    def chunk(name, data):
        return struct.pack('>I', len(data)) + name + data + struct.pack('>I', zlib.crc32(name + data))

    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', side, side, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', b''.join(compressed)) + chunk(b'IEND', b''))


def save_image(output, format_, content):
    if not isinstance(output, str) or not output.startswith('/') or '\0' in output:
        raise ValueError('path')
    path = Path(output)
    if path.suffix.lower() != '.' + format_.lower():
        raise ValueError('path')
    fd, temporary = tempfile.mkstemp(prefix='.pentad-qr-', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        # The native Save dialog confirmed the destination. Never leave a partial image.
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def handle(request, runner=run):
    if not isinstance(request, dict) or request.get('operation') not in ('preview', 'save'):
        raise ValueError('request')
    fg, bg = palette(request.get('foreground'), request.get('background'))
    shape = request.get('shape')
    if shape not in SHAPES:
        raise ValueError('shape')
    frame = request.get('frame', 'none')
    if frame not in FRAMES:
        raise ValueError('frame')
    matrix = request.get('matrix')
    if matrix is None and request['operation'] == 'preview':
        matrix = encode_matrix(request.get('text'), runner)
    eye = request.get('eye', 'square')
    gradient = request.get('gradient')
    cells, inks, eyes = styled_geometry(matrix, shape, fg, bg, gradient, eye, request.get('eyeOuter'), request.get('eyeCenter'))
    if request['operation'] == 'preview':
        return {'ok': True, 'matrix': matrix, 'frame': frame, 'eye': eye,
                'gradient': gradient not in (None, ''), 'gradientEnd': (gradient or '').upper(),
                'eyeOuter': (request.get('eyeOuter') or '').upper(), 'eyeCenter': (request.get('eyeCenter') or '').upper(),
                'svg': svg_image(cells, fg, bg, frame, inks, eyes)}
    format_ = request.get('format')
    if format_ not in ('PNG', 'SVG'):
        raise ValueError('format')
    data = png_image(cells, fg, bg, frame, request.get('scale', SCALE), inks, eyes) if format_ == 'PNG' else svg_image(cells, fg, bg, frame, inks, eyes).encode('utf-8')
    save_image(request.get('output'), format_, data)
    return {'ok': True}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    signal.signal(signal.SIGTERM, _cancel)
    try:
        if argv != ['--protocol', '1']:
            raise ValueError('protocol')
        raw = sys.stdin.buffer.read(MAX_REQUEST + 1)
        if len(raw) > MAX_REQUEST:
            raise ValueError('request')
        result = handle(json.loads(raw))
    except Cancelled:
        result = {'ok': False, 'reason': 'cancelled'}
    except ToolError as error:
        # Never expose the encoder's output or payload in diagnostics.
        result = {'ok': False, 'reason': error.reason if error.reason in ('unavailable', 'timeout') else 'encode'}
    except (ValueError, TypeError, UnicodeError, OSError, RecursionError):
        result = {'ok': False, 'reason': 'invalid'}
    print(json.dumps(result, separators=(',', ':')))
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
