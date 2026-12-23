"""Build the offline Windows zip from a configured working directory."""
import os
from pathlib import Path
import subprocess
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
subprocess.run([compiler, "/nologo", "/target:winexe", "/platform:x64",
                "/codepage:65001", "/out:Unitra.exe", "Launcher.cs"], check=True)
out = ROOT / "dist/Unitra-Windows-x64.zip"
out.parent.mkdir(exist_ok=True)
required = [".runtime/pythonw.exe", ".runtime/python.exe",
            "models/whisper/base/model.bin", "models/game-mt/model.bin",
            "models/opus-en-ru/model.bin"]
if not all(Path(f).exists() for f in required) or not list(Path("models/whisper").glob(
        "models--Systran--faster-whisper-medium/snapshots/*/model.bin")):
    raise SystemExit("Run setup.bat first")
with ZipFile(out.with_suffix(".part"), "w", ZIP_DEFLATED, compresslevel=1) as archive:
    archive.write("Unitra.exe", "Unitra/Unitra.exe")
    archive.write("START.txt", "Unitra/START.txt")
    for name in ("app.py", "audio.py", "process_audio.py", "streaming.py", "vad.py", "ocr.py",
                 "run-cpu.bat", "run-debug.bat", "run.bat", "README.md"):
        archive.write(name, "Unitra/Data/" + name)
    for folder in (".runtime", "models"):
        for path in sorted(Path(folder).rglob("*")):
            if not path.is_file() or path.suffix in (".part", ".pyc", ".pdb", ".log"):
                continue
            if any(part in ("__pycache__", ".cache", ".git") for part in path.parts):
                continue
            if path.parts[1] in ("include", "libs", "Doc", "Scripts"):
                continue
            archive.write(path, "Unitra/Data/" + path.as_posix())
out.with_suffix(".part").replace(out)
print(out, out.stat().st_size)
