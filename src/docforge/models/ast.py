"""Document AST Models conforming to specs/models/ast.model."""

from __future__ import annotations

from enum import Enum
from typing import Annotated, Any, List, Literal, Optional, Tuple, Union
from pydantic import BaseModel, Field, field_validator, model_validator


class BlockType(str, Enum):
    HEADING = "heading"
    PARAGRAPH = "paragraph"
    LIST = "list"
    TABLE = "table"
    CODE = "code"
    MATH = "math"
    IMAGE = "image"
    CALLOUT = "callout"
    THEMATIC_BREAK = "thematic_break"
    RAW_FALLBACK = "raw_fallback"
    GRID = "grid"


class MathMode(str, Enum):
    INLINE = "inline"
    BLOCK = "block"


class CalloutType(str, Enum):
    NOTE = "NOTE"
    TIP = "TIP"
    IMPORTANT = "IMPORTANT"
    WARNING = "WARNING"
    CAUTION = "CAUTION"

    def __str__(self) -> str:
        return self.value


CALLOUT_SYNONYMS: dict[str, CalloutType] = {
    "NOTE": CalloutType.NOTE,
    "INFO": CalloutType.NOTE,
    "INFORMATION": CalloutType.NOTE,
    "SUMMARY": CalloutType.NOTE,
    "TIP": CalloutType.TIP,
    "HINT": CalloutType.TIP,
    "IMPORTANT": CalloutType.IMPORTANT,
    "NOTICE": CalloutType.IMPORTANT,
    "WARNING": CalloutType.WARNING,
    "WARN": CalloutType.WARNING,
    "ALERT": CalloutType.WARNING,
    "DANGER": CalloutType.WARNING,
    "CAUTION": CalloutType.CAUTION,
}


def normalize_callout_type(val: Any) -> CalloutType:
    if isinstance(val, CalloutType):
        return val
    if isinstance(val, str):
        normalized = val.strip().upper()
        if normalized in CALLOUT_SYNONYMS:
            return CALLOUT_SYNONYMS[normalized]
        try:
            return CalloutType(normalized)
        except ValueError:
            return CalloutType.NOTE
    return CalloutType.NOTE


class BoundingBox(BaseModel):
    x0: float
    y0: float
    x1: float
    y1: float

    @model_validator(mode="after")
    def validate_invariants(self) -> BoundingBox:
        if self.x0 < 0 or self.y0 < 0:
            raise ValueError("Bounding box coordinates must be non-negative")
        if self.x0 > self.x1 or self.y0 > self.y1:
            raise ValueError("Invalid bounding box: x0 <= x1 and y0 <= y1 required")
        return self


class BaseBlock(BaseModel):
    id: Optional[str] = None
    type: BlockType
    page: int
    bbox: Optional[BoundingBox] = None
    raw_source: Optional[str] = None


class InlineType(str, Enum):
    STR = "str"
    EMPH = "emph"
    STRONG = "strong"
    CODE = "code"
    MATH = "math"
    LINK = "link"
    LINEBREAK = "linebreak"


class BaseInline(BaseModel):
    type: InlineType


class StrInline(BaseInline):
    type: Literal[InlineType.STR] = InlineType.STR
    text: str


class EmphInline(BaseInline):
    type: Literal[InlineType.EMPH] = InlineType.EMPH
    text: str


class StrongInline(BaseInline):
    type: Literal[InlineType.STRONG] = InlineType.STRONG
    text: str


class CodeInline(BaseInline):
    type: Literal[InlineType.CODE] = InlineType.CODE
    code: str


class MathInline(BaseInline):
    type: Literal[InlineType.MATH] = InlineType.MATH
    content: str
    math_mode: Literal["inline"] = "inline"


class LinkInline(BaseInline):
    type: Literal[InlineType.LINK] = InlineType.LINK
    target_url: str
    text: str


class LinebreakInline(BaseInline):
    type: Literal[InlineType.LINEBREAK] = InlineType.LINEBREAK


Inline = Annotated[
    Union[
        StrInline,
        EmphInline,
        StrongInline,
        CodeInline,
        MathInline,
        LinkInline,
        LinebreakInline,
    ],
    Field(discriminator="type"),
]


def inlines_to_markdown(inlines: List[Any]) -> str:
    """Serialize a sequence of Inline nodes back to markdown syntax."""
    parts: List[str] = []
    for inl in inlines:
        if isinstance(inl, StrInline):
            parts.append(inl.text)
        elif isinstance(inl, StrongInline):
            parts.append(f"**{inl.text}**")
        elif isinstance(inl, EmphInline):
            parts.append(f"*{inl.text}*")
        elif isinstance(inl, CodeInline):
            parts.append(f"`{inl.code}`")
        elif isinstance(inl, MathInline):
            parts.append(f"${inl.content}$")
        elif isinstance(inl, LinkInline):
            parts.append(f"[{inl.text}]({inl.target_url})")
        elif isinstance(inl, LinebreakInline):
            parts.append("\n")
        elif isinstance(inl, dict):
            itype = inl.get("type")
            if itype == "strong":
                parts.append(f"**{inl.get('text', '')}**")
            elif itype == "emph":
                parts.append(f"*{inl.get('text', '')}*")
            elif itype == "code":
                parts.append(f"`{inl.get('code', '')}`")
            elif itype == "math":
                parts.append(f"${inl.get('content', '')}$")
            elif itype == "link":
                parts.append(f"[{inl.get('text', '')}]({inl.get('target_url', '')})")
            elif itype == "linebreak":
                parts.append("\n")
            else:
                parts.append(inl.get("text", ""))
    return "".join(parts)


class HeadingBlock(BaseBlock):
    type: Literal[BlockType.HEADING] = BlockType.HEADING
    level: int = Field(ge=1, le=6)
    content: str = Field(default="")
    slug: str = Field(default="")
    inlines: List[Inline] = Field(default_factory=list)

    @model_validator(mode="after")
    def populate_heading_fields(self) -> HeadingBlock:
        if not self.content and self.inlines:
            self.content = inlines_to_markdown(self.inlines)
        if not self.slug and self.content:
            import re

            self.slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", self.content.lower()).strip("-")
        if not self.content and not self.inlines:
            raise ValueError("HeadingBlock requires non-empty content or inlines")
        return self


class ParagraphBlock(BaseBlock):
    type: Literal[BlockType.PARAGRAPH] = BlockType.PARAGRAPH
    content: str = Field(default="")
    is_continuation: bool = False
    inlines: List[Inline] = Field(default_factory=list)

    @model_validator(mode="after")
    def populate_paragraph_fields(self) -> ParagraphBlock:
        if not self.content and self.inlines:
            self.content = inlines_to_markdown(self.inlines)
        return self


class ListItem(BaseModel):
    content: str = ""
    inlines: List[Inline] = Field(default_factory=list)
    blocks: List[Any] = Field(default_factory=list)
    sub_items: List[ListItem] = Field(default_factory=list)

    @model_validator(mode="after")
    def populate_list_item_fields(self) -> ListItem:
        if not self.content:
            parts: List[str] = []
            if self.inlines:
                parts.append(inlines_to_markdown(self.inlines))
            if self.blocks:
                for b in self.blocks:
                    if hasattr(b, "content"):
                        if getattr(b, "type", None) == BlockType.CODE:
                            lang = getattr(b, "language", "") or ""
                            parts.append(f"```{lang}\n{b.content.rstrip()}\n```")
                        elif getattr(b, "type", None) == BlockType.MATH:
                            parts.append(f"$${b.content.strip()}$$")
                        else:
                            parts.append(str(b.content))
            if parts:
                self.content = "\n\n".join(parts)
        return self


class ListBlock(BaseBlock):
    type: Literal[BlockType.LIST] = BlockType.LIST
    ordered: bool = False
    start_index: Optional[int] = 1
    items: List[ListItem] = Field(min_length=1)


class TableCell(BaseModel):
    content: str = ""
    inlines: List[Inline] = Field(default_factory=list)
    colspan: int = 1
    rowspan: int = 1
    align: Optional[str] = "left"

    @model_validator(mode="after")
    def populate_table_cell_fields(self) -> TableCell:
        if not self.content and self.inlines:
            self.content = inlines_to_markdown(self.inlines)
        return self


class TableBlock(BaseBlock):
    type: Literal[BlockType.TABLE] = BlockType.TABLE
    header: List[str] = Field(default_factory=list)
    rows: List[List[str]] = Field(default_factory=list)
    complex_cells: Optional[List[List[TableCell]]] = None
    caption: Optional[str] = None
    raw_html: Optional[str] = None

    @model_validator(mode="after")
    def validate_content(self) -> TableBlock:
        if not self.header and not (self.complex_cells and len(self.complex_cells) > 0) and not self.rows and not self.raw_html:
            raise ValueError("TableBlock must have either header, rows, complex_cells, or raw_html")
        return self


class CodeBlock(BaseBlock):
    type: Literal[BlockType.CODE] = BlockType.CODE
    content: str
    language: Optional[str] = ""
    caption: Optional[str] = None


class MathBlock(BaseBlock):
    type: Literal[BlockType.MATH] = BlockType.MATH
    content: str
    math_mode: MathMode = MathMode.BLOCK
    equation_number: Optional[str] = None


class ImageBlock(BaseBlock):
    type: Literal[BlockType.IMAGE] = BlockType.IMAGE
    asset_path: str = Field(min_length=1)
    alt_text: str = ""
    caption: Optional[str] = None
    width_px: Optional[int] = None
    height_px: Optional[int] = None
    sha256: Optional[str] = None


class CalloutBlock(BaseBlock):
    type: Literal[BlockType.CALLOUT] = BlockType.CALLOUT
    callout_type: CalloutType = CalloutType.NOTE
    title: Optional[str] = None
    content: str

    @field_validator("callout_type", mode="before")
    @classmethod
    def validate_callout_type(cls, v: Any) -> CalloutType:
        return normalize_callout_type(v)


class ThematicBreakBlock(BaseBlock):
    type: Literal[BlockType.THEMATIC_BREAK] = BlockType.THEMATIC_BREAK


class RawFallbackBlock(BaseBlock):
    type: Literal[BlockType.RAW_FALLBACK] = BlockType.RAW_FALLBACK
    content: str
    warning_message: str = "Page rendered via deterministic raw-text fallback"


class GridBlock(BaseBlock):
    type: Literal[BlockType.GRID] = BlockType.GRID
    columns: int = 2
    cells: List[List[Any]] = Field(default_factory=list)
    caption: Optional[str] = None


Block = Annotated[
    Union[
        HeadingBlock,
        ParagraphBlock,
        ListBlock,
        TableBlock,
        CodeBlock,
        MathBlock,
        ImageBlock,
        CalloutBlock,
        ThematicBreakBlock,
        RawFallbackBlock,
        GridBlock,
    ],
    Field(discriminator="type"),
]

ListItem.model_rebuild()
GridBlock.model_rebuild()


class DocumentChunkAST(BaseModel):
    chunk_index: int = Field(ge=0)
    page_range: Tuple[int, int]
    bypass_used: bool = False
    fallback_used: bool = False
    llm_model: Optional[str] = None
    blocks: List[Block] = Field(default_factory=list)
    created_at: str

    @model_validator(mode="after")
    def validate_page_range(self) -> DocumentChunkAST:
        if self.page_range[0] < 1 or self.page_range[1] < self.page_range[0]:
            raise ValueError(f"Invalid page_range: {self.page_range}. start >= 1 and end >= start required")
        return self


class DocumentAST(BaseModel):
    source_pdf_hash: str
    total_pages: int
    selected_pages: List[int] = Field(min_length=1)
    chunks_count: int = Field(ge=1)
    blocks: List[Block] = Field(default_factory=list)
    toc_items: List[Any] = Field(default_factory=list)
    stitched_at: str
