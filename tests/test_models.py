import pytest
from pydantic import ValidationError
from docforge.models import (
    BlockType,
    BoundingBox,
    HeadingBlock,
    ParagraphBlock,
    TableBlock,
    DocumentChunkAST,
    DocumentAST,
    RangeSpec,
    ConcurrencyConfig,
    CliConfig,
    CacheManifest,
    ChunkCacheEntry,
    CalloutBlock,
    CalloutType,
    InlineType,
    StrInline,
    EmphInline,
    StrongInline,
    CodeInline,
    MathInline,
    LinkInline,
    LinebreakInline,
    GridBlock,
    ListItem,
    TableCell,
    CodeBlock,
)


def test_bounding_box_validation():
    bbox = BoundingBox(x0=10.0, y0=20.0, x1=50.0, y1=60.0)
    assert bbox.x0 == 10.0
    assert bbox.x1 == 50.0

    with pytest.raises(ValidationError):
        BoundingBox(x0=50.0, y0=20.0, x1=10.0, y1=60.0)

    with pytest.raises(ValidationError):
        BoundingBox(x0=-1.0, y0=0.0, x1=10.0, y1=10.0)


def test_heading_block():
    hb = HeadingBlock(page=1, level=2, content="Introduction", slug="introduction")
    assert hb.type == BlockType.HEADING
    assert hb.level == 2

    with pytest.raises(ValidationError):
        HeadingBlock(page=1, level=7, content="Invalid", slug="invalid")


def test_document_chunk_ast():
    chunk = DocumentChunkAST(
        chunk_index=0,
        page_range=(1, 4),
        created_at="2026-10-12T00:00:00Z",
        blocks=[
            HeadingBlock(page=1, level=1, content="Title", slug="title"),
            ParagraphBlock(page=1, content="Hello world"),
        ],
    )
    assert chunk.chunk_index == 0
    assert len(chunk.blocks) == 2

    with pytest.raises(ValidationError):
        DocumentChunkAST(chunk_index=-1, page_range=(1, 4), created_at="2026-10-12T00:00:00Z")

    with pytest.raises(ValidationError):
        DocumentChunkAST(chunk_index=0, page_range=(5, 2), created_at="2026-10-12T00:00:00Z")


def test_concurrency_config_invariants():
    cfg = ConcurrencyConfig(cpu_workers=4, llm_concurrency=3, sliding_window_size=2)
    assert cfg.sliding_window_size == 6  # auto-adjusted to llm_concurrency * 2


def test_callout_block_normalization_and_fallback():
    # Direct enum assignment
    b = CalloutBlock(page=1, callout_type=CalloutType.TIP, content="Use units")
    assert b.callout_type == CalloutType.TIP

    # Exact uppercase strings
    assert CalloutBlock(page=1, callout_type="NOTE", content="c").callout_type == CalloutType.NOTE
    assert CalloutBlock(page=1, callout_type="IMPORTANT", content="c").callout_type == CalloutType.IMPORTANT
    assert CalloutBlock(page=1, callout_type="WARNING", content="c").callout_type == CalloutType.WARNING
    assert CalloutBlock(page=1, callout_type="CAUTION", content="c").callout_type == CalloutType.CAUTION

    # Lowercase and whitespace stripping
    assert CalloutBlock(page=1, callout_type="note", content="c").callout_type == CalloutType.NOTE
    assert CalloutBlock(page=1, callout_type=" tip  ", content="c").callout_type == CalloutType.TIP
    assert CalloutBlock(page=1, callout_type="warning", content="c").callout_type == CalloutType.WARNING

    # Synonym mapping
    assert CalloutBlock(page=1, callout_type="info", content="c").callout_type == CalloutType.NOTE
    assert CalloutBlock(page=1, callout_type="INFORMATION", content="c").callout_type == CalloutType.NOTE
    assert CalloutBlock(page=1, callout_type="summary", content="c").callout_type == CalloutType.NOTE
    assert CalloutBlock(page=1, callout_type="hint", content="c").callout_type == CalloutType.TIP
    assert CalloutBlock(page=1, callout_type="notice", content="c").callout_type == CalloutType.IMPORTANT
    assert CalloutBlock(page=1, callout_type="alert", content="c").callout_type == CalloutType.WARNING
    assert CalloutBlock(page=1, callout_type="danger", content="c").callout_type == CalloutType.WARNING
    assert CalloutBlock(page=1, callout_type="warn", content="c").callout_type == CalloutType.WARNING

    # Arbitrary domain-specific strings fallback gracefully to NOTE without raising ValidationError
    assert CalloutBlock(page=1, callout_type="strategy", content="c").callout_type == CalloutType.NOTE
    assert CalloutBlock(page=1, callout_type="key concept", content="c").callout_type == CalloutType.NOTE
    assert CalloutBlock(page=1, callout_type="bio application", content="c").callout_type == CalloutType.NOTE
    assert CalloutBlock(page=1, callout_type="", content="c").callout_type == CalloutType.NOTE
    assert CalloutBlock(page=1, callout_type=None, content="c").callout_type == CalloutType.NOTE
    assert CalloutBlock(page=1, content="c").callout_type == CalloutType.NOTE


def test_typed_inlines_validation_and_synthesis():
    """Verify Issue #28: Typed Inline hierarchy model validation and synthesis."""
    inlines = [
        StrInline(text="Heading with "),
        StrongInline(text="bold"),
        StrInline(text=" and "),
        MathInline(content=r"\sqrt{x}"),
        LinkInline(text="documentation", target_url="https://example.org"),
    ]
    h = HeadingBlock(page=1, level=1, inlines=inlines)
    assert "Heading with **bold** and $\\sqrt{x}$[documentation](https://example.org)" in h.content
    assert h.slug.startswith("heading-with-bold")

    p = ParagraphBlock(
        page=1,
        inlines=[
            StrInline(text="Some "),
            EmphInline(text="italic"),
            StrInline(text=" and "),
            CodeInline(code="x = 42"),
            LinebreakInline(),
            StrInline(text="next line"),
        ],
    )
    assert p.content == "Some *italic* and `x = 42`\nnext line"
    assert len(p.inlines) == 6
    assert p.inlines[1].type == InlineType.EMPH
    assert p.inlines[3].type == InlineType.CODE


def test_grid_block_and_structured_list_item_and_table_cell():
    """Verify GridBlock, ListItem child blocks, and TableCell inlines."""
    # 1. ListItem with child blocks and inlines
    item = ListItem(
        inlines=[StrInline(text="Question 5 preamble:")],
        blocks=[
            CodeBlock(page=1, language="c", content='for (int i = 0; i < 10; i++) printf("%d", i);'),
            ParagraphBlock(page=1, content="Output question."),
        ],
    )
    assert "Question 5 preamble:" in item.content
    assert "```c" in item.content
    assert "Output question." in item.content
    assert len(item.blocks) == 2

    # 2. TableCell with inlines
    cell = TableCell(
        inlines=[MathInline(content=r"\theta_0"), StrInline(text=" parameter")],
        colspan=2,
    )
    assert cell.content == r"$\theta_0$ parameter"
    assert cell.colspan == 2

    # 3. GridBlock
    grid = GridBlock(
        page=1,
        columns=2,
        cells=[
            [ParagraphBlock(page=1, content="Col A")],
            [ParagraphBlock(page=1, content="Col B")],
        ],
        caption="Side-by-side Layout",
    )
    assert grid.type == BlockType.GRID
    assert grid.columns == 2
    assert len(grid.cells) == 2
    assert grid.caption == "Side-by-side Layout"



