"""The small window for adding and removing minion types."""

import tkinter as tk
from tkinter import ttk

from ..models import DataError
from .copyable import copyable_list
from .widgets import PAD, button_row, guarded


class TypesEditor(ttk.Frame):
    def __init__(self, parent, library, prompts, on_change=None, on_close=None):
        super().__init__(parent)
        self.library, self.prompts = library, prompts
        self.on_change = on_change or (lambda: None)
        self.new_type = tk.StringVar()
        button_row(self, [("Remove selected", guarded(prompts, self.remove)),
                          ("Close", on_close or (lambda: None))]).pack(side="bottom", anchor="e")
        entry_row = ttk.Frame(self)   # the buttons are packed before the list: they never shrink away
        entry_row.pack(side="bottom", fill="x", pady=PAD)
        self.type_list = tk.Listbox(self, height=5, width=24, exportselection=False)
        copyable_list(self.type_list)
        self.type_list.pack(fill="both", expand=True)
        ttk.Entry(entry_row, textvariable=self.new_type, width=16).pack(side="left")
        ttk.Button(entry_row, text="Add", command=guarded(prompts, self.add)).pack(side="left", padx=PAD)
        self.refresh()

    def refresh(self):
        self.type_list.delete(0, "end")
        for kind in self.library.types:
            self.type_list.insert("end", kind)

    def _changed(self):
        self.library.save()
        self.refresh()
        self.on_change()

    def add(self):
        self.library.add_type(self.new_type.get())
        self.new_type.set("")
        self._changed()

    def remove(self):
        chosen = self.type_list.curselection()
        if not chosen:
            raise DataError("Select a type first.")
        self.library.remove_type(self.library.types[chosen[0]])
        self._changed()
