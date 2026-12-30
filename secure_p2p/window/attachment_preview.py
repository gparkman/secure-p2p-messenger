from io import BytesIO
from pathlib import Path

from PIL import Image

from secure_p2p.window.theme import px

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".bmp"}
THUMBNAIL_SIZE = (px(96), px(96))
BYTES_PER_KB = 1024
MAX_SHOWN_NAME_CHARACTERS = 50


def format_size(byte_count: int) -> str:
    if byte_count < BYTES_PER_KB:
        return f"{byte_count} bytes"
    if byte_count < BYTES_PER_KB**2:
        return f"{byte_count / BYTES_PER_KB:.0f} KB"
    return f"{byte_count / BYTES_PER_KB**2:.1f} MB"


def shorten_name(file_name: str) -> str:
    if len(file_name) <= MAX_SHOWN_NAME_CHARACTERS:
        return file_name
    half = MAX_SHOWN_NAME_CHARACTERS // 2
    return f"{file_name[:half]}...{file_name[-half:]}"


def is_image(file_name: str) -> bool:
    return Path(file_name).suffix.lower() in IMAGE_EXTENSIONS


def load_thumbnail(image_file: Path | BytesIO, size: tuple[int, int] = THUMBNAIL_SIZE) -> Image.Image | None:
    try:
        with Image.open(image_file) as image:
            image.thumbnail(size)
            return image.convert("RGBA")
    # Pillow raises many exception types for corrupt files. Any of them only costs the preview, not the row.
    except Exception:
        return None
