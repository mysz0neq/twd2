from collections import Counter
from datetime import datetime
import math
import os
import re
import pandas as pd
from PIL import Image, ExifTags

# Obsługa zdjęć HEIC/HEIF (Samsung również potrafi zapisywać w HEIF)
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
VALID_EXTENSIONS = (".jpg", ".jpeg", ".heic", ".heif", ".png", ".webp")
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

# Najpopularniejsze natywne rozdzielczości ekranów telefonów Samsung Galaxy (min, max)
SAMSUNG_SCREEN_RESOLUTIONS = {
    (720, 1280),
    (720, 1480),
    (720, 1520),
    (720, 1560),
    (720, 1600),
    (904, 2316),   # Galaxy Z Fold (ekran zewnętrzny)
    (968, 2376),   # Galaxy Z Fold 6 (ekran zewnętrzny)
    (1080, 1920),
    (1080, 2220),
    (1080, 2280),
    (1080, 2340),
    (1080, 2400),
    (1080, 2640),  # Galaxy Z Flip
    (1440, 2560),
    (1440, 2960),
    (1440, 3040),
    (1440, 3088),
    (1440, 3120),
    (1440, 3200),
    (1812, 2176),  # Galaxy Z Fold (ekran wewnętrzny)
    (1856, 2160),  # Galaxy Z Fold 6 (ekran wewnętrzny)
}

# Rozdzielczości tabletów Samsung Galaxy Tab i iPadów do odfiltrowania screenshotów
TABLET_RESOLUTIONS = {
    (800, 1340),
    (1200, 1920),
    (1200, 2000),
    (1600, 2560),
    (1752, 2800),
    (1848, 2960),
    (768, 1024),
    (1488, 2266),
    (1536, 2048),
    (1620, 2160),
    (1640, 2360),
    (1668, 2224),
    (1668, 2388),
    (2048, 2732),
}

SAMSUNG_MODEL_PREFIXES = (
    "sm-", "gt-", "sc-", "sch-", "sgh-", "shv-", "shw-", "sph-", "samsung", "galaxy"
)
SAMSUNG_TABLET_PREFIXES = ("sm-t", "sm-x", "sm-p", "gt-p")

DATE_PATTERN = re.compile(
    r"(\d{4})[:\-/](\d{2})[:\-/](\d{2})[T _](\d{2})[:.](\d{2})[:.](\d{2})"
)
# Format nazw plików Samsunga: 20240512_183045.jpg, Screenshot_20240512-183045_Chrome.png
COMPACT_DATE_PATTERN = re.compile(
    r"(?<!\d)((?:19|20)\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])[_T\- ]([01]\d|2[0-3])([0-5]\d)([0-5]\d)(?!\d)"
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
    """Bezpiecznie pobiera podsekcję EXIF (chroni przed uszkodzonymi tagami)."""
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
    """Dekoduje pole EXIF UserComment."""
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


def is_apple_icc_profile(icc_bytes):
    """Wykrywa profil ICC Apple (odfiltrowuje przypadkowe screeny z iPhone'a/Maca)."""
    if not icc_bytes or not isinstance(icc_bytes, bytes):
        return False
    return any(marker in icc_bytes for marker in (b"APPL", b"appl", b"Apple"))


def normalize_date_str(raw_date):
    """Normalizuje datę do formatu 'YYYY:MM:DD HH:MM:SS'."""
    if not raw_date:
        return None
    cleaned = str(raw_date).strip("\x00 ")

    match = DATE_PATTERN.search(cleaned)
    if match:
        y, m, d, hh, mm, ss = match.groups()
        return f"{y}:{m}:{d} {hh}:{mm}:{ss}"

    compact = COMPACT_DATE_PATTERN.search(cleaned)
    if compact:
        y, m, d, hh, mm, ss = compact.groups()
        return f"{y}:{m}:{d} {hh}:{mm}:{ss}"

    return None


def get_file_fallback_date(filepath):
    """Zapasowo odczytuje datę z systemu plików (wcześniejsza z birthtime/mtime)."""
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
    3. Nazwa pliku Samsunga (np. 20240512_183045.jpg, Screenshot_20240512-183045_App.png)
    4. Data pliku z systemu plików — dla Messengera/WhatsAppa bez EXIF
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
        return filename_date, False

    return get_file_fallback_date(filepath), True


def classify_samsung_image(filepath, ext, exif, exif_sub, img, width, height, xmp_text):
    """
    Zwraca (czy_z_samsunga, czy_screenshot, powod_odrzucenia).
    - Odrzuca inne marki (Apple, Xiaomi, Google, Canon itd.) oraz tablety Galaxy Tab.
    - Przepuszcza zdjęcia z aparatu Samsunga, screenshoty (JPG/PNG) oraz zdjęcia z aplikacji
      czyszczących EXIF (Messenger, WhatsApp, Instagram).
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

    # 1. Twarde odrzucenie innych marek i urządzeń (nie-Samsung oraz tablety Galaxy Tab)
    if make_l and "samsung" not in make_l:
        return False, False, f"inna_marka ({make})"
    if model_l:
        if model_l.startswith(SAMSUNG_TABLET_PREFIXES) or "tab" in model_l:
            return False, False, f"tablet_samsung ({model})"
        if not ("samsung" in make_l or model_l.startswith(SAMSUNG_MODEL_PREFIXES)):
            return False, False, f"inny_model ({model})"
    if any(other in lens_l or other in xmp_l for other in ("iphone", "ipad")):
        return False, False, "apple_metadane"
    if any(os_name in software_l for os_name in ("ios", "macos", "mac os", "windows")):
        if "samsung" not in make_l:
            return False, False, f"inny_system ({software})"
    if not make_l and not model_l and is_apple_icc_profile(img.info.get("icc_profile")):
        return False, False, "apple_icc"

    dims = tuple(sorted((width, height)))
    has_camera_exposure = any(
        exif_sub.get(tag) is not None
        for tag in ("ExposureTime", "FNumber", "FocalLength", "ISOSpeedRatings", "PhotographicSensitivity")
    )

    # 2. Rozpoznanie zrzutu ekranu (Samsung zapisuje screeny jako JPG lub PNG)
    is_screenshot = (
        "screenshot" in user_comment.lower()
        or "screenshot" in xmp_l
        or fname_l.startswith("screenshot")
        or "zrzut ekranu" in fname_l
        or (ext == ".png" and not has_camera_exposure and not lens_l)
        or (not make_l and not model_l and not has_camera_exposure and dims in SAMSUNG_SCREEN_RESOLUTIONS)
    )

    if is_screenshot and not model_l and dims in TABLET_RESOLUTIONS:
        return False, False, "tablet_screenshot"

    return True, is_screenshot, None


def detect_camera_type(lens_model, exif_sub, is_screenshot):
    """
    Rozpoznaje screenshot, przedni aparat (selfie) oraz tylny aparat Samsunga.
    Samsung często nie zapisuje LensModel — wtedy używa heurystyki ogniskowej (FocalLength vs 35mm eq).
    """
    if is_screenshot:
        return "Zrzut ekranu"

    lens_str = str(lens_model or "").lower()
    if any(word in lens_str for word in ("front", "selfie")):
        return "Przedni (Selfie)"
    if any(word in lens_str for word in ("rear", "back", "wide", "tele", "ultra", "macro")):
        return "Tylny"

    focal_35 = safe_float(exif_sub.get("FocalLengthIn35mmFilm"))
    focal = safe_float(exif_sub.get("FocalLength"))

    if focal_35:
        if focal_35 <= 18 or focal_35 >= 45:
            return "Tylny"
        if 19 <= focal_35 <= 32 and focal and focal > 0:
            crop_factor = focal_35 / focal
            if focal <= 3.8 and crop_factor >= 6.5:
                return "Przedni (Selfie)"
            if focal >= 4.2:
                return "Tylny"
    elif focal and focal >= 4.2:
        return "Tylny"

    return "Nieznany / Inny"


def format_device_name(make, model):
    """Buduje spójną nazwę urządzenia (Samsung zapisuje Make małymi literami jako 'samsung')."""
    make = str(make or "").strip("\x00 ")
    model = str(model or "").strip("\x00 ")
    if make.lower() == "samsung":
        make = "Samsung"
    if make and model:
        return model if model.lower().startswith(make.lower()) else f"{make} {model}"
    if model:
        return model if model.lower().startswith("samsung") else f"Samsung {model}"
    return "Samsung"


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

            # Korekta orientacji dla formatów nieobracanych automatycznie przez Pillow (JPG)
            if ext not in (".heic", ".heif") and exif.get("Orientation") in (5, 6, 7, 8):
                width, height = height, width

            is_samsung, is_screenshot, reject_reason = classify_samsung_image(
                filepath, ext, exif, exif_sub, img, width, height, xmp_text
            )
            if not is_samsung:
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

            camera_type = detect_camera_type(lens_model, exif_sub, is_screenshot)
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
            "Uwaga: Brak biblioteki 'pillow-heif' — ewentualne pliki .HEIC zostaną pominięte. "
            "Zainstaluj: /usr/local/bin/python3 -m pip install pillow-heif"
        )

    print(f"Skanowanie folderu: {PHOTOS_FOLDER} dla osoby: {OWNER_NAME} (tylko Samsung)...")
    records = []
    ext_counter = Counter()
    skip_counter = Counter()
    fallback_date_count = 0
    scanned = 0

    for root, _, files in os.walk(PHOTOS_FOLDER):
        for filename in files:
            if filename.startswith("._"):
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
    print(f"  - Z datą z pliku (brak EXIF i daty w nazwie): {fallback_date_count}")
    print(f"  - Z zapisaną lokalizacją GPS: {df['lat'].notna().sum()} / {len(df)}")
    if skip_counter:
        print(f"  - Pominięte ({sum(skip_counter.values())}): {dict(skip_counter.most_common(5))}")


if __name__ == "__main__":
    main()