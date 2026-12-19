"""The battle replay window: pick a fight from any replay file, see both boards as
cards (picture, numbers, keywords, rules text), and either watch the fight play in
the simulator step by step or simulate it many times.

Thin over replay_file / replay_fight / battle_capture, which hold the logic and
the tests. The simulated battle starts from the logged boards but is random, so
it will not match the real one; the real attack sequence is listed beside it as
text. A real game only shows what is possible, never the odds (KNOWLEDGE.md).
Picture fetching happens only in the user's app (ArtLoader).
"""

import random
import tkinter as tk
from tkinter import ttk

from ..battle_capture import ATTACKER, MARKERS, NEW, SHIELD, SOURCE, TARGET
from .. import vocabulary as V
from ..card_art import CARD
from ..card_effects import load_catalog, usable_catalog
from ..card_file import load_cards
from ..models import DataError
from ..replay_file import read_replay
from ..duos import simulate_duos
from ..duos_odds import outcome_lines as duos_outcome_lines
from ..replay_fight import (FIND_TRIES, OUTCOMES, card_lines, find_outcome, frame_at, outcome_lines, play, setup_duos,
                            setup_fight, simulate, attack_steps)
from .copyable import SelectableText, copyable_canvas, read_only_text
from .art_loader import ArtLoader, unavailable_note
from .finger_scroll import STEP_PX, scroll_area
from .widgets import PAD, in_background

CELL_W, CELL_H, GAP = 130, 190, 8       # one card's space on the canvas, and between cards
KEYWORD_ROW = 18                         # the line of keyword markers under a card
ROW_TOPS = {1: 28, 0: 330}               # side B (opponent) on top, side A (you) below; room between for the arrow
CANVAS_W, CANVAS_H = 7 * (CELL_W + GAP) + 20, 560
SPEEDS = {"1x": 1.0, "2x": 2.0, "4x": 4.0}
STEP_MS = 1500                           # one step at 1x
ART_POLL_MS = 300
DEFAULT_RUNS = 1000
COLORS = {ATTACKER: "#ff9628", TARGET: "#f04646", SOURCE: "#af7dff", NEW: "#5ad282", SHIELD: "#ebaf28"}
BOARD_LABELS = {1: "Opponent (warband B)", 0: "You (warband A)"}


# --- Pure drawing helpers (tested without a window) -----------------------------------
def slot_x(index, count, width=CANVAS_W):
    """Left edge of the card at `index` when `count` cards are centred on the canvas."""
    return (width - (count * CELL_W + max(count - 1, 0) * GAP)) / 2 + index * (CELL_W + GAP)


def arrow_points(arrow, boards, width=CANVAS_W):
    """(x1, y1, x2, y2) of the attack arrow: from the edge of the attacker facing the
    other board to the edge of the target facing it. None if there is no arrow."""
    if arrow is None:
        return None
    ends = []
    for side, position in arrow:
        x = slot_x(position, len(boards[side]), width) + CELL_W / 2
        facing = ROW_TOPS[side] + (CELL_H if side == 1 else 0)   # opponent: its bottom; you: your top
        ends.append((x, facing))
    (x1, y1), (x2, y2) = ends
    return x1, y1, x2, y2


def keyword_line(card):
    return " ".join(MARKERS[k] for k in sorted(card.keywords) if k in MARKERS)


ART_NOTE_WRAP = 340   # pixels the missing-pictures note wraps at (two lines at most)


class BattleViewer(ttk.Frame):
    """One window. `path`: any Power.log-format file. `first`: (game, fight number) to show first."""

    preferred_size = (1100, 760)   # the size it opens at, cut to the screen (widgets.open_dialog)

    def __init__(self, parent, prompts, path, first=None, read=read_replay, load=None,
                 build=setup_fight, art=None):
        super().__init__(parent, padding=PAD)
        self.prompts = prompts
        self.path = path
        self.first = first
        self._read, self._load, self._build = read, load or _load_data, build
        self.art = art or ArtLoader()
        self.alive = True
        self.replay = None
        self.cards, self.catalog = {}, {}
        self.fights = []
        self.setup = None
        self.fight = None
        self.attack_rows = {}
        self.recording = None
        self.position = 0
        self.playing = False
        self.timer = self.art_timer = None
        self.token = 0                   # a newer pick makes older background answers stale
        self.shown = (self.stage_boards(), {})
        self.fight_choice = tk.StringVar()
        self.mode = tk.StringVar(value="play")
        self.speed = tk.StringVar(value="1x")
        self.runs = tk.StringVar(value=str(DEFAULT_RUNS))
        self.wanted = tk.StringVar(value="win")
        self.status = tk.StringVar(value="Reading the file ...")
        self._layout()
        self.bind("<Destroy>", self._destroyed)
        in_background(self, self._load_all, self._loaded)
        self.art_timer = self.after(ART_POLL_MS, self._art_poll)

    @staticmethod
    def stage_boards():
        return ([], [])

    # --- Layout ----------------------------------------------------------------------
    def _layout(self):
        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Label(top, text="Fight").pack(side="left")
        self.fight_box = ttk.Combobox(top, textvariable=self.fight_choice, state="readonly", width=40)
        self.fight_box.pack(side="left", padx=PAD)
        self.fight_box.bind("<<ComboboxSelected>>", lambda _: self.pick(self.fight_box.current()))
        ttk.Radiobutton(top, text="Play", variable=self.mode, value="play",
                        command=self._mode_changed).pack(side="left", padx=(PAD * 2, 0))
        ttk.Radiobutton(top, text="Simulate outcomes", variable=self.mode, value="simulate",
                        command=self._mode_changed).pack(side="left", padx=PAD)
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, pady=PAD)
        left = ttk.Frame(body)
        left.pack(side="left", fill="both", expand=True)
        # Packed from the bottom up, before the picture: when the window is short the picture shrinks
        # (it scrolls), the controls and texts stay.
        self.details = self._text(left, 4, 50)
        self.details.pack(side="bottom", fill="x", pady=(PAD, 0))
        SelectableText(left, textvariable=self.status, font=("TkDefaultFont", 12, "bold"),
                  wraplength=560).pack(side="bottom", fill="x", pady=(PAD, 0))
        self.controls = ttk.Frame(left)
        self.controls.pack(side="bottom", fill="x", pady=(PAD, 0))
        self._play_controls()
        self._simulate_controls()
        # Pictures that could not be had: one row, shown only while there are any.
        self.art_row = ttk.Frame(left)
        self.art_note = tk.StringVar()
        # A fixed wrap, so the row's height never depends on the width it is given: a wrap that followed
        # the width made the smallest size (measured wide) one line short once the window was narrowed.
        note = SelectableText(self.art_row, textvariable=self.art_note, wraplength=ART_NOTE_WRAP)
        self.retry_button = ttk.Button(self.art_row, text="Retry now", command=self.retry_pictures)
        self.retry_button.pack(side="right", anchor="n")
        note.pack(side="left", fill="x", expand=True)
        self._retrying = False
        stage = self.stage = ttk.Frame(left)
        stage.pack(fill="both", expand=True)
        # The drawing keeps its size (CANVAS_W x CANVAS_H); the window shows as much of it as fits and
        # scrolls the rest. The canvas itself asks for little, so it never sets the window's smallest size.
        self.canvas = tk.Canvas(stage, width=240, height=160, background="#181a22", highlightthickness=0,
                                scrollregion=(0, 0, CANVAS_W, CANVAS_H), yscrollincrement=STEP_PX)
        copyable_canvas(self.canvas)
        scroll_area(self.canvas)   # wheel and trackpad move the drawing up and down
        across = ttk.Scrollbar(stage, orient="horizontal", command=self.canvas.xview)
        down = ttk.Scrollbar(stage, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=across.set, yscrollcommand=down.set)
        across.pack(side="bottom", fill="x")
        down.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        right = ttk.Notebook(body)
        right.pack(side="left", fill="y", padx=(PAD * 2, 0))
        sim_page, real_page = ttk.Frame(right, padding=PAD), ttk.Frame(right, padding=PAD)
        right.add(sim_page, text="Simulated attacks")
        right.add(real_page, text="What really happened")
        self.sim_list = self._list(sim_page, 6, 34)
        self.sim_list.tag_configure("now", background="#ffd9a0")
        ttk.Label(real_page, text="The simulated fight is random and will not match it.",
                  wraplength=260, justify="left").pack(anchor="w")
        self.real_list = self._list(real_page, 6, 34)
        self._mode_changed()

    @staticmethod
    def _text(parent, height, width=80):
        box = read_only_text(parent, height=height, width=width, wrap="word")
        return box

    def _list(self, parent, height, width):
        """A text box with its scrollbar, filling `parent`."""
        bar = ttk.Scrollbar(parent, orient="vertical")
        box = self._text(parent, height, width)
        bar.configure(command=box.yview)
        box.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        box.pack(side="left", fill="both", expand=True)
        return box

    def _play_controls(self):
        row = self.play_row = ttk.Frame(self.controls)
        steps = ttk.Frame(row)
        steps.pack(anchor="w")
        for label, action in (("|<", lambda: self.go(0)), ("<", lambda: self.go(self.position - 1)),
                              (">", lambda: self.go(self.position + 1))):
            ttk.Button(steps, text=label, width=3, command=action).pack(side="left", padx=(0, PAD))
        self.play_button = ttk.Button(steps, text="Play", width=8, command=self.toggle_play)
        self.play_button.pack(side="left", padx=(0, PAD))
        ttk.Label(steps, text="Speed").pack(side="left")
        ttk.Combobox(steps, textvariable=self.speed, values=list(SPEEDS), state="readonly",
                     width=4).pack(side="left", padx=PAD)
        ttk.Button(steps, text="New random battle", command=self.reroll).pack(side="left")
        find = ttk.Frame(row)     # its own line: the window's smallest width stays what it was
        find.pack(anchor="w", pady=(PAD, 0))
        ttk.Label(find, text="Show me a").pack(side="left")
        ttk.Combobox(find, textvariable=self.wanted, values=list(OUTCOMES), state="readonly",
                     width=5).pack(side="left", padx=PAD)
        self.find_button = ttk.Button(find, text="Find one", command=self.find_wanted)
        self.find_button.pack(side="left")

    def _simulate_controls(self):
        row = self.sim_row = ttk.Frame(self.controls)
        ttk.Label(row, text="Battles").pack(side="left")
        ttk.Spinbox(row, from_=10, to=20000, textvariable=self.runs, width=7).pack(side="left", padx=PAD)
        ttk.Button(row, text="Run", command=self.run_simulation).pack(side="left")

    def _mode_changed(self):
        self.playing = False
        self._set_play_label()
        shown, hidden = (self.play_row, self.sim_row) if self.mode.get() == "play" else (self.sim_row, self.play_row)
        hidden.pack_forget()
        shown.pack(side="left")
        if self.mode.get() == "play":
            self.redraw()
        elif self.setup is None:
            self._write(self.details, "Pick a fight first.")
        else:
            self._write(self.details, f"Press Run to fight this board {self.runs.get()} times in the simulator.")

    # --- Loading ---------------------------------------------------------------------
    def _load_all(self):
        return self._read(self.path), *self._load()

    def _loaded(self, value, error):
        if not self.alive:
            return
        if error is not None:
            self.status.set("")
            self.prompts.error(str(error))
            return
        self.replay, self.cards, self.catalog = value
        self.fights = self.replay.fights
        self.fight_box.configure(values=[f.label() for f in self.fights])
        if not self.fights:
            self.status.set("No fights with both boards in this file.")
            return
        wanted = next((i for i, f in enumerate(self.fights)
                       if self.first == (f.combat.game, f.combat.number)), len(self.fights) - 1)
        self.fight_box.current(wanted)
        self.pick(wanted)

    def pick(self, index):
        """Show fight number `index` of the file (built in the background)."""
        if not 0 <= index < len(self.fights):
            return
        self.playing = False
        self.token += 1
        token = self.token
        fight = self.fights[index]
        self.fight = fight
        self.status.set("Building the boards ...")
        names = {**self.replay.names, **{c: i.name for c, i in self.cards.items()}}

        def work():
            setup = self._build(fight.combat, self.cards, self.catalog, names)
            return setup, play(setup, random.randrange(1 << 30))
        in_background(self, work, lambda value, error: self._built(token, value, error))
        self._write(self.real_list, "\n".join(fight.real_attacks(names)) or "(the log shows no attacks for this fight)")

    def _built(self, token, value, error):
        if not self.alive or token != self.token:
            return
        if error is not None:
            self.setup = self.recording = None
            self.status.set("")
            self.redraw()
            self.prompts.error(str(error))
            return
        self.setup, self.recording = value
        self._fill_attack_list()
        self.go(0)
        if self.mode.get() == "simulate":
            self._mode_changed()

    def reroll(self):
        """A new random battle from the same start boards."""
        if self.setup is None:
            raise DataError("Pick a fight first.")
        self.playing = False
        self.recording = play(self.setup, random.randrange(1 << 30))
        self._fill_attack_list()
        self.go(0)

    def find_wanted(self):
        """Look through random battles of this fight for one that you win, lose or tie (as chosen) and play it.
        Says plainly when none came up."""
        if self.setup is None:
            raise DataError("Pick a fight first.")
        wanted = self.wanted.get()
        if wanted not in OUTCOMES:
            raise DataError("Pick win, loss or tie first.")
        self.playing = False
        self.token += 1
        token, setup = self.token, self.setup
        self.status.set(f"Looking for a battle you {wanted} ...")
        self.find_button.state(["disabled"])
        in_background(self, lambda: find_outcome(setup, wanted, stop=lambda: not self.alive or token != self.token),
                      lambda value, error: self._found(token, wanted, value, error))

    def _found(self, token, wanted, value, error):
        if not self.alive:
            return
        self.find_button.state(["!disabled"])    # also when a newer pick made this answer stale
        if token != self.token:
            return
        if error is not None:
            self.status.set("")
            self.prompts.error(str(error))
            return
        recording, tried = value
        if recording is None:
            self.status.set(f"No battle ended in a {wanted} in {tried} tries: it is very unlikely or not possible "
                            "from these boards.")
            return
        self.recording = recording
        self._fill_attack_list()
        self.go(0)
        self.status.set(f"Found a {wanted} (battle {tried} of the search). " + self.status.get())

    # --- Playing ---------------------------------------------------------------------
    def go(self, number):
        if self.recording is None:
            return
        self.position = frame_at(self.recording, number).number
        self.redraw()

    def toggle_play(self):
        if self.recording is None:
            return
        self.playing = not self.playing
        if self.playing and self.position >= frame_at(self.recording, 0).total:
            self.position = 0
        self._set_play_label()
        if self.playing:
            self._tick()

    def _set_play_label(self):
        self.play_button.configure(text="Pause" if self.playing else "Play")

    def _tick(self):
        if not self.alive or not self.playing:
            return
        self.go(self.position + 1)
        if self.position >= frame_at(self.recording, 0).total:
            self.playing = False
            self._set_play_label()
            return
        self.timer = self.after(int(STEP_MS / SPEEDS.get(self.speed.get(), 1.0)), self._tick)

    # --- Drawing ---------------------------------------------------------------------
    def redraw(self):
        canvas = self.canvas
        canvas.delete("all")
        frame = frame_at(self.recording, self.position) if self.recording is not None else None
        boards = frame.boards if frame else self.stage_boards()
        roles = frame.roles if frame else {}
        self.shown = (boards, roles)
        for side, top in ROW_TOPS.items():
            canvas.create_text(10, top - 14, text=BOARD_LABELS[side], anchor="w", fill="#9a9fb2",
                               font=("TkDefaultFont", 11, "bold"))
            for index, card in enumerate(boards[side]):
                self._draw_card(side, index, card, slot_x(index, len(boards[side])), top, roles.get(card.ident))
        if frame is not None:
            points = arrow_points(frame.arrow, boards)
            if points:
                canvas.create_line(*points, arrow="last", width=6, fill=COLORS[ATTACKER], arrowshape=(18, 22, 8))
            self.status.set(f"Step {frame.number} of {frame.total}: {frame.text}"
                            if 0 < frame.number < frame.total else frame.text)
            self._show_actors(frame, boards)
            self._mark_current_attack()

    def _draw_card(self, side, index, card, x, y, role):
        canvas, tag = self.canvas, f"card{side}_{index}"
        picture = None
        card_id = self.setup.card_ids.get(card.name) if self.setup else None
        if card_id and not card.dying:
            picture = self.art.image(card_id, CARD, self)
        if card.dying:
            canvas.create_rectangle(x, y, x + CELL_W, y + CELL_H, fill="#3c282c", outline="#f04646",
                                    dash=(6, 4), width=3, tags=tag)
            canvas.create_text(x + CELL_W / 2, y + CELL_H / 2 - 14, text="DIES", fill="#f04646",
                               font=("TkDefaultFont", 20, "bold"), tags=tag)
            canvas.create_text(x + CELL_W / 2, y + CELL_H / 2 + 16, text=card.name, fill="#c8aaaa",
                               width=CELL_W - 12, tags=tag)
        elif picture is not None:
            canvas.create_image(x + CELL_W / 2, y + CELL_H / 2, image=picture, tags=tag)
        else:
            canvas.create_rectangle(x, y, x + CELL_W, y + CELL_H, fill="#2e3242", outline="#5a5f73", width=2, tags=tag)
            canvas.create_text(x + CELL_W / 2, y + 8, text=card.name, anchor="n", fill="#f0f0f5", width=CELL_W - 12,
                               font=("TkDefaultFont", 11, "bold"), tags=tag)
            body = " ".join(card_lines(card.name, self.setup, self.cards)[1:]) if self.setup else ""
            canvas.create_text(x + 8, y + 58, text=body[:150], anchor="nw", fill="#b4b8c8", width=CELL_W - 16,
                               font=("TkDefaultFont", 9), tags=tag)
        border = COLORS.get(role)
        shielded = V.DIVINE_SHIELD in card.keywords and not card.dying
        if border or shielded:
            canvas.create_rectangle(x - 3, y - 3, x + CELL_W + 3, y + CELL_H + 3, tags=tag,
                                    outline=border or COLORS[SHIELD], width=6 if border else 3)
        if not card.dying:
            for cx, value, color in ((x + 22, card.attack, "#ebaf28"), (x + CELL_W - 22, card.health, "#cd4141")):
                canvas.create_oval(cx - 18, y + CELL_H - 40, cx + 18, y + CELL_H - 4, fill=color, outline="#141414", tags=tag)
                canvas.create_text(cx, y + CELL_H - 22, text=str(value), fill="#141414",
                                   font=("TkDefaultFont", 14, "bold"), tags=tag)
        canvas.create_text(x + CELL_W / 2, y + CELL_H + 2, text=keyword_line(card), anchor="n",
                           fill="#c8c8d2", font=("TkDefaultFont", 9), tags=tag)
        canvas.tag_bind(tag, "<Button-1>", lambda _e, s=side, i=index: self.show_card(s, i))

    def _art_poll(self):
        if not self.alive:
            return
        if self.art.collect(self):
            self.redraw()
        self._show_art_note()
        self.art_timer = self.after(ART_POLL_MS, self._art_poll)

    def _show_art_note(self):
        """The missing-pictures row: its text set only when it changes, shown only while there is one."""
        if self._retrying:
            if self.art.pending:
                return
            self._retrying = False
            self.retry_button.state(["!disabled"])
        text = unavailable_note(self.art.failed)
        if text == self.art_note.get():
            return
        self.art_note.set(text)
        if text and not self.art_row.winfo_manager():
            self.art_row.pack(side="bottom", fill="x", pady=(PAD, 0), before=self.stage)
        elif not text:
            self.art_row.pack_forget()

    def retry_pictures(self):
        """Ask again now for every picture that failed; the row says so until the answers are in."""
        self.art.retry_now()
        self._retrying = True
        self.retry_button.state(["disabled"])
        self.art_note.set("Trying now...")
        self.redraw()   # drawing asks for the pictures again

    # --- Details and lists ----------------------------------------------------------------
    def show_card(self, side, index):
        """Click a card: its name, stats and rules text in the details pane."""
        boards = self.shown[0]
        if index < len(boards[side]) and self.setup is not None:
            card = boards[side][index]
            self._write(self.details, "\n".join(
                [*card_lines(card.name, self.setup, self.cards),
                 f"Now: {card.attack}/{card.health}" + (f"   {keyword_line(card)}" if keyword_line(card) else "")]))

    def _show_actors(self, frame, boards):
        if self.mode.get() != "play" or self.setup is None:
            return
        parts = []
        for role, label in ((ATTACKER, "Attacker"), (TARGET, "Target")):
            for side, cards in enumerate(boards):
                for card in cards:
                    if frame.roles.get(card.ident) == role:
                        parts.append(f"{label}: " + "\n".join(card_lines(card.name, self.setup, self.cards)))
        if parts:
            self._write(self.details, "\n\n".join(parts))

    def _fill_attack_list(self):
        self.attack_rows = {}
        lines = []
        for number, text in attack_steps(self.recording):
            lines.append(f"{len(lines) + 1}. {text}")
            self.attack_rows[number] = len(lines)
        self._write(self.sim_list, "\n".join(lines) or "(no attacks)")

    def _mark_current_attack(self):
        self.sim_list.tag_remove("now", "1.0", "end")
        row = self.attack_rows.get(self.position)
        if row:
            self.sim_list.tag_add("now", f"{row}.0", f"{row}.end+1c")
            self.sim_list.see(f"{row}.0")

    @staticmethod
    def _write(box, text):
        box.configure(state="normal")
        box.delete("1.0", "end")
        box.insert("1.0", text)
        box.configure(state="disabled")

    def shown_text(self, box):
        """What a text pane shows (for tests)."""
        return box.get("1.0", "end").rstrip("\n")

    # --- Simulate outcomes -----------------------------------------------------------
    def run_simulation(self):
        if self.setup is None:
            raise DataError("Pick a fight first.")
        try:
            runs = int(self.runs.get())
        except ValueError:
            raise DataError("Battles must be a whole number.") from None
        if not 1 <= runs <= 20000:
            raise DataError("Battles must be between 1 and 20000.")
        self.token += 1
        token, setup, fight = self.token, self.setup, self.fight
        self.status.set(f"Fighting {runs} battles ...")
        if fight.duos is not None:  # a Duos fight: the team fight with all four boards (rules unchecked)
            names = {**self.replay.names, **{c: i.name for c, i in self.cards.items()}}
            work = lambda: simulate_duos(setup_duos(fight.duos, self.cards, self.catalog, names), runs)
        else:
            work = lambda: simulate(setup, runs)
        in_background(self, work, lambda value, error: self._simulated(token, fight, value, error))

    def _simulated(self, token, fight, stats, error):
        if not self.alive or token != self.token:
            return
        self.status.set("")
        if error is not None:
            self.prompts.error(str(error))
            return
        lines = duos_outcome_lines(stats) if fight.duos is not None else outcome_lines(stats, fight)
        self._write(self.details, "\n".join(lines))

    def _destroyed(self, event):
        if event.widget is self:
            self.alive = self.playing = False
            for timer in (self.timer, self.art_timer):
                if timer is not None:
                    self.after_cancel(timer)
            self.art.stop()


def _load_data():
    """The private card file and effect catalog (empty when missing: boards then need hand matching)."""
    try:
        cards = load_cards()
    except (DataError, OSError):
        cards = {}
    return cards, usable_catalog(cards, load_catalog())[0]
