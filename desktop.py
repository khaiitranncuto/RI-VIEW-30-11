"""Desktop entry point using the bundled, relocatable Python runtime."""
import os
import sys
import threading
import ctypes
import webbrowser
from pathlib import Path


def main():
    root = Path(__file__).resolve().parent
    os.chdir(root)
    (root / 'logs').mkdir(exist_ok=True)
    if sys.stdout is None:
        sys.stdout = open(root / 'logs/desktop.log', 'a', encoding='utf-8', buffering=1)
    if sys.stderr is None:
        sys.stderr = sys.stdout
    from process_utils import install_hidden_subprocess_policy
    install_hidden_subprocess_policy()
    from app import app
    from werkzeug.serving import make_server
    server = make_server('127.0.0.1', 0, app, threaded=True)
    url = f'http://127.0.0.1:{server.server_port}'
    threading.Thread(target=server.serve_forever, daemon=True).start()
    # pythonw has no console streams. Keep diagnostics writable for worker errors.
    webbrowser.open(url)
    ctypes.windll.user32.MessageBoxW(
        None, 'RÌ VIEW đang chạy tại ' + url + '\n\nGiữ cửa sổ này mở khi xử lý video.\nNhấn OK để đóng ứng dụng.',
        'RÌ VIEW', 0x40)
    server.shutdown()


if __name__ == '__main__':
    main()
