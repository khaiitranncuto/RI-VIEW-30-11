# RÌ VIEW Windows

Run `python packaging/build_windows.py` on Windows x64 with Python 3.11 and Pillow.
The installer is written to `dist/RiView-Setup.exe`.

The build includes all root Python modules, templates, static resources, configuration
defaults, FFmpeg, the local voice source and ONNX weights, and its own Python runtime.
The installer extracts into the current user's LocalAppData and creates a desktop
shortcut. Each installation uses a separate version directory and copies existing
application settings forward. Prior work remains in the previous version directory.

The desktop shortcut starts `RiView.exe`, which uses the RÌ VIEW icon and Windows
application identity for its taskbar button and status window.
Open the desktop shortcut to launch the tool in the default browser. Keep its status
window open during processing. Gemini and online voices require Internet access.
API keys and output folders are configured by the user in the application.

The bundled Ngọc Huyền voice has research/noncommercial usage conditions. Read
`local_tts/models/LICENSE.md` for attribution and usage terms.

Create a `v*` Git tag to build and publish the installer through GitHub Actions.
Personal keys, logs, uploaded videos and generated task data are excluded from source.
