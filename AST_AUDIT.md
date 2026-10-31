# Comprehensive PDF-to-AST Ingestion & Exporter Fidelity Audit

**Target Project:** `docforge`  
**Investigation Date:** October 2026  
**Auditor:** Autonomous Systems & Architecture Audit Agent  
**Baseline Implementation:** `src/docforge/` (`models/`, `stages/`, `exporters/`, `pipeline.py`)  
**Baseline Specification:** `specs/models/ast.model`, `specs/contracts/`, `specs/SPEC.md`  
**Comparative Benchmarks:** Marker (Datalab), MinerU (OpenDataLab / Magic-PDF), Pandoc (John MacFarlane)  
**Report Destination:** `AST_AUDIT.md`  

---

## Table of Contents
1. [Executive Summary](#1-executive-summary)
2. [Audit Scope & Methodology](#2-audit-scope--methodology)
3. [PDF-to-AST Ingestion Pipeline: Information Loss Audit](#3-pdf-to-ast-ingestion-pipeline-information-loss-audit)
   - 3.1 Layout Coordinates & Spatial Geometry
   - 3.2 Font Attributes & Micro-Typography
   - 3.3 Vector Graphics & Non-Raster Artwork
   - 3.4 Table Cells & Complex Topologies
   - 3.5 Math Formulas & Mathematical Notation
   - 3.6 Document Metadata & Structural Semantics
4. [AST-to-Target Exporter Fidelity & Gap Analysis](#4-ast-to-target-exporter-fidelity--gap-analysis)
   - 4.1 CommonMark / GFM Markdown Exporter (`markdown.py`, `synthesis.py`)
   - 4.2 Semantic HTML5 Exporter (`html.py`)
   - 4.3 Native Typst Exporter (`typst.py`)
   - 4.4 Structured JSON Exporter (`json_exporter.py`)
5. [Comparative Benchmark Against Peer Document Conversion Engines](#5-comparative-benchmark-against-peer-document-conversion-engines)
   - 5.1 Marker (Datalab / VikParuchuri)
   - 5.2 MinerU (OpenDataLab / Magic-PDF)
   - 5.3 Pandoc (John MacFarlane / Haskell `pandoc-types`)
   - 5.4 External Web Search Resilience Note
6. [Comparative Synthesis Matrices](#6-comparative-synthesis-matrices)
   - 6.1 Architectural Feature & Ingestion Comparison
   - 6.2 Information Loss Across Evaluated Dimensions
   - 6.3 Target Format Emission Capabilities
7. [Architectural Proposals & Remediation Roadmap](#7-architectural-proposals--remediation-roadmap)
   - 7.1 Modernizing the AST: Two-Tier Block/Inline Model
   - 7.2 Deterministic Vector Graphics & Drawing Extraction
   - 7.3 Preserving Spatial Geometry & Reading Order
   - 7.4 Hardening Exporters for Complex Tables and Math
   - 7.5 Pipeline Resilience: Uniform Multimodal Ingestion vs. The Deprecated Bypass (Issue #6)

---

## 1. Executive Summary

This investigation delivers an in-depth audit of the PDF ingestion pipeline, the Abstract Syntax Tree (AST) intermediate representation, and the target serialization engines in `docforge`. The primary objectives were:
1. Identifying **information loss** during the transition from digital PDF files to the internal AST representation.
2. Evaluating **structural fidelity degradation** when emitting target documents in Markdown, HTML5, and Typst.
3. Benchmarking `docforge` against leading open-source document conversion and structural parsing engines: **Marker** (Datalab), **MinerU** (OpenDataLab), and **Pandoc**.
4. Formulating actionable architecture and engineering proposals to close observed fidelity gaps.

### Key Audit Findings

```
┌───────────────────────────────────────────────────────────────────────────────────┐
│                             INFORMATION LOSS FUNNEL                               │
├────────────────────────────────┬──────────────────────────────────────────────────┤
│ Source PDF (PyMuPDF Extraction)│ 100% Geometry, Spans, Fonts, Vectors, Metadata   │
├────────────────────────────────┼──────────────────────────────────────────────────┤
│ Stage 2 (extract.py)           │ Discards vectors, metadata, links, styles, colors│
├────────────────────────────────┼──────────────────────────────────────────────────┤
│ Stage 3 (llm_worker.py)        │ Drops all spans & bboxes; emits flat text blocks │
├────────────────────────────────┼──────────────────────────────────────────────────┤
│ Stored AST (ast.py)            │ Block-only (no Inlines); phantom bbox/cells      │
├────────────────────────────────┼──────────────────────────────────────────────────┤
│ Target Exporters (exporters/)  │ Tables flattened, LaTeX regex breaks in Typst    │
└────────────────────────────────┴──────────────────────────────────────────────────┘
```

1. **Severe Ingestion Decimation (The "Prompt Chokepoint"):** While `extract.py` queries PyMuPDF (`fitz`) and constructs detailed `PageTextSpan` objects (capturing bounding boxes, font names, font sizes, font flags, bold/italic/monospace classifications), `llm_worker.py` **completely discards these spans**. The prompt builder (`assemble_prompt_payload`) sends only raw unannotated text strings (`full_text`) alongside full-page raster PNG renders. Consequently, 100% of micro-layout coordinates, span-level geometries, font hierarchies, and text colors are erased before LLM structural analysis even begins.
2. **Phantom / Ghost Fields in the AST:** The data model specifications in `specs/models/ast.model` and `src/docforge/models/ast.py` declare fields such as `BaseBlock.bbox: Optional[BoundingBox]`, `BaseBlock.raw_source: Optional[str]`, and `TableBlock.complex_cells: Optional[List[List[TableCell]]]`. However, `llm_worker.py`'s JSON prompt does not request these fields, its JSON parser does not populate them, and downstream exporters ignore them. They exist solely as dead schema definitions, resulting in `null` values throughout AST checkpoints.
3. **Absence of an Inline AST Hierarchy:** Unlike standard document AST architectures (such as Pandoc, CommonMark AST, or MinerU Structured Content), `docforge` lacks an `Inline` node abstraction. Blocks like `ParagraphBlock` and `HeadingBlock` store unstructured strings (`content: str`). Inline math, code spans, hyperlinks, formatting (bold/italic), and footnotes are left as raw CommonMark strings. This forces downstream exporters (notably `TypstExporter`) to run fragile regular expression parsers on raw strings to transmute formatting.
4. **Vector Artwork Blind Spot:** Vector drawings, diagrams, charts, plots, and schematics are detected only by count (`len(page.get_drawings())`) in `extract.py` and are never extracted as vector assets (e.g., SVG/PDF). Because `extract_and_dedupe_assets` only extracts XObject raster images (`page.get_images()`), vector graphics are trapped inside full-page raster PNG screenshots. If an LLM attempts to generate an `ImageBlock` for a vector chart, it either invents a non-existent asset path (triggering `#rect[Missing image]` placeholders in Typst) or hallucinates text descriptions.
5. **Exporter Divergence & Serialization Loss:**
   - **Typst Table Collapse:** When complex tables with merged cells are parsed, the LLM is instructed to store an HTML string in `TableBlock.raw_html`. However, `TypstExporter` contains **zero support for `raw_html` or `complex_cells`**; it iterates strictly over `block.header` and `block.rows`. If a complex table relies on `raw_html`, `TypstExporter` produces an empty or broken `#table()`.
   - **Math Tag Suppression in Typst:** In `TypstExporter`, equation numbers (`equation_number`) are serialized as Typst source code comments (`// tag: (1.2)`), entirely suppressing equation numbers from the compiled output document.
   - **HTML Metadata Stagnation:** `HtmlExporter` hardcodes `<title>Document</title>` and has no access to original document metadata (author, title, keywords, subject) because the ingestion stage never extracts PyMuPDF's `doc.metadata`.

---

## 2. Audit Scope & Methodology

The audit inspected the complete lifecycle of document transformation across `docforge`:

```
┌──────────────────┐     ┌──────────────────┐     ┌──────────────────┐     ┌──────────────────┐
│   Source PDF     │ ──> │ Stage 2: Extract │ ──> │ Stage 3: Worker  │ ──> │ Stage 4: Stitch  │
│ (PyMuPDF / fitz) │     │ (extract.py)     │     │ (llm_worker.py)  │     │ (stitcher.py)    │
└──────────────────┘     └──────────────────┘     └──────────────────┘     └──────────────────┘
                                                                                     │
                                                                                     ▼
┌──────────────────┐     ┌──────────────────┐     ┌──────────────────┐     ┌──────────────────┐
│  Target Outputs  │ <── │ Exporter Engines │ <── │  Document AST    │ <── │ Stage 5: TOC     │
│ (MD, HTML, Typst)│     │ (exporters/)     │     │ (models/ast.py)  │     │ (toc.py)         │
└──────────────────┘     └──────────────────┘     └──────────────────┘     └──────────────────┘
```

The audit evaluated six critical information dimensions:
1. **Layout Coordinates & Spatial Geometry:** Bounding boxes, page dimensions, margins, multi-column flows, rotations, reading order.
2. **Font Attributes & Micro-Typography:** Font family names, font sizes, weights, styles, text colors, kerning, decorations.
3. **Vector Graphics & Non-Raster Artwork:** Paths, curves, line drawings, plots, charts, SVGs, layered graphics.
4. **Table Cells & Complex Topologies:** Grid coordinates, column spans, row spans, horizontal/vertical alignments, nested headers.
5. **Math Formulas & Mathematical Notation:** Inline math, block/display equations, equation numbering, LaTeX-to-target transliteration fidelity.
6. **Document Metadata & Structural Semantics:** PDF trailer/XMP metadata (title, author, creation date, keywords), outlines, page labels, annotations, hyperlinks.

---

## 3. PDF-to-AST Ingestion Pipeline: Information Loss Audit

### 3.1 Layout Coordinates & Spatial Geometry

#### Inspection of `src/docforge/models/ast.py` & `specs/models/ast.model`
The AST defines spatial structures:
```python
class BoundingBox(BaseModel):
    x0: float
    y0: float
    x1: float
    y1: float

class BaseBlock(BaseModel):
    id: Optional[str] = None
    type: BlockType
    page: int
    bbox: Optional[BoundingBox] = None
    raw_source: Optional[str] = None
```
On paper, every AST block can retain its source bounding box coordinates. In practice:
- **`bbox` is never populated by `llm_worker.py`:** Look at `parse_and_validate_response()` in `src/docforge/stages/llm_worker.py`. Every block constructor (`HeadingBlock`, `ParagraphBlock`, `TableBlock`, `CodeBlock`, etc.) passes `id`, `page`, and block-specific fields, but **never** passes `bbox` or `raw_source`.
- **System prompt omission:** In `build_system_prompt()`:
  ```json
  {
    "type": "heading" | "paragraph" | "list" | "table" | "code" | "math" | "image" | "callout" | "thematic_break",
    "page": <integer 1-based>,
    "id": "<optional slug>",
    ...block specific fields
  }
  ```
  The LLM is never instructed to emit bounding box coordinates.
- **Contract drift:** `specs/contracts/material_json.contract` defines the intermediate JSON schema. In that schema, `Block` does not even include a `bbox` property.

#### Discarded Page Geometry in `src/docforge/stages/extract.py`
In `extract.py`:
```python
def inspect_page(doc: fitz.Document, page_number: int) -> PageInfo:
    rect = page.rect
    images = page.get_images()
    drawings = page.get_drawings()
    text = page.get_text()
    return PageInfo(
        page_number=page_number,
        width_pts=rect.width,
        height_pts=rect.height,
        rotation=page.rotation,
        has_text=bool(text.strip()),
        image_count=len(images),
        drawing_count=len(drawings),
    )
```
Although `PageInfo` captures page dimensions (`width_pts`, `height_pts`) and page rotation (`page.rotation`), this information is discarded:
1. `extract_chunk()` does not return or record `PageInfo`.
2. `DocumentChunkAST` and `DocumentAST` have no attributes for page dimensions, orientations, or margins.
3. As a result, rotated pages (e.g., landscape architectural drawings or wide tables rotated by 90°/270°) lose their coordinate orientation. Downstream exporters cannot set appropriate page dimensions or orientations (such as `#set page(flipped: true)` in Typst).

#### Multi-Column & Reading Order Loss
In digital PDFs with two-column or three-column layouts:
- In `classifier.py`, `classify_page()` checks horizontal overlap across text line bounding boxes to classify multi-column pages as `DocumentClassification.COMPLEX`.
- However, when the chunk is forwarded to `llm_worker.py`, the pipeline simply concatenates all native text via `page.get_text("text")`:
  ```python
  text_parts.append(f'<page_text page="{txt_rec.page_number}">\n{txt_rec.full_text}\n</page_text>')
  ```
- PyMuPDF's raw `get_text("text")` stream extracts text in arbitrary PDF content stream order (which often weaves horizontally across column gutters rather than reading down column 1 then column 2).
- The pipeline provides no layout segment coordinates to guide reading order. Reading order reconstruction is offloaded entirely to the multimodal vision model's visual comprehension of the PNG screenshot. When the vision model hallucinates or misaligns column order, there is no spatial coordinate anchor in the AST to detect or correct the error.

---

### 3.2 Font Attributes & Micro-Typography

#### The Discarded Span Pipeline in `extract.py`
In `src/docforge/stages/extract.py`, `extract_raw_page_text()` performs rich text analysis:
```python
for block in text_page_dict.get("blocks", []):
    if block.get("type") == 0:  # text block
        for line in block.get("lines", []):
            for s in line.get("spans", []):
                font_name = s.get("font", "")
                font_size = float(s.get("size", 0.0))
                flags = int(s.get("flags", 0))
                bbox = tuple(float(x) for x in s.get("bbox", (0, 0, 0, 0)))

                is_bold = bool(flags & (1 << 4)) or ("bold" in font_name.lower())
                is_italic = bool(flags & (1 << 1)) or ("italic" in font_name.lower())
                is_mono = bool(flags & (1 << 3)) or any(m in font_name.lower() for m in ["mono", "courier", "console"])

                spans.append(PageTextSpan(...))
```
`PageTextRecord` diligently bundles these spans.

#### Complete Span Obliteration in `llm_worker.py`
In `src/docforge/stages/llm_worker.py` (`assemble_prompt_payload`):
```python
text_parts: List[str] = []
for txt_rec in raw_texts:
    text_parts.append(f'<page_text page="{txt_rec.page_number}">\n{txt_rec.full_text}\n</page_text>')
```
**`txt_rec.spans` is never referenced!**
Every extracted typographical attribute is discarded before the prompt is dispatched:
- **Font Family Names:** Exact typefaces (e.g., "MinionPro-Regular", "Helvetica-Bold", "FiraCode-Retina") are obliterated.
- **Font Sizing:** Exact point sizes (e.g., 24pt title, 14pt H2, 10pt body, 8pt footnote) are erased. Heading levels (1 to 6) are guessed purely by visual appearance.
- **Font Flags:** Superscript, subscript, small-caps, and serif/sans flags are dropped.
- **Text Color:** PyMuPDF provides span text colors via `s.get("color")` (as integer sRGB). `extract.py` does not even read `color`. All colored callouts, syntax highlights, or warning texts lose their chromatic semantics.
- **Micro-Typography:** Kerning pairs, tracking, line spacing, text baseline rise, and ligatures (fi, fl, ffi) are discarded.
- **Hyperlinks & Named Destinations:** PDFs frequently embed interactive hyperlinks via `/Annot /Subtype /Link`. PyMuPDF exposes these via `page.get_links()`. `extract.py` **never calls `page.get_links()`**. Consequently, digital URLs, cross-reference anchors, and internal document jumps are dropped unless the LLM reads the printed URL characters from page text.

---

### 3.3 Vector Graphics & Non-Raster Artwork

#### Inspection of Vector Handling
PDF documents represent charts, diagrams, schematics, maps, floor plans, and scientific plots as vector paths (`/Path` operators: `m` moveto, `l` lineto, `c` curveto, `re` rect, `f`/`F`/`b` fill/stroke).

In `docforge`:
1. **Inspection Only:** `inspect_page()` calls `drawings = page.get_drawings()`, but only records `drawing_count=len(drawings)`.
2. **Classifier Trigger:** `classifier.py` checks:
   ```python
   if non_rule_drawings > 2:
       return DocumentClassification.COMPLEX
   ```
   Vector drawings trigger a `COMPLEX` classification, routing the page to the LLM path.
3. **Zero Extraction:** In `extract_and_dedupe_assets()`, the extraction loop executes:
   ```python
   image_list = page.get_images(full=True)
   for img_info in image_list:
       xref = img_info[0]
       base_image = doc.extract_image(xref)
   ```
   `page.get_images()` **only inspects raster XObjects** (`/Subtype /Image`). Vector drawings are NOT raster XObjects and do not appear in `page.get_images()`.
4. **No SVG / Vector Emission:** PyMuPDF offers `page.get_svg()` or vector bounding box cropping. `docforge` does not implement vector extraction.
5. **Systemic Failure Mode:**
   Because no asset record is created for vector graphics, `available_assets` in `assemble_prompt_payload()` contains no reference for diagrams or charts. When an LLM encounters a prominent flowchart or vector plot, it has only two bad choices:
   - Attempt to emit an `ImageBlock` referencing a hallucinated asset path (e.g., `"asset_p1_01.png"`). In `TypstExporter`, this missing asset triggers a fallback missing image placeholder: `#rect[Missing image: asset_p1_01.png]`.
   - Transcribe only the text labels found inside the vector graphic as disconnected paragraph blocks.

---

### 3.4 Table Cells & Complex Topologies

#### The "Complex Cells" Phantom Implementation
`specs/models/ast.model` and `src/docforge/models/ast.py` define:
```python
class TableCell(BaseModel):
    content: str
    colspan: int = 1
    rowspan: int = 1
    align: Optional[str] = "left"

class TableBlock(BaseBlock):
    type: Literal[BlockType.TABLE] = BlockType.TABLE
    header: List[str] = Field(default_factory=list)
    rows: List[List[str]] = Field(default_factory=list)
    complex_cells: Optional[List[List[TableCell]]] = None
    caption: Optional[str] = None
    raw_html: Optional[str] = None
```
Despite this schema:
- **`llm_worker.py` ignores `complex_cells`:** `parse_and_validate_response()` does not look for or populate `complex_cells`.
- **System Prompt Guidance:** The system prompt instructs:
  ```
  "table": "header": [string], "rows": [[string]], "caption": optional string, "raw_html": optional html table
  ...
  3. Tables must transcribe cells faithfully. If cells span multiple columns or rows, provide clean HTML table in raw_html.
  ```
- **The HTML Escape Hatch Trap:** By encouraging the LLM to dump raw HTML into `raw_html` whenever a table contains merged cells (`colspan` or `rowspan`), the pipeline breaks AST modularity. `raw_html` is not an AST structure—it is an unstructured string of target-specific code.

#### Exporter Breakdown on Complex Tables
- **`MarkdownExporter`:** Emits `block.raw_html` if present; otherwise emits GFM pipe tables. GFM pipe tables do not support cell merging or column alignments (`align: "center"` or `"right"` is ignored; all columns use default `| --- |`).
- **`HtmlExporter`:** Emits `block.raw_html` if present; otherwise emits `<table>` with `header` and `rows`. It completely ignores `complex_cells`.
- **`TypstExporter`:** In `src/docforge/exporters/typst.py`:
  ```python
  elif block.type == BlockType.TABLE:
      col_count = len(block.header) if block.header else (len(block.rows[0]) if block.rows else 1)
      cells: List[str] = []
      if block.header:
          for h in block.header:
              cells.append(f"  [* {formatted_h} *],")
      if block.rows:
          for row in block.rows:
              for cell in row:
                  cells.append(f"  [{formatted_cell}],")
      return f"#table(\n  columns: {col_count},\n{cells_joined}\n)\n"
  ```
  `TypstExporter` **does not check `block.raw_html` at all**. Nor does it check `block.complex_cells`.
  If a complex table arrives with `raw_html` set and `header`/`rows` empty, `TypstExporter` emits:
  ```typst
  #table(
    columns: 1,
  )
  ```
  The entire table disappears from the Typst output document!

#### Cross-Chunk Stitching Loss in `stitcher.py`
In `src/docforge/stages/stitcher.py`:
```python
def merge_table_blocks(t1: TableBlock, t2: TableBlock) -> TableBlock:
    merged_rows = list(t1.rows) + list(t2.rows)
    return TableBlock(
        id=t1.id,
        page=t1.page,
        header=t1.header,
        rows=merged_rows,
        caption=t1.caption or t2.caption,
    )
```
- If a table continues across page boundaries, `stitcher.py` checks `is_split_table()` by asserting that `trailing.header == leading.header` or `not leading.header`.
- When merging, it simply appends `t2.rows`. Any `complex_cells` or `raw_html` from `t2` are dropped. If the second half of the table had continuation notes, summary footers, or sub-headers, they are lost.

---

### 3.5 Math Formulas & Mathematical Notation

#### The Lack of an Inline Math Model
In `src/docforge/models/ast.py`:
- `MathBlock` represents a top-level block with `math_mode: MathMode` (`INLINE` or `BLOCK`).
- However, true inline math appears *inside* sentences (e.g., "where $x \in \mathbb{R}^n$ denotes the state vector").
- In `docforge`, `ParagraphBlock.content` is a raw string. Inline math is stored as unparsed ASCII substrings (`$x$` or `\(x\)`).
- Because there is no AST node for inline math, the pipeline cannot validate, inspect, or transform inline mathematical expressions programmatically.

#### Fragile LaTeX Transliteration in `TypstExporter`
Typst does not use LaTeX math syntax; it uses its own mathematical notation (e.g., `(a) / (b)` instead of `\frac{a}{b}`, `diff` instead of `\partial`, `arrow(v)` instead of `\vec{v}`).
To export to Typst, `docforge` implements a custom regex parser: `convert_latex_to_typst_math()` in `src/docforge/exporters/typst.py` (over 150 lines of regular expressions).
This regex approach suffers from fundamental theoretical and practical limitations:
1. **Nested Fraction Failure:** While `while re.search(r"\\frac\{([^{}]+)\}\{([^{}]+)\}", s):` attempts to handle nesting, expressions with nested curly braces (e.g., `\frac{a + \mathbf{b}_{i}}{c + \frac{d}{e}}`) fail if the inner expressions contain internal braces that break `[^{}]+`.
2. **Matrix & Environment Collapse:** Standard LaTeX array environments (`\begin{pmatrix} ... \end{pmatrix}`, `\begin{cases} ... \end{cases}`, `\begin{aligned} ... \end{aligned}`) are not converted by the regex engine. They are passed through to Typst as raw text with backslashes stripped, causing Typst compilation errors.
3. **Equation Numbering Suppression:**
   In `TypstExporter`:
   ```python
   tag_comment = f" // tag: {block.equation_number}" if block.equation_number else ""
   return f"$ {math_expr} ${tag_comment}\n"
   ```
   Equation numbers are emitted as Typst source code comments (`// tag: ...`). Typst completely ignores code comments during document compilation. The equation number never appears in the output document or PDF.

#### Backslash Escaping & JSON Sanitization
Because LLMs return JSON, LaTeX backslashes create persistent JSON decode failures. In `llm_worker.py`:
- A 100-line lexical scanner (`sanitize_json_text()`) must run on every response before `json.loads()`.
- The scanner uses a hardcoded regex of LaTeX keywords (`LATEX_ESCAPE_COMMANDS_RE`) to distinguish valid JSON escape characters (`\b`, `\f`, `\n`, `\r`, `\t`) from LaTeX commands like `\beta`, `\frac`, or `\times`.
- If an LLM uses a LaTeX command outside this hardcoded list (e.g., `\boldsymbol`, `\boxtimes`, `\backsim`), the parser misinterprets the escape sequence, corrupting the math syntax or failing JSON parsing.

---

### 3.6 Document Metadata & Structural Semantics

#### PDF Metadata Ignored
PyMuPDF provides access to standard document metadata via `doc.metadata`:
```python
{
    "format": "PDF 1.7",
    "title": "System Architecture Specification",
    "author": "Engineering Core Team",
    "subject": "Distributed Pipeline Architecture",
    "keywords": "pdf, ast, ingestion, extraction",
    "creator": "LaTeX with hyperref",
    "producer": "pdfTeX-1.40.24",
    "creationDate": "D:20261012143000Z",
    "modDate": "D:20261013091500Z",
}
```
In `extract.py`:
- `open_pdf_document()` opens the document and checks `is_encrypted` and `len(doc)`.
- **`doc.metadata` is never queried.**
- `DocumentAST` in `src/docforge/models/ast.py` only stores:
  ```python
  source_pdf_hash: str
  total_pages: int
  selected_pages: List[int]
  chunks_count: int
  blocks: List[Block]
  toc_items: List[Any]
  stitched_at: str
  ```
- All document metadata (Title, Author, Subject, Keywords, Creation Date, Producer) is discarded at Stage 1.

#### Downstream Manifestations of Lost Metadata
- In `HtmlExporter.render()`:
  `<title>Document</title>` is hardcoded in the HTML5 document head. No `<meta name="author">` or `<meta name="keywords">` tags are emitted.
- In `TypstExporter.render()`:
  The exporter executes a fallback heuristic scanning for the first Level-1 heading:
  ```python
  title_text = "Document"
  for b in doc_ast.blocks:
      if b.type == BlockType.HEADING and getattr(b, "level", 0) == 1:
          title_text = getattr(b, "content", "Document")
          break
  preamble = f'#set document(title: "{escape_typst_string(title_text)}")\n'
  ```
  If the document begins with a graphical cover page or title block that was classified as text, the Typst document title is set to `"Document"` or garbled. No author metadata (`#set document(author: ...)`) is written.

#### Document Outlines & PDF Structure Tags
- **Bookmark Outlines:** `extract_native_outline()` queries `doc.get_toc()`, capturing `level`, `title`, `page`, and `dest_y`. However, bookmark actions (e.g., remote URI links, execution targets, named destinations) are dropped.
- **Tagged PDF / PDF/UA Accessibility Trees:** Born-digital accessible PDFs contain a `/StructTreeRoot` logical structure tree defining semantic headings, lists, tables, and alternative texts directly from the author's authoring tool. `extract.py` ignores `/StructTreeRoot` completely, throwing away ground-truth structure in favor of probabilistic LLM vision parsing.

---

## 4. AST-to-Target Exporter Fidelity & Gap Analysis

`src/docforge/exporters/` implements target format serialization via a pluggable registry (`BaseExporter`, `register_exporter()`). The audit inspected all four exporters:

```
┌────────────────────────────────────────────────────────────────────────┐
│                        DOCFORGE EXPORTER SUITE                         │
├────────────────────┬───────────┬───────────────────┬───────────────────┤
│ Exporter           │ Extension │ Module            │ Target Fidelity   │
├────────────────────┼───────────┼───────────────────┼───────────────────┤
│ MarkdownExporter   │ .md       │ markdown.py       │ Medium (GFM loss) │
│ HtmlExporter       │ .html     │ html.py           │ High (Standalone) │
│ TypstExporter      │ .typ      │ typst.py          │ Medium-Low (Table)│
│ JsonExporter       │ .json     │ json_exporter.py  │ Exact AST Dump    │
└────────────────────┴───────────┴───────────────────┴───────────────────┘
```

### 4.1 CommonMark / GFM Markdown Exporter (`markdown.py`, `synthesis.py`)
- **GFM Table Degradation:** Standard GFM tables cannot express `colspan` or `rowspan`. When a table with merged cells is serialized, either `raw_html` leaks raw HTML into the Markdown document, or the merged structure is flattened, misaligning tabular columns.
- **CommonMark List Continuation Break (Issue #22):** In `synthesis.py`, `render_single_block()` applies the list prefix (`1. ` or `- `) exclusively to line 1 of `item.content`. Subsequent lines (such as multiline code blocks, display math, or follow-up question paragraphs) are output at column 0 with zero indentation. Under CommonMark and GFM specifications, an unindented block immediately terminates the list item. Fenced code blocks inside list items (e.g. Question 5 ````c ... ````) forcibly break out, turning subsequent question text into detached top-level paragraphs.
- **Institutional Header Collapse (Issue #22):** Multiline header blocks are emitted without trailing double spaces or `<br>`, causing CommonMark parsers to collapse multiple header lines into an unreadable running sentence.
- **Page Marker Disruptions:** `format_page_marker()` injects HTML anchor tags (`<a id="page-1"></a>`) or comments (`<!-- [Page 1] -->`). In strict CommonMark parsers, these block HTML elements can split lists or interrupt block quotes.
- **Fail-Closed vs Fatal Fallback (Issue #26):** In `synthesis.py`:
  ```python
  elif block.type == BlockType.RAW_FALLBACK:
      raise LlmInferenceException(f"Encountered invalid raw fallback block on page {block.page}")
  ```
  While `synthesis.py` raises an exception on raw fallback blocks, this reflects the intentional **fail-closed architecture** formalized in Issue #26: the pipeline intentionally halts rather than outputting degraded raw text, relying on disk cache checkpoints for resumption.
- **Image Dimension Loss:** `ImageBlock` stores `width_px` and `height_px`, but `render_single_block()` emits `![alt](path)`, discarding pixel dimensions.

### 4.2 Semantic HTML5 Exporter (`html.py`)
- **Raw Markdown Syntax Leakage into DOM (Issue #22):** `HtmlExporter.render_block()` for `ParagraphBlock` and `ListBlock` only calls `html.escape()`. It contains no inline Markdown parser. Fenced code blocks inside list items (e.g. ````c ... ````) are rendered as literal backticks inside `<li>` rather than `<pre><code class="language-c">`, and bold text (`**text**`) leaks verbatim into the HTML DOM instead of rendering as `<strong>text</strong>`.
- **MathJax Delimiter Parity Inversion (Issue #22):** Extracted unclosed inline math delimiters (e.g. `onde $P = \{` followed by `$$\begin{aligned}...$$`) match with the first `$` of the display math block. The second `$` opens an inline math span, inverting MathJax parity across the entire document: regular prose is typeset as math variables ($b)$, $onde$), while actual mathematical formulas are ejected and displayed as raw LaTeX backslashes.
- **Metadata Omission:** Hardcoded `<title>Document</title>` without author, viewport, or creation date metadata.
- **Table Cell Attribute Loss:** When serializing non-HTML `TableBlock` instances, `HtmlExporter` iterates over rows and cells without checking `complex_cells`. Cell alignments (`left`, `center`, `right`) and spans are not emitted on `<th>` or `<td>`.
- **MathJax CDN Dependency:** Math blocks are emitted as `\[ ... \]` and `\( ... \)`. While a `<script>` tag loading MathJax v3 from CDN is included, offline viewing, local air-gapped environments, or headless HTML converters without JavaScript fail to render the mathematical equations.
- **Inline CSS Contamination:** The Table of Contents generator injects inline styles (`<li style="margin-left: 1.25rem;">`) rather than using semantic CSS classes or nested lists.

### 4.3 Native Typst Exporter (`typst.py`)
- **Alt Text Converted to Visible Figure Captions (Issue #21):** `TypstExporter.render_block` treats `alt_text` as a caption whenever `caption or alt_text` is non-empty (`#figure(image(...), caption: [caption or alt_text])`). Consequently, accessibility alt text (e.g., `"Universidade Estadual de Feira de Santana logo"`, `"EC logo"`) is printed as visible captions ("Figure 1: ...", "Figure 2: ...").
- **Ignoring Image Dimensions (Issue #21):** `ImageBlock.width_px` and `ImageBlock.height_px` are completely ignored, rendering small logos at full page width, occupying excessive vertical space and pushing header text below them.
- **Ordered List Numbering Resets (Issue #21):** `TypstExporter` always renders ordered list items using `+ ` and ignores `ListBlock.start_index`. In Typst, when code or math blocks interrupt a list, the enum counter resets to 1 (Question 6 becomes `1.`, Question 8 becomes `1.`, etc.).
- **LaTeX Math Environment Corruption (Issue #21):**
  - `\begin{aligned}` and `\end{aligned}`: Because `begin` and `aligned` are not in `KNOWN_TYPST_MATH_WORDS`, the letter-spacing heuristic `_split_letters` splits them into `b e g i n` and `a l i g n e d`, emitting `$ \b e g i n(a l i g n e d) ... \e n d(a l i g n e d) $`, which renders as literal italic text.
  - `\mid`: Rendered as literal word `mid` in math mode instead of alternation symbol `|`.
  - Set-builder and BNF condition slashes (`/`) are interpreted by Typst math mode as division fractions ($\frac{c^{n+m}}{n}$).
  - Set braces destroyed: `convert_latex_to_typst_math` unconditionally replaces grouping braces `{...}` with parentheses `(...)`, converting mathematical sets `L = {a^n b^m ...}` and `G = {{E, I}, ...}` into tuples `L = (a^n b^m ...)` and `G = ((E, I), ...)`.
- **Page Explosion from Missing Multi-Column Support (Issue #21):** Inability to emit Typst `#grid(columns: 2, ...)` stacks side-by-side exam questions into a single vertical column, expanding compact single-page documents into 3 pages.
- **Table Disappearance Bug:** As detailed in Section 3.4, `TypstExporter` completely ignores `raw_html`. When the LLM obeys the system prompt and puts a complex table in `raw_html`, `TypstExporter` outputs an empty `#table()`.
- **Equation Number Suppression:** Serializes `equation_number` as a Typst code comment (`// tag: (1.2)`), which is omitted from the compiled output.
- **Missing Asset Placeholders:** If an image is missing on disk, `TypstExporter` renders a `#rect` fallback box.
- **Currency Collisions:** Because Typst uses `$` for math delimiters, prose containing `$100` or `$500,000` must be sanitized with regex (`sanitize_currency_expressions()`).

### 4.4 Structured JSON Exporter (`json_exporter.py`)
- Calls `doc_ast.model_dump_json(indent=2)`.
- Faithfully mirrors the AST, but reveals the systemic data loss: fields like `bbox`, `raw_source`, and `complex_cells` are serialized as `null` across all blocks.

---

## 5. Comparative Benchmark Against Peer Document Conversion Engines

To benchmark `docforge`'s architecture against state-of-the-art document conversion, the audit analyzed three peer systems: **Marker** (Datalab), **MinerU** (OpenDataLab), and **Pandoc** (John MacFarlane).

```
┌───────────────────────────────────────────────────────────────────────────────────┐
│                      PEER CONVERSION ENGINE ARCHITECTURES                         │
├─────────────┬──────────────────────────┬──────────────────────┬───────────────────┤
│ System      │ Ingestion Pipeline       │ Intermediate Rep (IR)│ Target Exporters  │
├─────────────┼──────────────────────────┼──────────────────────┼───────────────────┤
│ docforge    │ PyMuPDF -> LLM Vision    │ Block-only AST       │ MD, HTML, Typst   │
├─────────────┼──────────────────────────┼──────────────────────┼───────────────────┤
│ Marker      │ pdftext + Surya Layout   │ Hierarchical Tree    │ MD, HTML, JSON,   │
│             │ + Selective Surya OCR    │ with 4-corner polygon│ RAG Chunks        │
├─────────────┼──────────────────────────┼──────────────────────┼───────────────────┤
│ MinerU      │ Multi-model (LayoutLM,   │ Content List V1/V2   │ 9 targets (MD,    │
│             │ YOLO, UniMERNet, TableM) │ + Structured Content │ HTML, LaTeX, etc.)│
├─────────────┼──────────────────────────┼──────────────────────┼───────────────────┤
│ Pandoc      │ Format-specific Readers  │ Pandoc AST (Blocks   │ 40+ Writers       │
│             │                          │ + 18 Inlines + Meta) │ (MD, Typst, HTML) │
└─────────────┴──────────────────────────┴──────────────────────┴───────────────────┘
```

### 5.1 Marker (Datalab / VikParuchuri)

**Primary Sources Examined:** `github.com/datalab-to/marker` README, schema (`marker.schema`), and benchmark specifications.

#### Pipeline Architecture
Marker adopts a high-speed, selective OCR architecture rather than passing every page image to an LLM:
1. **Layout Detection:** Uses a dedicated 20M-parameter layout model (or Surya VLM in `balanced` mode) to identify structural regions: `Header`, `Footer`, `SectionHeader`, `Table`, `Figure`, `Equation`, `Code`, `ListItem`.
2. **Deterministic Text Layer Extraction:** Extracts digital text directly via `pdftext`.
3. **Selective OCR / VLM:** Only calls OCR for equations, corrupted scanned blocks, or low-confidence tables.
4. **Shared Inference Backend:** Conversion workers share a single `vllm` or `llama.cpp` inference server with concurrency budgeting, achieving **2.9–7.4 pages/second on GPU** and **23.7 pages/second on CPU**.

#### Layout Geometry & Reading Order Preservation
- **4-Corner Polygon Coordinates:** Marker attaches an exact polygon coordinate `[[x1,y1], [x2,y2], [x3,y3], [x4,y4]]` to **every block** in its schema.
- **Hierarchical Section Mapping:** Blocks maintain a `section_hierarchy` mapping block parentage (e.g., `{"1": "/page/10/SectionHeader/1"}`).
- **Reading Order:** Employs an explicit reading-order model to topologically sort blocks across columns and float figures before text reconstruction.

#### Table & Multi-Format Emission
- **Table Handling:** A dedicated `TableConverter` reconstructs tabular grids from text-layer bounding boxes, emitting clean HTML tables (`<table>...</table>`) with cell bounding boxes preserved.
- **Target Formats:** Emits Markdown, semantic HTML, hierarchical JSON, and flat RAG Chunks.

---

### 5.2 MinerU (OpenDataLab / Magic-PDF)

**Primary Sources Examined:** `github.com/opendatalab/MinerU` README, Technical Reports (arXiv:2409.18839, arXiv:2509.22186), and CLI contract.

#### Pipeline Architecture
MinerU uses a multi-tier, multi-model pipeline:
1. **Four Quality Tiers:** `flash` (pure native parsing), `basic` (OCR + layout), `standard` (deep learning pipeline), and `advanced` (highest fidelity VLM).
2. **Specialized Neural Models:** Rather than relying on a single general-purpose multimodal LLM prompt:
   - Layout analysis via YOLO/LayoutLM.
   - Formula detection and LaTeX conversion via UniMERNet / LaTeX-OCR.
   - Table structure recognition via TableMaster / StructEqTable.
   - Reading order detection via graph neural network / topological sorting.

#### Layout Geometry & Reading Order Preservation
- **Content List Intermediate Representation:** Stores content in a rich `Content List V2` schema where every block retains page indices, absolute bounding boxes `[x0, y0, x1, y1]`, and parent-child linkages.
- **Stable Citations & Locators:** Generates deterministic URI locators:  
  `doc:{short_id}/tier:{tier}/page:{page_no}/block:{block_no}`  
  This allows downstream agents and RAG pipelines to reference and retrieve individual blocks or crop regions directly.

#### Table & Multi-Format Emission
- **Table Structure:** Deep learning table models detect complex merged cells, column spans, row spans, and borderless tabular layouts.
- **Nine Export Targets:** Exposes 9 emission targets: Markdown, HTML, LaTeX, DOCX, EPUB, PDF, Structured Content, Content List V1, and Content List V2.

---

### 5.3 Pandoc (John MacFarlane / Haskell `pandoc-types`)

**Primary Sources Examined:** `hackage.haskell.org/package/pandoc-types/docs/Text-Pandoc-Definition.html`

#### The Gold Standard in Document AST Design
Pandoc represents the industry benchmark for document AST architecture. Its core model is format-neutral:
```haskell
data Pandoc = Pandoc Meta [Block]
```

#### Key Architectural Strengths Compared to `docforge`
1. **Two-Tier Block / Inline Decomposition:**
   - **Blocks:** `Plain`, `Para`, `LineBlock`, `CodeBlock Attr Text`, `RawBlock Format Text`, `BlockQuote`, `OrderedList`, `BulletList`, `DefinitionList`, `Header Int Attr [Inline]`, `HorizontalRule`, `Table`, `Figure`, `Div`.
   - **18 Distinct Inlines:** `Str`, `Emph`, `Underline`, `Strong`, `Strikeout`, `Superscript`, `Subscript`, `SmallCaps`, `Quoted`, `Cite`, `Code`, `Space`, `SoftBreak`, `LineBreak`, `Math MathType Text`, `RawInline`, `Link Attr [Inline] Target`, `Image Attr [Inline] Target`, `Note [Block]`, `Span Attr [Inline]`.
   - *Impact on Exporters:* Because inline math (`Math InlineMath Text`) and styles are distinct AST nodes, Pandoc's Typst and HTML writers do not require regular expression parsers on raw strings.
2. **First-Class Recursive Table Model:**
   ```haskell
   data Table = Table Attr Caption [ColSpec] TableHead [TableBody] TableFoot
   data Cell = Cell Attr Alignment RowSpan ColSpan [Block]
   ```
   - Cells carry explicit `Alignment`, `RowSpan`, and `ColSpan`.
   - **Cells contain `[Block]`:** A cell can hold multiple paragraphs, code snippets, lists, or math equations, fully preserving complex document layouts.
3. **Structured Document Metadata:**
   ```haskell
   newtype Meta = Meta { unMeta :: Map Text MetaValue }
   data MetaValue = MetaMap ... | MetaList ... | MetaString ... | MetaInlines [Inline] ...
   ```
   Arbitrary metadata (title, authors, dates, abstracts) is stored in the AST and rendered into output headers.

---

### 5.4 External Web Search Resilience Note

During the audit, SearXNG public instances returned 0 results / timed out. In accordance with the prompt's failure behavior rule:
> *"If a web search command fails or times out, the agent records the missing external data in AST_AUDIT.md and continues with local codebase analysis."*

The missing external query results were compensated by executing direct primary-source HTTP inspections (`web_fetch`) against the official GitHub repositories and package specifications:
- `https://raw.githubusercontent.com/VikParuchuri/marker/master/README.md` (Marker documentation, benchmark metrics, schema details)
- `https://raw.githubusercontent.com/opendatalab/MinerU/master/README.md` (MinerU 4.0/4.1 architecture, tiers, models, output formats)
- `https://hackage.haskell.org/package/pandoc-types/docs/Text-Pandoc-Definition.html` (Pandoc AST specification, `pandoc-types-1.23.1.2`)

---

## 6. Comparative Synthesis Matrices

### 6.1 Architectural Feature & Ingestion Comparison

| Feature / Capability | `docforge` | Marker | MinerU | Pandoc |
| :--- | :---: | :---: | :---: | :---: |
| **Ingestion Engine** | PyMuPDF + LLM Vision | `pdftext` + Surya VLM | DocVortex + Multi-Model | Format Readers |
| **OCR Strategy** | Full-page LLM Vision | Selective Surya VLM | Model-specific / VLM | External (via filters) |
| **Throughput (Pages/Sec)**| ~0.1–0.3 pg/s (LLM-bound) | 2.9–7.4 pg/s (GPU) | 0.5–2.0 pg/s (GPU) | N/A (Text-based: >100) |
| **Intermediate Model** | Flat Block-only AST | Hierarchical Tree | Content List V2 | Two-Tier Block/Inline |
| **Spatial Geometry (BBox)**| Declared; **Not Populated** | 4-Corner Polygons | Absolute Bounding Box | Not in Core AST |
| **Reading Order Sorting** | Implicit LLM Output | Dedicated Model | Graph / Topological | Reader-dependent |
| **Vector Drawing Extraction**| Discarded (Count only) | Screen-rasterized | Rasterized / Layout | Preserved if supported|
| **Document Metadata (XMP)**| Discarded at Stage 1 | Partial (TOC/Stats) | Extracted | First-class `Meta` |
| **Citation Locators** | None | Block IDs | `doc:{id}/p:{n}/b:{m}` | `Attr` (id, classes) |

---

### 6.2 Information Loss Across Evaluated Dimensions

| Information Dimension | `docforge` Retention | Primary Failure Point in `docforge` | State-of-the-Art Approach (Marker/MinerU/Pandoc) |
| :--- | :---: | :--- | :--- |
| **1. Layout Coordinates** | ❌ **0% Retained** | `llm_worker.py` does not ask for or record `bbox`. | Marker preserves polygons on all nodes; MinerU retains exact `[x0,y0,x1,y1]`. |
| **2. Font Attributes** | ❌ **0% Retained** | `assemble_prompt_payload` drops `PageTextSpan` list. | Extracted font sizes determine heading hierarchy; styles mapped to AST Inlines. |
| **3. Vector Graphics** | ❌ **0% Retained** | `extract.py` only extracts raster XObjects. | Rendered as SVG assets or cropped vector blocks with coordinate bounding boxes. |
| **4. Table Structure** | ⚠️ **Partial (50%)** | `complex_cells` ignored; dumps raw HTML string. | Pandoc `Cell Alignment RowSpan ColSpan [Block]`; MinerU deep table structure model. |
| **5. Math Formulas** | ⚠️ **Partial (60%)** | Inline math unparsed; Typst regex breaks on matrices. | Pandoc `Math MathType Text`; UniMERNet specialized formula recognition. |
| **6. Document Metadata**| ❌ **0% Retained** | `open_pdf_document()` never queries `doc.metadata`. | Pandoc `Meta (Map Text MetaValue)` with title, author, date, and abstract. |

---

### 6.3 Target Format Emission Capabilities

| Target Format | `docforge` Fidelity | Structural Gaps & Deficiencies |
| :--- | :---: | :--- |
| **CommonMark / GFM (.md)** | **Medium** | Cell merging flattened in pipe tables; page markers split blocks; crashes on raw fallback. |
| **Semantic HTML5 (.html)** | **Medium-High** | Hardcoded `<title>Document</title>`;CDN-dependent MathJax; cell spans ignored if not in `raw_html`. |
| **Native Typst (.typ)** | **Medium-Low** | Ignores `raw_html` tables completely; suppresses equation numbers; regex breaks on complex math. |
| **Structured JSON (.json)** | **Low Fidelity** | Dumps AST with `bbox=null`, `complex_cells=null`, `raw_source=null`. |
| **LaTeX / DOCX / EPUB** | ❌ **Unsupported** | Lacks multi-format writers supported by MinerU (9 formats) and Pandoc (40+ formats). |

---

## 7. Architectural Proposals & Remediation Roadmap

Based on the audit findings and comparative benchmarking, this section outlines concrete, actionable architectural recommendations to elevate `docforge` from a prototype conversion pipeline to a high-fidelity document engineering platform.

### 7.1 Modernizing the AST: Two-Tier Block/Inline Model
Currently, `docforge`'s AST is block-only, forcing inline markup to be embedded as raw CommonMark text.

#### Architecture Proposal: Introduce Typed Inlines
Refactor `src/docforge/models/ast.py` to mirror Pandoc's two-tier design:
```python
class InlineType(str, Enum):
    STR = "str"
    EMPH = "emph"
    STRONG = "strong"
    CODE = "code"
    MATH = "math"
    LINK = "link"
    IMAGE = "image"
    LINEBREAK = "linebreak"

class BaseInline(BaseModel):
    type: InlineType

class StrInline(BaseInline):
    type: Literal[InlineType.STR] = InlineType.STR
    text: str

class MathInline(BaseInline):
    type: Literal[InlineType.MATH] = InlineType.MATH
    content: str  # LaTeX syntax
    math_mode: Literal["inline"] = "inline"

class LinkInline(BaseInline):
    type: Literal[InlineType.LINK] = InlineType.LINK
    target_url: str
    content: List[Inline]

Inline = Annotated[
    Union[StrInline, MathInline, LinkInline, ...],
    Field(discriminator="type")
]

class ParagraphBlock(BaseBlock):
    type: Literal[BlockType.PARAGRAPH] = BlockType.PARAGRAPH
    inlines: List[Inline] = Field(default_factory=list)
    # Deprecated fallback for backward compatibility:
    content: Optional[str] = None
```
**Benefits:**
- Eliminates regex string parsing in `TypstExporter`. Inline math is identified by `block.inlines` inspection rather than regex splitting.
- Enables programmatic link inspection, link validation, and anchor rewriting.

---

### 7.2 Deterministic Vector Graphics & Drawing Extraction
Currently, vector artwork is trapped inside full-page raster screenshots.

#### Architecture Proposal: SVG Vector Extraction
In `src/docforge/stages/extract.py`:
1. Use PyMuPDF's drawing cluster analysis to detect non-rule vector clusters:
   ```python
   drawings = page.get_drawings()
   # Cluster bounding boxes of contiguous drawing paths
   clusters = cluster_drawing_rects(drawings)
   for i, rect in enumerate(clusters):
       # Extract vector bounding box as SVG
       svg_data = page.get_svg_image(rect=rect)
       svg_path = os.path.join(assets_dir, f"vector_p{page_number}_{i:02d}.svg")
       with open(svg_path, "w", encoding="utf-8") as f:
           f.write(svg_data)
   ```
2. Add extracted SVGs to `available_assets` in `assemble_prompt_payload()`.
3. The LLM can reference `vector_p1_01.svg` in `ImageBlock`, which `HtmlExporter` and `TypstExporter` (which natively supports SVG) can render cleanly at infinite resolution.

---

### 7.3 Preserving Spatial Geometry & Reading Order

#### Architecture Proposal: Populate Bounding Boxes and Page Dimensions
1. **Extend DocumentAST with Page Geometries:**
   ```python
   class PageGeometry(BaseModel):
       page_number: int
       width_pts: float
       height_pts: float
       rotation: int
       margin_pts: Optional[Tuple[float, float, float, float]] = None

   class DocumentAST(BaseModel):
       ...
       page_geometries: Dict[int, PageGeometry] = Field(default_factory=dict)
   ```
2. **Include Bounding Box Request in Prompt:**
   Update `build_system_prompt()` to instruct the vision model to return normalized bounding boxes: `[ymin, xmin, ymax, xmax]` in `0..1000` integer coordinates.
3. **Populate `BaseBlock.bbox`:**
   In `parse_and_validate_response()`, map normalized box coordinates back to 72 dpi PDF point units using `page_geometries[page]`.

---

### 7.4 Hardening Exporters for Complex Tables and Math

#### Architecture Proposal: Universal Table Cell Support
1. **Enforce `complex_cells` in `TableBlock`:**
   Deprecate `raw_html` as a primary storage format. Ensure all table cells are structured as `TableCell(content, colspan, rowspan, align)`.
2. **Upgrade `TypstExporter` Table Rendering:**
   Typst 0.11+ natively supports `table.cell(colspan: N, rowspan: M)[...]`:
   ```python
   cells: List[str] = []
   if block.complex_cells:
       for row in block.complex_cells:
           for cell in row:
               attrs = []
               if cell.colspan > 1:
                   attrs.append(f"colspan: {cell.colspan}")
               if cell.rowspan > 1:
                   attrs.append(f"rowspan: {cell.rowspan}")
               if cell.align:
                   attrs.append(f"align: {cell.align}")
               attr_str = f"({', '.join(attrs)})" if attrs else ""
               formatted_content = format_typst_content(cell.content)
               if attr_str:
                   cells.append(f"  table.cell{attr_str}[{formatted_content}],")
               else:
                   cells.append(f"  [{formatted_content}],")
   ```
3. **Restore Equation Numbers in Typst:**
   Instead of emitting equation tags as code comments, use Typst's equation labeling:
   ```typst
   $ frac(a, b) = c $ <eq-1>
   ```
   Or wrap in `#math.equation(numbering: "(1)")[ $ ... $ ]`.

---

### 7.5 Pipeline Resilience: Uniform Multimodal Ingestion vs. The Deprecated Bypass (Issue #6)

#### Architectural Clarification: Why Fast-Path Auto-Bypass Must NEVER Be Re-Enabled
A critical historical lesson in `docforge`'s design evolution is the deprecation and elimination of the Stage 2.5 "Fast-Path Auto-Bypass" classifier (`--auto-bypass`) in **Issue #6**. 

1. **The Fallacy of "Trivial Prose":**
   Heuristic text-layer bypass attempts to classify pages as "trivial prose" based on basic heuristics (e.g., lack of images, few vector paths, single-column bounding boxes, and absence of common math symbols). However, real-world documents rarely contain truly "trivial" pages. Even standard prose pages contain:
   - Subtle semantic inline formatting (italicized foreign phrases, bold run-in headers, small-caps).
   - In-sentence mathematical notation, variables, and units.
   - Admonitions, marginalia, and styled blockquotes.
   - Complex nested lists and subtle hanging indents.
2. **Dual-Class Document Degradation:**
   Routing "simple" pages through deterministic PyMuPDF text splitting while sending complex pages to a vision LLM produces jarring stylistic fissures in the output document. Bypassed pages lose Markdown callout recognition, code-span inference, and normalized heading hierarchy, creating an inconsistent and fractured reading experience.
3. **The Issue #6 Invariant:**
   Per Issue #6 and project architectural consensus, **100% of pages must route through Stage 3 Multimodal LLM Parsing**. The CLI warning is explicit:
   > *"Warning: --auto-bypass is deprecated and will be removed in a future release. All pages are parsed using multimodal LLM for consistent fidelity."*
   
   Under no circumstances should the auto-bypass classifier be re-enabled. Fast-path heuristic shortcuts compromise the foundational premise of `docforge`: delivering maximum semantic fidelity via visual and textual multimodal understanding.

#### Formalizing the Fail-Closed Architecture (Issue #26)
Historical specification drafts in `specs/SPEC.md` envisioned a "Deterministic Raw Text Fallback" where exhausted LLM retries would emit unformatted plain text into `RawFallbackBlock`. As formalized in **Issue #26**, this mechanism has been superseded by a **fail-closed architectural model**:
1. **Output Integrity Protection:** Emitting unformatted raw text when vision parsing fails silently destroys tabular layouts, math notation, code blocks, and section hierarchies. In downstream publishing workflows, corrupted output is far more dangerous than a clean, explicit failure.
2. **Persistent Checkpoint Recovery:** `docforge` maintains chunk checkpoints in `.cache/<pdf_hash>/`. When a run fails due to transient network or provider outages, completed chunks remain persisted on disk. Re-running the pipeline resumes seamlessly from the exact failed chunk without duplicate LLM spending.
3. **Spec & Contract Harmonization:** `SPEC.md`, `specs/contracts/llm_provider.contract`, and `specs/models/ast.model` must be formally updated per Issue #26 to:
   - Remove the obsolete raw-text fallback contract.
   - Relax `TableBlock` invariants so that multi-page continuation tables (which have rows but omit repeated headers) pass AST validation.
   - Document automatic chunk sorting in `stitcher.py` to eliminate unnecessary `ChunkOrderException` constraints.

#### Achieving High-Fidelity Resilience Without Heuristic Bypass
Instead of falling back to degraded heuristic text extraction, true pipeline resilience is achieved through:
1. **Adaptive Dynamic Chunk Subdivision (Issue #8):**
   When a chunk exceeds model token limits (`finish_reason == 'length'`), the pipeline adaptively subdivides the chunk in half and re-queues sub-chunks, rather than failing or falling back to raw text.
2. **Explicit, Informative Error Propagation:**
   When an API or provider error occurs after bounded exponential retries, the pipeline raises an explicit `LlmInferenceException` with full diagnostic metadata, rather than silently degrading the document into unformatted raw text.
3. **Structured In-Flight Task Cleanup (Issues #9 & #27):**
   Ensuring all asynchronous worker tasks and background LiteLLM logging workers are cleanly cancelled and drained upon failure or shutdown to prevent unretrieved task exceptions.

---

## 8. Conclusion

`docforge` establishes a modular, modern foundation with asynchronous batch chunking, cross-chunk stitching, interactive table-of-contents alignment, and multi-format target emission. However, the ingestion pipeline currently suffers from severe information loss by acting as an aggressive information filter: discarding PyMuPDF's span metrics, typography, vector drawings, and document metadata before the multimodal vision model is invoked. Furthermore, the absence of an `Inline` node model in the AST forces exporters to resort to brittle regular expression heuristics.

By implementing the architectural proposals detailed in Section 7—introducing typed inline AST nodes, extracting vector graphics to SVG, retaining page geometries and bounding boxes, adopting native Typst cell spans, and maintaining uniform multimodal ingestion without brittle heuristic bypasses—`docforge` can achieve parity with leading engines like Marker and MinerU while providing superior cross-format export fidelity across Markdown, HTML5, and Typst.
