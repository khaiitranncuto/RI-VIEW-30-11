"""Publish the tested installer using the existing Git credential manager login."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import requests

root = Path(__file__).resolve().parents[1]
installer = root / 'dist/RiView-Setup.exe'
if not installer.exists():
    raise SystemExit('Build the installer first.')
credential = subprocess.run(['git', 'credential', 'fill'], input='protocol=https\nhost=github.com\n\n',
                            text=True, capture_output=True, check=True).stdout
fields = dict(line.split('=', 1) for line in credential.splitlines() if '=' in line)
session = requests.Session()
session.headers['Authorization'] = 'Bearer ' + fields['password']
session.headers['Accept'] = 'application/vnd.github+json'
base = 'https://api.github.com/repos/khaiitranncuto/RI-VIEW-30-11'
tag = 'v1.0.1'
if '--publish' in sys.argv:
    response = session.get(base + '/releases', params={'per_page': 30}, timeout=60)
    response.raise_for_status()
    release = next(item for item in response.json() if item['tag_name'] == tag)
    response = session.patch(base + '/releases/' + str(release['id']), json={'draft': False}, timeout=60)
    response.raise_for_status()
    print(response.json()['html_url'])
    raise SystemExit(0)
head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip()
response = session.post(base + '/releases', json={
    'tag_name': tag, 'target_commitish': head, 'name': 'RÌ VIEW 1.0.1',
    'body': 'Gắn logo RÌ VIEW cho taskbar và cửa sổ ứng dụng, cập nhật shortcut chạy RiView.exe. '
            'Windows x64. Tự cài Python, FFmpeg và giọng local đi kèm. '
            'Nhập API key trong ứng dụng. Giọng Ngọc Huyền có điều kiện dùng phi thương mại.\n\n'
            'SHA256 ' + hashlib.sha256(installer.read_bytes()).hexdigest(), 'draft': True}, timeout=60)
response.raise_for_status()
release = response.json()
with installer.open('rb') as stream:
    response = session.post(release['upload_url'].split('{')[0], params={'name': installer.name},
                            headers={'Content-Type': 'application/octet-stream'}, data=stream, timeout=1200)
response.raise_for_status()
if '--draft' in sys.argv:
    print('Installer uploaded to draft release ' + str(release['id']))
    raise SystemExit(0)
response = session.patch(base + '/releases/' + str(release['id']), json={'draft': False}, timeout=60)
response.raise_for_status()
print(response.json()['html_url'])
