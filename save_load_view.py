# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Tk save/load view, moved verbatim from save_load_system.py.

Cleanup tranche 3 (2026-12-31), step 2 of
GOD_MODULE_EXTRACTION_PLAN.md: SaveLoadView/SaveLoadWindow (~1,250
lines) were the Tk surface inside the save_load_system god module,
whose GameSaveManager core is what the native bundle imports (native
save/setup screens, staff screen, game_manager -- census 2026-12-31:
no closure importer reaches the view; only the quarantined legacy Tk
main and qa_beta_closure do). The class bodies are unchanged except
11 silent except-pass handlers converted to logger.debug (the
fantasy_draft_view tranche-2 precedent); only the header imports
they always relied on moved with them, and GameSaveManager is
imported from save_load_system. save_load_system re-exports
SaveLoadView/SaveLoadWindow/SAVE_UI_AVAILABLE/_SAVE_UI_IMPORT_ERROR
lazily, so existing importers are untouched and the native core
import never pulls this module (or tkinter/customtkinter) in. This
module is the quarantine candidate once the re-export is dropped.
Guards: tests/test_item10_delete_debt.py (zero except-pass, view
surface re-exported, core size ratchet) and
tests/test_r18_bundle_hygiene.py (closure/allowlist, Tk-blocked
import).
"""
import logging
import os
from datetime import datetime

logger = logging.getLogger(__name__)

# Tk/CTk are ONLY for the legacy SaveLoadView in this module. This
# module must still import when tkinter/customtkinter are absent
# (native bundle hard-excludes both; it is in the r18 closure via
# save_load_system's lazy re-export) -- the view then raises a
# visible RuntimeError on construction instead of killing the
# save/load core at import, as a missing customtkinter once did
# (GameManager swallowed it, save_manager silently became None).
_SAVE_UI_IMPORT_ERROR = None
try:
    import tkinter as tk
except Exception as _e:  # pragma: no cover - depends on install
    tk = None
    _SAVE_UI_IMPORT_ERROR = f"tkinter unavailable: {_e}"
# ttk/filedialog are only used by the legacy Tk SaveLoadView;
# importing them at module import taxed every native/headless
# startup (~60ms importtime) for a screen it never opens.
ttk = filedialog = None


def _ensure_legacy_ui_imports():
    global ttk, filedialog
    if ttk is None or filedialog is None:
        from tkinter import ttk as _ttk, filedialog as _fd
        ttk, filedialog = _ttk, _fd
try:
    from popup_system import InGamePopup, simpledialog
except Exception as _e:
    _SAVE_UI_IMPORT_ERROR = _SAVE_UI_IMPORT_ERROR or f"popup_system unavailable: {_e}"

    InGamePopup = object
    simpledialog = None
try:
    import customtkinter as ctk
    _CTK_AVAILABLE = True
except Exception as _e:
    _CTK_AVAILABLE = False
    _SAVE_UI_IMPORT_ERROR = _SAVE_UI_IMPORT_ERROR or f"customtkinter unavailable: {_e}"

    class _CtkStub:
        CTkFrame = object
        def __getattr__(self, name):
            raise RuntimeError(
                "legacy Tk save view unavailable: "
                + str(_SAVE_UI_IMPORT_ERROR)
                + ". The native save screen does not need it.")
    ctk = _CtkStub()
# Pinned constant (fix2 lane B): was imported from ctk_theme
# (BG="#0e0e11" there), which dragged the Tk theme module into the
# native bundle closure for one color used by the legacy Tk view.
BG = "#0e0e11"

#: True when the legacy Tk/CTk save view can actually be constructed.
SAVE_UI_AVAILABLE = bool(_CTK_AVAILABLE and tk is not None)


from save_load_system import GameSaveManager, delete_save, rename_save


class SaveLoadView(ctk.CTkFrame):
    """UI view for saving and loading games (full-screen).

    Blocking callers (e.g. the exit-to-desktop flow) should pass
    ``on_done`` -- it is called with a result dict
    ``{'saved': bool, 'cancelled': bool, 'loaded': bool,
    'loaded_path': str|None}`` before the view closes.
    """

    def __init__(self, parent, app=None, mode='save', on_done=None):
        if not SAVE_UI_AVAILABLE:
            raise RuntimeError(
                "legacy Tk save view unavailable: "
                + str(_SAVE_UI_IMPORT_ERROR)
                + ". Use the native save screen; saving/loading "
                  "themselves do not need Tk/CTk.")
        _ensure_legacy_ui_imports()
        ctk.CTkFrame.__init__(self, parent)
        self.app = app if app is not None else parent
        self._close_screen = None  # set by show_screen() or the SaveLoadWindow wrapper
        self.configure(fg_color=BG)
        self.mode = mode  # 'save' or 'load'
        self.on_done = on_done
        self.save_manager = GameSaveManager(self.app)
        self.save_completed = False  # Flag for exit handling
        self.loaded_file_path = None  # For load mode integration
        self.was_cancelled = False  # Track if dialog was cancelled

        self._create_interface()
        self._refresh_file_list()


    def _show_banner(self, text, kind="info"):
        """Show an in-view message banner (replaces messagebox popups)."""
        colors = {"info": ("#1a3a5c", "#4a9eff"), "error": ("#5c1a1a", "#ff6b6b"),
                  "warn": ("#5c4a1a", "#ffcc00"), "ok": ("#1a5c2a", "#51cf66")}
        bg, fg = colors.get(kind, colors["info"])
        banner = getattr(self, "_banner", None)
        if banner is None:
            try:
                import customtkinter as ctk
                banner = ctk.CTkLabel(self, text="", fg_color=bg, text_color=fg,
                                      corner_radius=6)
                banner.pack(fill="x", padx=12, pady=(8, 0))
                try:
                    banner.lower()
                except Exception:
                    logger.debug("save_load_view: suppressed", exc_info=True)
                self._banner = banner
            except Exception:
                return
        banner.configure(text=text, fg_color=bg, text_color=fg)
        # auto-clear after 6s
        try:
            after = getattr(self, "_banner_after", None)
            if after:
                self.after_cancel(after)
            self._banner_after = self.after(6000, lambda: banner.configure(text=""))
        except Exception:
            logger.debug("save_load_view: suppressed", exc_info=True)

    def _ask_confirm(self, text, on_yes, on_no=None):
        """Show an in-view Yes/No panel (replaces messagebox.askyesno)."""
        old = getattr(self, "_confirm_panel", None)
        if old is not None:
            try:
                old.destroy()
            except Exception:
                logger.debug("save_load_view: suppressed", exc_info=True)
        import customtkinter as ctk
        panel = ctk.CTkFrame(self, fg_color="#2a2a3a", corner_radius=8)
        # Overlay centered: packing appended the panel below the file
        # list, pushing Yes/No below the fold -- load could never be
        # confirmed at normal window sizes.
        panel.place(relx=0.5, rely=0.5, anchor="center")
        panel.lift()
        ctk.CTkLabel(panel, text=text, wraplength=520).pack(padx=12, pady=(10, 6))
        btns = ctk.CTkFrame(panel, fg_color="transparent")
        btns.pack(pady=(0, 10))

        def _yes():
            try:
                panel.destroy()
            except Exception:
                logger.debug("save_load_view: suppressed", exc_info=True)
            self._confirm_panel = None
            on_yes()

        def _no():
            try:
                panel.destroy()
            except Exception:
                logger.debug("save_load_view: suppressed", exc_info=True)
            self._confirm_panel = None
            if on_no:
                on_no()

        ctk.CTkButton(btns, text="Yes", command=_yes, width=90).pack(side="left", padx=6)
        ctk.CTkButton(btns, text="No", command=_no, width=90).pack(side="left", padx=6)
        self._confirm_panel = panel

    def close_view(self):
        """Close this screen (dashboard in screen mode, card in popup mode)."""
        fn = getattr(self, '_close_screen', None)
        if callable(fn):
            fn()
        else:
            self.destroy()

    def refresh(self):
        """Re-entrant refresh for screen-cache hits (gating Phase 1).

        Mode is fixed per screen id ('save_game' <-> mode='save',
        'load_game' <-> mode='load'), so the refresh only re-syncs the
        save lists -- a parked view never shows stale saves. In-progress
        input (typed save name, open confirm panels) is left alone.
        """
        try:
            self._refresh_file_list()
        except Exception:
            logger.debug("save_load_view: suppressed", exc_info=True)
        try:
            self._refresh_quick_save_slots()
        except Exception:
            logger.debug("save_load_view: suppressed", exc_info=True)

    def _notify_done(self, result):
        """Fire the on_done callback (blocking-flow replacement)."""
        cb = getattr(self, 'on_done', None)
        if callable(cb):
            try:
                cb(result)
            except Exception:
                logger.debug("save_load_view: suppressed", exc_info=True)

    def _result(self):
        return {'saved': self.save_completed,
                'cancelled': self.was_cancelled,
                'loaded': self.loaded_file_path is not None,
                'loaded_path': self.loaded_file_path}

    def on_window_close(self):
        """Handle window close events (X button, Alt+F4, Cancel buttons)."""
        # Set appropriate flags based on whether save was completed
        if not self.save_completed:
            self.was_cancelled = True

        self._notify_done(self._result())
        self.close_view()

    def _create_interface(self):
        """Create the save/load interface"""
        main_frame = ttk.Frame(self, style='Content.TFrame')
        main_frame.pack(fill='both', expand=True, padx=20, pady=20)

        # Title
        title_text = f"{'Save Game' if self.mode == 'save' else 'Load Game'}"
        title_label = ttk.Label(main_frame, text=title_text, style='Title.TLabel',
                               font=(self.app.FONT_FAMILY, 20, 'bold'))
        title_label.pack(pady=(0, 20))

        if self.mode == 'save':
            self._create_save_interface(main_frame)
        else:
            self._create_load_interface(main_frame)

    def _create_save_interface(self, parent):
        """Create enhanced save game interface"""
        # Create notebook for organized save interface
        save_notebook = ttk.Notebook(parent, style='TNotebook')
        save_notebook.pack(fill='both', expand=True)

        # Quick Save Tab
        quick_tab = ttk.Frame(save_notebook, style='Content.TFrame')
        save_notebook.add(quick_tab, text="Quick Save")
        self._create_quick_save_tab(quick_tab)

        # Advanced Save Tab
        advanced_tab = ttk.Frame(save_notebook, style='Content.TFrame')
        save_notebook.add(advanced_tab, text="Advanced Save")
        self._create_advanced_save_tab(advanced_tab)

        # Manage Saves Tab
        manage_tab = ttk.Frame(save_notebook, style='Content.TFrame')
        save_notebook.add(manage_tab, text="Manage Saves")
        self._create_manage_saves_tab(manage_tab)

    def _create_quick_save_tab(self, parent):
        """Create quick save interface"""
        # Game preview
        preview_frame = ttk.LabelFrame(parent, text="Current Game", style='Card.TLabelframe')
        preview_frame.pack(fill='x', padx=10, pady=10)

        preview_content = self._get_game_preview()
        preview_label = ttk.Label(preview_frame, text=preview_content,
                                 style='Card.TLabel', justify='left')
        preview_label.pack(padx=10, pady=10, anchor='w')

        # Quick save slots
        slots_frame = ttk.LabelFrame(parent, text="Quick Save Slots", style='Card.TLabelframe')
        slots_frame.pack(fill='both', expand=True, padx=10, pady=10)

        # Kept so _refresh_quick_save_slots can rebuild the slot rows
        # in place after a quick save, without rebuilding the whole tab.
        self._quick_slots_frame = slots_frame
        self._create_quick_save_slots(slots_frame)

        # Quick save buttons
        quick_buttons_frame = ttk.Frame(parent, style='Content.TFrame')
        quick_buttons_frame.pack(fill='x', padx=10, pady=10)

        ttk.Button(quick_buttons_frame, text="Cancel",
                  command=self.on_window_close,
                  style='TButton').pack(side='right')

    def _create_advanced_save_tab(self, parent):
        """Create advanced save interface with full customization"""
        # Save naming section
        naming_frame = ttk.LabelFrame(parent, text="Save Details", style='Card.TLabelframe')
        naming_frame.pack(fill='x', padx=10, pady=10)

        # Save name with suggestions
        name_row = ttk.Frame(naming_frame, style='Content.TFrame')
        name_row.pack(fill='x', padx=10, pady=5)

        ttk.Label(name_row, text="Save Name:", style='Content.TLabel').pack(side='left')

        self.save_name_var = tk.StringVar()
        name_entry = ttk.Entry(name_row, textvariable=self.save_name_var,
                              style='TEntry', width=30)
        name_entry.pack(side='left', padx=(10, 5))

        # Generate suggested names
        suggestions_btn = ttk.Button(name_row, text="Suggestions",
                                   command=self._show_name_suggestions,
                                   style='TButton')
        suggestions_btn.pack(side='left', padx=5)

        # Set default name
        self._set_default_save_name()

        # Save description
        desc_row = ttk.Frame(naming_frame, style='Content.TFrame')
        desc_row.pack(fill='x', padx=10, pady=5)

        ttk.Label(desc_row, text="Description:", style='Content.TLabel').pack(anchor='w')

        self.description_text = tk.Text(desc_row, height=3, width=50, wrap='word',
                                       font=(self.app.FONT_FAMILY, 9))
        self.description_text.pack(fill='x', pady=(5, 0))

        # Save category/folder
        category_row = ttk.Frame(naming_frame, style='Content.TFrame')
        category_row.pack(fill='x', padx=10, pady=5)

        ttk.Label(category_row, text="Category:", style='Content.TLabel').pack(side='left')

        self.category_var = tk.StringVar()
        category_combo = ttk.Combobox(category_row, textvariable=self.category_var,
                                     values=self._get_save_categories(),
                                     style='TCombobox', width=20)
        category_combo.pack(side='left', padx=(10, 0))
        category_combo.set("General")

        # Save options
        options_frame = ttk.LabelFrame(parent, text="Save Options", style='Card.TLabelframe')
        options_frame.pack(fill='x', padx=10, pady=10)

        options_grid = ttk.Frame(options_frame, style='Content.TFrame')
        options_grid.pack(fill='x', padx=10, pady=10)

        self.compress_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(options_grid, text="Compress save file (recommended)",
                       variable=self.compress_var, style='TCheckbutton').grid(row=0, column=0, sticky='w')

        self.backup_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(options_grid, text="Create backup of existing save",
                       variable=self.backup_var, style='TCheckbutton').grid(row=1, column=0, sticky='w')

        self.auto_screenshot_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(options_grid, text="Save screenshot for preview",
                       variable=self.auto_screenshot_var, style='TCheckbutton').grid(row=0, column=1, sticky='w', padx=(20, 0))

        self.include_stats_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(options_grid, text="Include detailed statistics",
                       variable=self.include_stats_var, style='TCheckbutton').grid(row=1, column=1, sticky='w', padx=(20, 0))

        # Save buttons
        buttons_frame = ttk.Frame(parent, style='Content.TFrame')
        buttons_frame.pack(fill='x', padx=10, pady=10)

        save_btn = ttk.Button(buttons_frame, text="Save Game",
                             command=self._advanced_save_game,
                             style='Accent.TButton')
        save_btn.pack(side='left', padx=(0, 10))

        save_as_btn = ttk.Button(buttons_frame, text="Save As...",
                                command=self._save_as_dialog,
                                style='TButton')
        save_as_btn.pack(side='left', padx=(0, 10))

        cancel_btn = ttk.Button(buttons_frame, text="Cancel",
                               command=self.on_window_close,
                               style='TButton')
        cancel_btn.pack(side='right')

    def _create_manage_saves_tab(self, parent):
        """Create save file management interface"""
        # File operations toolbar
        toolbar_frame = ttk.Frame(parent, style='Content.TFrame')
        toolbar_frame.pack(fill='x', padx=10, pady=10)

        ttk.Button(toolbar_frame, text="Open Save Folder",
                  command=self._open_save_folder, style='TButton').pack(side='left', padx=(0, 5))

        ttk.Button(toolbar_frame, text="Export Save",
                  command=self._export_save, style='TButton').pack(side='left', padx=5)

        ttk.Button(toolbar_frame, text="Import Save",
                  command=self._import_save, style='TButton').pack(side='left', padx=5)

        ttk.Button(toolbar_frame, text="Delete Selected",
                  command=self._delete_selected_save, style='TButton').pack(side='left', padx=5)

        # Enhanced file list with more details
        self._create_enhanced_file_list(parent, "Save File Manager")

    def _create_quick_save_slots(self, parent):
        """Create quick save slots interface"""
        slots_info = self._get_quick_save_slots()

        for i in range(6):  # 6 quick save slots
            slot_frame = ttk.Frame(parent, style='Content.TFrame')
            slot_frame.pack(fill='x', padx=10, pady=5)

            slot_info = slots_info.get(f"slot_{i+1}", {})

            # Slot number
            slot_label = ttk.Label(slot_frame, text=f"Slot {i+1}:",
                                  style='Content.TLabel', width=8)
            slot_label.pack(side='left')

            if slot_info:
                # Existing save
                info_text = f"{slot_info['name']} - {slot_info['date']} - {slot_info['team']}"
                info_label = ttk.Label(slot_frame, text=info_text,
                                      style='Content.TLabel', width=50)
                info_label.pack(side='left', padx=(5, 0))

                ttk.Button(slot_frame, text="Overwrite",
                          command=lambda s=i+1: self._quick_save_to_slot(s),
                          style='TButton').pack(side='right', padx=(0, 5))

                ttk.Button(slot_frame, text="Load",
                          command=lambda s=i+1: self._quick_load_from_slot(s),
                          style='TButton').pack(side='right', padx=5)
            else:
                # Empty slot
                empty_label = ttk.Label(slot_frame, text="<Empty Slot>",
                                       style='Content.TLabel', foreground='gray')
                empty_label.pack(side='left', padx=(5, 0))

                ttk.Button(slot_frame, text="Save Here",
                          command=lambda s=i+1: self._quick_save_to_slot(s),
                          style='TButton').pack(side='right')

    def _create_enhanced_file_list(self, parent, title):
        """Create enhanced file list with more details"""
        list_frame = ttk.LabelFrame(parent, text=title, style='Card.TLabelframe')
        list_frame.pack(fill='both', expand=True, padx=10, pady=10)

        # Enhanced columns with more information
        columns = {
            'filename': ('File Name', 180),
            'description': ('Description', 200),
            'team': ('Team', 120),
            'date': ('Game Date', 100),
            'size': ('Size', 80),
            'modified': ('Last Modified', 130),
            'category': ('Category', 80),
            'type': ('Type', 80),
            'filepath': ('', 0)  # Hidden column for storing file paths
        }

        self.file_tree = ttk.Treeview(list_frame, columns=list(columns.keys()),
                                     show='headings', height=12)

        for col_id, (header, width) in columns.items():
            self.file_tree.heading(col_id, text=header, command=lambda c=col_id: self._sort_files(c))
            self.file_tree.column(col_id, width=width, anchor='w')

        # Scrollbars
        v_scrollbar = ttk.Scrollbar(list_frame, orient='vertical', command=self.file_tree.yview)
        h_scrollbar = ttk.Scrollbar(list_frame, orient='horizontal', command=self.file_tree.xview)
        self.file_tree.configure(yscrollcommand=v_scrollbar.set, xscrollcommand=h_scrollbar.set)

        self.file_tree.grid(row=0, column=0, sticky='nsew', padx=10, pady=10)
        v_scrollbar.grid(row=0, column=1, sticky='ns', pady=10)
        h_scrollbar.grid(row=1, column=0, sticky='ew', padx=10)

        list_frame.grid_rowconfigure(0, weight=1)
        list_frame.grid_columnconfigure(0, weight=1)

        # Context menu for file operations
        self._create_file_context_menu()

        # Bind selection event
        self.file_tree.bind('<<TreeviewSelect>>', self._on_enhanced_file_select)
        self.file_tree.bind('<Double-1>', self._on_file_double_click)
        self.file_tree.bind('<Button-3>', self._show_file_context_menu)

    def _create_load_interface(self, parent):
        """Create load game interface"""
        # Load instructions
        instruction_label = ttk.Label(parent,
                                    text="Select a save file to load:",
                                    style='Content.TLabel')
        instruction_label.pack(pady=(0, 10))

        # File list (enhanced: has the filepath column _refresh_file_list needs)
        self._create_enhanced_file_list(parent, "Available Save Files")

        # Load buttons
        load_buttons_frame = ttk.Frame(parent, style='Content.TFrame')
        load_buttons_frame.pack(fill='x', pady=(10, 0))

        self.load_btn = ttk.Button(load_buttons_frame, text="Load Selected Game",
                                  command=self._load_game, style='Accent.TButton',
                                  state='disabled')
        self.load_btn.pack(side='left')

        cancel_btn = ttk.Button(load_buttons_frame, text="Cancel",
                               command=self.on_window_close,
                               style='TButton')
        cancel_btn.pack(side='right')

    def _create_file_list(self, parent, title):
        """Create the file list display"""
        list_frame = ttk.LabelFrame(parent, text=title, style='Card.TLabelframe')
        list_frame.pack(fill='both', expand=True, pady=(10, 0))

        # Create treeview for file list
        columns = {
            'filename': ('File Name', 200),
            'size': ('Size', 80),
            'modified': ('Last Modified', 150),
            'type': ('Type', 80)
        }

        self.file_tree = ttk.Treeview(list_frame, columns=list(columns.keys()),
                                     show='headings', height=15)

        for col_id, (header, width) in columns.items():
            self.file_tree.heading(col_id, text=header)
            self.file_tree.column(col_id, width=width, anchor='w')

        # Scrollbar for file list
        scrollbar = ttk.Scrollbar(list_frame, orient='vertical', command=self.file_tree.yview)
        self.file_tree.configure(yscrollcommand=scrollbar.set)

        self.file_tree.pack(side='left', fill='both', expand=True, padx=(10, 0), pady=10)
        scrollbar.pack(side='right', fill='y', pady=10)

        # Bind selection event for load mode
        if self.mode == 'load':
            self.file_tree.bind('<<TreeviewSelect>>', self._on_file_select)
            self.file_tree.bind('<Double-1>', self._on_file_double_click)

    def _refresh_file_list(self):
        """Refresh the list of save files with enhanced information"""
        # Clear existing items
        for item in self.file_tree.get_children():
            self.file_tree.delete(item)

        # Get save files with enhanced metadata
        save_files = self.save_manager.get_save_files()

        for save_file in save_files:
            filename = save_file['filename']
            description = save_file.get('description', '')[:50] + ('...' if len(save_file.get('description', '')) > 50 else '')
            team = save_file.get('team', 'Unknown')
            game_date = save_file.get('game_date', 'Unknown')
            if game_date != 'Unknown' and len(game_date) > 10:
                try:
                    game_date = game_date[:10]  # Show just the date part
                except:
                    logger.debug("save_load_view: suppressed", exc_info=True)

            size_mb = round(save_file['size'] / (1024 * 1024), 2)
            modified = save_file['modified'].strftime("%m/%d %H:%M")
            category = save_file.get('category', 'General')
            file_type = "Autosave" if save_file['is_autosave'] else "Manual"

            values = (filename, description, team, game_date, f"{size_mb} MB", modified, category, file_type)

            item_id = self.file_tree.insert('', 'end', values=values)
            # Store full file info as item data
            self.file_tree.set(item_id, 'filepath', save_file['filepath'])

    def _on_file_select(self, event):
        """Handle file selection in load mode"""
        if self.mode == 'load':
            selection = self.file_tree.selection()
            self.load_btn.config(state='normal' if selection else 'disabled')

    def _on_file_double_click(self, event):
        """Handle double-click on file in load mode"""
        if self.mode == 'load':
            self._load_game()
    def _save_game(self):
        """Save the current game using basic interface"""
        save_name = self.save_name_var.get().strip()
        if not save_name:
            self._show_banner("Please enter a save name", "error")
            return

        # Add .hm extension if not present
        if not save_name.endswith('.hm'):
            save_name += '.hm'

        # Check if file already exists
        filepath = os.path.join(self.save_manager.save_directory, save_name)
        if os.path.exists(filepath):
            self._ask_confirm(f"Save file '{save_name}' already exists. Overwrite?",
                              lambda: self._do_save_game(save_name))
            return
        self._do_save_game(save_name)

    def _do_save_game(self, save_name):
        """Perform the actual save (after overwrite confirmation)."""
        # Perform save
        success = self.save_manager.save_game(save_name, self.compress_var.get())

        if success:
            self._show_banner(f"Game saved successfully as '{save_name}'", "ok")
            self._refresh_file_list()
            self.save_completed = True  # Flag for exit handling
            self.app.on_game_saved()
            # Close the view after successful save
            self._notify_done(self._result())
            self.close_view()
        else:
            self._show_banner("Failed to save game", "error")

    def _advanced_save_game(self):
        """Save game with advanced options"""
        save_name = self.save_name_var.get().strip()
        if not save_name:
            self._show_banner("Please enter a save name", "error")
            return

        # Add .hm extension if not present
        if not save_name.endswith('.hm'):
            save_name += '.hm'

        # Create category folder if needed
        category = self.category_var.get().strip()
        if category and category != "General":
            category_dir = os.path.join(self.save_manager.save_directory, category)
            if not os.path.exists(category_dir):
                os.makedirs(category_dir)
            filepath = os.path.join(category_dir, save_name)
        else:
            filepath = os.path.join(self.save_manager.save_directory, save_name)

        # Check if file already exists and handle backup
        if os.path.exists(filepath):
            self._ask_confirm(f"Save file '{save_name}' already exists. Overwrite?",
                              lambda: self._do_advanced_save(save_name, filepath, category))
            return

        self._do_advanced_save(save_name, filepath, category)

    def _do_advanced_save(self, save_name, filepath, category):
        """Perform the advanced save (after overwrite confirmation)."""
        if os.path.exists(filepath) and self.backup_var.get():
            backup_name = f"{save_name}.backup"
            backup_path = os.path.join(os.path.dirname(filepath), backup_name)
            try:
                import shutil
                shutil.copy2(filepath, backup_path)
                print(f"Backup created: {backup_path}")
            except Exception as e:
                print(f"Failed to create backup: {e}")
        # Prepare enhanced save data
        enhanced_data = {
            'description': self.description_text.get('1.0', 'end-1c').strip(),
            'category': category,
            'include_stats': self.include_stats_var.get(),
            'screenshot': self.auto_screenshot_var.get()
        }

        # Perform enhanced save
        success = self.save_manager.save_enhanced_game(save_name,
                                                      self.compress_var.get(),
                                                      enhanced_data,
                                                      filepath)

        if success:
            self._show_banner(f"Game saved successfully as '{save_name}'", "ok")
            self._refresh_file_list()
            self.save_completed = True  # Flag for exit handling
            self.app.on_game_saved()
            # Close the view after successful save
            self._notify_done(self._result())
            self.close_view()
        else:
            self._show_banner("Failed to save game", "error")

    def _save_as_dialog(self):
        """Open save as dialog"""
        from tkinter import filedialog

        filename = filedialog.asksaveasfilename(
            title="Save Game As...",
            defaultextension=".hm",
            filetypes=[("Hockey Manager Save", "*.hm"), ("All Files", "*.*")],
            initialdir=self.save_manager.save_directory
        )

        if filename:
            # Extract just the filename for the entry
            import os
            base_name = os.path.basename(filename)
            self.save_name_var.set(base_name.replace('.hm', ''))
            self._advanced_save_game()

    def _quick_save_to_slot(self, slot_number):
        """Save to a quick save slot"""
        slot_name = f"QuickSave_Slot_{slot_number}"

        # Create quick save data
        enhanced_data = {
            'description': f"Quick Save Slot {slot_number}",
            'category': 'QuickSaves',
            'include_stats': True,
            'screenshot': False,
            'slot_number': slot_number
        }

        # Ensure QuickSaves directory exists
        quick_saves_dir = os.path.join(self.save_manager.save_directory, "QuickSaves")
        if not os.path.exists(quick_saves_dir):
            os.makedirs(quick_saves_dir)

        filepath = os.path.join(quick_saves_dir, f"{slot_name}.hm")

        success = self.save_manager.save_enhanced_game(slot_name + ".hm", True, enhanced_data, filepath)

        if success:
            self._show_banner(f"Game saved to Quick Save Slot {slot_number}", "ok")
            self._refresh_quick_save_slots()
            self.save_completed = True  # Flag for exit handling
            self.app.on_game_saved()
            # Close the view after successful quick save
            self._notify_done(self._result())
            self.close_view()
        else:
            self._show_banner(f"Failed to save to slot {slot_number}", "error")

    def _quick_load_from_slot(self, slot_number):
        """Load from a quick save slot"""
        slot_name = f"QuickSave_Slot_{slot_number}.hm"
        filepath = os.path.join(self.save_manager.save_directory, "QuickSaves", slot_name)

        if os.path.exists(filepath):
            def _load():
                if not self.save_manager.load_game(filepath):
                    self._show_banner(
                        f"Quick Save Slot {slot_number} could not be loaded",
                        "error")
            self._ask_confirm(
                f"Load Quick Save Slot {slot_number}? Anything since your "
                "last save will be lost.", _load)
        else:
            self._show_banner(f"Quick Save Slot {slot_number} is empty", "error")

    def _get_game_preview(self):
        """Get current game state preview"""
        try:
            preview_lines = []

            if hasattr(self.app, 'user_team') and self.app.user_team:
                preview_lines.append(f"Team: {self.app.user_team.team_name}")

                # Add roster info
                roster_count = len(getattr(self.app.user_team, 'roster', []))
                preview_lines.append(f"Roster Size: {roster_count} players")

            if hasattr(self.app, 'current_date'):
                preview_lines.append(f"Current Date: {self.app.current_date}")

            if hasattr(self.app, 'league') and self.app.league:
                preview_lines.append(f"Season: {getattr(self.app.league, 'season_year', 'Unknown')}")

            # Add record if available
            if hasattr(self.app, 'user_team') and self.app.user_team:
                wins = getattr(self.app.user_team, 'wins', 0)
                losses = getattr(self.app.user_team, 'losses', 0)
                preview_lines.append(f"Record: {wins}-{losses}")

            return "\n".join(preview_lines) if preview_lines else "Game information not available"

        except Exception as e:
            return f"Error getting game preview: {str(e)}"

    def _set_default_save_name(self):
        """Set a smart default save name"""
        suggestions = self._generate_name_suggestions()
        if suggestions:
            self.save_name_var.set(suggestions[0])
        else:
            # Fallback to timestamp
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            self.save_name_var.set(f"HockeyManager_{timestamp}")

    def _generate_name_suggestions(self):
        """Generate smart save name suggestions"""
        suggestions = []

        try:
            # Base info
            team_name = "HockeyManager"
            if hasattr(self.app, 'user_team') and self.app.user_team:
                team_name = self.app.user_team.team_name.replace(" ", "_")

            # Date info
            now = datetime.now()
            date_str = now.strftime("%Y%m%d")
            time_str = now.strftime("%H%M")

            # Game date if available
            game_date_str = ""
            if hasattr(self.app, 'current_date'):
                game_date_str = self.app.current_date.strftime("%m_%d")

            # Season info
            season_str = ""
            if hasattr(self.app, 'league') and self.app.league:
                season_str = f"_{getattr(self.app.league, 'season_year', '')}"

            # Generate suggestions
            suggestions.extend([
                f"{team_name}_{date_str}_{time_str}",
                f"{team_name}_Season{season_str}_{game_date_str}" if season_str and game_date_str else f"{team_name}_{date_str}",
                f"{team_name}_Backup_{date_str}",
                f"{team_name}_Milestone_{date_str}",
                f"Save_{team_name}_{now.strftime('%b%d')}"
            ])

            # Filter out empty suggestions
            suggestions = [s for s in suggestions if s and not s.endswith('_')]

        except Exception as e:
            print(f"Error generating suggestions: {e}")
            suggestions = [f"HockeyManager_{datetime.now().strftime('%Y%m%d_%H%M%S')}"]

        return suggestions[:5]  # Return top 5 suggestions

    def _show_name_suggestions(self):
        """Show save name suggestions dialog"""
        suggestions = self._generate_name_suggestions()

        # Create suggestion window
        suggestion_window = InGamePopup(self)
        suggestion_window.title("Save Name Suggestions")
        suggestion_window.geometry("400x300")
        suggestion_window.configure(background=self.app.BG_COLOR)

        ttk.Label(suggestion_window, text="Choose a save name:",
                 style='Content.TLabel').pack(pady=10)

        # Suggestions listbox
        listbox_frame = ttk.Frame(suggestion_window, style='Content.TFrame')
        listbox_frame.pack(fill='both', expand=True, padx=20, pady=10)

        suggestions_listbox = tk.Listbox(listbox_frame, height=10,
                                        font=(self.app.FONT_FAMILY, 10))
        suggestions_listbox.pack(fill='both', expand=True)

        for suggestion in suggestions:
            suggestions_listbox.insert('end', suggestion)

        # Buttons
        button_frame = ttk.Frame(suggestion_window, style='Content.TFrame')
        button_frame.pack(pady=10)

        def use_selected():
            selection = suggestions_listbox.curselection()
            if selection:
                self.save_name_var.set(suggestions[selection[0]])
            suggestion_window.destroy()

        ttk.Button(button_frame, text="Use Selected", command=use_selected,
                  style='Accent.TButton').pack(side='left', padx=5)
        ttk.Button(button_frame, text="Cancel", command=suggestion_window.destroy,
                  style='TButton').pack(side='left', padx=5)

        # Select first suggestion by default
        if suggestions:
            suggestions_listbox.selection_set(0)

    def _get_save_categories(self):
        """Get list of save categories"""
        categories = ["General", "Milestones", "Backups", "Experiments", "Seasons"]

        # Add existing categories from save directory
        try:
            save_dir = self.save_manager.save_directory
            if os.path.exists(save_dir):
                for item in os.listdir(save_dir):
                    item_path = os.path.join(save_dir, item)
                    if os.path.isdir(item_path) and item not in categories:
                        categories.append(item)
        except Exception as e:
            print(f"Error reading categories: {e}")

        return sorted(categories)

    def _get_quick_save_slots(self):
        """Get information about quick save slots"""
        slots = {}
        quick_saves_dir = os.path.join(self.save_manager.save_directory, "QuickSaves")

        if os.path.exists(quick_saves_dir):
            for i in range(1, 7):  # Slots 1-6
                slot_file = f"QuickSave_Slot_{i}.hm"
                slot_path = os.path.join(quick_saves_dir, slot_file)

                if os.path.exists(slot_path):
                    try:
                        # Get file info
                        stat = os.stat(slot_path)
                        modified = datetime.fromtimestamp(stat.st_mtime)

                        # Try to get save data for more info
                        save_data = self.save_manager._load_save_metadata(slot_path)
                        team_name = save_data.get('user_team', 'Unknown') if save_data else 'Unknown'

                        slots[f"slot_{i}"] = {
                            'name': f"Quick Save {i}",
                            'date': modified.strftime("%m/%d %H:%M"),
                            'team': team_name,
                            'filepath': slot_path
                        }
                    except Exception as e:
                        print(f"Error reading slot {i}: {e}")

        return slots

    def _refresh_quick_save_slots(self):
        """Refresh the quick save slots display in place.

        Rebuilds the slot rows inside the existing slots frame so the
        Quick Save tab shows a just-written slot immediately, without
        rebuilding the whole view.
        """
        frame = getattr(self, '_quick_slots_frame', None)
        if frame is None:
            return
        try:
            if not frame.winfo_exists():
                return
            for child in frame.winfo_children():
                child.destroy()
        except Exception:
            return
        try:
            self._create_quick_save_slots(frame)
        except Exception as e:
            print(f"Error refreshing quick save slots: {e}")

    def _open_save_folder(self):
        """Open the saves folder in file explorer"""
        import subprocess
        import os

        save_dir = self.save_manager.save_directory
        if os.path.exists(save_dir):
            try:
                # Windows
                if os.name == 'nt':
                    subprocess.run(['explorer', save_dir])
                # macOS
                elif os.name == 'posix' and 'darwin' in os.uname().sysname.lower():
                    subprocess.run(['open', save_dir])
                # Linux
                else:
                    subprocess.run(['xdg-open', save_dir])
            except Exception as e:
                self._show_banner(f"Could not open save folder: {e}", "error")
        else:
            self._show_banner("Save folder does not exist", "error")

    def _export_save(self):
        """Export selected save file"""
        selection = self.file_tree.selection()
        if not selection:
            self._show_banner("Please select a save file to export", "warn")
            return

        # Get selected file path
        item = selection[0]
        filepath = self.file_tree.set(item, 'filepath')

        # Ask for export location
        from tkinter import filedialog
        export_path = filedialog.asksaveasfilename(
            title="Export Save File",
            defaultextension=".hm",
            filetypes=[("Hockey Manager Save", "*.hm"), ("All Files", "*.*")]
        )

        if export_path:
            try:
                import shutil
                shutil.copy2(filepath, export_path)
                self._show_banner(f"Save file exported to:\n{export_path}", "ok")
            except Exception as e:
                self._show_banner(f"Failed to export save file:\n{str(e)}", "error")

    def _import_save(self):
        """Import a save file"""
        from tkinter import filedialog

        import_path = filedialog.askopenfilename(
            title="Import Save File",
            filetypes=[("Hockey Manager Save", "*.hm"), ("All Files", "*.*")]
        )

        if import_path:
            try:
                import shutil
                import os

                # Get destination path
                filename = os.path.basename(import_path)
                dest_path = os.path.join(self.save_manager.save_directory, filename)

                # Check if file already exists
                if os.path.exists(dest_path):
                    self._ask_confirm(f"A save file named '{filename}' already exists. Overwrite?",
                                      lambda: self._do_import_file(import_path, dest_path))
                    return

                self._do_import_file(import_path, dest_path)

            except Exception as e:
                self._show_banner(f"Failed to import save file:\n{str(e)}", "error")

    def _do_import_file(self, import_path, dest_path):
        """Copy the import file (after overwrite confirmation)."""
        import shutil
        shutil.copy2(import_path, dest_path)
        self._show_banner("Save file imported successfully", "ok")
        self._refresh_file_list()

    def _delete_selected_save(self):
        """Delete selected save file"""
        selection = self.file_tree.selection()
        if not selection:
            self._show_banner("Please select a save file to delete", "warn")
            return

        # Get selected file info
        item = selection[0]
        filename = self.file_tree.set(item, 'filename')
        filepath = self.file_tree.set(item, 'filepath')

        # Confirm deletion
        self._ask_confirm(f"Are you sure you want to delete '{filename}'?\n\nThis action cannot be undone.",
                          lambda: self._do_delete_save(filepath, filename))

    def _do_delete_save(self, filepath, filename):
        """Delete the save file (after confirmation)."""
        try:
            delete_save(filepath)
            self._show_banner(f"Save file '{filename}' has been deleted", "ok")
            self._refresh_file_list()
        except Exception as e:
            self._show_banner(f"Failed to delete save file:\n{str(e)}", "error")

    def _sort_files(self, column):
        """Sort the Manage-Saves file list by the clicked column.

        Clicking the same header again reverses the order. Size and
        Last Modified sort numerically/chronologically; everything else
        sorts case-insensitively as text.
        """
        if column == 'filepath':
            return  # hidden bookkeeping column, nothing to sort
        reverse = (getattr(self, '_sort_column', None) == column
                   and not getattr(self, '_sort_reverse', False))
        self._sort_column = column
        self._sort_reverse = reverse

        def _key(item):
            raw = self.file_tree.set(item, column)
            if column == 'size':
                try:
                    return float(str(raw).split()[0])
                except (ValueError, IndexError):
                    return 0.0
            if column == 'modified':
                for fmt in ("%m/%d %H:%M", "%m/%d/%Y %H:%M", "%Y-%m-%d %H:%M"):
                    try:
                        from datetime import datetime
                        return datetime.strptime(str(raw).strip(), fmt)
                    except (ValueError, TypeError):
                        continue
                return str(raw)
            return str(raw).lower()

        items = list(self.file_tree.get_children(''))
        try:
            items.sort(key=_key, reverse=reverse)
        except Exception:
            return
        for index, item in enumerate(items):
            self.file_tree.move(item, '', index)
        # Keep the header honest about the current direction.
        for col_id in self.file_tree['columns']:
            try:
                base = {'filename': 'File Name', 'description': 'Description',
                        'team': 'Team', 'date': 'Game Date', 'size': 'Size',
                        'modified': 'Last Modified', 'category': 'Category',
                        'type': 'Type'}.get(col_id, '')
                arrow = ''
                if col_id == column:
                    arrow = ' \u25bc' if reverse else ' \u25b2'
                self.file_tree.heading(col_id, text=f"{base}{arrow}")
            except Exception:
                continue

    def _create_file_context_menu(self):
        """Create context menu for file operations"""
        self.context_menu = tk.Menu(self, tearoff=0)
        self.context_menu.add_command(label="Load", command=self._context_load_file)
        self.context_menu.add_command(label="Rename", command=self._context_rename_file)
        self.context_menu.add_command(label="Export", command=self._export_save)
        self.context_menu.add_separator()
        self.context_menu.add_command(label="Delete", command=self._delete_selected_save)
        self.context_menu.add_command(label="Properties", command=self._show_file_properties)

    def _show_file_context_menu(self, event):
        """Show context menu for file operations"""
        try:
            self.context_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.context_menu.grab_release()

    def _context_load_file(self):
        """Load file from context menu"""
        if hasattr(self, '_load_game'):
            self._load_game()

    def _context_rename_file(self):
        """Rename file from context menu"""
        selection = self.file_tree.selection()
        if not selection:
            return

        # Get current filename
        item = selection[0]
        current_name = self.file_tree.set(item, 'filename')
        current_path = self.file_tree.set(item, 'filepath')

        # Gating T2-Phase 3: non-modal prompt; dismiss = keep the name.
        # The answer survives save/load via the resolver (filepath in
        # resolver_args); the draft survives navigation in the session.
        from popup_system import prompt_card, cards_available

        def _do_rename(new_name):
            if not new_name or not str(new_name).strip():
                return
            try:
                new_name = os.path.basename(
                    rename_save(current_path, new_name))
                self._show_banner(f"File renamed to '{new_name}'", "ok")
                self._refresh_file_list()
            except Exception as e:
                self._show_banner(f"Failed to rename file:\n{str(e)}", "error")

        if not cards_available(self):
            # Headless: legacy blocking prompt, identical semantics.
            new_name = simpledialog.askstring(
                "Rename File",
                f"Enter new name for '{current_name}':",
                initialvalue=current_name.replace('.hm', ''))
            _do_rename(new_name)
            return

        prompt_card(
            self, "Rename File",
            f"Enter new name for '{current_name}':",
            on_answer=_do_rename,
            initial=current_name.replace('.hm', ''),
            session_id="rename_file", dialog_id="rename_file_card",
            resolver="rename_file_answer",
            resolver_args={"filepath": current_path})

    def _show_file_properties(self):
        """Show detailed properties of selected file"""
        selection = self.file_tree.selection()
        if not selection:
            return

        item = selection[0]
        filepath = self.file_tree.set(item, 'filepath')

        # Load save metadata
        try:
            save_data = self.save_manager._load_save_metadata(filepath)
            if save_data:
                self._show_save_properties_dialog(save_data, filepath)
            else:
                self._show_banner("Could not read save file properties", "error")
        except Exception as e:
            self._show_banner(f"Failed to read file properties:\n{str(e)}", "error")

    def _show_save_properties_dialog(self, save_data, filepath):
        """Show save file properties in a dialog"""
        # Create properties window
        props_window = InGamePopup(self)
        props_window.title("Save File Properties")
        props_window.geometry("500x400")
        props_window.configure(background=self.app.BG_COLOR)

        # Create scrollable text widget to show properties
        text_frame = ttk.Frame(props_window, style='Content.TFrame')
        text_frame.pack(fill='both', expand=True, padx=20, pady=20)

        text_widget = tk.Text(text_frame, wrap='word',
                             font=(self.app.FONT_FAMILY, 10))
        scrollbar = ttk.Scrollbar(text_frame, orient='vertical', command=text_widget.yview)
        text_widget.configure(yscrollcommand=scrollbar.set)

        text_widget.pack(side='left', fill='both', expand=True)
        scrollbar.pack(side='right', fill='y')

        # Format properties text
        props_text = self._format_save_properties(save_data, filepath)
        text_widget.insert('1.0', props_text)
        text_widget.config(state='disabled')

        # Close button
        ttk.Button(props_window, text="Close", command=props_window.destroy,
                  style='TButton').pack(pady=10)

    def _format_save_properties(self, save_data, filepath):
        """Format save data into readable properties text"""
        lines = []
        lines.append("=== SAVE FILE PROPERTIES ===\n")

        # File info
        lines.append(f"File Path: {filepath}")

        if os.path.exists(filepath):
            stat = os.stat(filepath)
            lines.append(f"File Size: {round(stat.st_size / (1024 * 1024), 2)} MB")
            lines.append(f"Created: {datetime.fromtimestamp(stat.st_ctime).strftime('%Y-%m-%d %H:%M:%S')}")
            lines.append(f"Modified: {datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M:%S')}")

        lines.append("")

        # Save data info
        lines.append("=== GAME DATA ===")
        lines.append(f"Save Version: {save_data.get('version', 'Unknown')}")
        lines.append(f"Saved On: {save_data.get('timestamp', 'Unknown')}")
        lines.append(f"User Team: {save_data.get('user_team', 'Unknown')}")
        lines.append(f"Season Year: {save_data.get('season_year', 'Unknown')}")
        lines.append(f"Game Date: {save_data.get('game_date', 'Unknown')}")

        # Enhanced data if available
        if 'enhanced_data' in save_data:
            enhanced = save_data['enhanced_data']
            lines.append("")
            lines.append("=== SAVE DETAILS ===")
            lines.append(f"Description: {enhanced.get('description', 'None')}")
            lines.append(f"Category: {enhanced.get('category', 'General')}")
            lines.append(f"Include Stats: {enhanced.get('include_stats', True)}")

        return "\n".join(lines)

    def _on_enhanced_file_select(self, event):
        """Handle enhanced file selection"""
        if hasattr(self, 'load_btn'):
            selection = self.file_tree.selection()
            self.load_btn.config(state='normal' if selection else 'disabled')

    def _load_game(self):
        """Load the selected game"""
        selection = self.file_tree.selection()
        if not selection:
            self._show_banner("Please select a save file to load", "error")
            return

        # Get selected file path
        item = selection[0]
        filepath = self.file_tree.set(item, 'filepath')
        filename = self.file_tree.item(item)['values'][0]

        # Confirm load
        self._ask_confirm(f"Load game from '{filename}'?\n\nThis will replace your current game progress.",
                          lambda: self._do_load_game(filepath))
        return

    def _do_load_game(self, filepath):
        """Perform the load (after confirmation)."""
        # Perform load
        success = self.save_manager.load_game(filepath)

        if success:
            # Store loaded file path for main menu integration
            self.loaded_file_path = filepath
            # Notify parent if it has the callback
            if hasattr(self.app, 'on_game_loaded'):
                self.app.on_game_loaded()
            # Close the view after successful load
            self._notify_done(self._result())
            self.close_view()
        else:
            self._show_banner("Failed to load game", "error")


class SaveLoadWindow(InGamePopup):
    """Popup wrapper around SaveLoadView (backward compatibility).

    Keeps the old modal semantics so existing wait_window() call sites
    keep working until they are converted to the on_done pattern.
    """

    def __init__(self, parent, mode='save'):
        super().__init__(parent, modal=True)
        self.title(f"{'Save' if mode == 'save' else 'Load'} Game")
        app = (getattr(parent, 'app', None)
               or getattr(parent, 'parent', None) or parent)
        self._view = SaveLoadView(self, app=app, mode=mode)
        self._view._close_screen = self.destroy
        self._view.pack(fill="both", expand=True)
        try:
            self.protocol("WM_DELETE_WINDOW", self._view.on_window_close)
        except Exception:
            logger.debug("save_load_view: suppressed", exc_info=True)

    def __getattr__(self, name):
        view = self.__dict__.get("_view")
        if view is not None:
            try:
                return getattr(view, name)
            except AttributeError:
                logger.debug("save_load_view: suppressed", exc_info=True)
        return InGamePopup.__getattr__(self, name)
