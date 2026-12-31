"""Portable QR appearance presets: clients consume the same editable options."""

# Original Pentad V4 palettes. Colors are opaque RGB hex without '#'.
THEMES = (
    ("classic", "Classic", dict(foreground="000000", background="FFFFFF", shape="square", frame="none", eye="square")),
    ("glacier", "Glacier", dict(foreground="123A59", background="E8F7FF", gradient="0B4B50", eyeOuter="0B2B4D", eyeCenter="26538A", shape="rounded", frame="outline", eye="rounded")),
    ("berry", "Berry", dict(foreground="4D184E", background="FFF1FB", gradient="751B49", eyeOuter="4D184E", eyeCenter="6B1F46", shape="dots", frame="none", eye="ring")),
    ("amber", "Amber", dict(foreground="0F172A", background="FFF8E7", gradient="6B3B16", eyeOuter="0F172A", eyeCenter="5D3212", shape="rounded", frame="corners", eye="duotone")),
)


def theme_catalog():
    """Return editable copies; callers cannot mutate the canonical options."""
    return [dict(id=key, label=label, **options) for key, label, options in THEMES]
