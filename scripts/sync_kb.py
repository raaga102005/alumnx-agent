"""Downloads the latest Knowledge Base from Google Docs. Run: python scripts/sync_kb.py"""
from pathlib import Path

import httpx

URL = "https://docs.google.com/document/d/12lz4L7rbOod86ouZ_ir5pd_uwySbnuw6uUKwNaZcd84/export?format=txt"
text = httpx.get(URL, follow_redirects=True, timeout=30).raise_for_status().text.replace("\r\n", "\n")
if "Alumnx" not in text or len(text) < 5000:
    raise SystemExit("That does not look like the Knowledge Base. Nothing was changed.")
path = Path(__file__).parent.parent / "app" / "knowledge_base.txt"
changed = not path.exists() or path.read_text(encoding="utf-8") != text
path.write_text(text, encoding="utf-8", newline="\n")
print(f"{'Updated' if changed else 'No change'}: {len(text.split())} words. Next: python -m scripts.index_kb")
