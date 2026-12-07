"""Expose the bundled modules and launcher to pytest."""

from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'library'), str(ROOT / 'scripts')]
