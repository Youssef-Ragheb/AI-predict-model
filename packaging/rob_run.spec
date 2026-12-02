# PyInstaller build description (one folder, no console window).
# Build with packaging\build.ps1; the result is written outside OneDrive.

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, copy_metadata

ROOT = Path(SPECPATH).parent
SRC = ROOT / "src"

datas = [
    # Alembic reads the migration scripts as files.
    (str(SRC / "rob_run" / "storage" / "migrations"), "rob_run/storage/migrations"),
    (str(ROOT / "THIRD_PARTY_NOTICES.md"), "."),
    (str(ROOT / "docs" / "user"), "docs"),
]
# RapidOCR's configuration and its ONNX models, so nothing is downloaded at run time.
datas += collect_data_files("rapidocr", includes=["**/*.yaml", "**/*.onnx", "**/*.txt"])

# Licence texts of everything that is bundled (kept in each package's *.dist-info folder).
BUNDLED = [
    "alembic", "annotated-types", "certifi", "charset-normalizer", "colorlog", "flatbuffers", "formulaic", "idna",
    "interface_meta", "Mako", "MarkupSafe", "mss", "narwhals", "numpy", "omegaconf", "onnxruntime",
    "opencv-python-headless", "packaging", "pandas", "patsy", "pillow", "protobuf", "pyclipper", "pydantic",
    "pydantic_core", "pyqtgraph", "PySide6_Essentials", "python-dateutil", "PyYAML", "rapidocr", "requests", "scipy",
    "shapely", "shiboken6", "six", "SQLAlchemy", "statsmodels", "tqdm", "typing-inspection", "typing_extensions",
    "tzdata", "urllib3", "wrapt",
]
for name in BUNDLED:
    datas += copy_metadata(name)

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(SRC)],
    datas=datas,
    hiddenimports=["rob_run.storage.orm", "logging.config"],
    excludes=["tkinter", "pytest", "IPython", "matplotlib", "PyInstaller"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="RobRunIntelligence",
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name="RobRunIntelligence")
