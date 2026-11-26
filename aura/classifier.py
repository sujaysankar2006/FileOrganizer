from pathlib import Path
import re
import unicodedata

EXTENSIONS = {
    'Random Photos': '.jpg .jpeg .png .heic .heif .webp .tiff .tif .bmp .gif .avif',
    'PDFs': '.pdf', 'Documents': '.docx .doc .txt .rtf .odt .md',
    'Spreadsheets': '.xlsx .xls .csv .ods .tsv', 'Presentations': '.pptx .ppt .odp .key',
    'Videos': '.mp4 .mov .mkv .avi .m4v', 'Audio': '.mp3 .wav .m4a .flac .aac .ogg',
    'Archives': '.zip .rar .tar .gz .7z .bz2 .xz', 'Installers': '.dmg .pkg .img .iso',
    'Design Files': '.psd .ai .sketch .fig .svg .blend',
}

def classify(path: Path) -> str:
    return next((cat for cat, exts in EXTENSIONS.items() if path.suffix.lower() in exts.split()), 'Others')

def screenshot_filename(path: Path) -> bool:
    return bool(re.search(r'screen[ _-]?(?:shot|capture)', path.stem, re.I))

def unclear(name: str) -> bool:
    return bool(re.fullmatch(r'(?:img|dsc|dscn|pxl|image|photo|screenshot|screen[ _-]shot|document|download|untitled|file|scan)[\W_\d]*(?:at[\W_\d]*(?:am|pm)?)?|[\d\W_]+|[a-f\d]{16,}|[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12}', name, re.I))

def sanitize(name: str) -> str:
    name = unicodedata.normalize('NFKC', name)
    name = re.sub(r'[^\w -]', '', name, flags=re.UNICODE)
    return re.sub(r'[\s_]+', '_', name).strip('_-')[:80]

def safe_generated_name(name: str) -> bool:
    # Conservative: no digits, identifiers, addresses, credentials, or generic names.
    return bool(name and not any(c.isdigit() for c in name) and not re.search(r'password|passwd|secret|token|account|aadhaar|aadhar|ssn|passport|@', name, re.I) and not unclear(name))
