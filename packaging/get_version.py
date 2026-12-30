"""Imprime APP_VERSION de cctv/version.py (para scripts de compilación)."""
import re
from pathlib import Path

root = Path(__file__).resolve().parent.parent
text = (root / "cctv" / "version.py").read_text(encoding="utf-8")
print(re.search(r'APP_VERSION\s*=\s*"([^"]+)"', text).group(1))
