import sys
from cx_Freeze import setup, Executable

# Include all required libraries (Tkinter, Matplotlib, NumPy, PySerial)
build_exe_options = {
    "packages": [
        "tkinter",
        "serial",
        "serial.tools.list_ports",
        "numpy",
        "matplotlib",
        "matplotlib.backends.backend_tkagg",
        "matplotlib.widgets",
    ],
    "excludes": [
        "PyQt5",
        "PyQt6",
        "PySide6",
        "scipy",
        "unittest",
        "test",
    ],
    "include_msvcr": True,
    "include_files": ["N0aim_scale.ico"],
}

# Create Start Menu & Desktop shortcuts inside the MSI
shortcut_table = [
    (
        "DesktopShortcut",           # Shortcut ID
        "DesktopFolder",             # Directory
        "N0aim Precision Scale Lab", # Name
        "TARGETDIR",                 # Component
        "[TARGETDIR]N0aimScaleLab.exe",
        None,                        # Arguments
        "Precision Load Cell Telemetry & Analyzer",
        None, None, None, None,
        "TARGETDIR",
    ),
    (
        "ProgramMenuShortcut",
        "ProgramMenuFolder",
        "N0aim Precision Scale Lab",
        "TARGETDIR",
        "[TARGETDIR]N0aimScaleLab.exe",
        None,
        "Precision Load Cell Telemetry & Analyzer",
        None, None, None, None,
        "TARGETDIR",
    ),
]

msi_data = {"Shortcut": shortcut_table}

bdist_msi_options = {
    "upgrade_code": "{8A4E6F12-3C7B-4D91-9E20-5F1A2B3C4D5E}",  # Keep fixed for future updates
    "add_to_path": False,
    "initial_target_dir": r"[ProgramFiles64Folder]\N0aim Precision Scale Lab",
    "data": msi_data,
    "install_icon": "N0aim_scale.ico",
}

# "gui" hides the black PowerShell console window when users launch the app
base = "gui" if sys.platform == "win32" else None

executables = [
    Executable(
        script="scale_dashboard.py",
        base=base,
        target_name="N0aimScaleLab.exe",
        icon="N0aim_scale.ico",
    )
]

setup(
    name="N0aim Precision Scale Lab",
    version="1.0.0",
    description="ESP32-C3 Precision Scale Telemetry, Calibration & CSV Analyzer",
    author="N0aim",
    options={
        "build_exe": build_exe_options,
        "bdist_msi": bdist_msi_options,
    },
    executables=executables,
)