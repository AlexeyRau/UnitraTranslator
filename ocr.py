"""Распознавание текста на экране через Windows OCR (winsdk).

Не требует внешних OCR-движков и моделей — используется встроенный
OCR Windows. Языки зависят от установленных языковых пакетов.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Optional

log = logging.getLogger(__name__)


class OcrError(RuntimeError):
    pass


def ocr_languages() -> list[str]:
    try:
        from winsdk.windows.media.ocr import OcrEngine

        return [lang.language_tag for lang in OcrEngine.available_recognizer_languages]
    except Exception as exc:
        log.debug("Windows OCR недоступен: %s", exc)
        return []


def _prepare(image):
    from PIL import Image

    image = image.convert("RGB")
    w, h = image.size
    if w < 900:
        scale = min(2.5, 900.0 / max(1, w))
        image = image.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
    w, h = image.size
    if max(w, h) > 4000:
        scale = 4000.0 / max(w, h)
        image = image.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
    return image


def _to_bgra(image) -> tuple[bytes, int, int]:
    import numpy as np

    rgba = np.asarray(image.convert("RGBA"), dtype=np.uint8)
    bgra = rgba[:, :, [2, 1, 0, 3]]
    return bgra.tobytes(), image.width, image.height


async def _recognize_async(engine, bitmap):
    return await engine.recognize_async(bitmap)


def _resolve_tag(bcp47: str) -> Optional[str]:
    """Подбирает установленный язык OCR: точное совпадение или по основе (ru ≈ ru-RU)."""
    wanted = (bcp47 or "").strip().casefold()
    if not wanted:
        return None
    tags = ocr_languages()
    for tag in tags:
        if tag.casefold() == wanted:
            return tag
    primary = wanted.split("-")[0]
    for tag in tags:
        parts = tag.casefold().split("-")
        if parts[0] == primary:
            return tag
    return None


def recognize(image, bcp47: Optional[str] = None) -> str:
    from winsdk.windows.globalization import Language
    from winsdk.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
    from winsdk.windows.media.ocr import OcrEngine
    from winsdk.windows.security.cryptography import CryptographicBuffer

    if image is None:
        raise OcrError("Нет изображения")
    image = _prepare(image)

    engine = None
    if bcp47:
        tag = _resolve_tag(bcp47)
        if tag:
            try:
                engine = OcrEngine.try_create_from_language(Language(tag))
            except Exception:
                engine = None
        if engine is None:
            available = ", ".join(ocr_languages()) or "нет"
            raise OcrError(
                f"Windows OCR не поддерживает язык «{bcp47}». Установите языковой пакет "
                f"в параметрах Windows (Время и язык → Язык и регион). Доступно: {available}"
            )
    else:
        engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        available = ", ".join(ocr_languages()) or "нет"
        raise OcrError(
            "Windows OCR не поддерживает этот язык. Установите языковой пакет "
            f"в параметрах Windows. Доступно: {available}"
        )

    data, width, height = _to_bgra(image)
    buffer = CryptographicBuffer.create_from_byte_array(data)
    bitmap = SoftwareBitmap.create_copy_from_buffer(
        buffer, BitmapPixelFormat.BGRA8, width, height
    )
    result = asyncio.run(_recognize_async(engine, bitmap))
    lines = [line.text for line in result.lines if line.text]
    return "\n".join(lines).strip()
