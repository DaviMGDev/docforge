"""Stage 3: Bounded Multimodal LLM Structural Parsing & Worker Pool.

Conforms to specs/contracts/llm_provider.contract, specs/algorithms/multimodal_worker_pool.pseudo,
and specs/contracts/material_json.contract.
"""

from __future__ import annotations

import asyncio
import base64
from datetime import datetime, timezone
import json
import os
import random
import re
import time
from typing import Any, Callable, Dict, List, Optional
import litellm
litellm.telemetry = False
litellm.turn_off_message_logging = True

from docforge.exceptions import LlmInferenceException, LlmTruncationException, MissingApiKeyException
from docforge.logging import get_logger
from docforge.models.ast import (
    Block,
    CalloutBlock,
    CalloutType,
    CALLOUT_SYNONYMS,
    normalize_callout_type,
    CodeBlock,
    CodeInline,
    DocumentChunkAST,
    EmphInline,
    HeadingBlock,
    ImageBlock,
    Inline,
    LinebreakInline,
    LinkInline,
    ListBlock,
    ListItem,
    MathBlock,
    MathInline,
    ParagraphBlock,
    StrInline,
    StrongInline,
    TableBlock,
    TableCell,
    ThematicBreakBlock,
    GridBlock,
)
from docforge.models.cli_options import LlmConfig
from docforge.models.pipeline import AssetRecord, PageImageRecord, PageTextRecord

logger = get_logger("llm_worker")


def normalize_model_name(model_name: str) -> str:
    """Ensure Ollama models have proper provider prefix for LiteLLM."""
    if not model_name:
        return "ollama/gemma4:cloud"
    known_prefixes = (
        "ollama/", "ollama_chat/", "openai/", "anthropic/", "gemini/",
        "groq/", "mistral/", "bedrock/", "azure/", "openrouter/"
    )
    if any(model_name.startswith(p) for p in known_prefixes):
        return model_name

    # If model is gemma, llama, or contains colon tag like gemma4:cloud -> route to ollama
    if ":" in model_name or any(k in model_name.lower() for k in ["gemma", "llama", "qwen", "mistral", "deepseek", "phi"]):
        return f"ollama/{model_name}"

    return model_name


def validate_api_key_for_model(config: LlmConfig) -> None:
    """Validate required API key presence before executing pipeline."""
    model = config.model_name.lower()
    if config.api_key:
        return

    # Ollama models do not require an API key by default
    if model.startswith("ollama") or "gemma" in model or "llama" in model:
        return

    # Check common provider environment variables
    if "gpt" in model or "o1" in model or "o3" in model or "openai" in model:
        if not os.environ.get("OPENAI_API_KEY"):
            raise MissingApiKeyException(f"Error: OPENAI_API_KEY is required for model '{config.model_name}'")
    elif "claude" in model or "anthropic" in model:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise MissingApiKeyException(f"Error: ANTHROPIC_API_KEY is required for model '{config.model_name}'")
    elif "gemini" in model:
        if not os.environ.get("GEMINI_API_KEY") and not os.environ.get("GOOGLE_API_KEY"):
            raise MissingApiKeyException(f"Error: GEMINI_API_KEY is required for model '{config.model_name}'")


INLINE_TOKEN_REGEX = re.compile(
    r"(\$(?P<math>[^\$]+)\$)"
    r"|(\[(?P<link_text>[^\]]+)\]\((?P<link_url>[^)]+)\))"
    r"|(\*\*(?P<strong>[^*]+)\*\*)"
    r"|(\*(?P<emph>[^*]+)\*)"
    r"|(`(?P<code>[^`]+)`)"
    r"|(?P<linebreak>\n)"
)


def parse_inline_dict(d: dict) -> Optional[Inline]:
    """Convert a dictionary to a typed Inline model."""
    if not isinstance(d, dict):
        return StrInline(text=str(d))
    itype = str(d.get("type", "str")).lower()
    if itype == "math":
        return MathInline(content=str(d.get("content", "")))
    elif itype == "code":
        return CodeInline(code=str(d.get("code", d.get("text", ""))))
    elif itype == "strong":
        return StrongInline(text=str(d.get("text", "")))
    elif itype == "emph":
        return EmphInline(text=str(d.get("text", "")))
    elif itype == "link":
        return LinkInline(
            text=str(d.get("text", "")),
            target_url=str(d.get("target_url", d.get("url", ""))),
        )
    elif itype == "linebreak":
        return LinebreakInline()
    else:
        return StrInline(text=str(d.get("text", "")))


def parse_markdown_inlines(text: str) -> List[Inline]:
    """Parse inline formatting in raw CommonMark string into typed Inline AST nodes."""
    if not text:
        return []
    inlines: List[Inline] = []
    last_idx = 0
    for match in INLINE_TOKEN_REGEX.finditer(text):
        start, end = match.span()
        if start > last_idx:
            inlines.append(StrInline(text=text[last_idx:start]))
        m_dict = match.groupdict()
        if m_dict.get("math"):
            inlines.append(MathInline(content=m_dict["math"]))
        elif m_dict.get("link_text"):
            inlines.append(LinkInline(text=m_dict["link_text"], target_url=m_dict["link_url"]))
        elif m_dict.get("strong"):
            inlines.append(StrongInline(text=m_dict["strong"]))
        elif m_dict.get("emph"):
            inlines.append(EmphInline(text=m_dict["emph"]))
        elif m_dict.get("code"):
            inlines.append(CodeInline(code=m_dict["code"]))
        elif m_dict.get("linebreak"):
            inlines.append(LinebreakInline())
        last_idx = end
    if last_idx < len(text):
        inlines.append(StrInline(text=text[last_idx:]))
    return inlines


def resolve_inlines(raw_inlines: Any, raw_content: str) -> List[Inline]:
    """Resolve inlines from explicit JSON inlines list or fallback markdown parsing."""
    if raw_inlines and isinstance(raw_inlines, list):
        parsed = []
        for itm in raw_inlines:
            inl = parse_inline_dict(itm)
            if inl:
                parsed.append(inl)
        return parsed
    if raw_content:
        return parse_markdown_inlines(raw_content)
    return []


def build_system_prompt(custom_instructions: Optional[str] = None) -> str:
    """Construct system prompt enforcing structured JSON and CommonMark rules."""
    base_prompt = """You are a high-fidelity document structure parser.
Analyze the provided PDF page images and native ground truth text.
Output a single JSON object conforming to this schema:
{
  "blocks": [
    {
      "type": "heading" | "paragraph" | "list" | "table" | "code" | "math" | "image" | "callout" | "thematic_break",
      "page": <integer 1-based>,
      "id": "<optional slug>",
      ...block specific fields
    }
  ]
}

Block-specific field definitions:
- "heading": "level" (1-6), "content" (string), "slug" (kebab-case anchor), "inlines": optional [inline]
- "paragraph": "content" (CommonMark text), "inlines": optional [inline]
- "list": "ordered" (true/false), "items": [{"content": string, "inlines": optional [inline], "blocks": optional [block]}]
- "table": "header": [string], "rows": [[string]], "caption": optional string, "complex_cells": optional [[cell]], "raw_html": optional html table
- "grid": "columns" (integer e.g. 2), "cells": [[block, ...], [block, ...]] (for multi-column layouts, side-by-side questions or parallel grammars)
- "code": "content" (string), "language" (string), "caption": optional string
- "math": "content" (LaTeX syntax without $), "math_mode": "inline" | "block"
- "image": "asset_path" (must match available assets), "alt_text" (string), "caption": optional string
- "callout": "callout_type" ("NOTE" | "TIP" | "IMPORTANT" | "WARNING" | "CAUTION"), "content" (string)
- "thematic_break": (no extra fields)

Inline structure for "inlines":
[{"type": "str", "text": "..."} | {"type": "math", "content": "..."} | {"type": "code", "code": "..."} | {"type": "strong", "text": "..."} | {"type": "emph", "text": "..."} | {"type": "link", "text": "...", "target_url": "..."} | {"type": "linebreak"}]

IMPORTANT:
1. Formulas must be transcribed into clean standard LaTeX.
2. Code blocks must infer correct language tag and preserve indentation.
3. Tables must transcribe cells faithfully. If cells span multiple columns or rows, provide clean HTML table in raw_html.
4. Images must reference matching paths from the provided asset manifest.
5. Return ONLY raw JSON without markdown code fences.
"""
    if custom_instructions and custom_instructions.strip():
        return f"{base_prompt}\n\nADDITIONAL USER TRANSCRIPTION INSTRUCTIONS:\n{custom_instructions.strip()}\n"
    return base_prompt


def assemble_prompt_payload(
    page_numbers: List[int],
    page_images: List[PageImageRecord],
    raw_texts: List[PageTextRecord],
    available_assets: List[AssetRecord],
    custom_instructions: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Assemble multimodal messages list containing images and ground-truth text."""
    system_prompt = build_system_prompt(custom_instructions=custom_instructions)

    user_content: List[Dict[str, Any]] = []

    # Add images
    for img_rec in page_images:
        if os.path.exists(img_rec.image_path):
            with open(img_rec.image_path, "rb") as f:
                b64 = base64.b64encode(f.read()).decode("utf-8")
            user_content.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/png;base64,{b64}"},
            })

    # Add ground-truth text & asset manifests
    text_parts: List[str] = []
    for txt_rec in raw_texts:
        text_parts.append(f"<page_text page=\"{txt_rec.page_number}\">\n{txt_rec.full_text}\n</page_text>")

    for p in page_numbers:
        p_assets = [a for a in available_assets if a.page_number == p]
        if p_assets:
            manifest_json = json.dumps([{"path": a.file_path, "width": a.width_px, "height": a.height_px} for a in p_assets])
            text_parts.append(f"<available_assets page=\"{p}\">\n{manifest_json}\n</available_assets>")

    user_content.append({
        "type": "text",
        "text": "\n\n".join(text_parts),
    })

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_content},
    ]


LATEX_ESCAPE_COMMANDS_RE = re.compile(
    r"^(?:frac|flat|forall|beta|bar|binom|begin|bf|bm|bmod|bot|box|bullet|bold|boldsymbol|bmatrix|brace|brack|breve|big|Big|bigg|Bigg|bgroup|"
    r"times|theta|tau|tan|tanh|text|textbf|textit|textsf|texttt|tilde|top|to|triangle|triangleq|therefore|tag|tiny|tr|thicksim|thickapprox|"
    r"nabla|nu|neq|ne|not|neg|notin|natural|ni|nexists|normalsize|"
    r"rho|right|rangle|rm|root|rfloor|rceil|rightarrow|Rightarrow|restriction)\b"
)


def sanitize_json_text(raw_text: str) -> str:
    """Sanitize and repair common LLM JSON syntax issues (unescaped LaTeX backslashes, trailing commas).
    
    Robustly handles mixed escaping where some backslashes are already escaped (\\\\vec)
    while others are unescaped (\\vec), preventing corruption of double backslashes into
    invalid triple backslashes.
    """
    result = []
    i = 0
    n = len(raw_text)
    in_string = False

    while i < n:
        c = raw_text[i]

        if not in_string:
            if c == '"':
                in_string = True
            result.append(c)
            i += 1
            continue

        # Inside a JSON string
        if c == '"':
            in_string = False
            result.append(c)
            i += 1
            continue

        if c != '\\':
            result.append(c)
            i += 1
            continue

        # Count consecutive backslashes
        slash_start = i
        while i < n and raw_text[i] == '\\':
            i += 1
        slash_count = i - slash_start

        next_char = raw_text[i] if i < n else ''

        even_pairs = slash_count // 2
        has_unpaired = (slash_count % 2 == 1)

        result.append('\\\\' * even_pairs)

        if has_unpaired:
            is_valid_escape = False
            if next_char in ('"', '\\', '/', 'n', 'r'):
                rest = raw_text[i:i + 15]
                if LATEX_ESCAPE_COMMANDS_RE.match(rest):
                    is_valid_escape = False
                else:
                    is_valid_escape = True
            elif next_char in ('b', 'f', 't'):
                rest = raw_text[i:i + 15]
                if LATEX_ESCAPE_COMMANDS_RE.match(rest):
                    is_valid_escape = False
                else:
                    is_valid_escape = True
            elif next_char == 'u':
                hex_part = raw_text[i + 1:i + 5]
                if len(hex_part) == 4 and all(ch in '0123456789abcdefABCDEF' for ch in hex_part):
                    is_valid_escape = True
                else:
                    is_valid_escape = False

            if is_valid_escape:
                result.append('\\')
                if next_char == '"':
                    # Escaped quote inside string: consume it so it doesn't close string
                    result.append('"')
                    i += 1
            else:
                result.append('\\\\')

    s = ''.join(result)
    # Strip trailing commas before closing braces/brackets
    s = re.sub(r",\s*([\]}])", r"\1", s)
    return s


def repair_json_structure(cleaned: str) -> Optional[dict]:
    """Attempt structural repairs on malformed JSON like unclosed arrays or objects."""
    stripped = cleaned.rstrip()
    for suffix in [
        "}",
        "]}",
        "\"}]}",
        "\"}}",
        "}]}",
        "\"]}]}",
    ]:
        try:
            return json.loads(sanitize_json_text(stripped + suffix), strict=False)
        except json.JSONDecodeError:
            continue
    return None


def parse_and_validate_response(
    raw_response: str,
    chunk_index: int,
    page_numbers: List[int],
    model_name: str,
) -> DocumentChunkAST:
    """Parse JSON string and construct validated DocumentChunkAST."""
    cleaned = raw_response.strip()
    if cleaned.startswith("```json"):
        cleaned = cleaned[7:]
    elif cleaned.startswith("```"):
        cleaned = cleaned[3:]
    if cleaned.endswith("```"):
        cleaned = cleaned[:-3]
    cleaned = cleaned.strip()

    # Attempt regex cleanup of invalid LaTeX escapes and trailing commas if json fails
    try:
        data = json.loads(cleaned, strict=False)
    except json.JSONDecodeError:
        cleaned_repaired = sanitize_json_text(cleaned)
        try:
            data = json.loads(cleaned_repaired, strict=False)
        except json.JSONDecodeError:
            data = repair_json_structure(cleaned)
            if data is None:
                raise

def _parse_block(b: Dict[str, Any], chunk_index: int, default_page: int, i: Any) -> Optional[Block]:
    """Parse a single block dictionary into a typed Block model."""
    if not isinstance(b, dict):
        return None
    b_type = b.get("type")
    page = b.get("page", default_page)
    b_id = b.get("id") or f"blk_c{chunk_index}_p{page}_{i}"

    if b_type == "heading":
        raw_content = str(b.get("content", ""))
        inlines = resolve_inlines(b.get("inlines"), raw_content)
        slug = b.get("slug") or re.sub(r"[^\w\s-]", "", raw_content).lower().replace(" ", "-")
        return HeadingBlock(
            id=b_id,
            page=page,
            level=max(1, min(6, int(b.get("level", 1)))),
            content=raw_content,
            slug=slug or f"heading-{i}",
            inlines=inlines,
        )
    elif b_type == "paragraph":
        raw_content = str(b.get("content", ""))
        inlines = resolve_inlines(b.get("inlines"), raw_content)
        return ParagraphBlock(
            id=b_id,
            page=page,
            content=raw_content,
            is_continuation=bool(b.get("is_continuation", False)),
            inlines=inlines,
        )
    elif b_type == "list":
        items = []
        for j, it in enumerate(b.get("items", [])):
            if isinstance(it, dict):
                raw_c = str(it.get("content", ""))
                it_inlines = resolve_inlines(it.get("inlines"), raw_c)
                it_blocks = []
                for k, cb in enumerate(it.get("blocks", [])):
                    parsed_cb = _parse_block(cb, chunk_index, page, f"{i}_{j}_{k}")
                    if parsed_cb:
                        it_blocks.append(parsed_cb)
                sub_items = [
                    ListItem(content=str(s.get("content", ""))) if isinstance(s, dict) else ListItem(content=str(s))
                    for s in it.get("sub_items", [])
                ]
                items.append(
                    ListItem(
                        content=raw_c,
                        inlines=it_inlines,
                        blocks=it_blocks,
                        sub_items=sub_items,
                    )
                )
            else:
                raw_s = str(it)
                it_inlines = resolve_inlines(None, raw_s)
                items.append(ListItem(content=raw_s, inlines=it_inlines))
        if not items:
            items = [ListItem(content="")]
        return ListBlock(
            id=b_id,
            page=page,
            ordered=bool(b.get("ordered", False)),
            start_index=b.get("start_index", 1),
            items=items,
        )
    elif b_type == "table":
        raw_complex = b.get("complex_cells")
        parsed_complex = None
        if raw_complex and isinstance(raw_complex, list):
            parsed_complex = []
            for row_data in raw_complex:
                if isinstance(row_data, list):
                    row_cells = []
                    for cell_data in row_data:
                        if isinstance(cell_data, dict):
                            c_content = str(cell_data.get("content", ""))
                            c_inlines = resolve_inlines(cell_data.get("inlines"), c_content)
                            row_cells.append(
                                TableCell(
                                    content=c_content,
                                    inlines=c_inlines,
                                    colspan=int(cell_data.get("colspan", 1)) if str(cell_data.get("colspan", "1")).isdigit() else 1,
                                    rowspan=int(cell_data.get("rowspan", 1)) if str(cell_data.get("rowspan", "1")).isdigit() else 1,
                                    align=cell_data.get("align", "left"),
                                )
                            )
                        elif isinstance(cell_data, str):
                            row_cells.append(TableCell(content=cell_data, inlines=resolve_inlines(None, cell_data)))
                    parsed_complex.append(row_cells)

        return TableBlock(
            id=b_id,
            page=page,
            header=b.get("header", []),
            rows=b.get("rows", []),
            complex_cells=parsed_complex,
            caption=b.get("caption"),
            raw_html=b.get("raw_html"),
        )
    elif b_type == "code":
        return CodeBlock(
            id=b_id,
            page=page,
            content=str(b.get("content", "")),
            language=str(b.get("language", "")),
            caption=b.get("caption"),
        )
    elif b_type == "math":
        mmode = b.get("math_mode", "block")
        if mmode == "display" or mmode not in ("inline", "block"):
            mmode = "block"
        return MathBlock(
            id=b_id,
            page=page,
            content=str(b.get("content", "")),
            math_mode=mmode,
            equation_number=b.get("equation_number"),
        )
    elif b_type == "image":
        return ImageBlock(
            id=b_id,
            page=page,
            asset_path=str(b.get("asset_path", "assets/image.png")),
            alt_text=str(b.get("alt_text", "")),
            caption=b.get("caption"),
            width_px=b.get("width_px"),
            height_px=b.get("height_px"),
        )
    elif b_type == "callout":
        raw_callout_type = b.get("callout_type")
        title = b.get("title")
        if isinstance(raw_callout_type, str) and raw_callout_type.strip():
            raw_stripped = raw_callout_type.strip()
            callout_type = normalize_callout_type(raw_stripped)
            if not title and raw_stripped.upper() not in CALLOUT_SYNONYMS:
                title = raw_stripped
        else:
            callout_type = CalloutType.NOTE

        return CalloutBlock(
            id=b_id,
            page=page,
            callout_type=callout_type,
            title=title,
            content=str(b.get("content", "") or ""),
        )
    elif b_type == "thematic_break":
        return ThematicBreakBlock(id=b_id, page=page)
    elif b_type == "grid":
        raw_cells = b.get("cells", [])
        parsed_grid_cells = []
        for col_idx, col in enumerate(raw_cells):
            if isinstance(col, list):
                col_blocks = []
                for blk_idx, cb in enumerate(col):
                    parsed_cb = _parse_block(cb, chunk_index, page, f"{i}_{col_idx}_{blk_idx}")
                    if parsed_cb:
                        col_blocks.append(parsed_cb)
                parsed_grid_cells.append(col_blocks)
        cols = int(b.get("columns", max(len(parsed_grid_cells), 2)))
        return GridBlock(
            id=b_id,
            page=page,
            columns=cols,
            cells=parsed_grid_cells,
            caption=b.get("caption"),
        )
    return None


def parse_and_validate_response(
    raw_response: str,
    chunk_index: int,
    page_numbers: List[int],
    model_name: Optional[str] = None,
) -> DocumentChunkAST:
    """Validate and parse raw LLM output into typed DocumentChunkAST."""
    cleaned = raw_response.strip()
    if cleaned.startswith("```json"):
        cleaned = cleaned[7:]
    elif cleaned.startswith("```"):
        cleaned = cleaned[3:]
    if cleaned.endswith("```"):
        cleaned = cleaned[:-3]
    cleaned = cleaned.strip()

    # Attempt regex cleanup of invalid LaTeX escapes and trailing commas if json fails
    try:
        data = json.loads(cleaned, strict=False)
    except json.JSONDecodeError:
        cleaned_repaired = sanitize_json_text(cleaned)
        try:
            data = json.loads(cleaned_repaired, strict=False)
        except json.JSONDecodeError:
            data = repair_json_structure(cleaned)
            if data is None:
                raise

    raw_blocks = data.get("blocks", [])
    blocks: List[Block] = []

    for i, b in enumerate(raw_blocks):
        parsed = _parse_block(b, chunk_index, page_numbers[0], i)
        if parsed:
            blocks.append(parsed)

    return DocumentChunkAST(
        chunk_index=chunk_index,
        page_range=(min(page_numbers), max(page_numbers)),
        bypass_used=False,
        fallback_used=False,
        llm_model=model_name,
        blocks=blocks,
        created_at=datetime.now(timezone.utc).isoformat(),
    )


parse_llm_json_to_ast = parse_and_validate_response


async def process_chunk_with_llm(
    chunk_index: int,
    page_numbers: List[int],
    page_images: List[PageImageRecord],
    raw_texts: List[PageTextRecord],
    available_assets: List[AssetRecord],
    config: LlmConfig,
    semaphore: asyncio.Semaphore,
    status_callback: Optional[Callable[[int, str], None]] = None,
) -> DocumentChunkAST:
    """Submit chunk to multimodal LLM pool bounded by Semaphore(3) with retry and fallback."""
    async with semaphore:
        logger.debug(f"[LLM POOL] Acquired worker semaphore for chunk {chunk_index} (pages {min(page_numbers)}-{max(page_numbers)})")
        if status_callback:
            status_callback(chunk_index, "LLM_INFERENCE")

        messages = assemble_prompt_payload(
            page_numbers,
            page_images,
            raw_texts,
            available_assets,
            custom_instructions=getattr(config, "instructions", None),
        )

        attempt = 0
        last_error = ""

        normalized_model = normalize_model_name(config.model_name)
        while attempt < config.max_retries:
            attempt += 1
            call_start = time.monotonic()
            try:
                # Call litellm async completion
                kwargs: Dict[str, Any] = {
                    "model": normalized_model,
                    "messages": messages,
                    "temperature": config.temperature,
                    "max_tokens": config.max_tokens,
                    "timeout": config.request_timeout_seconds,
                    "response_format": {"type": "json_object"},
                }
                if config.context_window is not None:
                    if "extra_body" not in kwargs:
                        kwargs["extra_body"] = {}
                    kwargs["extra_body"]["num_ctx"] = config.context_window
                api_base = (
                    config.api_base
                    or os.environ.get("DOCFORGE_API_BASE")
                    or os.environ.get("PDF2MD_API_BASE")
                    or (os.environ.get("OLLAMA_API_BASE") if "ollama" in normalized_model else None)
                )
                if api_base:
                    kwargs["api_base"] = api_base

                api_key = (
                    config.api_key
                    or os.environ.get("DOCFORGE_API_KEY")
                    or os.environ.get("PDF2MD_API_KEY")
                    or (os.environ.get("OLLAMA_API_KEY") if "ollama" in normalized_model else None)
                )
                if api_key:
                    kwargs["api_key"] = api_key

                response = await litellm.acompletion(**kwargs)
                elapsed = time.monotonic() - call_start
                raw_text = response.choices[0].message.content or "{}"

                usage = getattr(response, "usage", None)
                p_tok = getattr(usage, "prompt_tokens", 0) or 0
                c_tok = getattr(usage, "completion_tokens", 0) or 0
                t_tok = getattr(usage, "total_tokens", 0) or 0

                finish_reason = response.choices[0].finish_reason if response.choices else None

                logger.info(
                    f"[LLM] Chunk {chunk_index}: {normalized_model} responded in {elapsed:.2f}s "
                    f"({len(raw_text)} bytes, {t_tok} tokens: {p_tok} prompt / {c_tok} completion)"
                )

                if finish_reason == "length":
                    logger.warning(
                        f"[LLM TRUNCATED] Chunk {chunk_index}: response truncated by token limit "
                        f"({c_tok}/{config.max_tokens} tokens, finish_reason='{finish_reason}')"
                    )
                    raise LlmTruncationException(
                        f"Chunk {chunk_index} (pages {min(page_numbers)}-{max(page_numbers)}) truncated "
                        f"by token limit ({c_tok}/{config.max_tokens}, finish_reason='{finish_reason}')"
                    )

                try:
                    return parse_and_validate_response(raw_text, chunk_index, page_numbers, normalized_model)
                except Exception as parse_err:
                    if c_tok > 0 and c_tok >= config.max_tokens:
                        logger.warning(
                            f"[LLM TRUNCATED] Chunk {chunk_index}: response truncated by token limit "
                            f"({c_tok}/{config.max_tokens} tokens)"
                        )
                        raise LlmTruncationException(
                            f"Chunk {chunk_index} (pages {min(page_numbers)}-{max(page_numbers)}) truncated "
                            f"by token limit ({c_tok}/{config.max_tokens}): {parse_err}"
                        ) from parse_err
                    raise parse_err

            except LlmTruncationException:
                # Fast fail so pipeline can dynamically subdivide chunk instead of wasting retries
                raise

            except Exception as e:
                elapsed = time.monotonic() - call_start
                last_error = str(e)
                if status_callback:
                    status_callback(chunk_index, f"RETRY_BACKOFF ({attempt}/{config.max_retries})")

                # Exponential backoff with jitter
                backoff_time = min(10.0, (1.5 ** attempt) + random.uniform(0.1, 0.5))
                logger.warning(
                    f"[LLM RETRY] Chunk {chunk_index}: Attempt {attempt}/{config.max_retries} failed after {elapsed:.2f}s "
                    f"({e}). Retrying in {backoff_time:.2f}s..."
                )
                await asyncio.sleep(backoff_time)

        # No fallback: fail explicitly when LLM retries are exhausted
        logger.error(
            f"[LLM FAILED] Chunk {chunk_index}: Retries exhausted for {normalized_model} "
            f"after {config.max_retries} attempts: {last_error}"
        )
        raise LlmInferenceException(
            f"Failed to process chunk {chunk_index} (pages {min(page_numbers)}-{max(page_numbers)}) "
            f"with model '{normalized_model}' after {config.max_retries} attempts: {last_error}"
        )
