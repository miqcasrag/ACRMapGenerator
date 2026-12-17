"""Every self.<name> the GUI's Api uses is one it has: a method or attribute renamed or moved elsewhere (to the
Session) would otherwise fail only when the page calls that method, as an error in the app."""

import ast
import inspect

from acr_map_generator.gui import api as api_mod


def test_every_name_the_api_uses_is_there():
    tree = ast.parse(inspect.getsource(api_mod))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Api")
    set_in_init = {
        t.attr
        for n in ast.walk(cls)
        if isinstance(n, ast.Assign)
        for t in n.targets
        if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == "self"
    }
    used = {
        (n.attr, n.lineno)
        for n in ast.walk(cls)
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "self"
    }
    missing = sorted((line, name) for name, line in used if name not in set_in_init and not hasattr(api_mod.Api, name))
    assert not missing, f"Api uses names it does not have: {missing}"
