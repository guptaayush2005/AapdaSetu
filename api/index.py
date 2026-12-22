import os
import sys

# Ensure project root is on sys.path so `backend.*` imports resolve on Vercel
_ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)

from backend.main import app  # noqa: E402,F401
