"""Ausgabe, Farben, Rückfragen, Menü, Bericht-Mitschnitt."""
from __future__ import annotations

import re
import sys
from contextlib import contextmanager
from pathlib import Path
from .i18n import tr

_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _c(code: int) -> str:
    return f"\033[{code}m" if sys.stdout.isatty() else ""


R, G, Y, B, N, BD = _c(31), _c(32), _c(33), _c(34), _c(0), _c(1)


def enable_color(on: bool = True) -> None:
    """Farbcodes erzwingen (z. B. für die GUI, wo stdout kein Terminal ist)."""
    global R, G, Y, B, N, BD
    if on:
        R, G, Y, B, N, BD = ("\033[31m", "\033[32m", "\033[33m", "\033[34m", "\033[0m", "\033[1m")
    else:
        R = G = Y = B = N = BD = ""


class Hooks:
    """Austauschbare Ein-/Ausgabe: die GUI ersetzt Konsolen-Rückfragen durch Dialoge."""
    ask = None       # (prompt: str) -> str
    confirm = None   # (question: str, default: bool) -> bool
    choose = None    # (prompt: str, options: list[str], allow_skip: bool) -> int | None


hooks = Hooks()


def ok(m: str) -> None:   print(f" {G}[OK]{N}   {tr(m)}")
def warn(m: str) -> None: print(f" {Y}[WARN]{N} {tr(m)}")
def err(m: str) -> None:  print(f" {R}[{tr('FEHL')}]{N} {tr(m)}")
def info(m: str) -> None: print(f" {B}[INFO]{N} {tr(m)}")
def sec(m: str) -> None:  print(f"\n{BD}=== {tr(m)} ==={N}")


def indent(text: str, n: int = 8) -> None:
    pad = " " * n
    for line in text.splitlines():
        print(pad + line)


def ask(prompt: str) -> str:
    prompt = tr(prompt)
    if hooks.ask:
        return hooks.ask(prompt)
    try:
        return input(prompt + " ").strip()
    except EOFError:
        return ""


def is_yes(answer: str) -> bool:
    """Beginnt die Antwort mit dem Ja-Buchstaben der aktuellen Sprache (de: j/y, en: y, fr: o/y …)?"""
    return answer.strip().lower()[:1] in tr("jy")


def confirm(question: str, yes: bool = False, default: bool = True) -> bool:
    """Ja/Nein-Frage. `yes=True` beantwortet automatisch mit Ja."""
    if yes:
        return True
    question = tr(question)
    if hooks.confirm:
        return hooks.confirm(question, default)
    hint = tr("[J/n]") if default else tr("[j/N]")
    a = ask(f" {question} {hint}").lower()
    if not a:
        return default
    return is_yes(a)


def choose(prompt: str, options: list[str], allow_skip: bool = True) -> int | None:
    """Nummerierte Auswahl (1-basiert angezeigt). Gibt den 0-basierten Index zurück."""
    if hooks.choose:
        return hooks.choose(prompt, options, allow_skip)
    for i, o in enumerate(options, 1):
        print(f"   {i:>2}) {tr(o)}")
    a = ask(f" {prompt}" + (tr(" (Enter = überspringen):") if allow_skip else ":"))
    if not a.isdigit():
        return None
    n = int(a)
    return n - 1 if 1 <= n <= len(options) else None


def menu(title: str, items: list[tuple[str, str]]) -> str:
    print(f"\n{BD}=== {tr(title)} ==={N}")
    for key, text in items:
        print(f"  {key}) {tr(text)}")
    return ask(tr(" Auswahl:"))


class _Tee:
    def __init__(self, real, fh):
        self._real, self._fh = real, fh

    def write(self, s: str) -> int:
        self._real.write(s)
        self._fh.write(_ANSI.sub("", s))
        return len(s)

    def flush(self) -> None:
        self._real.flush()
        self._fh.flush()

    def isatty(self) -> bool:
        return self._real.isatty()


@contextmanager
def tee_to(path: Path):
    """Ersetzt `| tee`: Konsole + Bericht ohne Farbcodes."""
    with open(path, "w", encoding="utf-8") as fh:
        real = sys.stdout
        sys.stdout = _Tee(real, fh)
        try:
            yield
        finally:
            sys.stdout = real
