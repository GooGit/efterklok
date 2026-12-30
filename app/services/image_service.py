import io
import math
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from app.config import get_settings

MAX_DIMENSION = 1024
WEBP_QUALITY = 82
EXIF_GPS_IFD_TAG = 0x8825
Image.MAX_IMAGE_PIXELS = 40_000_000


def _dms_to_decimal(dms: Any, ref: Any) -> float | None:
    if not isinstance(dms, (tuple, list)) or len(dms) != 3:
        return None
    try:
        deg, minutes, seconds = (float(v) for v in dms)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    if not all(math.isfinite(x) for x in (deg, minutes, seconds)):
        return None
    dec = deg + minutes / 60.0 + seconds / 3600.0
    ref_str = ref.decode("ascii", errors="ignore").strip().upper() if isinstance(ref, bytes) else str(ref or "").strip().upper()
    if ref_str in ("S", "W"):
        dec = -abs(dec)
    elif ref_str in ("N", "E"):
        dec = abs(dec)
    return dec


def extract_exif_gps(raw_bytes: bytes) -> tuple[float, float] | None:
    """Läser ut (lat, lon) ur EXIF GPSInfo-IFD som fallback om klienten skickar originalbild."""
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            exif = img.getexif()
            if not exif:
                return None
            gps_ifd = exif.get_ifd(EXIF_GPS_IFD_TAG)
            if not gps_ifd:
                return None
            lat = _dms_to_decimal(gps_ifd.get(2), gps_ifd.get(1))
            lon = _dms_to_decimal(gps_ifd.get(4), gps_ifd.get(3))
    except Exception:
        return None

    if lat is None or lon is None:
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None
    if abs(lat) < 1e-6 and abs(lon) < 1e-6:
        return None
    return (round(lat, 6), round(lon, 6))


def process_and_save_image(raw_bytes: bytes, eaten_at: datetime) -> tuple[str, bytes]:
    """
    Roterar enligt EXIF, skalar ner till max 1024 px, konverterar till WebP
    och sparar under IMAGE_STORAGE_DIR/YYYY/MM/<uuid>.webp.
    Returnerar (relativ_sökväg, webp_bytes).
    """
    settings = get_settings()

    with Image.open(io.BytesIO(raw_bytes)) as img:
        img = ImageOps.exif_transpose(img)
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        elif img.mode == "L":
            img = img.convert("RGB")

        img.thumbnail((MAX_DIMENSION, MAX_DIMENSION), Image.Resampling.LANCZOS)

        buf = io.BytesIO()
        img.save(buf, format="WEBP", quality=WEBP_QUALITY, method=4)
        webp_bytes = buf.getvalue()

    subdir = f"{eaten_at:%Y}/{eaten_at:%m}"
    filename = f"{uuid.uuid4()}.webp"
    rel_path = f"{subdir}/{filename}"

    full_path = settings.image_storage_dir / subdir / filename
    full_path.parent.mkdir(parents=True, exist_ok=True)
    full_path.write_bytes(webp_bytes)

    return rel_path, webp_bytes


def get_image_full_path(rel_path: str) -> Path:
    settings = get_settings()
    base = settings.image_storage_dir.resolve()
    target = (base / rel_path).resolve()
    if not target.is_relative_to(base):
        raise ValueError("Ogiltig bildsökväg")
    return target


def load_image_bytes(rel_path: str) -> bytes | None:
    try:
        path = get_image_full_path(rel_path)
        if path.is_file():
            return path.read_bytes()
    except ValueError:
        return None
    return None


def delete_image_file(rel_path: str) -> None:
    try:
        path = get_image_full_path(rel_path)
        if path.is_file():
            path.unlink()
    except (ValueError, OSError):
        pass
