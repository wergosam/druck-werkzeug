#!/usr/bin/env python3
"""Einfacher Starter: `python druck-start.py` öffnet die grafische Oberfläche,
`python druck-start.py filtertest` usw. führt Befehle auf der Konsole aus."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from druck.cli import main

args = sys.argv[1:] or ["gui"]
raise SystemExit(main(args))
