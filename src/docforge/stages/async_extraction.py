"""Manage the serial PDF extraction process without blocking the event loop."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
from typing import TypedDict

from docforge.exceptions import CorruptedPdfException, EncryptedPdfException, InvalidPageRangeException
from docforge.models.pipeline import ExtractionResult


class ExtractionRequest(TypedDict):
    pdf_path: str
    chunk_index: int
    page_numbers: list[int]
    cache_chunk_dir: str
    assets_dir: str
    dpi: int


class ExtractionWorker:
    def __init__(self) -> None:
        env = os.environ.copy()
        package_root = str(Path(__file__).resolve().parents[2])
        env["PYTHONPATH"] = os.pathsep.join(filter(None, (package_root, env.get("PYTHONPATH"))))
        self.process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "docforge.stages.extraction_worker",
                str(logging.getLogger("docforge").getEffectiveLevel()),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
            env=env,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )

    async def extract(self, request: ExtractionRequest) -> ExtractionResult:
        return await asyncio.to_thread(self._extract, request)

    def _extract(self, request: ExtractionRequest) -> ExtractionResult:
        if self.process.stdin is None or self.process.stdout is None:
            raise RuntimeError("PDF extraction worker streams are unavailable")
        self.process.stdin.write(json.dumps(request, ensure_ascii=True) + "\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            raise RuntimeError("PDF extraction worker exited without a response")
        response = json.loads(line)
        if not isinstance(response, dict):
            raise RuntimeError("PDF extraction worker returned an invalid response")
        if "error" in response:
            error_types = {
                "CorruptedPdfException": CorruptedPdfException,
                "EncryptedPdfException": EncryptedPdfException,
                "InvalidPageRangeException": InvalidPageRangeException,
                "FileNotFoundError": FileNotFoundError,
                "FileExistsError": FileExistsError,
                "IsADirectoryError": IsADirectoryError,
                "NotADirectoryError": NotADirectoryError,
                "PermissionError": PermissionError,
                "OSError": OSError,
                "ValueError": ValueError,
            }
            name = response.get("error_type")
            message = response["error"]
            if not isinstance(name, str) or not isinstance(message, str):
                raise RuntimeError("PDF extraction worker returned an invalid error")
            raise error_types.get(name, RuntimeError)(message)
        if "result" not in response:
            raise RuntimeError("PDF extraction worker returned no result")
        return ExtractionResult.model_validate(response["result"])

    async def stop(self, force: bool = False) -> None:
        if self.process.poll() is None:
            if force:
                try:
                    self.process.terminate()
                except ProcessLookupError:
                    pass
            elif self.process.stdin is not None:
                self.process.stdin.close()
            try:
                await asyncio.wait_for(self._wait_for_exit(), timeout=2)
            except TimeoutError:
                try:
                    self.process.kill()
                except ProcessLookupError:
                    pass
                await asyncio.wait_for(self._wait_for_exit(), timeout=2)

    async def _wait_for_exit(self) -> None:
        while self.process.poll() is None:
            await asyncio.sleep(0.05)

    def close_streams(self) -> None:
        if self.process.stdin is not None and not self.process.stdin.closed:
            self.process.stdin.close()
        if self.process.stdout is not None:
            self.process.stdout.close()
