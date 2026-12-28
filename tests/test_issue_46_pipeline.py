import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pymupdf as fitz
import pytest

from docforge.cache.manager import CacheManager
from docforge.exceptions import CorruptedPdfException, LlmInferenceException
from docforge.models.ast import DocumentChunkAST, ParagraphBlock
from docforge.models.cli_options import CliConfig, ConcurrencyConfig, LlmConfig, RangeSpec
from docforge.pipeline import PipelineRunner
from docforge.stages.async_extraction import ExtractionWorker
from docforge.stages.extract import compute_file_sha256


@pytest.fixture
def config(tmp_path):
    pdf_path = tmp_path / "input.pdf"
    doc = fitz.open()
    for page_number in range(1, 4):
        page = doc.new_page()
        page.insert_text((50, 50), f"Page {page_number}")
    doc.save(pdf_path)
    doc.close()
    return CliConfig(
        input_pdf_path=str(pdf_path),
        output_path=str(tmp_path / "output.md"),
        assets_dir_path=str(tmp_path / "assets"),
        cache_dir_path=str(tmp_path / "cache"),
        pages_spec=RangeSpec(raw_input="1-2"),
        chunk_size=1,
        adaptive_chunking=False,
        concurrency=ConcurrencyConfig(llm_concurrency=2, sliding_window_size=2),
        llm=LlmConfig(model_name="gemma4:cloud"),
    )


def result_for(chunk_index, page_numbers):
    page = page_numbers[0]
    return DocumentChunkAST(
        chunk_index=chunk_index,
        page_range=(page, page),
        blocks=[ParagraphBlock(id=f"p{page}", page=page, content=f"Page {page}")],
        created_at="2026-12-28T00:00:00Z",
    )


def cache_for(config):
    return CacheManager(
        pdf_path=config.input_pdf_path,
        pdf_sha256=compute_file_sha256(config.input_pdf_path),
        total_pages=3,
        config=config,
    )


class FailuresFirst(set):
    failures_first = True

    def __iter__(self):
        return iter(
            sorted(
                super().__iter__(),
                key=lambda task: (not task.cancelled() and task.exception() is not None) != self.failures_first,
            )
        )

    def intersection(self, other):
        return type(self)(super().intersection(other))


class SuccessesFirst(FailuresFirst):
    failures_first = False


@pytest.mark.asyncio
@pytest.mark.parametrize("ordering", [FailuresFirst, SuccessesFirst])
async def test_successful_sibling_is_cached_before_fatal_error(config, ordering):
    release = asyncio.Event()
    started = 0
    real_wait = asyncio.wait
    observed_orders = []

    class ObservedOrdering(ordering):
        def __iter__(self):
            tasks = list(super().__iter__())
            if getattr(self, "observe", False) and len(tasks) == 2:
                observed_orders.append([task.exception() is not None for task in tasks])
                self.observe = False
            return iter(tasks)

        def intersection(self, other):
            result = super().intersection(other)
            result.observe = True
            return result

    async def worker(chunk_index, page_numbers, **kwargs):
        nonlocal started
        started += 1
        if started == 2:
            release.set()
        await release.wait()
        if page_numbers == [1]:
            raise LlmInferenceException("page 1 failed")
        return result_for(chunk_index, page_numbers)

    async def ordered_wait(tasks, **kwargs):
        done, pending = await real_wait(tasks, **kwargs)
        ordered = ObservedOrdering(done)
        ordered.observe = True
        return ordered, pending

    with patch("docforge.pipeline.process_chunk_with_llm", side_effect=worker), patch(
        "docforge.pipeline.asyncio.wait", side_effect=ordered_wait
    ):
        with pytest.raises(LlmInferenceException, match="page 1 failed"):
            await PipelineRunner(config).run()

    assert observed_orders == [[ordering.failures_first, not ordering.failures_first]]
    assert cache_for(config).is_chunk_cached((2, 2))
    retried = []

    async def retry(chunk_index, page_numbers, **kwargs):
        retried.append(page_numbers)
        return result_for(chunk_index, page_numbers)

    with patch("docforge.pipeline.process_chunk_with_llm", side_effect=retry):
        ast, output_path, _ = await PipelineRunner(config).run()
    assert retried == [[1]]
    assert [block.page for block in ast.blocks] == [1, 2]
    assert Path(output_path).is_file()


@pytest.mark.asyncio
async def test_fatal_error_does_not_wait_for_unfinished_sibling(config):
    config.concurrency.sliding_window_size = 3
    started = asyncio.Event()
    unblock = asyncio.Event()
    cancelled = asyncio.Event()

    async def worker(chunk_index, page_numbers, **kwargs):
        if page_numbers == [1]:
            await started.wait()
            raise LlmInferenceException("page 1 failed")
        started.set()
        try:
            await unblock.wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return result_for(chunk_index, page_numbers)

    with patch("docforge.pipeline.process_chunk_with_llm", side_effect=worker):
        run_task = asyncio.create_task(PipelineRunner(config).run())
        await asyncio.wait_for(started.wait(), timeout=30)
        try:
            with pytest.raises(LlmInferenceException, match="page 1 failed"):
                await asyncio.wait_for(asyncio.shield(run_task), timeout=3)
        except TimeoutError:
            unblock.set()
            with pytest.raises(LlmInferenceException, match="page 1 failed"):
                await asyncio.wait_for(run_task, timeout=15)
            pytest.fail("fatal error waited for an unfinished sibling")

    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_successful_chunks_are_exported_and_cached(config):
    async def worker(chunk_index, page_numbers, **kwargs):
        return result_for(chunk_index, page_numbers)

    with patch("docforge.pipeline.process_chunk_with_llm", side_effect=worker):
        ast, output_path, _ = await PipelineRunner(config).run()

    assert [block.page for block in ast.blocks] == [1, 2]
    assert output_path == config.output_path
    cache = cache_for(config)
    assert cache.is_chunk_cached((1, 1))
    assert cache.is_chunk_cached((2, 2))


def test_default_window_tracks_llm_concurrency():
    assert ConcurrencyConfig(llm_concurrency=1).sliding_window_size == 2
    assert ConcurrencyConfig(llm_concurrency=4).sliding_window_size == 8
    assert ConcurrencyConfig(llm_concurrency=2, sliding_window_size=5).sliding_window_size == 5


@pytest.mark.asyncio
async def test_pipeline_limits_real_llm_worker_concurrency(config, monkeypatch):
    config.concurrency = ConcurrencyConfig(llm_concurrency=1)
    second_extracted = asyncio.Event()
    release_first = asyncio.Event()
    active = 0
    maximum_active = 0
    calls = 0
    extract = ExtractionWorker.extract

    async def observe_extract(self, request):
        result = await extract(self, request)
        if request["page_numbers"] == [2]:
            second_extracted.set()
        return result

    async def completion(**kwargs):
        nonlocal active, maximum_active, calls
        calls += 1
        active += 1
        maximum_active = max(maximum_active, active)
        try:
            if calls == 1:
                await release_first.wait()
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"blocks": []}'), finish_reason="stop")])
        finally:
            active -= 1

    monkeypatch.setattr(ExtractionWorker, "extract", observe_extract)
    monkeypatch.setattr("litellm.acompletion", completion)
    monkeypatch.setattr(
        "docforge.stages.llm_worker.parse_and_validate_response",
        lambda raw, index, pages, model: result_for(index, pages),
    )
    task = asyncio.create_task(PipelineRunner(config).run())
    try:
        await asyncio.wait_for(second_extracted.wait(), timeout=30)
        assert calls == 1
        assert active == 1
        release_first.set()
        ast, _, _ = await asyncio.wait_for(task, timeout=30)
        assert calls == 2
        assert maximum_active == 1
        assert [block.page for block in ast.blocks] == [1, 2]
    finally:
        release_first.set()
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_success_completed_during_shutdown_is_cached(config):
    config.concurrency.sliding_window_size = 3
    started = asyncio.Event()

    async def worker(chunk_index, page_numbers, **kwargs):
        if page_numbers == [1]:
            await started.wait()
            raise LlmInferenceException("page 1 failed")
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            return result_for(chunk_index, page_numbers)

    with patch("docforge.pipeline.process_chunk_with_llm", side_effect=worker):
        with pytest.raises(LlmInferenceException, match="page 1 failed"):
            await PipelineRunner(config).run()

    assert cache_for(config).is_chunk_cached((2, 2))


@pytest.mark.asyncio
async def test_extraction_worker_deduplicates_assets_across_requests(tmp_path):
    pdf_path = tmp_path / "images.pdf"
    doc = fitz.open()
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 32, 32), False)
    pix.clear_with(80)
    image = pix.tobytes("png")
    for _ in range(2):
        page = doc.new_page()
        page.insert_image(fitz.Rect(40, 40, 72, 72), stream=image)
    doc.save(pdf_path)
    doc.close()
    worker = ExtractionWorker()
    try:
        results = []
        for page_number in (1, 2):
            results.append(
                await worker.extract(
                    {
                        "pdf_path": str(pdf_path),
                        "chunk_index": page_number - 1,
                        "page_numbers": [page_number],
                        "cache_chunk_dir": str(tmp_path / f"render-{page_number}"),
                        "assets_dir": str(tmp_path / "assets"),
                        "dpi": 72,
                    }
                )
            )
        first, second = (result.extracted_assets[0] for result in results)
        assert not first.is_deduplicated
        assert second.is_deduplicated
        assert first.file_path == second.file_path
        assert Path(first.file_path).is_file()
    finally:
        await worker.stop(force=True)
        worker.close_streams()


@pytest.mark.asyncio
async def test_extraction_worker_preserves_document_errors(tmp_path):
    worker = ExtractionWorker()
    request = {
        "pdf_path": str(tmp_path / "missing.pdf"),
        "chunk_index": 0,
        "page_numbers": [1],
        "cache_chunk_dir": str(tmp_path / "render"),
        "assets_dir": str(tmp_path / "assets"),
        "dpi": 72,
    }
    try:
        with pytest.raises(FileNotFoundError):
            await worker.extract(request)
        Path(request["pdf_path"]).write_text("not a PDF")
        with pytest.raises(CorruptedPdfException):
            await worker.extract(request)
    finally:
        await worker.stop()
        worker.close_streams()


@pytest.mark.asyncio
async def test_sigint_during_extraction_stops_worker(config, tmp_path, monkeypatch):
    class InterruptSentinel(Exception):
        pass

    marker = tmp_path / "worker-started"
    processes = []
    real_popen = subprocess.Popen
    script = (
        "import pathlib,sys,time; sys.stdin.readline(); "
        "pathlib.Path(sys.argv[1]).write_text('started'); time.sleep(60)"
    )

    def start_blocked_worker(_args, **kwargs):
        process = real_popen([sys.executable, "-u", "-c", script, str(marker)], **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr("docforge.stages.async_extraction.subprocess.Popen", start_blocked_worker)
    monkeypatch.setattr("docforge.pipeline.KeyboardInterrupt", InterruptSentinel, raising=False)
    runner = PipelineRunner(config)
    task = asyncio.create_task(runner.run())
    try:
        async with asyncio.timeout(30):
            while not marker.exists():
                await asyncio.sleep(0.05)
        runner.handle_sigint()
        with pytest.raises(InterruptSentinel):
            await asyncio.wait_for(task, timeout=15)
        assert processes and processes[0].poll() is not None
        assert not list(Path(config.cache_dir_path).rglob("page_*.png"))
        assert not runner._active_tasks
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)


@pytest.mark.asyncio
async def test_repeated_cancellation_stops_extraction_and_releases_resources(config, tmp_path, monkeypatch):
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(max_workers=1))
    marker = tmp_path / "worker-started"
    processes = []
    real_popen = subprocess.Popen
    real_stop = ExtractionWorker.stop
    stopping = asyncio.Event()
    continue_stop = asyncio.Event()
    script = (
        "import pathlib,sys,time; sys.stdin.readline(); "
        "pathlib.Path(sys.argv[1]).write_text('started'); time.sleep(60)"
    )

    def start_blocked_worker(_args, **kwargs):
        process = real_popen([sys.executable, "-u", "-c", script, str(marker)], **kwargs)
        processes.append(process)
        return process

    async def gated_stop(self, force=False):
        if force:
            stopping.set()
            await continue_stop.wait()
        await real_stop(self, force)

    async def wait_for_marker():
        while not marker.exists():
            await asyncio.sleep(0.05)

    monkeypatch.setattr("docforge.stages.async_extraction.subprocess.Popen", start_blocked_worker)
    monkeypatch.setattr(ExtractionWorker, "stop", gated_stop)
    runner = PipelineRunner(config)
    task = asyncio.create_task(runner.run())
    try:
        await asyncio.wait_for(wait_for_marker(), timeout=30)
        task.cancel()
        await asyncio.wait_for(stopping.wait(), timeout=10)
        task.cancel()
        continue_stop.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=15)
        assert processes and processes[0].poll() is not None
        assert not list(Path(config.cache_dir_path).rglob("page_*.png"))
        assert not runner._active_tasks
    finally:
        continue_stop.set()
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
