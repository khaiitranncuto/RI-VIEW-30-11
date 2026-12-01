"""Desktop entry point using the bundled, relocatable Python runtime."""
import os
import sys
import threading
import subprocess
from pathlib import Path


DESKTOP_PORT = 55273


def main():
    root = Path(__file__).resolve().parent
    if '--server' not in sys.argv:
        subprocess.run([str(root / 'RiView.exe')], check=True)
        return
    os.chdir(root)
    (root / 'logs').mkdir(exist_ok=True)
    ready_stream = sys.stdout
    sys.stdout = open(root / 'logs/desktop.log', 'a', encoding='utf-8', buffering=1)
    sys.stderr = sys.stdout
    from app import app
    from process_utils import install_hidden_subprocess_policy
    install_hidden_subprocess_policy()
    from werkzeug.serving import make_server
    # Browser preferences belong to this origin, including its port.
    port = 0 if '--ephemeral-port' in sys.argv else DESKTOP_PORT
    server = make_server('127.0.0.1', port, app, threaded=True)
    url = f'http://127.0.0.1:{server.server_port}'
    threading.Thread(target=server.serve_forever, daemon=True).start()
    ready_stream.write('RI_VIEW_READY ' + url + '\n')
    ready_stream.flush()
    try:
        sys.stdin.readline()
    finally:
        server.shutdown()


if __name__ == '__main__':
    main()
