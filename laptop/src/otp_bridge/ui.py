"""Terminal look and feel: colours, symbols and small print helpers.

Uses the terminal's own palette (cyan, green, …) so it stays readable on both
light and dark terminal themes.
"""

from __future__ import annotations

from rich.console import Console
from rich.theme import Theme

THEME = Theme(
    {
        "accent": "bold cyan",
        "ok": "green",
        "warn": "yellow",
        "bad": "bold red",
        "muted": "bright_black",
        "code": "bold cyan",
        "cmd": "bold",
    }
)

console = Console(theme=THEME, highlight=False)
err = Console(theme=THEME, stderr=True, highlight=False)


def ok(message: str) -> None:
    console.print(f"[ok]✓[/] {message}")


def warn(message: str) -> None:
    console.print(f"[warn]![/] {message}")


def fail(message: str, hint: str | None = None) -> None:
    err.print(f"[bad]✗[/] {message}")
    if hint:
        err.print(f"  [muted]{hint}[/]")


def hint(message: str) -> None:
    console.print(f"  [muted]{message}[/]")


def format_code(code: str) -> str:
    if not code.isdigit():
        return code
    if len(code) == 6:
        return f"{code[:3]} {code[3:]}"
    if len(code) == 8:
        return f"{code[:4]} {code[4:]}"
    return code
