"""Desktop entry point using the bundled, relocatable Python runtime."""
import os
import threading
import tkinter as tk
import webbrowser
from pathlib import Path


def main():
    root = Path(__file__).resolve().parent
    os.chdir(root)
    from process_utils import install_hidden_subprocess_policy
    install_hidden_subprocess_policy()
    from app import app
    from werkzeug.serving import make_server
    server = make_server('127.0.0.1', 0, app, threaded=True)
    url = f'http://127.0.0.1:{server.server_port}'
    threading.Thread(target=server.serve_forever, daemon=True).start()
    window = tk.Tk()
    window.title('RÌ VIEW')
    window.geometry('380x160')
    icon = root / 'static' / 'brand' / 'ri-view.ico'
    if icon.exists():
        window.iconbitmap(str(icon))
    tk.Label(window, text='RÌ VIEW', font=('Segoe UI', 22, 'bold')).pack(pady=15)
    tk.Button(window, text='Mở RÌ VIEW', command=lambda: webbrowser.open(url)).pack()
    tk.Label(window, text='Giữ cửa sổ này mở trong khi xử lý video.').pack(pady=10)
    webbrowser.open(url)
    window.mainloop()
    server.shutdown()


if __name__ == '__main__':
    main()
