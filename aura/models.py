from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, model_validator

CATEGORIES = {
    'Random Photos': {'Nature', 'Animals', 'Food', 'Travel', 'Vehicles', 'Personal Photos', 'Others'},
    'Screenshots': {'Programming', 'Education', 'General'},
    'PDFs': {'Study Materials', 'Certificates', 'Resumes', 'Question Papers', 'Reports', 'Bills and Receipts', 'Personal Documents', 'General Documents'},
    'Documents': {'Academic Notes', 'Certificates', 'Resumes', 'Question Papers', 'Project Reports', 'Bills and Receipts', 'Personal Documents', 'General Documents'},
    **{name: set() for name in ('Spreadsheets', 'Presentations', 'Videos', 'Audio', 'Archives', 'Installers', 'Design Files', 'Others', 'Needs Review')},
}

class Analysis(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    file_type: Literal['image', 'document', 'other']
    category: str
    subcategory: str = ''
    suggested_name: Optional[str] = Field(default=None, max_length=100)
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    description: str = Field(default='', max_length=500)

    @model_validator(mode='after')
    def taxonomy(self):
        if self.category not in CATEGORIES or (self.subcategory and self.subcategory not in CATEGORIES[self.category]):
            raise ValueError('Invalid category/subcategory')
        if self.file_type == 'image' and self.category not in {'Random Photos', 'Screenshots', 'Needs Review'}:
            raise ValueError('Image category mismatch')
        if self.file_type == 'document' and self.category not in {'PDFs', 'Documents', 'Needs Review'}:
            raise ValueError('Document category mismatch')
        return self

class Config(BaseModel):
    folder: Path
    state: Path = Path('.aura')
    recursive: bool = False
    allow_icloud: bool = False
    provider: Literal['none', 'rules', 'ollama', 'codex'] = 'none'
    mode: Literal['ai', 'type'] = 'ai'
    model: Optional[str] = None
    allow_remote_file: list[Path] = Field(default_factory=list)
    ai_timeout: float = Field(default=120, gt=0, le=600, allow_inf_nan=False)
    ai_retries: int = Field(default=2, ge=0, le=5)
    ai_min_interval: float = Field(default=2, ge=0, le=300, allow_inf_nan=False)
    threshold: float = Field(default=0.85, ge=0, le=1)
    stable_seconds: float = Field(default=3, ge=0)
    max_bytes: int = Field(default=100 * 1024 * 1024, gt=0)
    ocr: bool = False
    notify: bool = False

    @property
    def output(self) -> Path:
        return self.folder / 'Organized'

class Plan(BaseModel):
    source: str
    destination: Optional[str] = None
    sha256: str = ''
    size: int = 0
    mtime_ns: int = 0
    inode: int = 0
    device: int = 0
    action: Literal['move', 'review', 'duplicate', 'skip']
    reason: str = ''
    analysis: Optional[Analysis] = None
