# PyInstaller spec for the ready-to-run PowerWidget download (NFR-04, WP8 T8.1).
#
#   pyinstaller packaging/powerwidget.spec --noconfirm
#
# builds dist/PowerWidget/ with the `powerwidget` program, its libraries in
# _internal/, and the facility configuration template in config.default/.
# On first run config/ is created from config.default/ next to the program;
# an upgrade replaces the program and config.default/ but never config/ or
# data/ (see docs/INSTALL.md). Double-clicking the program opens the web
# interface; every command of the CLI works as `powerwidget <command>`.
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent  # noqa: F821 - defined by PyInstaller

datas, binaries, hiddenimports = [], [], []
for package in ("streamlit", "altair", "reportlab", "matplotlib"):
    d, b, h = collect_all(package)
    datas += d
    binaries += b
    hiddenimports += h
# PowerWidget's own data: the Streamlit script, built-in mappings, report assets.
datas += collect_data_files("powerwidget", include_py_files=True)
for package in ("powerwidget", "numpy", "pandas", "PyYAML", "openpyxl", "pyarrow"):
    try:
        datas += copy_metadata(package)  # versions shown in the self-test record
    except Exception:
        pass
hiddenimports += collect_submodules("powerwidget")

a = Analysis(
    [str(ROOT / "src" / "powerwidget" / "__main__.py")],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "IPython", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="powerwidget",
    console=True,  # the CLI prints to the console; the GUI runs from it too
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    name="PowerWidget",
)
# The configuration template ships beside the program, not inside _internal/.
import shutil  # noqa: E402

target = Path(DISTPATH) / "PowerWidget" / "config.default"  # noqa: F821
shutil.rmtree(target, ignore_errors=True)
shutil.copytree(ROOT / "config", target)
for name in ("LICENSE", "README.md", "CHANGELOG.md"):
    shutil.copy2(ROOT / name, Path(DISTPATH) / "PowerWidget" / name)  # noqa: F821
