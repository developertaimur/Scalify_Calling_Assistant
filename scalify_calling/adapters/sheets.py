"""Google Sheets adapter placeholder. Not connected until authorized."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class SheetRow:
    stable_id: str
    values: dict[str, str]


class SheetsAdapter:
    def preview(self, spreadsheet_id: str, range_name: str) -> list[SheetRow]:
        raise NotImplementedError


class StubSheetsAdapter(SheetsAdapter):
    def preview(self, spreadsheet_id: str, range_name: str) -> list[SheetRow]:
        raise RuntimeError(
            "Google Sheets is not connected. Configure an authorized connection before sync."
        )


def get_sheets_adapter() -> SheetsAdapter:
    return StubSheetsAdapter()
