"""ACR Map Generator: build rally stages for Assetto Corsa Rally from open geodata."""


def _text_out() -> None:
    """The output in UTF-8, wherever it goes: names like "ČÚZK" printed whatever the Windows code page (redirected to a
    file or a pipe, Windows would write cp1252 and stop on such a letter). Python writes a Windows console in Unicode
    already; a byte it cannot write becomes "?" instead of an error."""
    import sys

    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def main() -> None:
    from .cli import main as _main

    _text_out()
    _main()
