"""Every import of the package's own modules resolves, the ones inside functions too: those run only when the function
is called, so a name moved or removed elsewhere (centreline._normals, #145) breaks only that view, at run time."""

import ast
import importlib
from pathlib import Path

import pytest

import acr_map_generator

PACKAGE = Path(acr_map_generator.__file__).parent


def _own_imports() -> list[tuple[str, int, str, str]]:
    """(file, line, module, name) of each `from <own module> import name` in the package."""
    out = []
    for f in sorted(PACKAGE.rglob("*.py")):
        parts = f.relative_to(PACKAGE.parent).with_suffix("").parts
        pkg = parts[:-1]  # the package the file is in (an __init__.py: its own)
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.ImportFrom):
                continue
            if node.level:
                base = pkg[: len(pkg) - (node.level - 1)]
                module = ".".join([*base, *([node.module] if node.module else [])])
            elif (node.module or "").startswith("acr_map_generator"):
                module = node.module
            else:
                continue
            out += [(str(f.relative_to(PACKAGE)), node.lineno, module, a.name) for a in node.names]
    return out


@pytest.mark.parametrize(("file", "line", "module", "name"), _own_imports(), ids=lambda v: str(v))
def test_the_name_imported_is_there(file, line, module, name):
    try:
        mod = importlib.import_module(module)
    except ModuleNotFoundError as e:  # an optional extra not installed (the GUI's webview, ...)
        if not (e.name or "").startswith("acr_map_generator"):
            pytest.skip(f"{e.name} not installed")
        raise
    if not hasattr(mod, name):
        importlib.import_module(f"{module}.{name}")  # a submodule (from . import pipeline)
