from pathlib import Path

from PIL import Image

LUCIDE_FOLDER = Path(__file__).with_name("lucide_icons")
LUCIDE_NAMES = {"attach": "plus", "remove": "x", "download": "download"}


def draw_icon(name: str, size: int) -> Image.Image:
    with Image.open(LUCIDE_FOLDER / f"{LUCIDE_NAMES[name]}.png") as picture:
        return picture.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
