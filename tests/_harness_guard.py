"""Explicit quarantine for tests whose QA harness is not in the tree.

Lane I (test truth): several tests import a ``qa_*`` harness
(evaluate.py / harvest.py / harness.py / qa_sim_truth.py) that is
not shipped in this checkout. They previously died at collection
with FileNotFoundError/ImportError, masking real collection health.
They are NOT deleted and NOT silently ignored: each one skips at
module level with this reason (visible via ``pytest -rs``), and
runs normally again the moment its harness is restored.
"""
import os
import sys


def require_harness(path, label):
    """Skip (loudly) unless the QA harness at ``path`` exists."""
    if os.path.exists(path):
        return
    msg = (f"QUARANTINED (lane I): {label} harness missing at "
           f"{path} -- test not run, not deleted; restore the "
           f"harness to re-enable")
    if "pytest" in sys.modules:
        import pytest
        pytest.skip(msg, allow_module_level=True)
    raise SystemExit(msg)


def stub_missing_gui_modules(names=("customtkinter", "tkinter",
                                    "tkinter.messagebox",
                                    "tkinter.filedialog",
                                    "tkinter.ttk", "tkinter.font")):
    """Stub GUI modules ONLY if they cannot be imported.

    Lane I: the old pattern stubbed whenever the name was not yet in
    sys.modules -- i.e. almost always at collection time -- poisoning
    every later test that needed the real tkinter/customtkinter.
    """
    import importlib
    import types as _types
    for name in names:
        if name in sys.modules:
            continue
        try:
            importlib.import_module(name)
        except Exception:
            mod = _types.ModuleType(name)
            mod.__getattr__ = lambda n: type(
                n, (), {"__init__": lambda s, *a, **k: None})
            sys.modules[name] = mod
