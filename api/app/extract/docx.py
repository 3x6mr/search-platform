"""DOCX -> PDF with headless LibreOffice, so Word files use the same viewer and page locations."""

import os
import shutil
import subprocess
from pathlib import Path

from app.extract import PermanentError

CONVERT_TIMEOUT_S = 180
_CANDIDATES = [
    "soffice",
    "libreoffice",
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
]


def find_soffice(configured: str = "") -> str | None:
    for candidate in [configured, *_CANDIDATES]:
        if candidate and (shutil.which(candidate) or Path(candidate).is_file()):
            return shutil.which(candidate) or candidate
    return None


def convert_docx(src: Path, out_dir: Path, soffice: str | None = None) -> Path:
    binary = soffice or find_soffice(os.environ.get("SOFFICE_BIN", ""))
    if not binary:
        raise RuntimeError(
            "LibreOffice is not installed"
        )  # transient: an ops problem, not the file

    # A throwaway profile per conversion: no shared lock, no saved settings, and
    # LibreOffice's default macro security means document macros never run.
    profile = out_dir / "lo-profile"
    src_copy = out_dir / "input.docx"
    shutil.copyfile(src, src_copy)
    cmd = [
        binary,
        f"-env:UserInstallation=file://{profile}",
        "--headless",
        "--norestore",
        "--nolockcheck",
        "--convert-to",
        "pdf",
        "--outdir",
        str(out_dir),
        str(src_copy),
    ]
    try:
        proc = subprocess.run(  # noqa: S603 (fixed argv, no shell)
            cmd,
            capture_output=True,
            timeout=CONVERT_TIMEOUT_S,
            check=False,
            env={**os.environ, "HOME": str(out_dir)},
        )
    except subprocess.TimeoutExpired as exc:
        raise PermanentError("This document took too long to convert.") from exc

    pdf = out_dir / "input.pdf"
    if proc.returncode != 0 or not pdf.is_file() or pdf.stat().st_size == 0:
        raise PermanentError("Could not read this Word document.")
    return pdf
