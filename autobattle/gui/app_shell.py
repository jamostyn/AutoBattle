"""What the packaged app adds around the tabs: a menu bar (File: import card data, open / close the
overlay, the switch that opens it by itself when Hearthstone starts; Help: check for updates), a note
when card data is missing, and a bottom bar with the update button. It also owns the overlay: every
few seconds it asks ``hearthstone_watch.AutoOverlay`` whether the game started or quit. ``main`` in
app.py builds it once; tests give fakes for every outside action."""

import traceback
import tkinter as tk
from tkinter import filedialog, ttk

from .. import card_data_import, card_data_source, compat, copy_text, data_folder, export_folder, hearthstone_watch, paths, settings
from ..models import DataError
from ..updates import current
from . import overlay as overlay_window
from . import card_data_window, update_button
from .copyable import SelectableText, read_only_text, set_text, tell_copies_to
from .log_saver import LogSaver
from .widgets import PAD, open_dialog

SAVE_EVERY = 60   # looks at the game (5 s each): save the game logs and games every ~5 minutes
IMPORT_TITLE = "Choose the folder that holds the card data (cards, effects, card_art)"
OPEN_OVERLAY, CLOSE_OVERLAY = "Open the overlay", "Close the overlay"
AUTO_LABEL = "Open the overlay when Hearthstone starts"
ORDER_LABEL = "Show the best order in the overlay"
PROBLEMS_LABEL = "Card data problems..."
SAVED_ASIDE = ("Something else changed your saved minions and warbands while the app was open, so nothing was written over "
               "them. What you see here is saved in its own file: {path}. Close the app and open it again to go on with "
               "the other version.")
DATA_FOLDER_LABEL = "Choose data folder..."
DATA_FOLDER_TITLE = "Choose the folder for your saved game logs and game records"
TEST_COPY_LABEL = "Choose test-copy folder..."
TEST_COPY_RESET = "Reset test-copy folder to default"
DATA_RESET = "Reset data folder to default"
TEST_COPY_TITLE = "Choose the folder where test copies of games are saved"
DATA_RESTART_NOTE = "Close and open Autobattler Helper again so it uses the new data folder."
RESTART_NOTE = "Close and open Autobattler Helper again so everything uses the new card data."


def problems_note(count):
    """The status line when there are card-data problems (skipped effects, stats the log corrects)."""
    return f"{count} card data problem{'s' if count != 1 else ''} (Help > {PROBLEMS_LABEL})"


def overlay_failed_text(problem):
    """What the user is told when the overlay can't open: the reason, then the details to copy and send."""
    details = "".join(traceback.format_exception(type(problem), problem, problem.__traceback__)).strip()
    return (f"The overlay couldn't be opened ({type(problem).__name__}: {problem}).\n\n"
            f"Details (select and copy, or press Copy):\n{details}")


def merge_problems(problems, new):
    """Add the lines of new that problems lacks (in place, in order, once each); returns those added."""
    added = [line for line in dict.fromkeys(new) if line not in problems]
    problems.extend(added)
    return added


def show_problems(parent, problems):
    """A scrollable window listing every skipped card effect, one per line."""
    def content(window, close):
        frame = ttk.Frame(window)
        ttk.Label(frame, text="Card effects that did not load (their minions work without the effect), and cards "
                              "whose stats in the game log differ from the card file (the log's are used).",
                  wraplength=560, justify="left").pack(anchor="w")
        ttk.Button(frame, text="Close", command=close).pack(side="bottom", anchor="e")   # before the text: never cut off
        box = ttk.Frame(frame)
        box.pack(fill="both", expand=True, pady=PAD)
        text = read_only_text(box, width=70, height=8, wrap="word")
        bar = ttk.Scrollbar(box, command=text.yview)
        text.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        set_text(text, "\n".join(problems))
        return frame
    return open_dialog(parent, "Card data problems", content)


class AppShell:
    def __init__(self, root, prompts, above, backend=None, pick_folder=None, import_data=None,
                 open_overlay=None, missing_text=None, preferences=None, game_running=None,
                 card_problems=(), dialog=None, pick_data_folder=None, data_folder_choice=None,
                 pick_test_folder=None, test_folder_choice=None, card_updates=None, saver=None):
        """above: the widget the bars are packed before (the notebook).
        backend: the updater (None: running from source, no update button).
        preferences: the saved on / off choices (settings.Settings).
        game_running: returns True / False / None, is Hearthstone running (hearthstone_watch.game_running).
        card_problems: sentences about card effects skipped at start-up (shown on request, never as a pop-up);
            the overlay adds cards whose base stats the game log corrects (add_card_problems).
        dialog: shows them in a window, dialog(parent, problems) (tests pass a fake).
        pick_data_folder / data_folder_choice: ask for a folder; the module with save_choice / offer_due /
        copy_over (data_folder).
        card_updates: card_data_window.CardDataUpdates (None: made here if the feature is set up, else absent).
        saver: a LogSaver, asked every SAVE_EVERY looks to save the game logs and every game in them
        (None: the real one; the overlay is not needed for games to be saved).
        The other arguments replace the real outside actions in tests."""
        self.root, self.prompts, self.above = root, prompts, above
        self.backend = current() if backend is None else (backend or None)
        self.pick_folder = pick_folder or (lambda: filedialog.askdirectory(parent=root, title=IMPORT_TITLE))
        self.import_data = import_data or card_data_import.import_card_data
        self.pick_data_folder = pick_data_folder or (
            lambda: filedialog.askdirectory(parent=root, title=DATA_FOLDER_TITLE))
        self.data = data_folder_choice or data_folder
        self.pick_test_folder = pick_test_folder or (
            lambda: filedialog.askdirectory(parent=root, title=TEST_COPY_TITLE))
        self.test_folders = test_folder_choice or export_folder
        self.open_overlay = open_overlay or overlay_window.open_overlay
        self.preferences = preferences or settings.Settings()
        self.card_problems, self.dialog = list(card_problems), dialog or show_problems
        self.overlay = None   # the open Overlay, or None
        self.watcher = hearthstone_watch.AutoOverlay(
            lambda: self.preferences.get(settings.AUTO_OPEN_OVERLAY), game_running or hearthstone_watch.game_running,
            self.overlay_is_open, self._open_overlay, self.close_overlay)
        self._job = None
        self.saver, self.looks, self.saver_text = saver or LogSaver(), 0, ""
        self.update_text = self.card_data_text = ""   # what the bottom-left line says besides the card problems
        self.copied_text, self._copied_job = "", None   # "Copied" for a moment after a table copy
        if card_updates is None and card_data_source.set_up():
            card_updates = card_data_window.CardDataUpdates(root, self.say_card_data)
        self.card_updates = card_updates
        root.protocol("WM_DELETE_WINDOW", self.quit)
        self.missing_text = missing_text or paths.missing_text
        self.aside_text = ""   # where the minions and warbands are saved, once that isn't the usual file
        self.update_button = None
        self.bottom = ttk.Frame(root)
        self.bottom.pack(side="bottom", fill="x", before=above)
        self.notice = SelectableText(root, foreground="#a33", wraplength=700, justify="left")
        self.notice.pack(side="top", fill="x", padx=PAD, before=above)
        self.status = SelectableText(self.bottom, text="", wraplength=640, justify="left")   # beside the update button
        self.status.pack(side="left", padx=PAD)
        if self.backend:
            self.update_button = update_button.UpdateButton(self.bottom, self._restart, self.backend, self._busy)
            self.update_button.pack(side="right", padx=4, pady=2)
        self._menus()
        self.refresh_notice()
        self._show_status()
        tell_copies_to(self.say_copied)

    def _menus(self):
        bar = tk.Menu(self.root)
        file_menu = tk.Menu(bar, tearoff=False, postcommand=self.refresh_resets)
        # Two groups, split by a line: where the program's data comes from, then the overlay.
        file_menu.add_command(label="Import card data from a folder...", command=self.import_clicked)
        if self.card_updates:
            file_menu.add_command(label=card_data_window.MENU_LABEL, command=self.card_updates.open)
        file_menu.add_command(label=DATA_FOLDER_LABEL, command=self.data_folder_clicked)
        file_menu.add_command(label=DATA_RESET, command=self.data_reset_clicked)
        file_menu.add_command(label=TEST_COPY_LABEL, command=self.test_folder_clicked)
        file_menu.add_command(label=TEST_COPY_RESET, command=self.test_reset_clicked)
        file_menu.add_separator()
        file_menu.add_command(label=OPEN_OVERLAY, command=self.overlay_clicked)
        self.auto_open = tk.BooleanVar(master=self.root, value=self.preferences.get(settings.AUTO_OPEN_OVERLAY))
        file_menu.add_checkbutton(label=AUTO_LABEL, variable=self.auto_open, command=self.auto_open_clicked)
        self.show_order = tk.BooleanVar(master=self.root, value=self.preferences.get(settings.BEST_ORDER_IN_OVERLAY))
        file_menu.add_checkbutton(label=ORDER_LABEL, variable=self.show_order, command=self.show_order_clicked)
        self.file_menu = file_menu
        bar.add_cascade(label="File", menu=file_menu)
        self.help_menu = tk.Menu(bar, tearoff=False)
        if self.update_button:
            self.help_menu.add_command(label=f"{update_button.CHECK}...", command=self.update_button.clicked)
        self._problems_entry = False
        self._add_problems_entry()
        bar.add_cascade(label="Help", menu=self.help_menu)
        self.root.configure(menu=bar)

    def _add_problems_entry(self):
        """The Help entry, once there is something to list (never twice)."""
        if self.card_problems and not self._problems_entry:
            self.help_menu.add_command(label=PROBLEMS_LABEL, command=self.problems_clicked)
            self._problems_entry = True

    def add_card_problems(self, lines):
        """New card-data lines found while the app runs (the overlay calls this on the window thread)."""
        if merge_problems(self.card_problems, lines):
            self._add_problems_entry()
            self._show_status()

    def problems_clicked(self):
        self.dialog(self.root, self.card_problems)

    def say_card_data(self, text):
        """What the card-data updates have to say (card_data_window.py); "" takes it away."""
        self.card_data_text = text
        self._show_status()

    def _show_status(self):
        """The bottom-left line: the update message while updating, else "Copied" for a moment after a table
        copy, else the card data's news and problems."""
        notes = [self.card_data_text, problems_note(len(self.card_problems)) if self.card_problems else ""]
        self.status.configure(text=self.update_text or self.copied_text or "  ·  ".join(filter(None, notes)))

    def say_copied(self, text):
        """A table copy is on the clipboard: the status line says `text` for copy_text.NOTE_MS."""
        try:
            if self._copied_job is not None:
                self.root.after_cancel(self._copied_job)
            self.copied_text = text
            self._show_status()
            self._copied_job = self.root.after(copy_text.NOTE_MS, self._copied_over)
        except tk.TclError:   # the window is closing
            pass

    def _copied_over(self):
        self.copied_text, self._copied_job = "", None
        self._show_status()

    def saved_aside(self, path):
        """Library.on_aside: a message once, and a line that stays. The message waits until the save's caller is done."""
        if not self.aside_text:
            self.aside_text = SAVED_ASIDE.format(path=path)
            self.refresh_notice()
            self.root.after_idle(lambda: self.prompts.info(self.aside_text))

    def refresh_notice(self):
        """The red line under the menu (copyable): saved-aside library, missing card data, and the last problem
        saving the game logs and records (e.g. an upgrade that kept an old record as it was)."""
        self.saver_text = getattr(self.saver, "problem", "") or ""
        text = "\n".join(filter(None, [self.aside_text, self.missing_text(), self.saver_text]))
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

    def data_folder_clicked(self):
        """Pick the data folder, save it, offer once to copy what the OS default folder holds."""
        folder = self.pick_data_folder()
        if not folder:
            return
        try:
            self.data.save_choice(folder)
            old = compat.user_data_folder()
            due = self.data.offer_due(old, folder)
            copied = ""
            if due:
                self.data.mark_offered(folder)
                if self.prompts.confirm(f"The old folder holds {len(due)} saved log / game record file(s) "
                                        f"that {folder} lacks. Copy them over? The old ones stay where "
                                        "they are; nothing is overwritten."):
                    copied = f"{self.data.copy_over(old, folder)} file(s) copied.\n\n"
        except DataError as problem:
            self.prompts.error(str(problem))
            return
        _, source = self.data.resolve()
        override = ("" if source in ("saved choice", "OS default") else
                    f"\n\nNote: the {source} still decides which folder is used, so the choice has no "
                    "effect while it is set.")
        self.prompts.info(f"{copied}Data folder saved: {folder}\n\n{DATA_RESTART_NOTE}{override}")

    def test_folder_clicked(self):
        """Pick the folder "Save a test copy" writes to; takes effect at once."""
        folder = self.pick_test_folder()
        if not folder:
            return
        try:
            self.test_folders.save_choice(folder)
        except DataError as problem:
            self.prompts.error(str(problem))
            return
        self.prompts.info(f"Test copies will be saved in:\n{folder}")

    def refresh_resets(self):
        """Each reset entry is usable only while its folder is set (runs each time the menu opens)."""
        for label, saved in ((DATA_RESET, self.data.saved_folder()), (TEST_COPY_RESET, self.test_folders.saved_folder())):
            self.file_menu.entryconfigure(label, state="normal" if saved else "disabled")

    def test_reset_clicked(self):
        """Back to the default test-copy folder; the data folder choice is untouched."""
        try:
            self.test_folders.clear_choice()
            folder, _ = self.test_folders.resolve()
        except DataError as problem:
            self.prompts.error(str(problem))
            return
        self.prompts.info(f"Test copies will be saved in the default folder:\n{folder}")

    def data_reset_clicked(self):
        """Back to the default data folder (the OS app-data folder, unless the env or the local file names one);
        files are never moved or deleted; the test-copy choice is untouched."""
        try:
            self.data.clear_choice()
        except DataError as problem:
            self.prompts.error(str(problem))
            return
        self.prompts.info(f"Data folder choice reset to the default. Nothing was moved or deleted.\n\n{DATA_RESTART_NOTE}")

    def overlay_is_open(self):
        return self.overlay is not None and self.overlay.is_open

    def overlay_clicked(self):
        """The File menu entry: opens the overlay, or closes it when it is open."""
        if self.overlay_is_open():
            self.close_overlay()
        else:
            self._open_overlay()

    def _open_overlay(self):
        if self.overlay_is_open():
            return
        try:
            self.overlay = self.open_overlay(self.root, on_close=self._overlay_closed,
                                             on_problems=self.add_card_problems,
                                             best_order_on=lambda: self.preferences.get(settings.BEST_ORDER_IN_OVERLAY))
        except Exception as problem:   # any failure is said (copyable, with its details), never swallowed
            self.overlay = None
            self.prompts.error(overlay_failed_text(problem))
            return
        self.file_menu.entryconfigure(OPEN_OVERLAY, label=CLOSE_OVERLAY)

    def close_overlay(self):
        if self.overlay is not None:
            self.overlay.close()   # calls _overlay_closed

    def _overlay_closed(self):
        self.overlay = None
        try:
            self.file_menu.entryconfigure(CLOSE_OVERLAY, label=OPEN_OVERLAY)
        except tk.TclError:   # the menu is already gone: the app is closing
            pass

    def auto_open_clicked(self):
        self.preferences.set(settings.AUTO_OPEN_OVERLAY, bool(self.auto_open.get()))
        self.watch()   # switched on while the game runs: the overlay opens now

    def show_order_clicked(self):
        """Saved at once; the overlay asks the setting every second, so it takes effect without a restart."""
        self.preferences.set(settings.BEST_ORDER_IN_OVERLAY, bool(self.show_order.get()))

    def watch(self):
        """One look at whether the game started or quit, then the next look in a few seconds."""
        if self._job is not None:
            self.root.after_cancel(self._job)
        try:
            self.watcher.check()
            self.looks += 1
            if self.looks % SAVE_EVERY == 0:
                self.saver.save()   # games get saved with the overlay closed or off, and after the game quit
            if (getattr(self.saver, "problem", "") or "") != self.saver_text:   # set on the saver's own thread
                self.refresh_notice()
        finally:   # a failure in one look (shown by the app) never stops the looks that follow
            self._job = self.root.after(hearthstone_watch.CHECK_SECONDS * 1000, self.watch)

    def quit(self):
        """Close the overlay properly (its last game record and log copy), then the app."""
        for job in (self._job, self._copied_job):
            if job is not None:
                self.root.after_cancel(job)
        self._job = self._copied_job = None
        self.close_overlay()
        self.root.destroy()

    def start(self):
        """After the window is up: say how the last update went (once), then look quietly for a new one."""
        note = getattr(self.backend, "take_note", lambda: None)()
        if note:
            self.prompts.info(note)
        if self.update_button:
            self.update_button.auto_check()
        if self.card_updates:
            self.card_updates.quiet_check()
        self.watch()   # the game may already be running: the overlay opens at once

    def _busy(self, label):
        if self.update_button:
            self.help_menu.entryconfigure(0, state="disabled" if label else "normal")
        self.update_text = "Updating... the app will close and open again by itself." if label == "Updating…" else ""
        self._show_status()

    def _restart(self):
        """The new files are in place; a helper starts the app again once this one has quit."""
        try:
            self.backend.start_again()
        finally:
            self.quit()
