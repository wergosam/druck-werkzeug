if not __package__:                                  # `python druck/__main__.py`
    import sys
    from pathlib import Path
    sys.path[0] = str(Path(__file__).resolve().parent.parent)
    from druck.cli import main
else:
    from .cli import main

raise SystemExit(main())
