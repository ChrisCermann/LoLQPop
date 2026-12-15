"""'Problem melden' in the web app: builds a report file the phone can share."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from ..config import DATA_DIR
from ..report import build_report, issue_url, report_name, save_report
from ..runtime import LOG_PATH
from .base import ActionError, Feature

log = logging.getLogger(__name__)


class ReportFeature(Feature):
    name = "report"

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self.log_path: Path = LOG_PATH
        self.folder: Path | None = DATA_DIR / "reports"  # None: do not keep a copy (demo)

    def create(self, description: str, snapshot: dict[str, Any], device: str = "") -> dict[str, Any]:
        """Report text, path, file name and GitHub link; also saved in the data folder. Blocking (reads the log)."""
        text = build_report(description, self.ctx.config, snapshot, self.log_path, device)
        name, path = report_name(), ""
        if self.folder is not None:
            try:
                path = str(save_report(text, self.folder, name))
            except OSError as exc:
                log.warning("Could not save report: %s", exc)
        log.info("Problem report created (%d characters)", len(text))
        return {"name": name, "path": path, "text": text, "issue_url": issue_url(description, snapshot, self.ctx.config)}

    async def action_create(self, payload: dict[str, Any]) -> dict[str, Any]:
        description = payload.get("text", "")
        device = payload.get("device", "")
        if not isinstance(description, str) or not isinstance(device, str):
            raise ActionError("Ungültige Beschreibung.")
        if not description.strip() and payload.get("from_pc") is not True:  # tray: described in the issue
            raise ActionError("Beschreib kurz, was passiert ist.")
        snapshot = self.ctx.snapshot()  # on the event loop, the log is read in a thread
        return await asyncio.to_thread(self.create, description, snapshot, device)
