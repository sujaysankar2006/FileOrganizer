"""Local classification and bounded, interchangeable analysis providers."""
from __future__ import annotations

from collections import OrderedDict
import time
import urllib.error
from pathlib import Path
from PIL import Image, ImageOps

from .ai import Provider, OllamaProvider, document_text, screenshot_signals
from .classifier import unclear
from .models import Analysis, Config
from .safety import sha256


def image_input(path: Path, source_path=None):
    """Validate and produce a metadata-free, bounded JPEG, never the original."""
    import io
    if path.suffix.lower() in {'.heic', '.heif'}:
        from pillow_heif import register_heif_opener
        register_heif_opener()
    with Image.open(path) as original:
        original.verify()
    with Image.open(path) as original:
        if original.width * original.height > 40_000_000:
            raise ValueError('Image exceeds pixel limit')
        signals = screenshot_signals(source_path or path, original)
        image = ImageOps.exif_transpose(original).convert('RGB')
        image.thumbnail((1024, 1024))
        # New image drops EXIF, ICC, comments, and other source metadata.
        clean = Image.new('RGB', image.size)
        clean.paste(image)
        buffer = io.BytesIO()
        clean.save(buffer, format='JPEG', quality=85)
        return signals, buffer.getvalue()


class RulesProvider(Provider):
    """Offline, conservative rules. No captioning or identity inference."""
    def __init__(self, ocr=False):
        self.ocr = ocr

    def analyze(self, path: Path, category: str) -> Analysis:
        kind = 'image' if category == 'Random Photos' else 'document'
        if kind == 'image':
            signals, _ = image_input(path)
            if signals['filename_hint'] or signals['macos_capture_metadata']:
                return Analysis(file_type=kind, category='Screenshots', confidence=.95,
                                description='Local rule: screenshot filename or capture metadata; name preserved.')
            if not unclear(path.stem):
                return Analysis(file_type=kind, category=category, confidence=.9,
                                description='Local rule: valid image and meaningful filename; name preserved.')
        else:
            text = document_text(path, self.ocr).lower()
            if not unclear(path.stem):
                return Analysis(file_type=kind, category=category, confidence=.9,
                                description='Local rule: readable document and meaningful filename; name preserved.')
            if 'invoice' in text and ('total' in text or 'amount due' in text):
                return Analysis(file_type=kind, category=category, subcategory='Bills and Receipts',
                                confidence=.9, description='Local rule: invoice and total markers; name preserved.')
            if 'question paper' in text and ('marks' in text or 'examination' in text):
                return Analysis(file_type=kind, category=category, subcategory='Question Papers',
                                confidence=.9, description='Local rule: examination markers; name preserved.')
        return Analysis(file_type=kind, category='Needs Review', confidence=0,
                        description='Local rules cannot confidently classify this content; original retained.')


class ProviderError(RuntimeError):
    """Sanitized error safe to include in a local review report."""


class TransientError(ProviderError):
    def __init__(self, message, retry_after=0):
        super().__init__(message)
        self.retry_after = retry_after


class ConsentRequired(ProviderError):
    pass


class ReliableProvider(Provider):
    """Sequential pacing, bounded retries, memory-only cache, and offline fallback.

    Never cache fallback/error results: a later preview can recover after cooldown.
    Instances are used by Aura's single inference worker, not concurrently.
    """
    def __init__(self, primary, fallback, retries=2, min_interval=2):
        self.primary = primary
        self.fallback = fallback
        self.retries = retries
        self.min_interval = min_interval
        self.cache = OrderedDict()
        self.next_request = 0.0
        self.cooldown = 0.0

    def analyze(self, path: Path, category: str) -> Analysis:
        if not unclear(path.stem):
            return self.fallback.analyze(path, category)
        reason = 'AI unavailable'
        try:
            # Check consent even on cache hits; permission is bound to file bytes.
            authorize = getattr(self.primary, 'authorize', None)
            if authorize:
                authorize(path)
            key = (sha256(path), path.suffix.lower(), path.stem, category)
            if key in self.cache:
                self.cache.move_to_end(key)
                return self.cache[key].model_copy(deep=True)
            if time.monotonic() < self.cooldown:
                raise ProviderError('AI rate-limit cooldown active')
            for attempt in range(self.retries + 1):
                time.sleep(max(0, self.next_request - time.monotonic()))
                try:
                    result = self.primary.analyze(path, category)
                    result = Analysis.model_validate(result.model_dump())
                    expected = 'image' if category == 'Random Photos' else 'document'
                    if result.file_type != expected or (expected == 'document' and result.category not in {category, 'Needs Review'}):
                        raise ProviderError('AI response category mismatch')
                    self.cache[key] = result.model_copy(deep=True)
                    if len(self.cache) > 256:
                        self.cache.popitem(last=False)
                    return result
                except (TransientError, TimeoutError, urllib.error.URLError) as exc:
                    # Authentication, policy and schema failures must not be retried.
                    if isinstance(exc, urllib.error.HTTPError) and exc.code not in {408, 429, 500, 502, 503, 504}:
                        raise ProviderError('AI request refused') from None
                    delay = getattr(exc, 'retry_after', 0)
                    if isinstance(exc, urllib.error.HTTPError):
                        try:
                            delay = float(exc.headers.get('Retry-After', 0))
                        except (TypeError, ValueError):
                            delay = 0
                    delay = max(2 ** attempt, delay)
                    if attempt == self.retries or delay > 60:
                        self.cooldown = time.monotonic() + max(30, min(delay, 3600))
                        raise ProviderError('AI retries exhausted or rate limited') from None
                    time.sleep(delay)
                finally:
                    self.next_request = time.monotonic() + self.min_interval
        except ConsentRequired:
            reason = 'Remote analysis not permitted for these file bytes'
        except Exception:
            # Never persist stdout/stderr, document text, or Pydantic input errors.
            reason = 'AI unavailable, invalid response, or rate limited'
        result = self.fallback.analyze(path, category)
        return result.model_copy(update={'description': reason + '; ' + result.description})


def create_provider(config: Config):
    if config.mode == 'type' or config.provider == 'none':
        return None
    local = RulesProvider(config.ocr)
    if config.provider == 'rules':
        return local
    if config.provider == 'ollama':
        primary = OllamaProvider(config.model or 'gemma3:4b', config.ocr, config.ai_timeout)
    else:
        from .codex_provider import CodexProvider
        primary = CodexProvider(model=config.model, ocr=config.ocr, timeout=config.ai_timeout,
                                allowed_files=config.allow_remote_file, root=config.folder,
                                max_bytes=config.max_bytes)
    return ReliableProvider(primary, local, config.ai_retries, config.ai_min_interval)
