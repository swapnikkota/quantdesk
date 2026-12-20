# PyInstaller spec for QuantDesk. Build from the repo root:
#     pyinstaller packaging/quantdesk.spec --noconfirm
# Output: dist/QuantDesk.app (macOS) or dist/QuantDesk/QuantDesk.exe (Windows/Linux)
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent
VERSION = re.search(r'__version__\s*=\s*"([^"]+)"', (ROOT / "quantdesk" / "__init__.py").read_text()).group(1)

# Every module of the app, listed from the source tree (works whether or not it is pip-installed)
own_modules = [
    ".".join(p.relative_to(ROOT).with_suffix("").parts).removesuffix(".__init__")
    for p in (ROOT / "quantdesk").rglob("*.py")
]
hiddenimports = own_modules + collect_submodules("yfinance")
datas = collect_data_files("yfinance")

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    hiddenimports=hiddenimports,
    datas=datas,
    excludes=["tkinter", "PyQt5", "PyQt6", "IPython", "jupyter", "pytest", "PySide6.Qt3DCore",
              "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQuick", "PySide6.QtQml"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="QuantDesk",
    console=False,
    target_arch=None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="QuantDesk")

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="QuantDesk.app",
        bundle_identifier="com.swapnikkota.quantdesk",
        version=VERSION,
        info_plist={
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "12.0",
        },
    )
