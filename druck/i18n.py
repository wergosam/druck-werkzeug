"""Mehrsprachigkeit: deutsche Originaltexte sind der Schlüssel, Übersetzungen liegen in druck/translations/.

tr("Text")            -> Übersetzung oder, falls es keine gibt, der deutsche Text
tr("Hallo {name}", name=x) -> wie oben, danach mit .format(...) gefüllt
Die Sprache wird in ~/.config/druck/config.json (Schlüssel "language") gespeichert.
"""
from __future__ import annotations

import importlib
import os

# Kennung -> Name in der Sprache selbst (so findet man die eigene Sprache immer wieder)
LANGUAGES: dict[str, str] = {
    "de": "Deutsch",
    "en": "English",
    "fr": "Français",
    "it": "Italiano",
    "es": "Español",
    "pt_BR": "Português (Brasil)",
}
DEFAULT = "de"

_lang = DEFAULT
_table: dict[str, str] = {}


def normalize(code: str | None) -> str | None:
    """„pt_BR.UTF-8“, „fr_CH“, „de-AT“ … -> eine der Kennungen aus LANGUAGES (sonst None)."""
    if not code:
        return None
    base = code.split(".")[0].split("@")[0].replace("-", "_")
    if base in LANGUAGES:
        return base
    short = base.split("_")[0].lower()
    if short == "pt":
        return "pt_BR"                      # einzige portugiesische Fassung
    return short if short in LANGUAGES else None


def detect(env: dict | None = None) -> str:
    """Sprache aus der Systemumgebung. Unbekannte Sprache -> Englisch; keine Angabe/„C“ -> Deutsch (bisheriges Verhalten)."""
    env = os.environ if env is None else env
    for var in ("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG"):
        val = (env.get(var) or "").split(":")[0].strip()
        if not val or val in ("C", "POSIX"):
            continue
        return normalize(val) or "en"
    return DEFAULT


def set_language(code: str | None) -> str:
    """Stellt die Sprache ein und liefert die tatsächlich gewählte Kennung (unbekannt -> Deutsch)."""
    global _lang, _table
    code = normalize(code) or DEFAULT
    _lang = code
    _table = {}
    if code != DEFAULT:
        try:
            _table = importlib.import_module(f"{__package__}.translations.{code}").T
        except ImportError:
            _table = {}
    return code


def current() -> str:
    return _lang


def trc(context: str, text: str) -> str:
    """Übersetzung mit Kontext (Schlüssel „kontext|text“), z. B. für Einzahl/Mehrzahl desselben Wortes."""
    return _table.get(f"{context}|{text}", text) if _table else text


def tr(text, **kw):
    """Übersetzt einen deutschen Text (nur Strings; alles andere kommt unverändert zurück)."""
    if not isinstance(text, str):
        return text
    out = _table.get(text, text) if _table else text
    return out.format(**kw) if kw else out
