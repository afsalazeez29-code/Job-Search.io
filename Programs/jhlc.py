"""Main command: python Programs/jhlc.py run."""
import sys
from pathlib import Path

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from Programs.Lifecycle.batch_runner import main

if __name__ == '__main__':
    raise SystemExit(main())
