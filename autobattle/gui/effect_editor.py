"""The form for one effect: when it fires, what it does, who it hits."""

import tkinter as tk
from tkinter import ttk

from .. import vocabulary as V
from ..models import DataError, describe_effect, validate_effect
from .copyable import SelectableText
from .widgets import PAD, button_row, guarded, number_box, open_dialog, read_int
from .window_fit import ScrollArea, label_width, screen_size

ANY_TYPE = "Any type"
ANY_TRIGGER = "(any)"
NO_COUNTER = "nothing"
FIELD_WIDTH = 20  # least width of a drop-down; each is widened to its longest choice (window_fit.label_width)


def key_for(labels, label):
    """The stored word behind a label shown on screen (None if unknown)."""
    return next((key for key, shown in labels.items() if shown == label), None)


def bonus_groups(types, groups):
    """Who a 'this game' bonus can reach: the types, every minion, then the minion names.
    `groups`: types and names together (an event filter offers only those)."""
    return types + [V.EVERY_MINION] + [g for g in groups if g not in types and g != V.EVERY_MINION]


class EffectEditor(ttk.Frame):
    """on_done(effect) runs with a checked effect; on_close() closes the window.
    own_name lets a minion summon copies of itself before it is saved.
    for_player=True offers only what a player card can use."""

    def __init__(self, parent, library, prompts, own_name="", on_done=None, on_close=None,
                 for_player=False, dialog=open_dialog):
        super().__init__(parent)
        self.library, self.prompts, self.own_name = library, prompts, own_name.strip()
        self.for_player = for_player
        self.dialog = dialog          # opens the form for the effect a grant gives
        self.granted = None           # that effect, once set
        self.granted_note = tk.StringVar(value="(not set)")
        self.extra_hits = tk.StringVar(value="0")  # give divine shield: extra hits if already shielded
        self.overflow = None          # summon: effect for each that does not fit, if set
        self.overflow_note = tk.StringVar(value="(none)")
        self.triggers = ({k: V.TRIGGERS[k] for k in (*V.PLAYER_TRIGGERS, V.ALWAYS)} if for_player
                         else {k: v for k, v in V.TRIGGERS.items() if k not in V.PLAYER_ONLY_TRIGGERS})
        self.on_done = on_done or (lambda effect: None)
        self.on_close = on_close or (lambda: None)
        self.trigger = tk.StringVar(value=next(iter(self.triggers.values())) if for_player
                                    else V.TRIGGERS[V.DEATHRATTLE])
        self.action = tk.StringVar(value=V.ACTIONS[V.SUMMON])
        self.avenge = tk.StringVar(value="3")
        self.avenge_counter = tk.StringVar(value=NO_COUNTER)  # "X left" read from a counter
        self.with_keyword = tk.StringVar(value=ANY_TYPE)   # buff: only minions with this keyword
        self.tier_parity = tk.StringVar(value=ANY_TYPE)    # buff: only odd- or even-tier minions
        self.aura_max_tier = tk.StringVar(value="0")       # aura: only minions of this tier or lower (0 = any)
        self.discard_hand = tk.StringVar(value="0")  # summon: hand cards discarded first (0 = none)
        self.at_least = tk.StringVar(value="6")      # "once this reaches N Attack"
        self.times = tk.StringVar(value="1")
        self.limit = tk.StringVar(value="0")         # most runs each combat; 0 = no limit
        self.event_kind = tk.StringVar(value=ANY_TYPE)  # only friendly minions of this type
        self.event_trigger = tk.StringVar(value=ANY_TRIGGER)  # only minions with this trigger
        self.summon = tk.StringVar()
        self.count = tk.StringVar(value="1")
        self.target = tk.StringVar()
        self.kind = tk.StringVar(value=ANY_TYPE)
        self.attack = tk.StringVar(value="1")
        self.health = tk.StringVar(value="1")
        self.amount = tk.StringVar(value="1")
        self.aura_attack = tk.StringVar(value="1")   # auras: both may be 0, not both at once
        self.aura_health = tk.StringVar(value="0")
        self.hero_limit = tk.StringVar(value="15")   # aura_hero_low: most hero health it applies at
        self.keyword = tk.StringVar(value=next(iter(V.KEYWORD_CHOICES.values())))
        self.removed = {k: tk.BooleanVar(value=False) for k in V.KEYWORDS}  # remove_keywords: only these
        self.per_type = tk.BooleanVar(value=False)
        self.each_excess = tk.BooleanVar(value=False)  # excess_summon: once per extra minion
        self.first = tk.BooleanVar(value=False)  # start_of_combat: before the minions' Start of Combat
        self.keep_keywords = tk.BooleanVar(value=False)
        self.except_summoned = tk.BooleanVar(value=False)
        self.return_copy = tk.BooleanVar(value=False)
        self.return_after_last = tk.BooleanVar(value=False)
        self.only_one = tk.BooleanVar(value=False)
        self.group = tk.StringVar()                  # game_buff: a type, every minion or a minion name
        self.pool_only = tk.BooleanVar(value=False)
        self.tavern_spell = tk.BooleanVar(value=False)
        self.with_deathrattle = tk.BooleanVar(value=False)  # random summon filters
        self.plain = tk.BooleanVar(value=False)  # summon_dead: the card's own stats
        self.own_tier = tk.BooleanVar(value=False)
        self.attacks_now = tk.BooleanVar(value=False)  # summon: they attack immediately
        self.logged_amount = tk.BooleanVar(value=False)  # a counter from the log replaces the number
        self.grown = tk.StringVar(value=V.COUNTERS[1])  # grow_counter: which counter  # buff: plus the player's tavern spell bonus
        self.pick = tk.StringVar(value=next(iter(V.HAND_PICKS.values())))
        self.hand_attack = tk.StringVar(value="0")  # summon from hand: bonus first
        self.hand_health = tk.StringVar(value="0")
        self.script = tk.StringVar()
        self.script_note = tk.StringVar()
        # field -> "nothing" / "counter 1" / "counter 2": the owner's counter added to it
        self.counter_vars = {f: tk.StringVar(value=NO_COUNTER)
                             for fields in V.COUNTER_FIELDS.values() for f in fields}
        # field -> "nothing" / "this minion's attack" / "...health": the owner's stat added to it
        self.stat_vars = {f: tk.StringVar(value=NO_COUNTER) for f in self.counter_vars}
        # A summon's stats; blank keeps the summoned card's own.
        self.summon_attack, self.summon_health = tk.StringVar(), tk.StringVar()
        self.parts = tk.StringVar()  # combined summon: part minion names, comma-separated
        self.also_get = tk.BooleanVar(value=False)
        self._layout()

    def _layout(self):
        # The buttons are packed first, at the bottom, outside the scrolling part: they never leave the window.
        button_row(self, [("Add effect", guarded(self.prompts, self.done)),
                          ("Cancel", self.on_close)]).pack(side="bottom", anchor="e")
        head = ttk.Frame(self)
        head.pack(fill="x")
        for row, (label, var, labels) in enumerate([("When", self.trigger, self.triggers),
                                                    ("Does", self.action, V.ACTIONS)]):
            ttk.Label(head, text=label).grid(row=row, column=0, sticky="w", pady=PAD)
            box = ttk.Combobox(head, textvariable=var, values=list(labels.values()),
                               state="readonly", width=label_width(labels.values(), FIELD_WIDTH))
            box.grid(row=row, column=1, sticky="w")
            box.bind("<<ComboboxSelected>>", lambda _: self.show_details())
        # The fields change with the choices and can be many: they scroll; the area asks for the screen
        # height less the rest of the form, never more.
        self.area = ScrollArea(self, max_height=max(160, screen_size(self)[1] - 330))
        self.area.pack(fill="both", expand=True, pady=PAD)
        self.details = self.area.body
        self.show_details()

    def summon_choices(self):
        names = sorted(self.library.minions, key=str.lower)
        if self.own_name and self.own_name not in names:
            names.insert(0, self.own_name)
        return names

    def group_choices(self):
        """Minion types, then minion names: what a 'this game' bonus or an
        event filter can name."""
        return list(self.library.types) + [n for n in self.summon_choices() if n not in self.library.types]

    def bonus_choices(self):
        """Who a 'this game' bonus can reach: a type, every minion, or a minion by name."""
        return bonus_groups(list(self.library.types), self.group_choices())

    def _choice(self, var, values):
        """A read-only drop-down; keeps var on a value that is in the list."""
        if var.get() not in values:
            var.set(values[0] if values else "")
        return ttk.Combobox(self.details, textvariable=var, values=values,
                            state="readonly", width=label_width(values, FIELD_WIDTH))

    def _rows_for_action(self, action):
        d = self.details
        if action == V.SUMMON:
            return [("Minion", self._choice(self.summon, self.summon_choices())),
                    ("How many", number_box(d, self.count, 1, V.MAX_SUMMON)),
                    ("Attack", number_box(d, self.summon_attack, 0, V.MAX_STAT)),
                    ("Health", number_box(d, self.summon_health, 0, V.MAX_STAT)),
                    ("", ttk.Label(d, text="Blank attack/health: the card's own.", foreground="gray")),
                    ("", ttk.Checkbutton(d, text="Give them this minion's bonus keywords",
                                         variable=self.keep_keywords)),
                    ("", ttk.Checkbutton(d, text="Avenge: its own deaths don't count",
                                         variable=self.except_summoned)),
                    ("", ttk.Checkbutton(d, text="Not while one is already on the board",
                                         variable=self.only_one)),
                    ("", ttk.Checkbutton(d, text="They attack immediately",
                                         variable=self.attacks_now)),
                    ("Discard hand cards", number_box(d, self.discard_hand, 0, V.HAND_SIZE)),
                    ("", ttk.Button(d, text="Effect for each that does not fit...",
                                    command=lambda: self.open_granted_dialog(self.set_overflow))),
                    ("", SelectableText(d, textvariable=self.overflow_note, foreground="gray", wraplength=360))
                    ] + self._counter_rows(action)
        if action == V.SUMMON_DEAD:
            return [("How many", number_box(d, self.count, 1, V.MAX_SUMMON)),
                    ("Only type", self._choice(self.kind, [ANY_TYPE] + self.library.types)),
                    ("", ttk.Checkbutton(d, text="Plain copies (the card's own stats)", variable=self.plain))]
        if action == V.SUMMON_RANDOM:
            return [("How many", number_box(d, self.count, 1, V.MAX_SUMMON)),
                    ("Only type", self._choice(self.kind, [ANY_TYPE] + self.library.types)),
                    ("", ttk.Checkbutton(d, text="Only minions with a deathrattle", variable=self.with_deathrattle)),
                    ("", ttk.Checkbutton(d, text="Only minions of your tavern tier", variable=self.own_tier)),
                    ("", ttk.Label(d, text="Picked from library minions marked 'in the shop pool'.",
                                   foreground="gray"))]
        if action == V.SUMMON_COMBINED:
            return [("How many", number_box(d, self.count, 1, V.MAX_SUMMON)),
                    ("Parts", ttk.Entry(d, textvariable=self.parts, width=40)),
                    ("", ttk.Label(d, text="Library minion names, separated by commas.", foreground="gray")),
                    ("", ttk.Checkbutton(d, text="Also get a copy in the hand", variable=self.also_get))]
        if action == V.GET_RANDOM:
            return [("How many", number_box(d, self.count, 1, V.HAND_SIZE)),
                    ("Only type", self._choice(self.kind, [ANY_TYPE] + self.library.types)),
                    ("", ttk.Label(d, text="Picked from library minions marked 'in the shop pool'.",
                                   foreground="gray"))]
        if action == V.GET_CARDS:
            return [("How many", number_box(d, self.count, 1, V.HAND_SIZE))]
        if action == V.SUMMON_FROM_HAND:
            return [("How many", number_box(d, self.count, 1, V.MAX_SUMMON)),
                    ("Which", self._choice(self.pick, list(V.HAND_PICKS.values()))),
                    ("Only type", self._choice(self.kind, [ANY_TYPE] + self.library.types)),
                    ("+ Attack first", number_box(d, self.hand_attack, 0, V.MAX_STAT)),
                    ("+ Health first", number_box(d, self.hand_health, 0, V.MAX_STAT)),
                    ("", ttk.Label(d, text="The +attack/+health go on the hand minion too.",
                                   foreground="gray"))]
        if action in (V.GAIN_DEATHRATTLES, V.BECOME_COPY):
            return []
        if action == V.COPY_DEATHRATTLES:
            return [("How many minions", number_box(d, self.count, 1, V.BOARD_SIZE))]
        if action in (V.EXTRA_DEATHRATTLES, V.EXTRA_BATTLECRIES):
            return [("Extra times", number_box(d, self.count, 1, V.MAX_TIMES))]
        if action == V.ALL_TYPES:
            return []
        if action == V.AURA_ATTACK:
            return [("+ Attack", number_box(d, self.aura_attack, 0, V.MAX_STAT)),
                    ("+ Health", number_box(d, self.aura_health, 0, V.MAX_STAT)),
                    ("Only type", self._choice(self.kind, [ANY_TYPE] + self.library.types)),
                    ("Highest tier", number_box(d, self.aura_max_tier, 0, V.MAX_TIER)),
                    ("", ttk.Label(d, text="Highest tier 0 = minions of any tier.", foreground="gray"))]
        if action == V.AURA_PER_DEAD:
            return [("+ Attack", number_box(d, self.aura_attack, 0, V.MAX_STAT)),
                    ("+ Health", number_box(d, self.aura_health, 0, V.MAX_STAT)),
                    ("Counting", self._choice(self.group, [ANY_TYPE] + self.group_choices())),
                    ("", ttk.Label(d, text="For each friendly one (a type or a minion) that died this combat.",
                                   foreground="gray"))]
        if action == V.AURA_PER_HERO_DAMAGE:
            return [("+ Attack", number_box(d, self.aura_attack, 0, V.MAX_STAT)),
                    ("+ Health", number_box(d, self.aura_health, 0, V.MAX_STAT)),
                    ("", ttk.Label(d, text="For each damage your hero has taken this game.", foreground="gray"))]
        if action == V.AURA_HERO_LOW:
            return [("+ Attack", number_box(d, self.aura_attack, 0, V.MAX_STAT)),
                    ("+ Health", number_box(d, self.aura_health, 0, V.MAX_STAT)),
                    ("Hero health at most", number_box(d, self.hero_limit, 1, V.MAX_STAT)),
                    ("", ttk.Label(d, text="Armor does not count as health.", foreground="gray"))]
        if action == V.GAME_BUFF:
            return [("Type/minion", self._choice(self.group, self.bonus_choices())),
                    ("+ Attack", number_box(d, self.attack, 0, V.MAX_STAT)),
                    ("+ Health", number_box(d, self.health, 0, V.MAX_STAT)),
                    ("", ttk.Checkbutton(d, text="Minions there already have it (only later ones get it)",
                                         variable=self.pool_only)),
                    ("", ttk.Checkbutton(d, text="A tavern spell (adds this game's tavern spell bonus)",
                                         variable=self.tavern_spell))] + self._counter_rows(action)
        if action == V.GROW_COUNTER:
            return [("Counter", self._choice(self.grown, list(V.COUNTERS.values()))),
                    ("Add", number_box(d, self.amount, 1, V.MAX_STAT))]
        if action in (V.GEM_BONUS, V.SPELL_BONUS):
            rows = [("+ Attack", number_box(d, self.attack, 0, V.MAX_STAT)),
                    ("+ Health", number_box(d, self.health, 0, V.MAX_STAT))]
            return rows + self._counter_rows(action)
        if action == V.CUSTOM:
            names = sorted(self.library.scripts)
            box = self._choice(self.script, names)
            box.bind("<<ComboboxSelected>>", lambda _: self._show_script_note())
            self._show_script_note()
            return [("Effect file", box),
                    ("", SelectableText(d, textvariable=self.script_note, foreground="gray",
                                   wraplength=360))]
        rows = [("Who", self._choice(self.target, list(self.targets(action).values())))]
        if action in V.TYPE_FILTER_ACTIONS:
            rows.append(("Only type", self._choice(self.kind, [ANY_TYPE] + self.library.types)))
        if action == V.BUFF:
            rows += [("+ Attack", number_box(d, self.attack, 0, V.MAX_STAT)),
                     ("+ Health", number_box(d, self.health, 0, V.MAX_STAT)),
                     ("", ttk.Checkbutton(d, text="A tavern spell (adds this game's tavern spell bonus)",
                                          variable=self.tavern_spell)),
                     ("Only with", self._choice(self.with_keyword, [ANY_TYPE] + [V.KEYWORD_CHOICES[k] for k in V.KEYWORDS])),
                     ("Only tier", self._choice(self.tier_parity, [ANY_TYPE, *V.PARITIES]))]
        elif action == V.GIVE_KEYWORD:
            rows.append(("Keyword", self._choice(self.keyword, list(V.KEYWORD_CHOICES.values()))))
            rows.append(("Extra hits", number_box(d, self.extra_hits, 0, V.MAX_TIMES)))
            rows.append(("", ttk.Label(d, text="Divine shield only: one that already has it takes this many "
                                               "more hits to break (0: none).", foreground="gray")))
        elif action == V.REMOVE_KEYWORDS:
            ticks = ttk.Frame(d)
            for spot, (word, var) in enumerate(self.removed.items()):
                ttk.Checkbutton(ticks, text=V.KEYWORD_CHOICES[word], variable=var).grid(
                    row=spot // 3, column=spot % 3, sticky="w")
            rows += [("Keywords", ticks), ("", ttk.Label(d, text="None ticked: every bonus keyword.", foreground="gray"))]
        elif action == V.GRANT:
            rows += [("", ttk.Button(d, text="Effect to give...", command=self.open_granted_dialog)),
                     ("", SelectableText(d, textvariable=self.granted_note, foreground="gray", wraplength=360))]
        elif action == V.DAMAGE:
            rows.append(("Damage", number_box(d, self.amount, 1, V.MAX_STAT)))
        elif action == V.SET_HEALTH:
            rows.append(("New health", number_box(d, self.amount, 1, V.MAX_STAT)))
        elif action == V.SUMMON_COPY:
            rows += [("Copy's attack", number_box(d, self.summon_attack, 1, V.MAX_STAT)),
                     ("Copy's health", number_box(d, self.summon_health, 1, V.MAX_STAT)),
                     ("", ttk.Label(d, text="Blank: the original's own stats.", foreground="gray"))]
        elif action == V.DESTROY:
            rows.append(("", ttk.Checkbutton(d, text="Once there is space, an exact copy comes back",
                                             variable=self.return_copy)))
            rows.append(("", ttk.Checkbutton(d, text="After your last minion dies, exact copies come back",
                                             variable=self.return_after_last)))
        return rows + self._counter_rows(action)

    def open_granted_dialog(self, store=None):
        """A second effect form, for the effect a grant gives, or (store) any
        other effect held inside this one (minion form: it may use any minion
        trigger; it cannot itself give effects)."""
        def made(effect):
            (store or self.set_granted)(effect)
        self.dialog(self, "Effect to give", lambda window, close: EffectEditor(
            window, self.library, self.prompts, own_name=self.own_name, on_done=made, on_close=close,
            dialog=self.dialog))

    def set_granted(self, effect):
        self.granted = effect
        self.granted_note.set(describe_effect(effect))

    def set_overflow(self, effect):
        self.overflow = effect
        self.overflow_note.set(describe_effect(effect))

    def _counter_rows(self, action):
        counter_choices = [NO_COUNTER] + list(V.COUNTERS.values())
        stat_choices = [NO_COUNTER] + [label for key, label in V.OWN_STATS.items()
                                       if action == V.BUFF or key not in V.TARGET_STATS]
        rows = []
        for field in V.COUNTER_FIELDS.get(action, ()):
            rows += [(f"{field.capitalize()} also +", self._choice(self.counter_vars[field], counter_choices)),
                     (f"{field.capitalize()} also +", self._choice(self.stat_vars[field], stat_choices))]
        if rows:
            rows.append(("", ttk.Checkbutton(self.details, text="A counter read from the game log replaces the number",
                                             variable=self.logged_amount)))
        return rows

    def targets(self, action):
        """The targets this action may use here (a player card has no 'this minion')."""
        return {k: label for k, label in V.TARGETS[action].items()
                if not (self.for_player and k in V.MINION_ONLY_TARGETS)}

    def _show_script_note(self):
        script = self.library.scripts.get(self.script.get())
        self.script_note.set(script.description if script else
                             "No effect files yet. See docs/CUSTOM_EFFECTS.md.")

    def show_details(self):
        """Swap the lower part of the form to the fields this trigger and action need."""
        for child in self.details.winfo_children():
            child.destroy()
        rows = []
        trigger = key_for(V.TRIGGERS, self.trigger.get())
        if trigger == V.AVENGE:
            rows.append(("Avenge X", number_box(self.details, self.avenge, 1, V.MAX_AVENGE)))
            rows.append(("X left from", self._choice(self.avenge_counter,
                                                     [NO_COUNTER] + list(V.COUNTERS.values()))))
        if trigger == V.REACHES_ATTACK:
            rows.append(("At least", number_box(self.details, self.at_least, 1, V.MAX_STAT)))
        if trigger == V.EXCESS_SUMMON:
            rows.append(("", ttk.Checkbutton(self.details, text="For each minion with no room (not once per summon)",
                                             variable=self.each_excess)))
        if trigger == V.START_OF_COMBAT:
            rows.append(("", ttk.Checkbutton(self.details, text="First: before the minions' Start of Combat "
                                             "(a hero power acting through this)", variable=self.first)))
        if trigger in V.EVENT_TYPE_TRIGGERS:
            rows.append(("Only friendly", self._choice(self.event_kind, [ANY_TYPE] + self.group_choices())))
            rows.append(("Only if it has", self._choice(self.event_trigger,
                                                        [ANY_TRIGGER] + list(V.TRIGGERS.values()))))
        rows += self._rows_for_action(key_for(V.ACTIONS, self.action.get()))
        rows.append(("Times", number_box(self.details, self.times, 1, V.MAX_TIMES)))
        rows.append(("", ttk.Checkbutton(self.details, text="Once for each of your minion types",
                                         variable=self.per_type)))
        if trigger not in V.ONCE_PER_COMBAT_TRIGGERS:
            rows.append(("Max/combat", number_box(self.details, self.limit, 0, V.MAX_TIMES)))
            rows.append(("", ttk.Label(self.details, text="Max/combat: 0 = no limit; 1 = \"the first time each combat\"",
                                       foreground="gray")))
        for row, (label, widget) in enumerate(rows):
            ttk.Label(self.details, text=label, width=-10).grid(row=row, column=0, sticky="w", pady=2)
            widget.grid(row=row, column=1, sticky="w")

    def get_effect(self):
        """The effect as stored in the library; raises DataError if unusable."""
        trigger = key_for(self.triggers, self.trigger.get())
        action = key_for(V.ACTIONS, self.action.get())
        effect = {"trigger": trigger, "action": action}
        if trigger == V.AVENGE:
            effect["avenge"] = read_int(self.avenge, "Avenge X")
            if self.avenge_counter.get() != NO_COUNTER:
                effect[V.AVENGE_COUNTER] = key_for(V.COUNTERS, self.avenge_counter.get())
        if trigger == V.REACHES_ATTACK:
            effect["at_least"] = read_int(self.at_least, "At least")
        if trigger == V.EXCESS_SUMMON and self.each_excess.get():
            effect[V.EACH_EXCESS] = True
        if trigger == V.START_OF_COMBAT and self.first.get():
            effect[V.FIRST] = True
        if trigger in V.EVENT_TYPE_TRIGGERS and self.event_kind.get() != ANY_TYPE:
            effect["event_type"] = self.event_kind.get()
        if trigger in V.EVENT_TYPE_TRIGGERS and self.event_trigger.get() != ANY_TRIGGER:
            effect[V.EVENT_TRIGGER] = key_for(V.TRIGGERS, self.event_trigger.get())
        if trigger not in V.ONCE_PER_COMBAT_TRIGGERS and read_int(self.limit, "Max/combat"):
            effect["limit"] = read_int(self.limit, "Max/combat")  # left out when there is no limit
        if action == V.SUMMON:
            effect["minion"] = self.summon.get()
            effect["count"] = read_int(self.count, "How many")
            for stat, var in (("attack", self.summon_attack), ("health", self.summon_health)):
                if var.get().strip():
                    effect[stat] = read_int(var, f"Summoned {stat}")
            self._add_counters(effect, action)
            if self.keep_keywords.get():
                effect[V.KEEP_KEYWORDS] = True
            if self.except_summoned.get():
                effect[V.EXCEPT_SUMMONED] = True
            if self.only_one.get():
                effect[V.ONLY_ONE] = True
            if self.attacks_now.get():
                effect[V.ATTACKS_NOW] = True
            if read_int(self.discard_hand, "Discard hand cards"):
                effect[V.DISCARD_HAND] = read_int(self.discard_hand, "Discard hand cards")
            if self.overflow is not None:
                effect[V.OVERFLOW] = dict(self.overflow)
        elif action == V.CUSTOM:
            effect["script"] = self.script.get()
        elif action == V.SUMMON_DEAD:
            effect["count"] = read_int(self.count, "How many")
            if self.kind.get() != ANY_TYPE:
                effect["type"] = self.kind.get()
            if self.plain.get():
                effect[V.PLAIN] = True
        elif action == V.SUMMON_COMBINED:
            effect["count"] = read_int(self.count, "How many")
            effect["parts"] = [p.strip() for p in self.parts.get().split(",") if p.strip()]
            if self.also_get.get():
                effect[V.ALSO_GET] = True
        elif action == V.GET_RANDOM:
            effect["count"] = read_int(self.count, "How many")
            if self.kind.get() != ANY_TYPE:
                effect["type"] = self.kind.get()
        elif action == V.GET_CARDS:
            effect["count"] = read_int(self.count, "How many")
        elif action == V.SUMMON_RANDOM:
            effect["count"] = read_int(self.count, "How many")
            if self.kind.get() != ANY_TYPE:
                effect["type"] = self.kind.get()
            for key, var in ((V.WITH_DEATHRATTLE, self.with_deathrattle), (V.OWN_TIER, self.own_tier)):
                if var.get():
                    effect[key] = True
        elif action == V.SUMMON_FROM_HAND:
            effect["count"] = read_int(self.count, "How many")
            effect["pick"] = key_for(V.HAND_PICKS, self.pick.get())
            if self.kind.get() != ANY_TYPE:
                effect["type"] = self.kind.get()
            for stat, var in (("attack", self.hand_attack), ("health", self.hand_health)):
                bonus = read_int(var, f"{stat.capitalize()} to add")
                if bonus:
                    effect[stat] = bonus
        elif action in (V.GAIN_DEATHRATTLES, V.BECOME_COPY):
            pass
        elif action == V.COPY_DEATHRATTLES:
            effect["count"] = read_int(self.count, "How many minions")
        elif action in (V.EXTRA_DEATHRATTLES, V.EXTRA_BATTLECRIES):
            effect["count"] = read_int(self.count, "Extra times")
        elif action == V.ALL_TYPES:
            pass
        elif action in V.AURA_ACTIONS:
            effect["attack"] = read_int(self.aura_attack, "+ Attack")
            health = read_int(self.aura_health, "+ Health")
            if health or action != V.AURA_ATTACK:  # a stored aura_attack with no health is the old form
                effect["health"] = health
            if action == V.AURA_ATTACK and self.kind.get() != ANY_TYPE:
                effect["type"] = self.kind.get()
            if action == V.AURA_ATTACK and read_int(self.aura_max_tier, "Highest tier"):
                effect[V.MAX_TIER_FIELD] = read_int(self.aura_max_tier, "Highest tier")
            if action == V.AURA_PER_DEAD and self.group.get() != ANY_TYPE:
                effect["group"] = self.group.get().strip()
            if action == V.AURA_HERO_LOW:
                effect["at_most"] = read_int(self.hero_limit, "Hero health at most")
        elif action == V.GAME_BUFF:
            effect["group"] = self.group.get().strip()
            effect["attack"] = read_int(self.attack, "Attack to add")
            effect["health"] = read_int(self.health, "Health to add")
            if self.pool_only.get():
                effect[V.POOL_ONLY] = True
            if self.tavern_spell.get():
                effect[V.TAVERN_SPELL] = True
            self._add_counters(effect, action)
        elif action == V.GROW_COUNTER:
            effect["counter"] = key_for(V.COUNTERS, self.grown.get())
            effect["amount"] = read_int(self.amount, "Add")
        elif action in (V.GEM_BONUS, V.SPELL_BONUS):
            effect["attack"] = read_int(self.attack, "Attack to add")
            effect["health"] = read_int(self.health, "Health to add")
            self._add_counters(effect, action)
        else:
            effect["target"] = key_for(self.targets(action), self.target.get())
            if action in V.TYPE_FILTER_ACTIONS and self.kind.get() != ANY_TYPE:
                effect["type"] = self.kind.get()
            if action == V.BUFF:
                effect["attack"] = read_int(self.attack, "Attack to add")
                effect["health"] = read_int(self.health, "Health to add")
                if self.tavern_spell.get():
                    effect[V.TAVERN_SPELL] = True
                if self.with_keyword.get() != ANY_TYPE:
                    effect[V.WITH_KEYWORD] = key_for({k: V.KEYWORD_CHOICES[k] for k in V.KEYWORDS}, self.with_keyword.get())
                if self.tier_parity.get() != ANY_TYPE:
                    effect[V.TIER_PARITY] = self.tier_parity.get()
            elif action == V.GIVE_KEYWORD:
                effect["keyword"] = key_for(V.KEYWORD_CHOICES, self.keyword.get())
                hits = read_int(self.extra_hits, "Extra hits") if self.extra_hits.get().strip() else 0
                if hits and effect["keyword"] == V.DIVINE_SHIELD:
                    effect[V.EXTRA_HITS] = hits
            elif action == V.REMOVE_KEYWORDS:
                words = [word for word, var in self.removed.items() if var.get()]
                if words:
                    effect[V.KEYWORD_LIST] = words
            elif action == V.DAMAGE:
                effect["amount"] = read_int(self.amount, "Damage")
            elif action == V.SET_HEALTH:
                effect["amount"] = read_int(self.amount, "New health")
            elif action == V.SUMMON_COPY:
                for stat, var in (("attack", self.summon_attack), ("health", self.summon_health)):
                    if var.get().strip():
                        effect[stat] = read_int(var, f"Copy's {stat}")
            elif action == V.DESTROY:
                if self.return_after_last.get():
                    effect[V.RETURN_AFTER_LAST] = True  # wins over the other box
                elif self.return_copy.get():
                    effect[V.RETURN_COPY] = True
            elif action == V.GRANT:
                if self.granted is None:
                    raise DataError("Set the effect to give first.")
                effect["effect"] = dict(self.granted)
            self._add_counters(effect, action)
        if self.per_type.get():
            effect[V.PER_TYPE] = True
        times = read_int(self.times, "Times")
        if times != 1:
            effect["times"] = times  # left out when 1 so simple effects stay short in the file
        validate_effect(effect)
        return effect

    def _add_counters(self, effect, action):
        counters = {field: key_for(V.COUNTERS, self.counter_vars[field].get())
                    for field in V.COUNTER_FIELDS.get(action, ())
                    if self.counter_vars[field].get() != NO_COUNTER}
        if counters:
            effect["counters"] = counters
            if self.logged_amount.get():
                effect[V.LOGGED_AMOUNT] = True
        stats = {field: key_for(V.OWN_STATS, self.stat_vars[field].get())
                 for field in V.COUNTER_FIELDS.get(action, ())
                 if self.stat_vars[field].get() != NO_COUNTER}
        if stats:
            effect["plus_stat"] = stats

    def done(self):
        self.on_done(self.get_effect())
        self.on_close()
