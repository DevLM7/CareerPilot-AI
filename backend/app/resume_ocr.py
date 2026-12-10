import hashlib
import os
import tempfile
from pathlib import Path
from threading import Lock

import httpx
from pymupdf import Page

from .config import DATA_DIR

MODEL_URL = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/eng.traineddata"
MODEL_SHA256 = "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"
MODEL_NAME = "eng.traineddata"
MAX_MODEL_BYTES = 5_000_000
OCR_LOCK = Lock()


def language_directory() -> Path:
    return DATA_DIR / "ocr"


def install_english_model() -> Path:
    folder = language_directory()
    model = folder / MODEL_NAME
    if model.is_file() and hashlib.sha256(model.read_bytes()).hexdigest() == MODEL_SHA256:
        return model
    folder.mkdir(parents=True, exist_ok=True)
    with httpx.stream("GET", MODEL_URL, timeout=25) as response:
        response.raise_for_status()
        content = bytearray()
        for chunk in response.iter_bytes():
            content.extend(chunk)
            if len(content) > MAX_MODEL_BYTES:
                raise ValueError("English OCR model exceeds its expected size")
    if hashlib.sha256(content).hexdigest() != MODEL_SHA256:
        raise ValueError("English OCR model failed its checksum")
    with tempfile.NamedTemporaryFile(dir=folder, prefix="eng-", suffix=".tmp", delete=False) as temporary:
        temporary.write(content)
    temporary_path = Path(temporary.name)
    try:
        temporary_path.replace(model)
    finally:
        temporary_path.unlink(missing_ok=True)
    return model


def read_scanned_page(page: Page) -> str:
    folder = language_directory()
    override = os.getenv("TESSDATA_PREFIX")
    if not (folder / MODEL_NAME).is_file() and override:
        folder = Path(override)
    if not (folder / MODEL_NAME).is_file():
        raise ValueError("This PDF needs text recognition. Run setup.bat to install English OCR, or use a PDF with selectable text.")
    longest_side = max(page.rect.width, page.rect.height)
    if longest_side <= 0:
        return ""
    dpi = min(220, int(72 * 3200 / longest_side))
    if dpi < 72:
        raise ValueError("This scanned page is too large. Resize it before importing.")
    with OCR_LOCK:
        try:
            recognized = page.get_textpage_ocr(language="eng", dpi=dpi, full=True, tessdata=str(folder))
            return page.get_text(textpage=recognized, sort=True)
        except (RuntimeError, ValueError) as error:
            raise ValueError("Could not read this scanned page. Try a higher-quality scan or a text-based copy.") from error


if __name__ == "__main__":
    try:
        install_english_model()
    except (httpx.HTTPError, OSError, ValueError):
        raise SystemExit("English OCR model could not be installed. Run setup again to retry.") from None
    print("Local English resume OCR is available.")

