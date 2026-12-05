"""Generate the standalone prototype from src/index.html and the demo seed."""
import datetime
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from db import seed_state

source = (ROOT / "src/index.html").read_text(encoding="utf-8")
marker = "<!-- KC_DEMO_SEED -->"
if source.count(marker) != 1:
    raise ValueError("Expected one demo seed marker in src/index.html")

# Keep builds reproducible. The HTML shifts demo dates on its first launch.
seed = seed_state(datetime.date(2026, 12, 5))
payload = json.dumps(seed, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
output = source.replace(marker, '<script type="application/json" id="kc-demo-seed">' + payload + "</script>")
for name in ['pico/pico.js', 'pico/facefinder.js', 'ocrad/ocrad.js']:
    tag = f'<script src="vendor/{name}"></script>'
    assert output.count(tag) == 1
    code = (ROOT / 'src/vendor' / name).read_text()
    output = output.replace(tag, '<script>' + code + '</script>')
target = ROOT / "local/index.html"
target.parent.mkdir(exist_ok=True)
target.write_text(output, encoding="utf-8")
