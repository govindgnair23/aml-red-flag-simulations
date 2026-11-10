"""Runs inside the sandbox subprocess: install the import guard, then run the script.

Only imports made from code under the work directory are checked, so allowed
libraries can still import whatever they need internally. This is a guard
against accidents, not a security boundary.
"""

import builtins
import importlib
import json
import runpy
import sys

_config = json.loads(sys.argv[1])
_ALLOWED = tuple(_config["allowed"])
_WORK = _config["work"]
_SCRIPT = _config["script"]
_original_import = builtins.__import__
_original_import_module = importlib.import_module


def _is_allowed(name):
    return any(name == entry or name.startswith(entry + ".") for entry in _ALLOWED)


def _check(name, fromlist, level, frame):
    if level or not frame.f_code.co_filename.startswith(_WORK):
        return
    if _is_allowed(name):
        return
    items = [item for item in fromlist if item != "*"]
    if items and all(_is_allowed(f"{name}.{item}") for item in items):
        return
    raise ImportError(f"import of {name!r} is not allowed in the sandbox")


def _guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
    _check(name, fromlist or (), level, sys._getframe(1))
    return _original_import(name, globals, locals, fromlist, level)


def _guarded_import_module(name, package=None):
    _check(name, (), 1 if name.startswith(".") else 0, sys._getframe(1))
    return _original_import_module(name, package)


builtins.__import__ = _guarded_import
importlib.import_module = _guarded_import_module
sys.argv = [_SCRIPT]
sys.path.insert(0, _WORK)
runpy.run_path(_SCRIPT, run_name="__main__")
