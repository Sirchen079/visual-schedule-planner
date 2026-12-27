"""File classification shared by the library and model attachments."""
from pathlib import Path

MODALITIES = ('text', 'image', 'audio', 'video')
MEDIA_EXTENSIONS = {
    '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
    '.gif': 'image/gif', '.webp': 'image/webp', '.bmp': 'image/bmp',
    '.svg': 'image/svg+xml', '.heic': 'image/heic', '.avif': 'image/avif',
    '.wav': 'audio/wav', '.mp3': 'audio/mpeg', '.ogg': 'audio/ogg',
    '.flac': 'audio/flac', '.m4a': 'audio/mp4', '.aac': 'audio/aac',
    '.mp4': 'video/mp4', '.mov': 'video/quicktime', '.webm': 'video/webm',
    '.avi': 'video/x-msvideo', '.mkv': 'video/x-matroska',
}
_ALIASES = {'image/jpg': 'image/jpeg', 'audio/x-wav': 'audio/wav',
            'audio/wave': 'audio/wav', 'audio/mp3': 'audio/mpeg'}


def media_type(file) -> tuple[str, str]:
    mime = (file.mime_type or '').split(';', 1)[0].strip().lower()
    mime = _ALIASES.get(mime, mime)
    if not mime.startswith(('image/', 'audio/', 'video/')):
        mime = MEDIA_EXTENSIONS.get(Path(file.original_name).suffix.lower(), mime)
    kind = mime.split('/', 1)[0]
    return (kind if kind in MODALITIES else 'text'), mime


def detect_media(file) -> str | None:
    """Return 'image', 'audio', 'video', or None BEFORE ensure_parsed is called."""
    kind, _ = media_type(file)
    return kind if kind != 'text' else None
