# S1-2 bundle guard: tkinter/customtkinter are hard-excluded from the
# native bundle; this module's non-UI core must still import there.
# Widget classes subclass stub bases when Tk is absent and are simply
# never instantiated by the native UI.
class _TkStubModule:
    _cache = {}
    def __getattr__(self, _name):
        if _name not in self._cache:
            self._cache[_name] = type(_name, (object,), {})
        return self._cache[_name]
try:
    import tkinter as tk
    from tkinter import ttk, filedialog
except Exception:  # pragma: no cover - bundle without Tk
    tk = ttk = filedialog = _TkStubModule()
try:
    import customtkinter as ctk
except Exception:  # pragma: no cover - bundle without Tk
    ctk = _TkStubModule()
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
# progress_window.py
# Progress dialog for database generation

from popup_system import InGamePopup
import time

class ProgressWindow:
    """Professional progress window for database generation"""
    
    def __init__(self, parent=None):
        self.root = InGamePopup(parent) if parent else tk.Tk()
        self.root.title("Puck Dynasty - Database Generation")
        self.root.geometry("500x200")
        self.root.configure(bg='#1e1e1e')
        self.root.resizable(False, False)
        
        # Center the window
        self.root.transient(parent)
        self.root.grab_set()
        
        # Center on parent or screen
        if parent:
            parent.update_idletasks()
            x = parent.winfo_x() + (parent.winfo_width() // 2) - 250
            y = parent.winfo_y() + (parent.winfo_height() // 2) - 100
        else:
            x = (self.root.winfo_screenwidth() // 2) - 250
            y = (self.root.winfo_screenheight() // 2) - 100
        
        self.root.geometry(f"500x200+{x}+{y}")

        # Stay visible and on top while generation runs (the UI thread is
        # busy generating, so without this the window can end up hidden
        # behind other windows and appear frozen).
        try:
            self.root.lift()
            self.root.attributes('-topmost', True)
            self.root.focus_force()
        except Exception:
            pass

        self.progress_var = tk.DoubleVar()
        self.status_var = tk.StringVar(value="Initializing database generation...")
        self.detail_var = tk.StringVar(value="")
        
        self._create_ui()
        
    def _create_ui(self):
        """Create the progress dialog UI"""
        # Full-bleed branded background behind the progress content
        try:
            from branding import cover_photo
            bg_canvas = tk.Canvas(self.root, highlightthickness=0, bg='#1e1e1e')
            bg_canvas.place(relx=0, rely=0, relwidth=1, relheight=1)
            self._bg_photo = cover_photo('loading_bg.png', 500, 200)
            if self._bg_photo is not None:
                bg_canvas.create_image(250, 100, image=self._bg_photo)
        except Exception:
            pass  # Background is decorative; never break the progress dialog

        # Main frame with professional styling
        main_frame = tk.Frame(self.root, bg='#1e1e1e', bd=0)
        main_frame.pack(fill='both', expand=True, padx=20, pady=20)

        # Title
        title_label = tk.Label(main_frame,
                              text="Generating Hockey Database",
                              font=("Segoe UI", 16, "bold"),
                              bg='#1e1e1e',
                              fg='#3B82F6')
        title_label.pack(pady=(0, 20))
        
        # Status label
        self.status_label = tk.Label(main_frame, 
                                   textvariable=self.status_var,
                                   font=("Segoe UI", 12),
                                   bg='#1e1e1e', 
                                   fg='#ffffff',
                                   wraplength=450)
        self.status_label.pack(pady=(0, 10))
        
        # Progress bar with professional styling
        style = ttk.Style()
        style.theme_use('clam')
        style.configure("Professional.Horizontal.TProgressbar",
                       background='#3B82F6',
                       troughcolor='#404040',
                       borderwidth=0,
                       lightcolor='#3B82F6',
                       darkcolor='#3B82F6')
        
        self.progress_bar = ttk.Progressbar(main_frame,
                                          variable=self.progress_var,
                                          maximum=100,
                                          style="Professional.Horizontal.TProgressbar",
                                          length=400,
                                          mode='determinate')
        self.progress_bar.pack(pady=(0, 15))
        
        # Detail label for specific operations
        self.detail_label = tk.Label(main_frame, 
                                    textvariable=self.detail_var,
                                    font=("Segoe UI", 10),
                                    bg='#1e1e1e', 
                                    fg='#B0B0B0',
                                    wraplength=450)
        self.detail_label.pack()
        
        # Prevent window closing during generation
        self.root.protocol("WM_DELETE_WINDOW", self._on_closing)
        
    def _on_closing(self):
        """Prevent closing during generation"""
        pass  # Do nothing - prevent closing
        
    def update_progress(self, percentage, status, detail=""):
        """Update the progress bar and status"""
        self.progress_var.set(percentage)
        self.status_var.set(status)
        self.detail_var.set(detail)
        # Full event-loop pump, not just idle tasks: on Windows
        # update_idletasks() alone often never actually paints the window,
        # so the app looks frozen during generation.
        try:
            self.root.update()
        except Exception:
            pass

    def close(self):
        """Close the progress window"""
        try:
            self.root.attributes('-topmost', False)
        except Exception:
            pass
        try:
            self.root.destroy()
        except:
            pass

class DatabaseGenerationProgress:
    """Context manager for database generation progress"""
    
    def __init__(self, parent=None):
        self.parent = parent
        self.progress_window = None
        self.is_cancelled = False
        self.headless = False
        self._last_logged_pct = -1

    def __enter__(self):
        if isinstance(tk, _TkStubModule):
            # No Tk installed at all: same logging-only path.
            self.headless = True
            return self
        try:
            self.progress_window = ProgressWindow(self.parent)
        except tk.TclError as e:
            # Headless environment (no $DISPLAY): tkinter cannot create a
            # window and raises TclError. Degrade to a logging-only progress
            # reporter instead of crashing, so callers (e.g. database
            # generation) keep running the full gated pipeline instead of
            # silently falling back to the legacy ungated generator.
            # Only TclError is caught: any other constructor bug propagates
            # to the caller with its full traceback (Copilot PR review).
            self.headless = True
            self.progress_window = None
            print(f"[DatabaseGenerationProgress] No display available "
                  f"({type(e).__name__}: {e}); running headless, "
                  f"progress will be logged to stdout.")
        return self
        
    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.progress_window:
            self.progress_window.close()
            
    def update(self, percentage, status, detail=""):
        """Update progress"""
        if self.progress_window:
            self.progress_window.update_progress(percentage, status, detail)
        elif self.headless:
            # Log progress milestones to stdout when headless so long
            # database generations remain observable in server/sim logs.
            pct = int(percentage or 0)
            if pct >= self._last_logged_pct + 10 or pct >= 100:
                self._last_logged_pct = (pct // 10) * 10
                msg = f"[dbgen] {pct}% - {status}"
                if detail:
                    msg += f" ({detail})"
                print(msg)
            
    def set_status(self, status, detail=""):
        """Set status without changing percentage"""
        if self.progress_window:
            current_progress = self.progress_window.progress_var.get()
            self.progress_window.update_progress(current_progress, status, detail)

# Test the progress window
if __name__ == "__main__":
    root = tk.Tk()
    root.withdraw()  # Hide main window
    
    with DatabaseGenerationProgress() as progress:
        progress.update(0, "Starting database generation...")
        time.sleep(1)
        
        progress.update(25, "Generating teams and leagues...", "Creating NHL teams")
        time.sleep(1)
        
        progress.update(50, "Generating players...", "Creating forwards (1,250 / 2,500)")
        time.sleep(1)
        
        progress.update(75, "Generating contracts and staff...", "Assigning contracts")
        time.sleep(1)
        
        progress.update(100, "Database generation complete!", "Ready to start game")
        time.sleep(1)
    
    print("Progress test complete")
