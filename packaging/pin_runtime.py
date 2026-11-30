from importlib.metadata import version, PackageNotFoundError
from pathlib import Path

names = ['Flask', 'google-genai', 'edge-tts', 'imageio-ffmpeg', 'Pillow', 'requests']
rows = [name + '==' + version(name) for name in names]
Path(__file__).with_name('requirements-windows.txt').write_text('\n'.join(rows) + '\n', encoding='utf-8')
print('\n'.join(rows), flush=True)
