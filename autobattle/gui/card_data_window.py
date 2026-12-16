"""File > Card data updates...: signing in to GitHub, looking for new card data, signing out.

``CardDataUpdates`` is made once per run by app_shell when the feature is set up (card_data_source.set_up). It
owns the sign-in and the fetching, runs one piece of work at a time in the background, and knows what to show
(``View``: plain data, no widgets). ``CardDataWindow`` only draws that. It is an ordinary window beside the main
one: it blocks nothing, and closing it while a code is waiting gives the code up.
"""

import tkinter as tk
import webbrowser
from dataclasses import dataclass
from tkinter import font as tkfont
from tkinter import ttk

from .. import card_data_source, card_data_sync, compat, github_sign_in, paths, secret_store
from .copyable import read_only_text
from .widgets import PAD, in_background, open_beside

MENU_LABEL = "Card data updates..."
TITLE = "Card data updates"
SIGN_IN, CHECK, SIGN_OUT, COPY, COPIED, PAGE, CANCEL, CLOSE = (
    "Sign in with GitHub", "Check now", "Sign out", "Copy code", "Copied", "Open the GitHub page", "Cancel", "Close")
INVITED = ("Card data updates are only for people who were invited. Click the button, then sign in to GitHub with the "
           "account that was invited. The app never sees your password.")
STEPS = ("Your code is below. It works for {minutes} minutes.\n\n"
         "1. Click Copy code.\n"
         f"2. Click Open the GitHub page ({github_sign_in.PAGE}), paste the code there and follow GitHub's steps. "
         "GitHub may ask you to sign in first.\n"
         "3. Come back to this window. It changes by itself when you are done.")
NOT_KEPT = "This computer has no safe place to keep the sign-in, so you stay signed in until you close the app."
SIGNED_OUT_NOTE = "Card data: you were signed out. Sign in again under File."
NEWS_LINES = 10


@dataclass(frozen=True)
class View:
    text: str
    buttons: tuple       # labels, the main one first; what each does is CardDataUpdates.actions
    code: str = ""
    busy: bool = False   # work is running: every button but the last one rests


class CardDataUpdates:
    def __init__(self, root, say, session=None, sync=None, background=in_background, dialog=open_beside,
                 show_page=webbrowser.open):
        """say(text): puts a line at the bottom of the main window ("" takes it away). The rest: for tests."""
        self.root, self.say, self.background, self.dialog, self.show_page = root, say, background, dialog, show_page
        self.session = session or github_sign_in.Session(
            card_data_source.CLIENT_ID, secret_store.for_this_computer(), compat.user_data_folder() / "github-sign-in.lock")
        self.sync = sync or card_data_sync.CardDataSync(self.session, paths.synced_versions(),
                                                        paths.SYNCED[0] if paths.SYNCED else None)
        self.window, self.content = None, None
        self.code = None        # the sign-in being waited for
        self.working, self.waiting = False, []
        self.last = None        # the last look's Result
        self.view = View("", (CLOSE,))
        self.actions = {SIGN_IN: self.sign_in, CHECK: self.check_now, SIGN_OUT: self.sign_out, COPY: self.copy_code,
                        COPIED: self.copy_code, PAGE: lambda: self.show_page(github_sign_in.PAGE), CANCEL: self.cancel,
                        CLOSE: self.close}

    # -- work ----------------------------------------------------------------------------------------
    def _run(self, work, done):
        """One piece of work at a time, in order. done(value, error) on the window's thread, also when this window
        is closed: the main window is what waits for it."""
        self.waiting.append((work, done))
        if not self.working:
            self._next()

    def _next(self):
        self.working = bool(self.waiting)
        if not self.waiting:
            return
        work, done = self.waiting.pop(0)

        def finished(value, error):
            try:
                done(value, error)
            finally:
                self._next()
        self.background(self.root, work, finished)

    def _show(self, view):
        self.view = view
        if self.content is not None:
            self.content.show(view)

    def quiet_check(self):
        """At start: for signed-in people, at most once a day. Says something only when new card data is ready or
        the sign-in ended."""
        if self.sync.due():
            self._run(lambda: self.sync.check() if self.session.signed_in() else None, self._quietly_checked)

    def _quietly_checked(self, result, error):
        self.last = result
        if result is not None and result.kind == card_data_sync.READY:
            self.say(result.text)
        elif result is not None and result.kind == card_data_sync.SIGNED_OUT:
            self.say(SIGNED_OUT_NOTE)

    # -- the window ------------------------------------------------------------------------------------
    def open(self):
        if self.window is not None:
            self.window.lift()
            self.window.focus_set()
            return
        self.view = View("One moment...", (CLOSE,), busy=True)
        self.window = self.dialog(self.root, TITLE, self._make)
        self._run(self.session.signed_in, self._opened)

    def _make(self, window, close):
        self._destroy = close
        self.content = CardDataWindow(window, self)
        window.protocol("WM_DELETE_WINDOW", self.close)
        return self.content

    def close(self):
        self.code = None
        self.window = self.content = None
        self._destroy()

    def _opened(self, signed_in, error):
        if error is not None:
            self._signed_out(str(error))
        elif signed_in:
            ready = self.last is not None and self.last.kind == card_data_sync.READY
            self._signed_in(self.last.text if ready else "You are signed in.")
        else:
            self._signed_out()

    def _signed_out(self, note=""):
        self._show(View(f"{note}\n\n{INVITED}" if note else INVITED, (SIGN_IN, CLOSE)))

    def _signed_in(self, text):
        using = f"Card data in use: {self.sync.in_use}." if self.sync.in_use else \
            "Card data in use: the one you imported from a folder."
        self._show(View("\n\n".join([text, using, *([] if self.session.kept else [NOT_KEPT])]), (CHECK, SIGN_OUT, CLOSE)))

    # -- signing in --------------------------------------------------------------------------------------
    def sign_in(self):
        self._show(View("Asking GitHub for a code...", (SIGN_IN, CLOSE), busy=True))
        window = self.window
        self._run(self.session.start, lambda code, error: self._got_code(window, code, error))

    def _got_code(self, window, code, error):
        if self.window is not window:   # closed meanwhile, perhaps opened again
            return
        if error is not None:
            self._signed_out(str(error))
            return
        self.code = code
        minutes = max(int(code.until - self.session.now()) // 60, 1)
        self._show(View(STEPS.format(minutes=minutes), (COPY, PAGE, CANCEL), code.user_code))
        self.root.after(code.wait_s * 1000, lambda: self._look(code))

    def _look(self, code):
        if self.code is code:
            self._run(lambda: self.session.look_once(code), lambda wait, error: self._looked(code, wait, error))

    def _looked(self, code, wait, error):
        if self.code is not code:              # given up while GitHub was being asked
            if wait is None and error is None:   # and it had just worked: take it back
                self._run(self.session.sign_out, lambda *_: None)
            return
        if isinstance(error, github_sign_in.NoAnswer):   # no internet for a moment: go on until the code runs out
            wait, error = code.wait_s, None
        if error is not None:
            self.code = None
            self._signed_out(str(error))
        elif wait is not None:
            self.root.after(wait * 1000, lambda: self._look(code))
        else:
            self.code = None
            self.say("")
            self.check_now()

    def copy_code(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.view.code)
        self._show(View(self.view.text, (COPIED, *self.view.buttons[1:]), self.view.code))

    def cancel(self):
        self.code = None
        self._signed_out()

    # -- signed in -----------------------------------------------------------------------------------------
    def check_now(self):
        self._show(View("Looking for new card data. A download can take a minute; you can close this window meanwhile.",
                        (CHECK, SIGN_OUT, CLOSE), busy=True))
        self._run(self.sync.check, self._checked)

    def _checked(self, result, error):
        if error is not None:
            self._signed_in(str(error))
            return
        self.last = result
        if result.kind == card_data_sync.READY:
            self.say(result.text)
        if result.kind == card_data_sync.SIGNED_OUT:
            self._signed_out(result.text)
            return
        news = [f"- {line}" for line in result.news[:NEWS_LINES]]
        self._signed_in("\n".join([result.text, *(["", "What's new:"] + news if news else [])]))

    def sign_out(self):
        def done(_, error):
            if isinstance(error, github_sign_in.NoAnswer):   # another copy is busy with it: nothing has changed
                self._signed_in(str(error))
                return
            self._signed_out(str(error) if error else "You are signed out. The card data you have stays.")
        self._show(View("Signing out...", (CHECK, SIGN_OUT, CLOSE), busy=True))
        self._run(self.session.sign_out, done)


class CardDataWindow(ttk.Frame):
    """Draws a View. Every state takes the same room: the code line and three buttons always have their place."""

    def __init__(self, parent, updates):
        super().__init__(parent)
        self.updates = updates
        self.columnconfigure((0, 1, 2), weight=1)
        self.rowconfigure(0, weight=1)
        self.code_font = tkfont.nametofont("TkFixedFont", self).copy()
        self.code_font.configure(size=24, weight="bold")
        buttons = ttk.Frame(self)      # placed first: never cut off by a long text
        buttons.grid(row=2, column=0, columnspan=3, sticky="ew")
        longest = max(map(len, (SIGN_IN, CHECK, SIGN_OUT, COPY, COPIED, PAGE, CANCEL, CLOSE)))
        self.buttons = [ttk.Button(buttons, width=longest) for _ in range(3)]
        for column, button in enumerate(self.buttons):
            button.grid(row=0, column=column, padx=(0, PAD))
            buttons.columnconfigure(column, minsize=button.winfo_reqwidth() + PAD)
        self.code = ttk.Entry(self, width=12, font=self.code_font, justify="center", state="readonly")
        self.code.grid(row=1, column=0, columnspan=3, pady=PAD)
        self.rowconfigure(1, minsize=self.code.winfo_reqheight() + 2 * PAD)
        box = ttk.Frame(self)
        box.grid(row=0, column=0, columnspan=3, sticky="nsew")
        self.text = read_only_text(box, width=66, height=11, wrap="word")
        bar = ttk.Scrollbar(box, command=self.text.yview)
        self.text.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        window = self.winfo_toplevel()
        window.bind("<Return>", self._enter)
        window.bind("<Escape>", lambda _: self.buttons[len(self.updates.view.buttons) - 1].invoke())
        self.show(updates.view)

    def show(self, view):
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", view.text)
        self.text.configure(state="disabled")
        self.code.configure(state="normal")
        self.code.delete(0, "end")
        self.code.insert(0, view.code)
        self.code.configure(state="readonly")
        self.code.grid() if view.code else self.code.grid_remove()
        for number, button in enumerate(self.buttons):
            if number >= len(view.buttons):
                button.grid_remove()
                continue
            label = view.buttons[number]
            last = number == len(view.buttons) - 1
            button.configure(text=label, command=self.updates.actions[label],
                             state="disabled" if view.busy and not last else "normal")
            button.grid()
        self.buttons[0].focus_set()

    def _enter(self, _):
        focused = self.focus_get()
        (focused if focused in self.buttons else self.buttons[0]).invoke()
