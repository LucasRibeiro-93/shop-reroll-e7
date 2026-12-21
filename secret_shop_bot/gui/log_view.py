"""Live log: colored by level, Normal/Detalhado filter, auto-scroll, copy."""
from __future__ import annotations

import logging
import tkinter as tk
from collections import deque
from tkinter import ttk

MAX_LINES = 5000

LEVELS = {"Normal": logging.INFO, "Detalhado": logging.DEBUG}


class LogView(ttk.Frame):
    def __init__(self, master, dark: bool, open_runs=None):
        super().__init__(master)
        self.lines: deque[tuple[int, str]] = deque(maxlen=MAX_LINES)
        self.level = logging.INFO

        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Label(bar, text="Log", font=("Segoe UI Semibold", 11)).pack(side="left", padx=(0, 12))
        self.filter = ttk.Combobox(bar, values=list(LEVELS), width=11, state="readonly")
        self.filter.set("Normal")
        self.filter.bind("<<ComboboxSelected>>", lambda e: self._refilter())
        self.filter.pack(side="left")
        self.follow = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text="Rolar sozinho", variable=self.follow).pack(side="left", padx=10)
        ttk.Button(bar, text="Copiar", command=self.copy).pack(side="left")
        ttk.Button(bar, text="Limpar", command=self.clear).pack(side="left", padx=(6, 0))
        if open_runs:
            ttk.Button(bar, text="Pasta de registros", command=open_runs).pack(side="right")

        box = ttk.Frame(self)
        box.pack(fill="both", expand=True)
        self.text = tk.Text(box, height=10, wrap="none", font=("Consolas", 10), relief="flat", borderwidth=0,
                            padx=8, pady=6, state="disabled", undo=False,
                            bg="#1c1c1c" if dark else "#ffffff", fg="#e4e4e4" if dark else "#1c1c1c",
                            insertbackground="#e4e4e4" if dark else "#1c1c1c",
                            selectbackground="#2f5f8f" if dark else "#bcd6f5")
        ys = ttk.Scrollbar(box, orient="vertical", command=self.text.yview)
        xs = ttk.Scrollbar(box, orient="horizontal", command=self.text.xview)
        self.text.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        self.text.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        box.rowconfigure(0, weight=1)
        box.columnconfigure(0, weight=1)
        self.text.tag_configure("debug", foreground="#8a8a8a" if dark else "#7a7a7a")
        self.text.tag_configure("warning", foreground="#e8b931" if dark else "#9a6700")
        self.text.tag_configure("error", foreground="#ff7070" if dark else "#c42b1c")

    @staticmethod
    def _tag(levelno: int) -> str:
        if levelno >= logging.ERROR:
            return "error"
        if levelno >= logging.WARNING:
            return "warning"
        return "debug" if levelno < logging.INFO else "info"

    def add(self, entries: list[tuple[int, str]]) -> None:
        """Append a batch of (levelno, line)."""
        self.lines.extend(entries)
        shown = [(lv, ln) for lv, ln in entries if lv >= self.level]
        if not shown:
            return
        self.text.configure(state="normal")
        for lv, ln in shown:
            self.text.insert("end", ln + "\n", self._tag(lv))
        excess = int(self.text.index("end-1c").split(".")[0]) - MAX_LINES
        if excess > 0:
            self.text.delete("1.0", f"{excess + 1}.0")
        self.text.configure(state="disabled")
        if self.follow.get():
            self.text.see("end")

    def _refilter(self) -> None:
        self.level = LEVELS[self.filter.get()]
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")
        entries, self.lines = list(self.lines), deque(maxlen=MAX_LINES)
        self.add(entries)

    def clear(self) -> None:
        self.lines.clear()
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")

    def copy(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(self.text.get("1.0", "end-1c"))
