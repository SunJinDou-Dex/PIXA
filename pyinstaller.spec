# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller configuration for PIXA (one folder, 64-bit Windows). Run via build.bat.

Result: dist/Pixa/ with Pixa.exe (window), pixa-cli.exe (self-test), _internal/, README.txt, LICENSE.txt, licenses/.
PyTorch and diffusers are not inside: setup loads them into gpu/ next to the EXE (tools/downloads.py). They are plain
Python packages there, so the EXE has to bring the whole standard library.
"""
import importlib.metadata as md
import re
import shutil
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable,
                                                 VarFileInfo, VarStruct, VSVersionInfo)

ROOT = Path(SPECPATH).resolve()
SRC = (ROOT / "pixa_report.py").read_text(encoding="utf-8")
VERSION = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', SRC, re.M).group(1)
PUBLISHER = "SunJinDou"
ICON = str(ROOT / "ui" / "pixa.ico")

NOT_NEEDED = {"test", "idlelib", "turtledemo", "turtle", "ensurepip", "venv", "antigravity", "this", "lib2to3", "_pyrepl"}
LIB = Path(sys.base_prefix) / "Lib"
stdlib = [m for m in sys.stdlib_module_names if m not in NOT_NEEDED]
stdlib += [s for m in stdlib if (LIB / m / "__init__.py").is_file()
           for s in collect_submodules(m, on_error="ignore") if ".test" not in s]
SYSTEM = Path("C:/Windows/System32")
RUNTIME = ("msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll", "vcruntime140_1.dll", "vcruntime140_threads.dll", "vcomp140.dll")  # for PyTorch

a = Analysis([str(ROOT / "PIXA.py")], pathex=[str(ROOT)],
             # python3.dll: for packages in gpu/ built against the stable ABI (safetensors, tokenizers)
             binaries=[(str(SYSTEM / n), ".") for n in RUNTIME] + [(str(Path(sys.base_prefix) / "python3.dll"), ".")],
             datas=[(str(ROOT / "lang"), "lang"), (str(ROOT / "ui"), "ui"),
                    *((str(ROOT / n), ".") for n in ("styles.txt", "flux3_system_prompts.json", "flux3_files.json"))],
             hiddenimports=stdlib + collect_submodules("PIL"),
             excludes=["torch", "torchvision", "diffusers", "transformers", "accelerate", "huggingface_hub", "numpy",
                       "setuptools", "pip", "PyInstaller", "yaml", "regex", "safetensors", "tokenizers", "psutil",
                       "packaging", "certifi", "typing_extensions", *NOT_NEEDED])
pyz = PYZ(a.pure)


def version_info(description, filename):
    numbers = tuple(int(x) for x in VERSION.split(".")) + (0,)
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
        kids=[StringFileInfo([StringTable("040904B0", [
            StringStruct("CompanyName", PUBLISHER),
            StringStruct("FileDescription", description),
            StringStruct("FileVersion", VERSION),
            StringStruct("InternalName", Path(filename).stem),
            StringStruct("LegalCopyright", f"© 2026 {PUBLISHER} – GPL-3.0-or-later"),
            StringStruct("OriginalFilename", filename),
            StringStruct("ProductName", "Pixa"),
            StringStruct("ProductVersion", VERSION)])]),
            VarFileInfo([VarStruct("Translation", [0x0409, 1200])])])


common = dict(exclude_binaries=True, upx=False, icon=ICON)
exe_gui = EXE(pyz, a.scripts, [], name="Pixa", console=False,
              version=version_info("Pixa – From Text to Image", "Pixa.exe"), **common)
exe_cli = EXE(pyz, a.scripts, [], name="pixa-cli", console=True,
              version=version_info("Pixa – self-test", "pixa-cli.exe"), **common)
COLLECT(exe_gui, exe_cli, a.binaries, a.datas, upx=False, name="Pixa")

DIST = Path(DISTPATH) / "Pixa"
for name in ("README.txt", "LICENSE.txt"):
    shutil.copy2(ROOT / name, DIST)

# Licence texts of what is in the EXE folder (the packages in gpu/ keep theirs in their .dist-info folders)
LIC = DIST / "licenses"
LIC.mkdir()
pillow = md.distribution("pillow")
for f in pillow.files:
    if re.match(r"LICEN[CS]E", Path(f).name, re.I):
        shutil.copy2(pillow.locate_file(f), LIC / f"Pillow-{Path(f).name}")
base = Path(sys.base_prefix)
for src, dst in ((base / "LICENSE.txt", "Python-LICENSE.txt"),
                 (base / "tcl" / "tcl8.6" / "license.terms", "Tcl-license.terms"),
                 (base / "tcl" / "tk8.6" / "license.terms", "Tk-license.terms")):
    if src.is_file():
        shutil.copy2(src, LIC / dst)
