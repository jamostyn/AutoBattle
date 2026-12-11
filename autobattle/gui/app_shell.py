"""What the packaged app adds around the tabs: a menu bar (File: import card data, open the
overlay; Help: check for updates), a note when card data is missing, and a bottom bar with the
update button. ``main`` in app.py builds it once; tests give fakes for every outside action."""

import tkinter as tk
from tkinter import filedialog, ttk

from .. import card_data_import, compat, paths
from ..models import DataError
from ..updates import current
from . import update_button
from .widgets import PAD

IMPORT_TITLE = "Choose the folder that holds the card data (cards, effects, card_art)"
RESTART_NOTE = "Close and open Autobattler Helper again so everything uses the new card data."


class AppShell:
    def __init__(self, root, prompts, above, backend=None, pick_folder=None, import_data=None,
                 open_overlay=None, missing_text=None):
        """above: the widget the bars are packed before (the notebook).
        backend: the updater (None: running from source, no update button).
        The other arguments replace the real outside actions in tests."""
        self.root, self.prompts, self.above = root, prompts, above
        self.backend = current() if backend is None else (backend or None)
        self.pick_folder = pick_folder or (lambda: filedialog.askdirectory(parent=root, title=IMPORT_TITLE))
        self.import_data = import_data or card_data_import.import_card_data
        self.open_overlay = open_overlay or compat.open_overlay
        self.missing_text = missing_text or paths.missing_text
        self.update_button = None
        self.bottom = ttk.Frame(root)
        self.bottom.pack(side="bottom", fill="x", before=above)
        self.notice = ttk.Label(root, foreground="#a33", wraplength=900, justify="left")
        self.notice.pack(side="top", fill="x", padx=PAD, before=above)
        self.status = ttk.Label(self.bottom, text="")
        self.status.pack(side="left", padx=PAD)
        if self.backend:
            self.update_button = update_button.UpdateButton(self.bottom, self._restart, self.backend, self._busy)
            self.update_button.pack(side="right", padx=4, pady=2)
        self._menus()
        self.refresh_notice()

    def _menus(self):
        bar = tk.Menu(self.root)
        file_menu = tk.Menu(bar, tearoff=False)
        file_menu.add_command(label="Import card data from a folder...", command=self.import_clicked)
        file_menu.add_command(label="Open the overlay", command=self.overlay_clicked)
        bar.add_cascade(label="File", menu=file_menu)
        self.help_menu = tk.Menu(bar, tearoff=False)
        if self.update_button:
            self.help_menu.add_command(label=f"{update_button.CHECK}...", command=self.update_button.clicked)
        bar.add_cascade(label="Help", menu=self.help_menu)
        self.root.configure(menu=bar)

    def refresh_notice(self):
        text = self.missing_text()
        self.notice.configure(text=text or "")
        if not text:
            self.notice.pack_forget()
        else:
            self.notice.pack(side="top", fill="x", padx=PAD, before=self.above)
        return text

    def import_clicked(self):
        folder = self.pick_folder()
        if not folder:
            return
        try:
            summary = self.import_data(folder)
        except DataError as problem:
            self.prompts.error(str(problem))
            return
        self.refresh_notice()
        self.prompts.info(f"{summary.text()}\n\n{RESTART_NOTE}")

    def overlay_clicked(self):
        try:
            self.open_overlay()
        except OSError as problem:
            self.prompts.error(f"The overlay couldn't be started ({problem}).")

    def start(self):
        """After the window is up: say how the last update went (once), then look quietly for a new one."""
        note = getattr(self.backend, "take_note", lambda: None)()
        if note:
            self.prompts.info(note)
        if self.update_button:
            self.update_button.auto_check()

    def _busy(self, label):
        if self.update_button:
            self.help_menu.entryconfigure(0, state="disabled" if label else "normal")
        self.status.configure(text="Updating... the app will close and open again by itself."
                              if label == "Updating…" else "")

    def _restart(self):
        """The new files are in place; a helper starts the app again once this one has quit."""
        try:
            self.backend.start_again()
        finally:
            self.root.destroy()
