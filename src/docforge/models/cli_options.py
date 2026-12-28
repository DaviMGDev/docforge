"""CLI Options & Configuration Models conforming to specs/models/cli_options.model."""

from __future__ import annotations

import os
from enum import Enum
from typing import Any, List, Optional, Union
from pydantic import BaseModel, Field, model_validator


class OutputFormat(str, Enum):
    MD = "md"
    JSON = "json"
    BOTH = "both"
    HTML = "html"
    TYP = "typ"
    TYPST = "typst"
    ALL = "all"


class SplitStrategy(str, Enum):
    NONE = "none"
    PAGE = "page"
    CHAPTER = "chapter"
    SECTION = "section"
    CHAPTER_PAGE = "chapter/page"


def parse_output_formats(format_input: Union[str, List[str], Any]) -> List[str]:
    """Parse format option string or sequence into list of normalized format identifiers."""
    if isinstance(format_input, (list, tuple, set)):
        normalized: List[str] = []
        for item in format_input:
            sub = parse_output_formats(item)
            for s in sub:
                if s not in normalized:
                    normalized.append(s)
        return normalized or ["md"]

    if not isinstance(format_input, str):
        format_input = str(format_input)

    cleaned = format_input.strip().lower()
    if cleaned == "both":
        return ["md", "json"]
    if cleaned == "all":
        return ["md", "json", "html", "typ"]

    parts = [p.strip() for p in cleaned.split(",") if p.strip()]
    normalized: List[str] = []
    for p in parts:
        if p == "typst":
            p = "typ"
        if p not in normalized:
            normalized.append(p)
    return normalized or ["md"]


class PageMarkerMode(str, Enum):
    ANCHOR = "anchor"
    BADGE = "badge"
    COMMENT = "comment"
    NONE = "none"


class LogLevel(str, Enum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARN = "WARN"
    ERROR = "ERROR"


class RangeSpec(BaseModel):
    raw_input: str
    normalized_pages: List[int] = Field(default_factory=list)


class ConcurrencyConfig(BaseModel):
    cpu_workers: int = Field(default_factory=lambda: min(os.cpu_count() or 1, 4), ge=1)
    llm_concurrency: int = Field(default=3, ge=1, le=10)
    sliding_window_size: int = Field(default=6, ge=1)

    @model_validator(mode="after")
    def validate_invariants(self) -> ConcurrencyConfig:
        if "sliding_window_size" not in self.model_fields_set or self.sliding_window_size < self.llm_concurrency:
            self.sliding_window_size = self.llm_concurrency * 2
        return self


class LlmConfig(BaseModel):
    model_name: str = "gpt-4o"
    api_key: Optional[str] = None
    api_base: Optional[str] = None
    temperature: float = 0.0
    max_tokens: int = 8192
    request_timeout_seconds: float = 120.0
    max_retries: int = 3
    context_window: Optional[int] = None
    instructions: Optional[str] = None
    prompt_file: Optional[str] = None


class CliConfig(BaseModel):
    input_pdf_path: str
    output_path: str
    output_format: OutputFormat = OutputFormat.MD
    output_formats: List[str] = Field(default_factory=lambda: ["md"])
    standalone: bool = True
    embed_assets: bool = False
    split_by: Optional[str] = None
    split_pattern: Optional[str] = None
    assets_dir_path: str = "assets"
    cache_dir_path: str = ".cache"
    pages_spec: Optional[RangeSpec] = None
    page_marker_mode: PageMarkerMode = PageMarkerMode.ANCHOR
    generate_toc: bool = True
    chunk_size: int = Field(default=4, ge=1, le=16)
    adaptive_chunking: bool = True
    no_stitch: bool = False
    dpi: int = Field(default=150, ge=72, le=400)
    auto_bypass: bool = False
    no_cache: bool = False
    verbose: bool = False
    log_level: Optional[LogLevel] = None
    concurrency: ConcurrencyConfig = Field(default_factory=ConcurrencyConfig)
    llm: LlmConfig = Field(default_factory=LlmConfig)
    instructions: Optional[str] = None
    prompt_file: Optional[str] = None

    @model_validator(mode="after")
    def sync_formats(self) -> CliConfig:
        if not self.output_formats or self.output_formats == ["md"]:
            if self.output_format == OutputFormat.BOTH:
                self.output_formats = ["md", "json"]
            elif self.output_format == OutputFormat.JSON:
                self.output_formats = ["json"]
            elif self.output_format in (OutputFormat.HTML, OutputFormat.TYP, OutputFormat.TYPST):
                fmt = "typ" if self.output_format in (OutputFormat.TYP, OutputFormat.TYPST) else self.output_format.value
                self.output_formats = [fmt]
            elif self.output_format == OutputFormat.ALL:
                self.output_formats = ["md", "json", "html", "typ"]
            elif self.output_format == OutputFormat.MD:
                self.output_formats = ["md"]
        return self
