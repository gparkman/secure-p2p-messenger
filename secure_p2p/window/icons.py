from collections.abc import Sequence
from pathlib import Path

from PIL import Image, ImageDraw

LUCIDE_FOLDER = Path(__file__).with_name("lucide_icons")
LUCIDE_NAMES = {"attach": "plus", "remove": "x", "record": "mic", "play": "play", "download": "download"}
GRID_UNITS = 24
PIXELS_PER_UNIT = 16
BAR_COLOR = "black"
BAR_UNITS = 3
BAR_GAP_UNITS = 5
QUIET_BAR_UNITS = 6


def draw_icon(name: str, size: int) -> Image.Image:
    with Image.open(LUCIDE_FOLDER / f"{LUCIDE_NAMES[name]}.png") as picture:
        return picture.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)


def draw_sound_bars(loudnesses: Sequence[float], height: int) -> Image.Image:
    step = BAR_UNITS + BAR_GAP_UNITS
    units_wide = step * len(loudnesses) - BAR_GAP_UNITS
    image = Image.new("RGBA", (units_wide * PIXELS_PER_UNIT, GRID_UNITS * PIXELS_PER_UNIT), (255, 255, 255, 0))
    draw = ImageDraw.Draw(image)
    for index, loudness in enumerate(loudnesses):
        left = index * step
        length = QUIET_BAR_UNITS + loudness**0.5 * (GRID_UNITS - QUIET_BAR_UNITS)
        top = (GRID_UNITS - length) / 2
        corners = [edge * PIXELS_PER_UNIT for edge in (left, top, left + BAR_UNITS, top + length)]
        draw.rounded_rectangle(corners, BAR_UNITS * PIXELS_PER_UNIT / 2, BAR_COLOR)
    return image.resize((round(height * units_wide / GRID_UNITS), height), Image.Resampling.LANCZOS)
