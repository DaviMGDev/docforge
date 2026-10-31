# Comprehensive System Audit: Specification & Implementation Review

**Target Project:** `docforge` (formerly `pdf2md`)  
**Auditor:** Automated System Audit Agent  
**Second-Opinion Evaluator:** OpenAI Codex (`codex exec` v0.165.0, `gpt-6-luna`)  
**Specification Baseline:** `specs/SPEC.md` (v1.0.0), `specs/contracts/`, `specs/models/`, `specs/algorithms/`, `specs/features/`  
**Implementation Baseline:** `src/docforge/`, `src/pdf2md/`, `pyproject.toml`, `tests/`  
**Audit Date:** October 2026  

---

## Table of Contents
1. [Executive Summary](#1-executive-summary)
2. [Declared Dependencies & Tool Configurations (`pyproject.toml`)](#2-declared-dependencies--tool-configurations-pyprojecttoml)
3. [Specification Quality Evaluation](#3-specification-quality-evaluation)
   - 3.1 Completeness Analysis
   - 3.2 Internal Consistency Analysis
   - 3.3 Fit with Codebase Analysis
   - 3.4 Ambiguities, Unstated Assumptions, and Missing Failure Modes
4. [Consolidated Findings & Defect Classifications](#4-consolidated-findings--defect-classifications)
   - 4.1 Critical Severity Defects
   - 4.2 Major Severity Defects
   - 4.3 Minor Severity Defects
5. [Test Suite Quality & Coverage Evaluation](#5-test-suite-quality--coverage-evaluation)
6. [Runtime & Low-Spec Environment Observations](#6-runtime--low-spec-environment-observations)
7. [Remediation Roadmap & Recommendations](#7-remediation-roadmap--recommendations)

---

## 1. Executive Summary

This comprehensive audit evaluates both the architectural specifications in `specs/` and the Python implementation across `src/docforge/` and `tests/`. The audit assesses completeness, internal consistency, contract fidelity, error-handling resilience, and test coverage. Independent second-opinion evaluations were conducted via non-interactive OpenAI Codex invocations (`codex exec`) for all critical and major findings to ensure consensus verification.

### Findings Breakdown by Severity
| Severity | Specification Defect | Code Defect / Contract Drift | Total |
| :--- | :---: | :---: | :---: |
| **Critical** | 0 | 2 | **2** |
| **Major** | 2 | 3 | **5** |
| **Minor** | 3 | 3 | **6** |
| **Total** | **5** | **8** | **13** |

### High-Level Verdict
1. **Core Architectural Disconnections:** Two foundational resilience mechanisms explicitly mandated by `specs/SPEC.md`—Stage 2.5 Fast-Path Auto-Bypass and Deterministic Raw-Text Fallback—were actively removed or disabled in the implementation. Stage 2.5 was marked as deprecated in the CLI and completely bypassed in the pipeline runner. The deterministic raw-text fallback was replaced with an unconditional exception raise that crashes the entire conversion job when LLM retries are exhausted.
2. **Specification Stagnation vs. Implementation Expansion:** The implementation added advanced modular exporters (HTML5 and Typst) and extensive CLI configuration options (e.g., `--standalone`, `--embed-assets`, `--split-by`, `--context-window`, `--instructions`, `--prompt-file`) that are absent from `specs/SPEC.md`. Conversely, the specification retains invariants (such as requiring table headers) that conflict with other spec files and real-world cross-page table continuation.
3. **Test Suite Inversion:** Several unit and BDD tests were updated to assert the *broken* or drifted behavior (e.g., verifying that the pipeline ignores `--auto-bypass`, or asserting that `process_chunk_with_llm` raises an unhandled exception instead of generating a fallback AST). While the test suite reports 100% pass (125/125 tests passed), this green status masks severe architectural drift.

---

## 2. Declared Dependencies & Tool Configurations (`pyproject.toml`)

### 2.1 Dependencies Inventory
The project manifest at `pyproject.toml` declares the following dependencies:

| Package | Declared Constraint | Purpose / Operational Role | Security / Stability Notes |
| :--- | :--- | :--- | :--- |
| `python` | `>=3.11` | Runtime environment (tested under Python 3.12.13) | Modern typing, `asyncio.TaskGroup`, exception groups |
| `pymupdf` | `>=1.23.0` | Native PDF stream extraction, vector drawing analysis, pixmap rendering | PyMuPDF wheels bundle MuPDF C-library; zero external OS binary dependencies |
| `litellm` | `>=1.40.0` | Universal multimodal LLM provider client (OpenAI, Anthropic, Gemini, Ollama) | Disables telemetry via `litellm.telemetry = False`; generates async logging background tasks |
| `pydantic` | `>=2.0.0` | Formal data validation, JSON serialization, and AST models | Uses V2 `model_validator` and `field_validator` |
| `rich` | `>=13.0.0` | Terminal rendering, live progress dashboards, structured traceback display | Dual console configuration (stdout for UI, stderr for error logging) |
| `typer` | `>=0.9.0` | Command-line interface parser and flag binding | Uses Typer with Click backend |
| `pillow` | `>=10.0.0` | Raster image dimension verification, format conversions, and inspection | High-fidelity image manipulation |
| `python-dotenv` | `>=1.0.0` | Environment file loading for API keys and configuration discovery | Supports hierarchical `.env` resolution |

### 2.2 Dev Dependencies & Build Configuration
- **Dev Dependencies:** `pytest>=8.0.0`, `pytest-asyncio>=0.23.0`.
- **Build Backend:** `hatchling` (`[build-system] requires = ["hatchling"]`).
- **Wheel Packages:** Packages mapped to `src/docforge` and backward-compatible alias `src/pdf2md`.
- **CLI Entrypoints:**
  - `docforge = "docforge.cli:app"`
  - `pdf2md = "docforge.cli:app"`
- **Pytest Settings:** `asyncio_mode = "auto"`, `testpaths = ["tests"]`, and `filterwarnings` suppressing `pytest.PytestUnraisableExceptionWarning`.

### 2.3 Runtime Test Execution Results
- Command executed: `uv run pytest -v` (single-worker execution, constrained hardware safe).
- Result: **125 passed, 1 warning in 33.54s**.
- Observation: Pytest succeeds, but unawaited litellm coroutines (`LoggingWorker._worker_loop`, `Logging.async_success_handler`) trigger runtime warnings on event loop shutdown.

---

## 3. Specification Quality Evaluation

### 3.1 Completeness Analysis
- **Missing Exporters:** `specs/SPEC.md` (§1.1, §3.6, §4, §7.2) and `specs/contracts/cli.contract` explicitly state that the engine outputs CommonMark/GFM Markdown (`md`), unified JSON AST (`json`), or both (`both`). However, `src/docforge/exporters/` implements full production-grade HTML5 (`html.py`) and Typst (`typst.py`) exporters. Neither HTML nor Typst is documented in `SPEC.md`.
- **Missing CLI Flags in Specification:** Numerous flags supported by `docforge.cli:convert` are absent from `specs/SPEC.md` §7.2 and `specs/contracts/cli.contract`:
  - `--standalone / --no-standalone`
  - `--embed-assets / --single-file`
  - `--split-by` (page, chapter, section, chapter/page)
  - `--split-pattern`
  - `--output-template`
  - `--max-tokens`
  - `--context-window / --num-ctx`
  - `--timeout`
  - `--instructions / --prompt`
  - `--prompt-file`
  - `--debug`
  - `--log-level`
- **Missing Error Specifications:** `specs/contracts/cli.contract` defines Exit Code 2 as `CORRUPT_PDF` and Exit Code 3 as `ENCRYPTED_PDF`. It omits definitions for output filesystem errors (`DiskWriteException`), which causes the CLI to misclassify write failures as corrupted input files.

### 3.2 Internal Consistency Analysis
- **`raw_fallback` Block Type Omission:** `specs/SPEC.md` §3.4.4 and §8 define Deterministic Raw Text Fallback. In `specs/models/ast.model` (line 18, 114) and `specs/contracts/material_json.contract` (line 79), `raw_fallback` is defined as a valid AST block. However, `specs/SPEC.md` §4.1 ("Document Block Types") and §4.2 ("Intermediate JSON Schema") omit `raw_fallback` from the enumerated list and schema enum.
- **Table Invariant Contradiction:** `specs/models/ast.model` (lines 91-92) defines:
  ```
  invariant: length(header) > 0 or (complex_cells != None and length(complex_cells) > 0)
  ```
  However, `specs/contracts/stitcher.contract` (line 52) explicitly permits continuing severed tables where `length(table_b.header) == 0`. A continuation table block with simple string rows and no header violates `ast.model`, causing a validation failure if instantiated as a valid chunk.
- **Default `max_tokens` Inconsistency:** `specs/models/cli_options.model` (line 52) specifies `max_tokens: Integer = 4096`. In contrast, `specs/SPEC.md` §8, `src/docforge/cli.py` (line 168), and `src/docforge/config.py` (line 79) set the default to `8192`.
- **Stitcher Empty Input Semantics:** `specs/algorithms/cross_chunk_stitcher.pseudo` (lines 14-23) states that if `len(chunks) == 0`, the algorithm returns `DocumentAST(selected_pages=[], chunks_count=0, ...)`. This directly violates `specs/models/ast.model` (lines 174-175) which requires `invariant: length(selected_pages) > 0` and `invariant: chunks_count >= 1`, as well as `specs/contracts/stitcher.contract` (line 20) which requires `length(chunks) >= 1`.

### 3.3 Fit with Codebase Analysis
- **Disconnection of Stage 2.5:** `SPEC.md` presents Stage 2.5 (Fast-Path Prose Bypass) as a key architectural milestone to save cost and time. The codebase has fully implemented the classifier in `src/docforge/stages/classifier.py`, but `src/docforge/pipeline.py` never invokes it.
- **Elimination of Fallback:** `SPEC.md` describes raw-text fallback as an essential resilience guarantee. The codebase explicitly replaced fallback with an unhandled exception (`LlmInferenceException`) in `llm_worker.py` and actively raises an error on `BlockType.RAW_FALLBACK` in `synthesis.py`.
- **Page Clamping Divergence:** `SPEC.md` §3.1.2 Rule 3 requires clamping out-of-bounds indices to `[1, total_pages]`. `src/docforge/stages/partition.py` clamps Python slices, but raises `InvalidPageRangeException` on print range upper-bound overshoots.

### 3.4 Ambiguities, Unstated Assumptions, and Missing Failure Modes
- **Disjoint Range Stitches:** In `specs/contracts/stitcher.contract`, `RAISES: ChunkOrderException: if chunks are out of sequence or disjoint when contiguity was expected`. The specification never defines what constitutes an illegal "disjoint" chunk sequence versus legal intentional page selection gaps (e.g. `--pages 1-5, 20-25`).
- **CMYK Asset Handling:** `SPEC.md` §3.2.4 specifies converting CMYK pixmaps to sRGB via `fitz.Pixmap(fitz.csRGB, pixmap)`. The specification does not detail handling of alpha channel transparency masks or JPX/JBIG2 encoding quirks, which the implementation had to resolve via try-except fallbacks in `src/docforge/stages/extract.py`.

---

## 4. Consolidated Findings & Defect Classifications

### 4.1 Critical Severity Defects

---

#### Finding DEFECT-CRIT-01: Complete Disconnection & Deprecation of Stage 2.5 Fast-Path Auto-Bypass
- **Classification:** Critical Code Defect & Specification Drift
- **Affected Files & Lines:**
  - `src/docforge/cli.py`: Lines 183–186, 196–200
  - `src/docforge/pipeline.py`: Lines 35, 120–175
  - `tests/test_classifier.py`: Lines 89–108
- **Specification Reference:**
  - `specs/SPEC.md` §1.2 ("Graceful Fallback & Hybrid Fast-Path")
  - `specs/SPEC.md` §2 ("Stage 2.5: Fast-Path Check")
  - `specs/SPEC.md` §3.3 ("Stage 2.5: Fast-Path Hybrid Bypass Classifier")
  - `specs/features/fast_path_bypass.feature` (Lines 1–43)
  - `specs/algorithms/auto_bypass_classifier.pseudo` (Lines 1–95)
- **Observed Implementation:**
  In `src/docforge/cli.py`, `--auto-bypass` is flagged as `[Deprecated]`, outputting:
  ```python
  if auto_bypass:
      err_console.print(
          "[yellow]Warning: --auto-bypass is deprecated and will be removed in a future release. "
          "All pages are parsed using multimodal LLM for consistent fidelity.[/yellow]"
      )
  ```
  In `src/docforge/pipeline.py`, line 35 imports `from docforge.stages.classifier import build_bypass_chunk_ast, classify_chunk`, but `classify_chunk` is **never invoked** anywhere in `PipelineRunner.run()`. Every single chunk is unconditionally dispatched to `process_chunk_with_llm`.
  In `tests/test_classifier.py`, line 89 implements `test_pipeline_routes_to_llm_even_with_auto_bypass` which tests that `PipelineRunner` ignores `auto_bypass=True` and routes to the LLM.
- **Operational Impact:**
  Trivial single-column text pages that should convert in <10ms with zero LLM API cost instead spend ~12 seconds per chunk performing redundant multimodal network inference (or local Ollama inference), completely negating the cost and latency advantages promised in the specification.
- **Codex Second-Opinion Analysis & Consensus Notes:**
  - *Codex Finding:* "Yes, this is a contract deviation and an implementation defect. The spec describes `--auto-bypass` as an opt-in core path that classifies each chunk and skips Stage 3 when every page qualifies. The implementation instead warns that the option is deprecated, never uses the imported bypass functions, and has a test that explicitly requires routing to the LLM. That test codifies behavior contrary to the stated contract. The test should be treated as a signal of intentional divergence or stale implementation, not as evidence that the spec is satisfied."
  - *Consensus Verdict:* **Consensus-Verified.** Both agent and Codex agree that this represents a major/critical contract violation.
- **Remediation Recommendation:**
  Integrate `classify_chunk` and `build_bypass_chunk_ast` into `PipelineRunner.run()` prior to scheduling `process_chunk_with_llm`. When `self.config.auto_bypass` is enabled and chunk classification is `TRIVIAL_PROSE`, directly generate the AST with `bypass_used=True`, cache it, and bypass the LLM task queue. Remove the deprecation notice in `cli.py` and update `test_pipeline_routes_to_llm_even_with_auto_bypass` to assert zero LLM invocations.

---

#### Finding DEFECT-CRIT-02: Active Rejection of `RawFallbackBlock` in Synthesis and Total Elimination of Fallback in LLM Worker
- **Classification:** Critical Code Defect & Contract Violation
- **Affected Files & Lines:**
  - `src/docforge/stages/synthesis.py`: Line 119
  - `src/docforge/stages/llm_worker.py`: Lines 539–548
  - `src/docforge/pipeline.py`: Lines 105–180
  - `tests/test_bdd_features.py`: Lines 359–370
- **Specification Reference:**
  - `specs/SPEC.md` §1.2 ("When LLM calls fail repeatedly (after 3 exponential retries), the pipeline deterministically falls back to formatted native text.")
  - `specs/SPEC.md` §3.4.4 ("Deterministic Raw Text Fallback: ... Prepends an admonition block: `> [!WARNING] Page N rendered via deterministic raw-text fallback.`")
  - `specs/SPEC.md` §8 ("LLM Outage / Network Offline: Fall back to Deterministic Raw-Text AST generation with warning admonition. Conversion completes without crashing.")
  - `specs/contracts/llm_provider.contract` ("ENSURES: if LLM repeatedly fails after config.max_retries (3 attempts): result.fallback_used == true, result.blocks contain RawFallbackBlock populated from raw_texts, method NEVER raises uncaught network/rate-limit exception to pipeline")
  - `specs/features/cli_and_error_handling.feature` ("Scenario: Deterministic raw-text fallback upon repeated LLM errors ... conversion job completes with exit code 0")
  - `specs/algorithms/markdown_emitter.pseudo`: Lines 101–103
- **Observed Implementation:**
  1. In `src/docforge/stages/synthesis.py` line 119:
     ```python
     elif block.type == BlockType.RAW_FALLBACK:
         raise LlmInferenceException(f"Encountered invalid raw fallback block on page {block.page}")
     ```
  2. In `src/docforge/stages/llm_worker.py` lines 539–548:
     ```python
     # No fallback: fail explicitly when LLM retries are exhausted
     logger.error(
         f"[LLM FAILED] Chunk {chunk_index}: Retries exhausted for {normalized_model} "
         f"after {config.max_retries} attempts: {last_error}"
     )
     raise LlmInferenceException(
         f"Failed to process chunk {chunk_index} ... after {config.max_retries} attempts: {last_error}"
     )
     ```
  3. In `src/docforge/pipeline.py`, when `process_chunk_with_llm` raises `LlmInferenceException`, `drain_completed` does not handle it. The exception propagates to `except BaseException:`, cancelling all running tasks and causing the entire document conversion to abort.
  4. In `tests/test_bdd_features.py` line 359, the scenario was modified to `# Scenario: Multi-retry failure raises LlmInferenceException (no raw-text fallback)` to enforce that an exception is raised.
- **Operational Impact:**
  Any transient upstream provider outage (HTTP 500/503), quota exhaustion, or repeated JSON parsing failure causes large document conversions (e.g. 500+ pages) to crash entirely and discard user time, directly violating the core architectural reliability guarantee.
- **Codex Second-Opinion Analysis & Consensus Notes:**
  - *Codex Finding:* "Yes—this is a clear contract violation and implementation defect. The cited spec, provider contract, and feature scenario require the worker to recover after repeated LLM or validation failures by building a DocumentChunkAST from Stage 2’s raw text and completing the conversion. The implementation instead raises LlmInferenceException, rejects raw fallback blocks in synthesis, and lets the exception cancel the pipeline. Changing the BDD scenario to expect the exception does not satisfy the contract; it records the contrary behavior. A transient or persistent LLM failure turns an otherwise processable document into a failed conversion."
  - *Consensus Verdict:* **Consensus-Verified.** Both agent and Codex agree that the code directly violates the provider contract and feature requirements.
- **Remediation Recommendation:**
  1. Restore `build_raw_fallback_ast(chunk, raw_texts, error_msg)` in `src/docforge/stages/llm_worker.py`. When retries are exhausted, construct a `DocumentChunkAST` with `fallback_used=True` containing a `RawFallbackBlock` for each page.
  2. In `src/docforge/stages/synthesis.py`, replace the `raise LlmInferenceException` with the specified Markdown warning banner:
     ```python
     elif block.type == BlockType.RAW_FALLBACK:
         warning = f"> [!WARNING] Page {block.page}: {block.warning_message}\n\n"
         return warning + block.content + "\n"
     ```
  3. Align `tests/test_bdd_features.py` with `specs/features/cli_and_error_handling.feature`.

---

### 4.2 Major Severity Defects

---

#### Finding DEFECT-MAJ-01: Missing `EncryptedPdfException` and Violation of Exit Code 3 Contract
- **Classification:** Major Code Defect & Contract Violation
- **Affected Files & Lines:**
  - `src/docforge/exceptions.py`
  - `src/docforge/stages/extract.py`: Lines 44–47
  - `src/docforge/cli.py`: Lines 212–222, 530–555
- **Specification Reference:**
  - `specs/SPEC.md` §8 ("Password Protected PDF: Document is encrypted with user/owner password -> Prompt user for --password or abort with EncryptedPdfException (exit code 3).")
  - `specs/contracts/cli.contract` ("3: ENCRYPTED_PDF - PDF is password protected.")
  - `specs/contracts/extractor.contract` ("inspect_document ... RAISES: EncryptedPdfException: if PDF requires password and none provided")
- **Observed Implementation:**
  `EncryptedPdfException` is completely absent from `src/docforge/exceptions.py`. When an encrypted PDF is opened in `src/docforge/stages/extract.py` line 46, it raises `CorruptedPdfException`:
  ```python
  if doc.is_encrypted:
      if not doc.authenticate(""):
          raise CorruptedPdfException(f"Encrypted PDF requires password: {pdf_path}")
  ```
  Consequently, `src/docforge/cli.py` line 217 catches `CorruptedPdfException` and exits with code 2 instead of code 3.
- **Operational Impact:**
  Automated workflows, orchestration agents, and batch ingestion pipelines cannot distinguish between a malformed/corrupted PDF and an encrypted file requiring authentication credentials.
- **Codex Second-Opinion Analysis & Consensus Notes:**
  - *Codex Finding:* "Assessment: Yes. This is a defect and a clear mismatch with the documented contract. Severity: Major. It violates a documented, machine-readable error contract, so consumers cannot reliably distinguish 'password required' from 'corrupt PDF.' Automation that branches on exit code 3 or ENCRYPTED_PDF may misclassify the file, fail to prompt or request credentials, or send it down a corrupt-file retry or alert path."
  - *Consensus Verdict:* **Consensus-Verified.**
- **Remediation Recommendation:**
  Define `class EncryptedPdfException(DocForgeException): pass` in `src/docforge/exceptions.py`. Raise `EncryptedPdfException` in `open_pdf_document`. Add dedicated handling in `src/docforge/cli.py` to output actionable error messaging and exit with `sys.exit(3)`.

---

#### Finding DEFECT-MAJ-02: `DiskWriteException` Exit Code Misclassification in CLI
- **Classification:** Major Code Defect & Contract Violation
- **Affected Files & Lines:**
  - `src/docforge/cli.py`: Lines 66–72, 114–118, 256–259
- **Specification Reference:**
  - `specs/contracts/cli.contract` (Exit Code Specification)
- **Observed Implementation:**
  In `src/docforge/cli.py` line 258:
  ```python
  except DiskWriteException as e:
      err_console.print(f"[red]Error: {e}[/red]")
      sys.exit(2)
  ```
  When the destination output path conflicts with the input source file or disk writing fails, `resolve_output_path` raises `DiskWriteException`, and the CLI terminates with exit code 2. In `specs/contracts/cli.contract`, exit code 2 is strictly defined as `CORRUPT_PDF - PDF is corrupted and cannot be repaired`, while exit code 1 is `GENERAL_ERROR - Unhandled internal error`.
- **Operational Impact:**
  CI/CD scripts and automated runners misclassify filesystem permission errors, disk-full events, or path overwrite collisions as input PDF corruption.
- **Codex Second-Opinion Analysis & Consensus Notes:**
  - *Codex Finding:* "Assessment: Defect. The CLI maps a destination-path or write failure to exit code 2, which the contract reserves for a corrupted PDF. The CLI also has a separate CorruptedPdfException handler that uses code 2, reinforcing that this code is intended to identify that specific condition. Severity: Major. Scripts that rely on exit codes can misclassify ordinary output failures as corrupt input files and take the wrong recovery action."
  - *Consensus Verdict:* **Consensus-Verified.**
- **Remediation Recommendation:**
  Update `src/docforge/cli.py` line 259 to exit with `sys.exit(1)` (or define a distinct documented exit code for filesystem I/O errors in `cli.contract`).

---

#### Finding DEFECT-MAJ-03: Print Page Range Upper-Bound Rejection Violates Clamping Specification
- **Classification:** Major Code Defect & Contract Violation
- **Affected Files & Lines:**
  - `src/docforge/stages/partition.py`: Lines 79–88
- **Specification Reference:**
  - `specs/SPEC.md` §3.1.2 Rule 3 ("Out-of-bounds indices are clamped to [1, total_pages]. If an entire specified range lies outside document bounds, an InvalidPageRangeException is raised.")
  - `specs/algorithms/page_range_parser.pseudo`: Lines 68–70
- **Observed Implementation:**
  In `src/docforge/stages/partition.py` lines 80–86:
  ```python
  if start_p < 1 or end_p > total_pages:
      if start_p == 0:
          raise InvalidPageRangeException(...)
      raise InvalidPageRangeException(
          f"Page range {token} out of document bounds (1-{total_pages})"
      )
  ```
  If a user supplies `--pages 1-100` on a 50-page document, `partition.py` raises `InvalidPageRangeException`. In contrast, Python slice notation in lines 62–63 clamps bounds via `stop_clamped = min(max(stop_val, 0), total_pages)`.
- **Operational Impact:**
  Inconsistent behavior between print range syntax and slice syntax. Batch jobs that specify large ranges to cover all available pages abort with exit code 4 rather than processing all valid pages up to `total_pages`.
- **Codex Second-Opinion Analysis & Consensus Notes:**
  - *Codex Finding:* "Assessment: Yes. Based on the quoted contract and implementation, this is a contract violation for print notation. Rule 3 says out-of-bounds indices are clamped, and the pseudocode filters out-of-bounds pages while selecting the in-bounds ones. For 1-100 on a 50-page PDF, the expected result is pages 1–50; the implementation raises instead. The exception is appropriate when the entire range lies outside document bounds. Severity: Major."
  - *Consensus Verdict:* **Consensus-Verified.**
- **Remediation Recommendation:**
  Update `partition.py` print range logic to clamp `start_clamped = max(1, start_p)` and `end_clamped = min(total_pages, end_p)`. Only raise `InvalidPageRangeException` if `start_p > total_pages` or if the resolved page set is empty.

---

#### Finding DEFECT-MAJ-04: Specification Model Invariant Rejects Headerless Continuing Table Blocks
- **Classification:** Major Specification Defect & Internal Consistency Gap
- **Affected Files & Lines:**
  - `specs/models/ast.model`: Lines 91–92
  - `specs/contracts/stitcher.contract`: Line 52
  - `src/docforge/models/ast.py`: Lines 128–132
- **Specification Reference:**
  - `specs/models/ast.model`
- **Observed Implementation & Gap:**
  In `specs/models/ast.model` line 91:
  ```
  invariant: length(header) > 0 or (complex_cells != None and length(complex_cells) > 0)
  ```
  However, in `specs/contracts/stitcher.contract` line 52:
  ```
  REQUIRES: length(table_a.header) == length(table_b.header) or length(table_b.header) == 0
  ```
  When a multi-page table is split, the second chunk's table block carries data rows without a repeating header. Under `ast.model`, such a continuation table block is structurally invalid because `length(header) == 0` and `complex_cells == None`. The Python implementation at `src/docforge/models/ast.py` was forced to deviate from `ast.model` by allowing rows to satisfy the invariant:
  ```python
  if not self.header and not (self.complex_cells and len(self.complex_cells) > 0) and not self.rows and not self.raw_html:
      raise ValueError("TableBlock must have either header, rows, complex_cells, or raw_html")
  ```
- **Operational Impact:**
  Any AST validator strictly enforcing `ast.model` rejects valid multi-page document chunks during ingestion.
- **Codex Second-Opinion Analysis & Consensus Notes:**
  - *Codex Finding:* "Assessment: This is both a specification defect and a spec/implementation consistency gap. The AST invariant rejects a headerless table containing ordinary rows, even though the stitcher contract explicitly permits a headerless second table. The Python validator accepts that case, so the model spec and implementation disagree. Severity: Major."
  - *Consensus Verdict:* **Consensus-Verified.**
- **Remediation Recommendation:**
  Update `specs/models/ast.model` invariant to:
  ```
  invariant: length(header) > 0 or (complex_cells != None and length(complex_cells) > 0) or length(rows) > 0 or (raw_html != None and length(raw_html) > 0)
  ```

---

#### Finding DEFECT-MAJ-05: Undocumented Multi-Format Exporters and Extended CLI Options in SPEC.md
- **Classification:** Major Specification Coverage Gap
- **Affected Files & Lines:**
  - `specs/SPEC.md`: §1.1, §3.6, §4, §7.2
  - `specs/contracts/cli.contract`
  - `src/docforge/exporters/html.py`
  - `src/docforge/exporters/typst.py`
  - `src/docforge/cli.py`: Lines 126–160
- **Specification Reference:**
  - `specs/SPEC.md`
- **Observed Gap:**
  `SPEC.md` solely documents Markdown and JSON AST outputs, specifying format choices as `md`, `json`, and `both`. The codebase, however, provides mature HTML5 (`html.py`) and Typst (`typst.py`) exporters, supporting `--standalone`, `--embed-assets`, `--split-by`, `--split-pattern`, and `--output-template`. None of these features or their configuration semantics exist in `SPEC.md` or `cli.contract`.
- **Operational Impact:**
  Architectural documentation and compliance audits cannot verify the implementation against requirements because substantial portions of the product's surface area have no specification.
- **Codex Second-Opinion Analysis & Consensus Notes:**
  - *Codex Finding:* "Assessment: This is a specification coverage gap and a CLI contract inconsistency. The CLI contract and SPEC.md describe md, json, and both, while the CLI supports additional formats and options, and the code registers HTML and Typst exporters. Severity: Major. The canonical specification omits user-visible output formats and options, so it does not describe the product's actual CLI surface."
  - *Consensus Verdict:* **Consensus-Verified.**
- **Remediation Recommendation:**
  Formalize the exporter subsystem in `specs/SPEC.md` by adding §3.7 ("Multi-Format Export Subsystem: HTML5 & Typst") and updating §7.2 with all active CLI options and format targets.

---

### 4.3 Minor Severity Defects

---

#### Finding DEFECT-MIN-01: Omission of `raw_fallback` from `specs/SPEC.md` §4.1 and §4.2 Block Type Lists
- **Classification:** Minor Specification Inconsistency
- **Affected Files & Lines:**
  - `specs/SPEC.md`: Lines 288–340
  - `specs/models/ast.model`: Line 20
  - `specs/contracts/material_json.contract`: Line 78
- **Observed Gap:**
  `specs/models/ast.model` and `specs/contracts/material_json.contract` define `raw_fallback` in `BlockType` and the JSON Schema enum. However, `SPEC.md` §4.1 lists only 9 block types and §4.2 omits `raw_fallback` from `properties.blocks.items.properties.type.enum`.
- **Codex Second-Opinion Analysis & Consensus Notes:**
  - *Codex Finding:* "Assessment: Specification inconsistency. The AST model and JSON contract include raw_fallback, and the specification describes deterministic raw-text fallback elsewhere, but §4.1 and §4.2 omit the type from their lists. Severity: Minor."
  - *Consensus Verdict:* **Consensus-Verified.**
- **Remediation Recommendation:**
  Add `raw_fallback` to the enumerated list in §4.1 and the schema enum in §4.2 of `specs/SPEC.md`.

---

#### Finding DEFECT-MIN-02: Default Completion Token Capacity Discrepancy (4096 vs 8192)
- **Classification:** Minor Specification / Implementation Discrepancy
- **Affected Files & Lines:**
  - `specs/models/cli_options.model`: Line 52
  - `specs/SPEC.md`: §8
  - `src/docforge/cli.py`: Line 168
  - `src/docforge/config.py`: Line 79
- **Observed Gap:**
  `specs/models/cli_options.model` defines `max_tokens: Integer = 4096`. However, `src/docforge/cli.py` and `src/docforge/config.py` default to `8192`.
- **Codex Second-Opinion Analysis & Consensus Notes:**
  - *Codex Finding:* "Assessment: This is a direct specification/implementation inconsistency. The model defines a default of 4096, while the CLI and config use 8192, which SPEC.md also assumes. Severity: Minor."
  - *Consensus Verdict:* **Consensus-Verified.**
- **Remediation Recommendation:**
  Update `specs/models/cli_options.model` line 52 to `max_tokens: Integer = 8192`.

---

#### Finding DEFECT-MIN-03: AST Stitcher Silently Bypasses Chunk Ordering Verification & Injects Synthetic Values on Empty Input
- **Classification:** Minor Code Defect & Contract Deviation
- **Affected Files & Lines:**
  - `src/docforge/stages/stitcher.py`: Lines 161–175
  - `specs/contracts/stitcher.contract`: Lines 20–29
  - `specs/algorithms/cross_chunk_stitcher.pseudo`: Lines 14–23
- **Observed Gap:**
  `specs/contracts/stitcher.contract` mandates `REQUIRES: chunks[i].chunk_index < chunks[i+1].chunk_index` and `RAISES: ChunkOrderException`. In `src/docforge/stages/stitcher.py` line 173, `stitcher.py` unconditionally runs `sorted_chunks = sorted(chunks, key=lambda c: c.chunk_index)` without validating sequential order or raising `ChunkOrderException`. Furthermore, on empty input (`if not chunks:`), it synthesizes `selected_pages=[1], chunks_count=1` to circumvent Pydantic schema validation.
- **Codex Second-Opinion Analysis & Consensus Notes:**
  - *Codex Finding:* "Assessment: Both behaviors violate the stated contract. An empty list fails the length(chunks) >= 1 precondition, but the implementation fabricates a one-chunk result. Sorting also accepts input that the contract requires to already be ordered, rather than rejecting it with ChunkOrderException. Severity: Major for ordering if callers rely on validation; Minor for empty input."
  - *Consensus Verdict:* **Consensus-Verified.**
- **Remediation Recommendation:**
  In `src/docforge/stages/stitcher.py`, validate that `chunks` is non-empty and that chunk indices are strictly monotonic before processing. Raise `ChunkOrderException` on out-of-order chunks.

---

#### Finding DEFECT-MIN-04: Adaptive Chunking Word and Image Count Heuristic Threshold Mismatch
- **Classification:** Minor Specification / Implementation Inconsistency
- **Affected Files & Lines:**
  - `src/docforge/stages/partition.py`: Lines 136–141
  - `specs/SPEC.md`: §3.1.3
- **Observed Gap:**
  `specs/SPEC.md` §3.1.3 states: "If a chunk's pages average > 800 words/page or > 3 images/page, the chunk size is dynamically throttled down to 1–2 pages". In `src/docforge/stages/partition.py`, the thresholds are:
  ```python
  if avg_words > 1200 or avg_images > 4:
      return 1
  elif avg_words > 700 or avg_images > 2:
      return min(2, base_chunk_size)
  ```
- **Remediation Recommendation:**
  Align `specs/SPEC.md` §3.1.3 and `src/docforge/stages/partition.py` on the exact density tiers (e.g. tier 1: >1200 words / >4 images -> 1 page; tier 2: >700 words / >2 images -> 2 pages).

---

#### Finding DEFECT-MIN-05: Exponential Backoff Parameters Misaligned with Specification
- **Classification:** Minor Implementation Drift
- **Affected Files & Lines:**
  - `src/docforge/stages/llm_worker.py`: Line 527
  - `specs/SPEC.md`: §3.4.4
- **Observed Gap:**
  `specs/SPEC.md` §3.4.4 specifies $t_{\text{wait}} = \min(60, 2^{\text{attempt}} + \text{uniform}(0, 1))$. In `src/docforge/stages/llm_worker.py` line 527, the formula is:
  ```python
  backoff_time = min(10.0, (1.5 ** attempt) + random.uniform(0.1, 0.5))
  ```
- **Remediation Recommendation:**
  Reconcile the backoff formula parameters between `SPEC.md` and `llm_worker.py`.

---

#### Finding DEFECT-MIN-06: Unawaited LiteLLM Background Async Tasks Triggering Pending Task Runtime Warnings
- **Classification:** Minor Code Quality & Runtime Environment Issue
- **Affected Files & Lines:**
  - `src/docforge/cli.py`: Lines 490–520
  - `pyproject.toml`: `[tool.pytest.ini_options]` filterwarnings
- **Observed Gap:**
  LiteLLM initializes background logging workers (`LoggingWorker._worker_loop`, `Logging.async_success_handler`). In `cli.py`, closing the asyncio event loop (`loop.close()`) immediately after `loop.run_until_complete` destroys these pending tasks without awaiting them, triggering runtime warnings and console noise.
- **Remediation Recommendation:**
  Before closing the event loop in `cli.py`, gather and cancel all lingering `asyncio.all_tasks(loop)` and await their cancellation.

---

## 5. Test Suite Quality & Coverage Evaluation

### 5.1 Analysis of Current Coverage
The test suite consists of 19 test modules containing 125 test cases across `tests/`. All 125 tests pass. However, detailed static and runtime analysis reveals that parts of the test suite actively conceal contract regressions:

1. **Masking of Fast-Path Bypass Drift (`test_classifier.py`):**
   `test_pipeline_routes_to_llm_even_with_auto_bypass` in `tests/test_classifier.py` runs `PipelineRunner` with `auto_bypass=True` and asserts that the generated document does *not* carry bypass provenance metadata. This test was specifically written to validate the broken behavior rather than the specification requirement.
2. **Inversion of Fallback Scenario (`test_bdd_features.py`):**
   In `tests/test_bdd_features.py` (lines 359–370), the test for `specs/features/cli_and_error_handling.feature` asserts that `process_chunk_with_llm` raises `LlmInferenceException`. The actual BDD feature in `cli_and_error_handling.feature` states that the chunk automatically falls back to raw text and completes with exit code 0. The test suite inverted the contract expectation.
3. **Missing Integration Tests for Encrypted PDFs:**
   No test in `tests/` verifies password-protected PDF handling or exit code 3.
4. **Missing Tests for Out-of-Bounds Print Range Clamping:**
   No test verifies that `--pages 1-100` on a 10-page document clamps to pages 1–10.

---

## 6. Runtime & Low-Spec Environment Observations

### 6.1 Hardware Constraints
The target host environment is constrained (Intel Pentium Dual-Core T4300, 2 threads @ 2.10GHz, ~3.8 GB RAM).

### 6.2 Resource Safety Audit
1. **Concurrency Controls:** Concurrency bounding is well respected. CPU-bound rendering uses `min(os.cpu_count(), 4)` and network calls are bounded by `asyncio.Semaphore(3)`.
2. **Sliding Memory Window:** The sliding window implementation in `src/docforge/pipeline.py` and `CacheManager.purge_chunk_renders()` correctly removes intermediate bitmap buffers from disk after chunk processing, preventing memory ballooning on large documents.
3. **Execution Runtime Hard Cap:** The test suite completed in 33.54s, comfortably below the 60-second limit.

---

## 7. Remediation Roadmap & Recommendations

### Priority 1: Critical Fixes (Immediate)
1. **Re-enable Stage 2.5 Auto-Bypass in `pipeline.py`:**
   Hook `classify_chunk` and `build_bypass_chunk_ast` into the chunk dispatch loop. Remove the deprecation warning from `cli.py`.
2. **Restore Deterministic Raw-Text Fallback:**
   Re-implement fallback AST construction when LLM retries fail in `llm_worker.py`. Update `synthesis.py` to render `RawFallbackBlock` with the standard `> [!WARNING]` banner instead of raising `LlmInferenceException`. Fix the inverted BDD test in `tests/test_bdd_features.py`.

### Priority 2: Major Contract Alignment Fixes
3. **Implement `EncryptedPdfException` & Exit Code 3:**
   Define `EncryptedPdfException` in `exceptions.py`. Raise it in `extract.py` and catch it in `cli.py` to exit with status code 3.
4. **Correct `DiskWriteException` Exit Code:**
   Ensure `DiskWriteException` in `cli.py` exits with status code 1.
5. **Implement Print Range Clamping:**
   Update `src/docforge/stages/partition.py` to clamp print range upper bounds to `total_pages` in accordance with `SPEC.md` §3.1.2 Rule 3.
6. **Relax `ast.model` Table Invariant:**
   Update `specs/models/ast.model` to allow continuation tables with rows and no header.
7. **Document Multi-Format Exporters in `SPEC.md`:**
   Add specifications for HTML5, Typst, and their associated CLI flags in `specs/SPEC.md` and `specs/contracts/cli.contract`.

### Priority 3: Minor Alignment & Hygiene
8. Synchronize default `max_tokens` (8192) across `cli_options.model`, `config.py`, and `cli.py`.
9. Include `raw_fallback` in `SPEC.md` §4.1 and §4.2.
10. Add strict monotonic chunk ordering checks in `stitcher.py`.
11. Cleanly drain background tasks before event loop teardown in `cli.py`.
