# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Tk, where there is one.

The shipped game has no tkinter or customtkinter, but the engine half of
several old window modules is still imported there. They get stand-ins
whose widget classes can be subclassed and are never built.
"""


class TkStub:
    """Any attribute is an empty class of that name."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        made = type(name, (object,), {})
        setattr(self, name, made)
        return made


try:
    import tkinter as tk
    from tkinter import ttk, filedialog
except Exception:  # no Tk, or a broken one
    tk = ttk = filedialog = TkStub()
try:
    import customtkinter as ctk
except Exception:
    ctk = TkStub()
