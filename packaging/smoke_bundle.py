"""Verify packaged entry points without calling paid external services."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]).resolve()
os.chdir(root)
sys.path.insert(0, str(root))
from app import app
from tts_engine import local_ngochuyen_command
from video_renderer import get_ffmpeg_exe

with app.test_client() as client:
    response = client.get('/')
    assert response.status_code == 200, response.status_code
    assert client.get('/static/brand/ri-view.ico').status_code == 200
subprocess.run([get_ffmpeg_exe(), '-version'], check=True, capture_output=True)
with tempfile.TemporaryDirectory() as folder:
    icon_result = Path(folder) / 'taskbar-icon.txt'
    subprocess.run([str(root / 'RiView.exe'), '--verify-icon', str(icon_result)],
                   check=True, timeout=30)
    assert icon_result.read_text(encoding='utf-8').startswith('PASS:'), 'Taskbar icon check failed'
    audio = Path(folder) / 'voice.wav'
    subprocess.run(local_ngochuyen_command() + ['Xin chào, đây là Rì View.', str(audio), '1.0'],
                   check=True, timeout=180)
    assert audio.stat().st_size > 44
print('PASS: packaged taskbar icons, UI, FFmpeg and local voice synthesis', flush=True)
