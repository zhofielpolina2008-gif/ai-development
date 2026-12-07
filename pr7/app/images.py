"""Перевірка файлу і підготовка зображення."""

import os
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from warnings import catch_warnings, simplefilter

from dotenv import load_dotenv
from PIL import Image, ImageOps

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

UPLOAD_MAX_BYTES = int(float(os.getenv("UPLOAD_MAX_MB", "10")) * 1024 * 1024)
IMAGE_MAX_SIDE = int(os.getenv("IMAGE_MAX_SIDE", "1600"))
MAX_PIXELS = 40_000_000


class ImageError(Exception):
    def __init__(self, message: str, status_code: int):
        super().__init__(message)
        self.status_code = status_code


@dataclass
class PreparedImage:
    data: bytes
    mime: str
    original: dict
    sent: dict


def prepare(content: bytes, *, max_side: int = IMAGE_MAX_SIDE) -> PreparedImage:
    if not content:
        raise ImageError("Файл порожній.", 400)
    if len(content) > UPLOAD_MAX_BYTES:
        raise ImageError("Файл завеликий. Виберіть менше зображення.", 413)
    if max_side < 1:
        raise ValueError("IMAGE_MAX_SIDE має бути додатним числом.")

    try:
        with catch_warnings():
            simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(content)) as opened:
                if opened.format not in {"PNG", "JPEG", "WEBP"}:
                    raise ImageError("Потрібне зображення PNG, JPEG або WebP.", 415)
                width, height = opened.size
                if width * height > MAX_PIXELS:
                    raise ImageError("Зображення має забагато пікселів.", 413)
                if getattr(opened, "n_frames", 1) != 1:
                    raise ImageError("Потрібне одне нерухоме зображення.", 415)
                opened.verify()

            with Image.open(BytesIO(content)) as opened:
                image = ImageOps.exif_transpose(opened).convert("RGBA")
                image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
                background = Image.new("RGB", image.size, "white")
                background.paste(image, mask=image.getchannel("A"))
                buffer = BytesIO()
                background.save(buffer, format="PNG")
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ImageError("Зображення має забагато пікселів.", 413) from exc
    except (OSError, ValueError, SyntaxError) as exc:
        raise ImageError("Файл пошкоджений або це не зображення.", 415) from exc

    data = buffer.getvalue()
    return PreparedImage(
        data=data,
        mime="image/png",
        original={"width": width, "height": height, "bytes": len(content)},
        sent={"width": image.width, "height": image.height, "bytes": len(data)},
    )
