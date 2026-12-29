from collections import Counter
from datetime import datetime
import math
import os
import re
import pandas as pd
from PIL import Image, ExifTags

# Obsługa zdjęć HEIC/HEIF z iPhone'a
try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
    HEIF_ENABLED = True
except ImportError:
    HEIF_ENABLED = False

# ================= KONFIGURACJA =================
OWNER_NAME = "Szymon"
PHOTOS_FOLDER = r"/Users/szymon/Pictures/zdjecia"
GPS_ROUNDING = 3  # Zaokrąglenie GPS dla prywatności (~100 m)
VALID_EXTENSIONS = (".heic", ".heif", ".jpg", ".jpeg", ".png", ".webp")
# ================================================

CSV_COLUMNS = [
    "osoba",
    "szerokosc_px",
    "wysokosc_px",
    "orientacja",
    "lat",
    "lon",
    "typ_aparatu",
    "iso",
    "jasnosc_sceny",
    "lampa_blyskowa",
    "urzadzenie",
    "data_czas",
    "data",
    "miesiac",
    "godzina",
    "dzien_tygodnia",
]

# Natywne rozdzielczości ekranów iPhone'ów (min, max) do rozpoznawania screenshotów
IPHONE_SCREEN_RESOLUTIONS = {
    (640, 960),
    (640, 1136),
    (750, 1334),
    (828, 1792),
    (1080, 1920),
    (1080, 2340),
    (1125, 2436),
    (1170, 2532),
    (1179, 2556),
    (1206, 2622),
    (1242, 2208),
    (1242, 2688),
    (1260, 2736),
    (1284, 2778),
    (1290, 2796),
    (1320, 2868),
}

# Natywne rozdzielczości iPadów (min, max) do odfiltrowania screenshotów z iPada
IPAD_RESOLUTIONS = {
    (768, 1024),
    (1488, 2266),
    (1536, 2048),
    (1620, 2160),
    (1640, 2360),
    (1668, 2224),
    (1668, 2388),
    (1668, 2420),
    (2048, 2732),
    (2064, 2752),
}

DATE_PATTERN = re.compile(
    r"(\d{4})[:\-/](\d{2})[:\-/](\d{2})[T _](\d{2})[:.](\d{2})[:.](\d{2})"
)
XMP_DATE_PATTERN = re.compile(
    r"(?:DateTimeOriginal|DateCreated|CreateDate)[^>\"']*[>=\"']+"
    r"(\d{4}[:\-/]\d{2}[:\-/]\d{2}[T ]\d{2}:\d{2}:\d{2})"
)


def safe_float(value):
    """Bezpiecznie konwertuje wartości EXIF (w tym IFDRational i krotki) na float."""
    if value is None:
        return None
    if isinstance(value, (tuple, list)):
        if not value:
            return None
        value = value[0]
    try:
        num = float(value)
        return None if (math.isnan(num) or math.isinf(num)) else num
    except Exception:
        return None


def safe_get_ifd(exif_raw, ifd_tag):
    """Bezpiecznie pobiera podsekcję EXIF (chroni przed uszkodzonymi tagami w PNG/JPG)."""
    if not exif_raw:
        return {}
    try:
        return exif_raw.get_ifd(ifd_tag) or {}
    except Exception:
        return {}


def convert_to_degrees(value):
    """Konwertuje współrzędne GPS z formatu EXIF na stopnie dziesiętne."""
    try:
        d, m, s = value
        res = float(d) + (float(m) / 60.0) + (float(s) / 3600.0)
        return None if (math.isnan(res) or math.isinf(res)) else res
    except Exception:
        return None


def get_gps_coords(gps_info):
    """Wyciąga szerokość i długość geograficzną z sekcji GPSInfo."""
    if not gps_info:
        return None, None

    gps_data = {ExifTags.GPSTAGS.get(k, k): v for k, v in gps_info.items()}

    lat = gps_data.get("GPSLatitude")
    lat_ref = gps_data.get("GPSLatitudeRef")
    lon = gps_data.get("GPSLongitude")
    lon_ref = gps_data.get("GPSLongitudeRef")

    if lat and lat_ref and lon and lon_ref:
        lat_deg = convert_to_degrees(lat)
        lon_deg = convert_to_degrees(lon)
        if lat_deg is not None and lon_deg is not None:
            if isinstance(lat_ref, bytes):
                lat_ref = lat_ref.decode("utf-8", errors="ignore")
            if isinstance(lon_ref, bytes):
                lon_ref = lon_ref.decode("utf-8", errors="ignore")
            lat_ref = str(lat_ref).strip("\x00 ").upper()
            lon_ref = str(lon_ref).strip("\x00 ").upper()

            if lat_ref != "N":
                lat_deg = -lat_deg
            if lon_ref != "E":
                lon_deg = -lon_deg
            return round(lat_deg, GPS_ROUNDING), round(lon_deg, GPS_ROUNDING)
    return None, None


def decode_user_comment(raw_val):
    """Dekoduje pole EXIF UserComment (np. b'ASCII\\x00\\x00\\x00Screenshot')."""
    if not raw_val:
        return ""
    if isinstance(raw_val, bytes):
        for prefix in (
            b"ASCII\x00\x00\x00",
            b"UNICODE\x00",
            b"JIS\x00\x00\x00\x00\x00",
            b"\x00" * 8,
        ):
            if raw_val.startswith(prefix):
                raw_val = raw_val[len(prefix):]
                break
        return raw_val.decode("utf-8", errors="ignore").strip("\x00 ")
    return str(raw_val).strip("\x00 ")


def get_xmp_text(img):
    """Pobiera surowy tekst XMP z metadanych obrazu."""
    for key in ("XML:com.adobe.xmp", "xmp"):
        val = img.info.get(key)
        if val:
            if isinstance(val, bytes):
                return val.decode("utf-8", errors="ignore")
            return str(val)
    return ""


def normalize_date_str(raw_date):
    """Normalizuje datę do formatu 'YYYY:MM:DD HH:MM:SS'."""
    if not raw_date:
        return None
    cleaned = str(raw_date).strip("\x00 ")
    match = DATE_PATTERN.search(cleaned)
    if not match:
        return None
    y, m, d, hh, mm, ss = match.groups()
    return f"{y}:{m}:{d} {hh}:{mm}:{ss}"


def get_file_fallback_date(filepath):
    """Zapasowo odczytuje datę z systemu plików macOS (wcześniejsza z birthtime/mtime)."""
    try:
        stat = os.stat(filepath)
        timestamps = []
        birthtime = getattr(stat, "st_birthtime", None)
        if birthtime and birthtime > 0:
            timestamps.append(birthtime)
        if stat.st_mtime and stat.st_mtime > 0:
            timestamps.append(stat.st_mtime)
        if not timestamps:
            return None
        return datetime.fromtimestamp(min(timestamps)).strftime("%Y:%m:%d %H:%M:%S")
    except Exception:
        return None


def extract_date_str(filepath, exif, exif_sub, xmp_text, img_info):
    """
    Kolejność szukania daty:
    1. EXIF (DateTimeOriginal -> DateTimeDigitized -> DateTime)
    2. XMP / metadane tekstowe PNG
    3. Data z nazwy pliku (jeśli występuje)
    4. Data pliku z systemu macOS (birthtime / mtime) — dla Messengera i screenów bez EXIF
    """
    candidates = [
        exif_sub.get("DateTimeOriginal"),
        exif_sub.get("DateTimeDigitized"),
        exif.get("DateTimeOriginal"),
        exif.get("DateTime"),
        img_info.get("Creation Time"),
        img_info.get("date:create"),
        img_info.get("date:modify"),
    ]
    for c in candidates:
        parsed = normalize_date_str(c)
        if parsed:
            return parsed, False

    if xmp_text:
        match = XMP_DATE_PATTERN.search(xmp_text)
        if match:
            parsed = normalize_date_str(match.group(1))
            if parsed:
                return parsed, False

    filename_date = normalize_date_str(os.path.basename(filepath))
    if filename_date:
        return filename_date, True

    return get_file_fallback_date(filepath), True


def classify_iphone_image(filepath, ext, exif, exif_sub, width, height, xmp_text):
    """
    Zwraca (czy_z_iphona, czy_screenshot, powod_odrzucenia).
    - Odrzuca pliki z wyraźnymi metadanymi innych urządzeń (Android, aparaty, iPad, Mac).
    - Przepuszcza zdjęcia z aparatu iPhone'a, screenshoty (PNG/JPG) oraz zdjęcia z aplikacji
      iOS czyszczących EXIF (np. aparat Messengera, WhatsApp, Instagram).
    """
    make = str(exif.get("Make") or "").strip("\x00 ")
    model = str(exif.get("Model") or "").strip("\x00 ")
    software = str(exif.get("Software") or "").strip("\x00 ")
    lens_model = str(exif_sub.get("LensModel") or exif.get("LensModel") or "").strip("\x00 ")
    user_comment = decode_user_comment(exif_sub.get("UserComment"))

    make_l = make.lower()
    model_l = model.lower()
    software_l = software.lower()
    lens_l = lens_model.lower()
    xmp_l = xmp_text.lower()
    fname_l = os.path.basename(filepath).lower()

    # 1. Twarde odrzucenie innych marek i urządzeń (nie-iPhone)
    if model_l and "iphone" not in model_l:
        return False, False, f"inny_model ({model})"
    if make_l and "apple" not in make_l:
        return False, False, f"inna_marka ({make})"
    if "ipad" in lens_l or "ipad" in xmp_l:
        return False, False, "ipad"
    if any(os_name in software_l for os_name in ("android", "windows", "mac os x", "macos")):
        if "iphone" not in model_l:
            return False, False, f"inny_system ({software})"

    dims = tuple(sorted((width, height)))
    has_camera_exposure = any(
        exif_sub.get(tag) is not None
        for tag in ("ExposureTime", "FNumber", "FocalLength", "ISOSpeedRatings", "PhotographicSensitivity")
    )

    # 2. Rozpoznanie zrzutu ekranu (PNG lub JPG z EXIF Screenshot / rozdzielczością ekranu iPhone'a)
    is_screenshot = (
        "screenshot" in user_comment.lower()
        or "screenshot" in xmp_l
        or "screenshot" in fname_l
        or "zrzut ekranu" in fname_l
        or (ext == ".png" and not has_camera_exposure and not lens_l)
        or (not make_l and not model_l and not has_camera_exposure and dims in IPHONE_SCREEN_RESOLUTIONS)
    )

    if is_screenshot and dims in IPAD_RESOLUTIONS:
        return False, False, "ipad_screenshot"

    # 3. Wszystko, co przeszło filtr (iPhone EXIF, screenshoty PNG/JPG, Messenger/app JPG bez EXIF)
    return True, is_screenshot, None


def detect_camera_type(lens_model, is_screenshot):
    """Rozpoznaje screenshot, przedni aparat (selfie), tylny aparat lub aplikację bez EXIF (np. Messenger)."""
    if is_screenshot:
        return "Zrzut ekranu"

    lens_str = str(lens_model or "").lower()
    if any(word in lens_str for word in ("front", "truedepth", "selfie")):
        return "Przedni (Selfie)"
    if any(word in lens_str for word in ("back", "rear", "wide", "telephoto", "dual", "triple")):
        return "Tylny"
    return "Nieznany / Inny"


def format_device_name(make, model):
    """Buduje spójną nazwę urządzenia dla CSV."""
    make = str(make or "").strip("\x00 ")
    model = str(model or "").strip("\x00 ")
    if make and model:
        return model if model.lower().startswith(make.lower()) else f"{make} {model}"
    if model:
        return model if model.lower().startswith("apple") else f"Apple {model}"
    return "Apple iPhone"


def extract_metadata_from_image(filepath):
    try:
        ext = os.path.splitext(filepath)[1].lower()
        with Image.open(filepath) as img:
            width, height = img.size

            exif_raw = img.getexif()
            exif = {ExifTags.TAGS.get(k, k): v for k, v in exif_raw.items()} if exif_raw else {}
            exif_ifd = safe_get_ifd(exif_raw, ExifTags.IFD.Exif)
            exif_sub = {ExifTags.TAGS.get(k, k): v for k, v in exif_ifd.items()} if exif_ifd else {}
            gps_ifd = safe_get_ifd(exif_raw, ExifTags.IFD.GPSInfo)
            xmp_text = get_xmp_text(img)

            # Korekta orientacji dla formatów nieobracanych automatycznie przez Pillow (głównie JPG z iPhone'a)
            if ext not in (".heic", ".heif") and exif.get("Orientation") in (5, 6, 7, 8):
                width, height = height, width

            is_iphone, is_screenshot, reject_reason = classify_iphone_image(
                filepath, ext, exif, exif_sub, width, height, xmp_text
            )
            if not is_iphone:
                return None, reject_reason, False

            date_str, used_fallback_date = extract_date_str(
                filepath, exif, exif_sub, xmp_text, img.info
            )
            if not date_str:
                return None, "brak_daty", False

            orientation = "Pionowe" if height >= width else "Poziome"
            lat, lon = get_gps_coords(gps_ifd)

            lens_model = exif_sub.get("LensModel") or exif.get("LensModel")
            brightness = safe_float(exif_sub.get("BrightnessValue"))
            iso = safe_float(
                exif_sub.get("ISOSpeedRatings") or exif_sub.get("PhotographicSensitivity")
            )
            flash_raw = exif_sub.get("Flash", 0)
            used_flash = int(bool(flash_raw & 1)) if isinstance(flash_raw, int) else 0

            camera_type = detect_camera_type(lens_model, is_screenshot)
            device_name = format_device_name(exif.get("Make"), exif.get("Model"))

            record = {
                "osoba": OWNER_NAME,
                "data_czas_raw": date_str,
                "szerokosc_px": width,
                "wysokosc_px": height,
                "orientacja": orientation,
                "lat": lat,
                "lon": lon,
                "typ_aparatu": camera_type,
                "iso": iso,
                "jasnosc_sceny": round(brightness, 2) if brightness is not None else None,
                "lampa_blyskowa": used_flash,
                "urzadzenie": device_name,
            }
            return record, None, used_fallback_date
    except Exception as e:
        return None, f"blad_odczytu ({type(e).__name__})", False


def main():
    if not os.path.exists(PHOTOS_FOLDER):
        print(f"Błąd: Folder '{PHOTOS_FOLDER}' nie istnieje.")
        return

    if not HEIF_ENABLED:
        print(
            "Uwaga: Brak biblioteki 'pillow-heif' — pliki .HEIC zostaną pominięte! "
            "Zainstaluj: /usr/local/bin/python3 -m pip install pillow-heif"
        )

    print(f"Skanowanie folderu: {PHOTOS_FOLDER} dla osoby: {OWNER_NAME} (tylko iPhone)...")
    records = []
    ext_counter = Counter()
    skip_counter = Counter()
    fallback_date_count = 0
    scanned = 0

    for root, _, files in os.walk(PHOTOS_FOLDER):
        for filename in files:
            if filename.startswith("._"):  # Pomija ukryte pliki zasobów macOS
                continue
            ext = os.path.splitext(filename)[1].lower()
            if ext in VALID_EXTENSIONS:
                scanned += 1
                filepath = os.path.join(root, filename)
                meta, reject_reason, used_fallback_date = extract_metadata_from_image(filepath)
                if meta:
                    records.append(meta)
                    ext_counter[ext] += 1
                    if used_fallback_date:
                        fallback_date_count += 1
                else:
                    skip_counter[reject_reason or "pominieto"] += 1

                if scanned % 100 == 0:
                    print(f"  Przeskanowano {scanned} plików (dopasowano {len(records)})...")

    script_dir = os.path.dirname(os.path.abspath(__file__))
    output_file = os.path.join(script_dir, f"exif_{OWNER_NAME.lower()}.csv")

    if not records:
        pd.DataFrame(columns=CSV_COLUMNS).to_csv(output_file, index=False, encoding="utf-8-sig")
        print(f"\nPrzeskanowano {scanned} plików, nie znaleziono pasujących zdjęć.")
        print(f"Utworzono pusty plik: '{output_file}'")
        return

    df = pd.DataFrame(records)
    df["data_czas"] = pd.to_datetime(
        df["data_czas_raw"], format="%Y:%m:%d %H:%M:%S", errors="coerce"
    )
    df = df.dropna(subset=["data_czas"]).sort_values("data_czas")

    df["data"] = df["data_czas"].dt.strftime("%Y-%m-%d")
    df["miesiac"] = df["data_czas"].dt.strftime("%Y-%m")
    df["godzina"] = df["data_czas"].dt.hour
    df["dzien_tygodnia"] = df["data_czas"].dt.strftime("%A")
    df = df[CSV_COLUMNS]

    df.to_csv(output_file, index=False, encoding="utf-8-sig")
    
    screenshots_count = (df["typ_aparatu"] == "Zrzut ekranu").sum()
    print(f"\nGotowe! Przeskanowano {scanned} plików.")
    print(f"Zapisano {len(df)} rekordów do pliku: '{output_file}'")
    print(f"  - Według formatu: {dict(ext_counter)}")
    print(f"  - Zdjęcia z aparatu / Messengera / inne: {len(df) - screenshots_count}")
    print(f"  - Zrzuty ekranu: {screenshots_count}")
    print(f"  - Z datą z pliku (brak EXIF, np. Messenger / screen): {fallback_date_count}")
    print(f"  - Z zapisaną lokalizacją GPS: {df['lat'].notna().sum()} / {len(df)}")
    if skip_counter:
        print(f"  - Pominięte ({sum(skip_counter.values())}): {dict(skip_counter.most_common(5))}")


if __name__ == "__main__":
    main()