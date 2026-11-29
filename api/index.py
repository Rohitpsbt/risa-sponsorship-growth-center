"""Vercel entry point: exposes the FastAPI app from server/api.py as a Python serverless function."""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "server")]

# load server/api.py under a distinct name (this folder is also called "api")
_spec = importlib.util.spec_from_file_location("risa_api", ROOT / "server" / "api.py")
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
app = _mod.app
