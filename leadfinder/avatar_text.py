"""Optional local OCR for public business logos. No photos or OCR strings in storage."""
from functools import lru_cache
import hashlib
from io import BytesIO
from pathlib import Path
import tempfile
import urllib.request

from outreach_rules import writes_russian


@lru_cache(maxsize=1)
def model():
    try:
        import tesserocr
        with urllib.request.urlopen("https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/rus.traineddata", timeout=6) as r:
            data = r.read(4000000)
        if hashlib.sha256(data).hexdigest() != "e16e5e036cce1d9ec2b00063cf8b54472625b9e14d893a169e2b0dedeb4df225":
            return None
        folder = tempfile.TemporaryDirectory()
        (Path(folder.name) / "rus.traineddata").write_bytes(data)
        return folder
    except Exception:
        return None


def read_logo(data):
    import tesserocr
    from PIL import Image
    with Image.open(BytesIO(data)) as im:
        if max(im.size) > 1024:
            return ""
        text = tesserocr.image_to_text(im.convert("L"), lang="rus", path=model().name, psm=tesserocr.PSM.SPARSE_TEXT)
    return text[:1200]


def russian(data):
    return writes_russian([read_logo(data)])
