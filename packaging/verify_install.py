"""Check every installed file against the build manifest, then smoke test."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

root = Path(sys.argv[1]).resolve()
manifest = json.loads((root / 'bundle-manifest.json').read_text(encoding='utf-8'))
for relative, expected in manifest.items():
    path = root / relative
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise SystemExit('Installed file mismatch: ' + relative)
source = Path(__file__).resolve().parents[1]
for path in source.glob('*.py'):
    if path.read_bytes() != (root / path.name).read_bytes():
        raise SystemExit('Source module mismatch: ' + path.name)
subprocess.run([str(root / 'runtime/python.exe'), str(source / 'packaging/smoke_bundle.py'), str(root)], check=True)
print(f'PASS: {len(manifest)} installed files verified, all source modules preserved', flush=True)
