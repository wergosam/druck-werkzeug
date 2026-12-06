"""Prozesse starten, sudo verwalten, Trockenlauf (--dry-run)."""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path

from . import ui
from .i18n import tr


@dataclass
class Result:
    rc: int
    out: str = ""
    err: str = ""

    @property
    def ok(self) -> bool:
        return self.rc == 0

    @property
    def lines(self) -> list[str]:
        return self.out.splitlines()


class Shell:
    def __init__(self, dry_run: bool = False):
        self.dry_run = dry_run
        self.is_root = os.geteuid() == 0
        self.sudo_ready = self.is_root
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        # GUI-Haken: password_provider(retry) -> str | None ; live_hook(cmd) -> int
        self.password_provider = None
        self.live_hook = None

    # ---- Hilfen --------------------------------------------------------
    @staticmethod
    def have(tool: str) -> bool:
        return shutil.which(tool) is not None

    def need(self, *tools: str) -> bool:
        missing = [t for t in tools if not self.have(t)]
        for t in missing:
            ui.err(tr('Benötigtes Programm fehlt: {t}', t=t))
        return not missing

    @staticmethod
    def _env(extra: dict[str, str] | None = None) -> dict[str, str]:
        env = {**os.environ, "LC_ALL": "C", "LANG": "C"}
        if extra:
            env.update(extra)
        return env

    # ---- sudo ----------------------------------------------------------
    def ensure_sudo(self, required: bool = True) -> bool:
        if self.sudo_ready:
            return True
        if not self.have("sudo"):
            if required:
                ui.err("sudo wird benötigt, ist aber nicht installiert (als Administrator nachinstallieren, z. B. "
                       "„su -c 'apt-get install sudo'“ bzw. dnf/zypper, und den Benutzer in die Gruppe sudo/wheel aufnehmen)")
            return False
        if not self._authenticate():
            if required:
                ui.err("sudo-Authentifizierung fehlgeschlagen")
            return False
        self.sudo_ready = True
        self._thread = threading.Thread(target=self._keepalive, daemon=True)
        self._thread.start()
        return True

    def _authenticate(self) -> bool:
        if self.password_provider is None:
            return subprocess.run(["sudo", "-v"]).returncode == 0
        for attempt in range(3):
            pw = self.password_provider(attempt > 0)
            if pw is None:
                return False
            r = subprocess.run(["sudo", "-S", "-p", "", "-v"], input=pw + "\n", text=True,
                               capture_output=True, env=self._env())
            if r.returncode == 0:
                return True
        return False

    def _keepalive(self) -> None:
        while not self._stop.wait(50):
            subprocess.run(["sudo", "-n", "true"], capture_output=True)

    def close(self) -> None:
        self._stop.set()

    def _wrap(self, cmd: list[str], sudo: bool) -> list[str]:
        if not sudo or self.is_root:
            return cmd
        return ["sudo", "-n", *cmd] if self.sudo_ready else ["sudo", *cmd]

    # ---- Ausführen -----------------------------------------------------
    def run(self, cmd: list[str | Path], *, sudo: bool = False, timeout: float | None = None,
            env: dict[str, str] | None = None, stdout_file: Path | None = None,
            input: str | None = None, mutating: bool = False) -> Result:
        """Befehl ausführen und Ausgabe einsammeln. Kein Exception-Wurf bei rc != 0.

        mutating=True: im Trockenlauf nur anzeigen, nicht ausführen.
        stdout_file: Binärausgabe (z. B. PDF/Raster) direkt in eine Datei schreiben.
        """
        full = self._wrap([str(c) for c in cmd], sudo)
        if mutating and self.dry_run:
            ui.info("[dry-run] " + shlex.join(full))
            return Result(0)
        try:
            if stdout_file is not None:
                with open(stdout_file, "wb") as fh:
                    p = subprocess.run(full, stdout=fh, stderr=subprocess.PIPE, text=True,
                                       timeout=timeout, env=self._env(env), input=input)
                return Result(p.returncode, "", p.stderr or "")
            p = subprocess.run(full, capture_output=True, text=True, errors="replace",
                               timeout=timeout, env=self._env(env), input=input)
            return Result(p.returncode, p.stdout, p.stderr)
        except subprocess.TimeoutExpired:
            return Result(124, "", tr('Zeitüberschreitung nach {timeout} s', timeout=timeout))
        except PermissionError:
            return Result(126, "", tr('Programm nicht ausführbar (keine Berechtigung): {v1}', v1=full[0]))
        except FileNotFoundError:
            return Result(127, "", tr('Programm nicht gefunden: {v1}', v1=full[0]))
        except OSError as e:
            return Result(126, "", tr('Programm konnte nicht gestartet werden ({v1}): {e}', v1=full[0], e=e))

    def run_live(self, cmd: list[str | Path], *, sudo: bool = False,
                 mutating: bool = True) -> int:
        """Befehl mit direktem Terminal-Zugriff (für pacman-Rückfragen)."""
        full = self._wrap([str(c) for c in cmd], sudo)
        if mutating and self.dry_run:
            ui.info("[dry-run] " + shlex.join(full))
            return 0
        if self.live_hook:
            return self.live_hook(full)
        try:
            return subprocess.run(full, env=self._env()).returncode
        except FileNotFoundError:
            ui.err(tr('Programm nicht gefunden: {v1}', v1=full[0]))
            return 127
        except OSError as e:
            ui.err(tr('Programm konnte nicht gestartet werden ({v1}): {e}', v1=full[0], e=e))
            return 126
