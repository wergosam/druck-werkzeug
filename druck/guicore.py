"""GUI-Kern ohne tkinter: ANSI-Parser, Befehlsausführung im Pseudo-Terminal, Thread-Brücke.

Alles hier ist ohne Display testbar; die Fenster selbst stehen in gui.py.
"""
from __future__ import annotations

import os
import queue
import re
import select
import signal
import subprocess
import termios
from typing import Callable

# ---- ANSI -> Text-Tags ---------------------------------------------------------
_SGR = re.compile(r"\x1b\[([0-9;]*)m")
_OTHER_CSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-ln-z]")      # alles außer Farben (m)
_TAGS = {1: "bold", 31: "red", 32: "green", 33: "yellow", 34: "blue", 36: "blue"}


def parse_ansi(chunk: str, state: set[str]) -> list[tuple[str, tuple[str, ...]]]:
    """Zerlegt Text in (Text, Tags)-Stücke. `state` bleibt zwischen Aufrufen erhalten,
    weil Farbcodes und Text in verschiedenen Blöcken ankommen können."""
    chunk = _OTHER_CSI.sub("", chunk)
    out: list[tuple[str, tuple[str, ...]]] = []
    pos = 0
    for m in _SGR.finditer(chunk):
        if m.start() > pos:
            out.append((chunk[pos:m.start()], tuple(sorted(state))))
        for code in (m[1] or "0").split(";"):
            n = int(code) if code.isdigit() else 0
            if n == 0:
                state.clear()
            elif n in _TAGS:
                if n != 1:                  # neue Farbe ersetzt die alte
                    for c in ("red", "green", "yellow", "blue"):
                        state.discard(c)
                state.add(_TAGS[n])
            elif n == 22:
                state.discard("bold")
            elif n == 39:
                for c in ("red", "green", "yellow", "blue"):
                    state.discard(c)
        pos = m.end()
    if pos < len(chunk):
        out.append((chunk[pos:], tuple(sorted(state))))
    return out


# ---- Rückfragen eines Kindprozesses erkennen -------------------------------------
_YN = re.compile(r"\[(Y/n|y/N|J/n|j/N|N/y|n/Y)\]\s*$")
_PW = re.compile(r"(?i)(password|passwort)[^\n]*:\s*$")


def detect_prompt(buf: str) -> tuple[str, bool] | None:
    """('yn', Standard-ist-Ja) oder ('password', False) – sonst None."""
    m = _YN.search(buf)
    if m:
        return "yn", m[1][0] in "YJ"
    if _PW.search(buf):
        return "password", False
    return None


def last_line(buf: str) -> str:
    lines = [l.strip() for l in re.split(r"[\r\n]+", buf) if l.strip()]
    return lines[-1] if lines else ""


def run_pty(cmd: list[str], env: dict[str, str], on_output: Callable[[str], None],
            on_prompt: Callable[[str, str], str | None]) -> int:
    """Startet cmd in einem Pseudo-Terminal (pacman verhält sich dann wie interaktiv),
    leitet Ausgabe weiter und beantwortet Rückfragen über on_prompt(kind, text) -> Antwort.
    Strg+C (KeyboardInterrupt) wird als SIGINT an den Kindprozess weitergereicht."""
    master, slave = os.openpty()
    attrs = termios.tcgetattr(slave)
    attrs[3] &= ~termios.ECHO               # Antworten/Passwörter nicht zurückspiegeln
    termios.tcsetattr(slave, termios.TCSANOW, attrs)
    try:
        p = subprocess.Popen(cmd, stdin=slave, stdout=slave, stderr=slave, close_fds=True, env=env)
    except OSError as e:
        os.close(slave)
        os.close(master)
        on_output(f"Programm konnte nicht gestartet werden ({cmd[0]}): {e}\n")
        return 126 if isinstance(e, PermissionError) else 127
    os.close(slave)
    buf = ""
    try:
        while True:
            ready, _, _ = select.select([master], [], [], 0.2)
            if ready:
                try:
                    data = os.read(master, 4096)
                except OSError:             # EIO: Kindprozess hat das Terminal geschlossen
                    break
                if not data:
                    break
                text = data.decode("utf-8", "replace")
                on_output(text)
                buf = (buf + text)[-400:]
                kind = detect_prompt(buf)
                if kind:
                    answer = on_prompt(kind[0], last_line(buf) if kind[0] == "yn" else buf)
                    if answer is None:
                        answer = "n" if kind[0] == "yn" else ""
                    os.write(master, answer.encode() + b"\n")
                    buf = ""
            elif p.poll() is not None:
                break
    except KeyboardInterrupt:
        p.send_signal(signal.SIGINT)
        try:
            p.wait(timeout=15)
        except subprocess.TimeoutExpired:
            p.terminate()
        raise
    finally:
        os.close(master)
    return p.wait()


# ---- Threads <-> GUI ---------------------------------------------------------------
class QueueWriter:
    """Ersatz für sys.stdout im Arbeits-Thread: Text landet in einer Queue."""

    def __init__(self, q: "queue.Queue[str]"):
        self.q = q

    def write(self, s: str) -> int:
        if s:
            self.q.put(s)
        return len(s)

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        return False


class Bridge:
    """Der Arbeits-Thread ruft GUI-Funktionen über call() auf (blockiert bis zur Antwort);
    der GUI-Thread arbeitet die Aufrufe in pump() ab."""

    def __init__(self) -> None:
        self.out: "queue.Queue[str]" = queue.Queue()
        self._calls: "queue.Queue[tuple]" = queue.Queue()

    def call(self, fn: Callable, *args):
        res: "queue.Queue[tuple[bool, object]]" = queue.Queue(1)
        self._calls.put((fn, args, res))
        ok, val = res.get()
        if not ok:
            raise val  # type: ignore[misc]
        return val

    def post(self, fn: Callable, *args) -> None:
        """Fire-and-forget (kein Warten auf das Ergebnis)."""
        self._calls.put((fn, args, None))

    def drain_output(self, limit: int = 200) -> str:
        parts = []
        for _ in range(limit):
            try:
                parts.append(self.out.get_nowait())
            except queue.Empty:
                break
        return "".join(parts)

    def pump(self) -> None:
        while True:
            try:
                fn, args, res = self._calls.get_nowait()
            except queue.Empty:
                return
            try:
                val = fn(*args)
                if res is not None:
                    res.put((True, val))
            except BaseException as e:      # an den wartenden Thread weiterreichen
                if res is not None:
                    res.put((False, e))
