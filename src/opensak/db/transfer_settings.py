"""
src/opensak/db/transfer_settings.py — named, saveable settings for moving and
copying caches to another database (#1499).

Stored like the file export settings (see export/file_export_settings), as
JSON files in <app data>/transfer_settings/, with the settings of the most
recent transfer kept as "… last used" — shared by Move and Copy. from_dict()
falls back to the default for every missing or invalid key, so older settings
keep loading when options are added.
"""

from __future__ import annotations

from dataclasses import dataclass, fields

from opensak.db.transfer import CUSTOM_FIELDS, IF_EXISTS, IF_MISSING, TransferOptions
from opensak.export.file_export_settings import FileExportProfile


@dataclass
class TransferSettings(TransferOptions):
    """All options of the Move/Copy Caches dialog."""

    open_target: bool = False       # switch to the target database afterwards

    def to_dict(self) -> dict:
        return {f.name: getattr(self, f.name) for f in fields(self)}

    @classmethod
    def from_dict(cls, data: dict) -> "TransferSettings":
        settings = cls()
        choices = {"if_exists": IF_EXISTS, "if_missing": IF_MISSING,
                   "custom_fields": CUSTOM_FIELDS}
        for f in fields(cls):
            value = data.get(f.name)
            if value in choices[f.name] if f.name in choices else isinstance(value, bool):
                setattr(settings, f.name, value)
        return settings


class TransferProfile(FileExportProfile):
    """A named TransferSettings, saved as JSON."""

    settings_class = TransferSettings
    dir_name = "transfer_settings"
