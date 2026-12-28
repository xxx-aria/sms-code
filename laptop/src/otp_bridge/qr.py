"""QR codes in the terminal, drawn with half-block characters.

Always black on white (whatever the terminal theme), because phone scanners expect
dark modules on a light background.
"""

from __future__ import annotations

import segno
from rich.text import Text


def qr_text(data: str, border: int = 2) -> Text:
    matrix = [list(row) for row in segno.make(data, error="l", micro=False).matrix]
    width = len(matrix[0]) + 2 * border
    blank = [0] * width
    rows = [blank] * border + [[0] * border + row + [0] * border for row in matrix] + [blank] * border
    if len(rows) % 2:
        rows.append(blank)

    text = Text(no_wrap=True)
    for top, bottom in zip(rows[0::2], rows[1::2]):
        line = "".join(
            "█" if t and b else "▀" if t else "▄" if b else " "
            for t, b in zip(top, bottom)
        )
        text.append(line, style="black on white")
        text.append("\n")
    return text


def qr_size(data: str, border: int = 2) -> tuple[int, int]:
    """(columns, lines) the QR code needs in the terminal."""
    modules = len(segno.make(data, error="l", micro=False).matrix) + 2 * border
    return modules, (modules + 1) // 2
