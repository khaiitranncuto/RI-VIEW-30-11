"""Build a self-contained per-user Windows installer without touching local settings."""
import ast
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build' / 'windows'
APP = BUILD / 'app'


def run(args):
    subprocess.run([str(arg) for arg in args], check=True)


def main():
    from PIL import Image
    Image.open(ROOT / 'static/brand/ri-view.png').save(
        ROOT / 'static/brand/ri-view.ico', sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])
    BUILD.mkdir(parents=True, exist_ok=True)
    APP.mkdir(exist_ok=True)
    # A complete CPython distribution preserves tkinter and subprocess worker behavior.
    archive = BUILD / 'python.nupkg'
    if not archive.exists():
        urllib.request.urlretrieve('https://www.nuget.org/api/v2/package/python/3.11.9', archive)
    runtime = APP / 'runtime'
    if not (runtime / 'python.exe').exists():
        with zipfile.ZipFile(archive) as source:
            for entry in source.infolist():
                if entry.filename.startswith('tools/') and not entry.is_dir():
                    target = runtime / entry.filename[len('tools/'):]
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with source.open(entry) as reader, target.open('wb') as writer:
                        shutil.copyfileobj(reader, writer)
    python = runtime / 'python.exe'
    compiler = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    run([compiler, '/nologo', '/target:winexe', '/platform:x64',
         '/reference:System.Windows.Forms.dll', '/reference:System.Drawing.dll',
         '/win32icon:' + str(ROOT / 'static/brand/ri-view.ico'),
         '/out:' + str(APP / 'RiView.exe'), ROOT / 'packaging/DesktopHost.cs'])
    # App-local MSVC runtimes let native wheels load on fresh Windows machines.
    system = Path(os.environ['WINDIR']) / 'System32'
    for name in ('msvcp140.dll', 'vcruntime140.dll', 'vcruntime140_1.dll', 'concrt140.dll'):
        source = system / name
        if source.exists() and not (runtime / name).exists():
            shutil.copy2(source, runtime / name)
    run([python, '-m', 'pip', 'install', '--no-compile', '--no-warn-script-location', '-r', ROOT / 'packaging/requirements-windows.txt',
         'onnxruntime', 'numpy', 'soundfile', 'scipy', 'Unidecode', 'PyYAML', 'faster-whisper'])
    for source in ROOT.glob('*.py'):
        shutil.copy2(source, APP / source.name)
    for name in ('templates', 'static'):
        shutil.copytree(ROOT / name, APP / name, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('output', 'videos', 'temp', 'temp_preview', '__pycache__'))
    for source in ROOT.glob('*.json'):
        if source.name in ('app_settings.json', 'video_analysis_results.json'):
            continue
        shutil.copy2(source, APP / source.name)
    for name in ('ViFastTts', 'models'):
        shutil.copytree(ROOT / 'local_tts' / name, APP / 'local_tts' / name,
                        dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__', '.git'))
    # Smoke test imports and the exact local voice worker runtime before packaging.
    run([python, '-c', 'import app, onnxruntime, faster_whisper'])
    run([python, ROOT / 'packaging/smoke_bundle.py', APP])
    manifest = {}
    for path in APP.rglob('*'):
        relative = path.relative_to(APP)
        if (path.is_file() and '__pycache__' not in path.parts
                and relative.parts[0] not in ('logs', '.cache', '.jobs')
                and path.name != 'bundle-manifest.json'):
            manifest[path.relative_to(APP).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    (APP / 'bundle-manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    payload = BUILD / 'payload.zip'
    with zipfile.ZipFile(payload, 'w', zipfile.ZIP_DEFLATED) as bundle:
        for relative in manifest:
            bundle.write(APP / relative, relative)
        bundle.write(APP / 'bundle-manifest.json', 'bundle-manifest.json')
    output = ROOT / 'dist'
    output.mkdir(exist_ok=True)
    compiler = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    run([compiler, '/nologo', '/target:winexe', '/platform:x64',
         '/reference:System.IO.Compression.dll', '/reference:System.IO.Compression.FileSystem.dll',
         '/reference:System.Windows.Forms.dll',
         '/reference:System.Drawing.dll',
         '/reference:Microsoft.CSharp.dll',
         '/win32icon:' + str(ROOT / 'static/brand/ri-view.ico'),
         '/resource:' + str(payload) + ',payload.zip',
         '/out:' + str(output / 'RiView-Setup.exe'), ROOT / 'packaging/Installer.cs'])
    print(output / 'RiView-Setup.exe', flush=True)


if __name__ == '__main__':
    main()
