from typing import Any

from loguru import logger
from PySide6.QtGui import QColor

from app.controllers.metadata_controller import MetadataController
from app.models.metadata.metadata_db import AuxMetadataEntry
from app.models.metadata.metadata_structure import AboutXmlMod, ModType
from app.models.settings import Settings
from app.utils.mod_utils import resolve_workshop_updated_timestamp


class CustomListWidgetItemMetadata:
    """
    A class to store metadata for CustomListWidgetItem.
    """

    def __init__(
        self,
        path: str,
        settings: Settings,
        errors_warnings: str = "",
        errors: str = "",
        warnings: str = "",
        warning_toggled: bool = False,
        filtered: bool = False,
        hidden_by_filter: bool = False,
        user_notes: str = "",
        invalid: bool | None = None,
        mismatch: bool | None = None,
        mod_color: QColor | None = None,
        mod_tags: list[str] | None = None,
        alternative: str | None = None,
        list_type: str | None = None,
        aux_entry: AuxMetadataEntry | None = None,
    ) -> None:
        """
        Must provide a path, the rest is optional.

        Unless explicitly provided, invalid and mismatch are automatically set based on the path using metadata controller.

        :param path: str, the path of the mod which corresponds to a mod's metadata key
        :param settings: Settings, settings model instance
        :param errors_warnings: a string of errors and warnings
        :param errors: a string of errors for the notification tooltip
        :param warnings: a string of warnings for the notification tooltip
        :param warning_toggled: a bool representing if the warning/error icons are toggled off
        :param filtered: a bool representing whether the widget's item is filtered
        :param hidden_by_filter: a bool representing whether the widget's item is hidden because of a filter
        :param invalid: a bool representing whether the widget's item is an invalid mod
        :param user_notes: str, representing the users own notes for this mod
        :param mismatch: a bool representing whether the widget's item has a version mismatch
        :param mod_color: QColor, the color of the mod's text/background in the modlist
        :param alternative: a string representing whether the widget's item has an alternative mod
        :param aux_entry: the mod's Aux Metadata DB entry, source of color, notes, tags and warning toggle
        """
        # Do not cache the metadata controller, aux metadata controller or settings controller
        # They will cause freezes/crashes when dragging mods from inactive->active or vice versa

        # Metadata attributes
        self.path = path
        self.errors_warnings = errors_warnings
        self.errors = errors
        self.warnings = warnings
        self.filtered = filtered
        self.hidden_by_filter = hidden_by_filter
        self.warning_toggled = warning_toggled or (
            aux_entry is not None and aux_entry.ignore_warnings
        )
        self.invalid = (
            invalid if invalid is not None else self.get_invalid_by_path(path)
        )
        self.mismatch = (
            mismatch if mismatch is not None else self.get_mismatch_by_path(path)
        )
        if mod_color is None and aux_entry is not None and aux_entry.color_hex:
            mod_color = QColor(aux_entry.color_hex)
        self.mod_color = mod_color
        self.alternative = (
            alternative
            if alternative is not None
            else self.get_alternative_by_path(path)
        )
        if mod_tags is None:
            mod_tags = sorted(t.tag for t in aux_entry.tags) if aux_entry else []
        self.mod_tags = mod_tags
        # Workshop update timestamp, only resolved when the indicator is enabled
        self.updated_timestamp: int | None = (
            self.get_updated_timestamp_by_path(path, aux_entry)
            if settings.mod_list_updated_indicator
            else None
        )
        # Startup impact (per-mod load time), stamped during the bulk
        # errors/warnings recompute when the feature is enabled
        self.startup_impact_s: float | None = None
        self.startup_impact_tooltip: str = ""
        # Persist list type for UI logic that depends on which list the item is in (Active/Inactive)
        self.list_type = list_type
        self.user_notes = user_notes or (aux_entry.user_notes if aux_entry else "")

    def get_invalid_by_path(self, path: str) -> bool:
        """
        Get the invalid status of the mod by its path.

        :param path: str, the path of the mod
        :return: bool, the invalid status of the mod
        """
        metadata_controller = MetadataController.instance()
        try:
            mod = metadata_controller.get_mod(path)
            if mod is None:
                return False
            return not isinstance(mod, AboutXmlMod)
        except KeyError:
            logger.error(f"Path {path} not found in metadata")
            return False

    def get_mismatch_by_path(self, path: str) -> bool:
        """
        Get the version mismatch status of the mod by its path.

        :param path: str, the path of the mod
        :return: bool, the version mismatch status of the mod
        """
        metadata_controller = MetadataController.instance()
        try:
            return metadata_controller.is_version_mismatch(path)
        except KeyError:
            logger.error(f"Path {path} not found in metadata")
            return False

    def get_updated_timestamp_by_path(
        self, path: str, aux_entry: AuxMetadataEntry | None
    ) -> int | None:
        """
        Get the workshop update timestamp for the mod by its path.

        Only Steam Workshop / SteamCMD mods have a meaningful workshop update
        time; every other source (local, git, Ludeon) returns None so the
        "recently updated" indicator never shows for them.

        :param path: str, the path of the mod
        :return: int | None, the epoch update timestamp, or None if unavailable
        """
        metadata_controller = MetadataController.instance()
        try:
            mod = metadata_controller.get_mod(path)
        except KeyError:
            logger.error(f"Path {path} not found in metadata")
            return None
        if mod is None or mod.mod_type not in (
            ModType.STEAM_WORKSHOP,
            ModType.STEAM_CMD,
        ):
            return None
        return resolve_workshop_updated_timestamp(aux_entry)

    def get_alternative_by_path(self, path: str) -> str | None:
        """
        Get the "has alternative" status of the mod by its path.

        :param path: str, the path of the mod
        :return: None if there is no alternative, otherwise the replacement string.
        """
        metadata_controller = MetadataController.instance()
        try:
            mr = metadata_controller.has_alternative_mod(path)
            if mr is None:
                return None
            return f"{mr.name} ({mr.pfid}) by {mr.author}"

        except KeyError:
            logger.info(f"Path {path} not found in metadata - probably non-steam mod")
            return None

    def __getitem__(self, key: str) -> Any:
        """
        Get the value of the attribute by key.

        :param key: str, the attribute name
        :return: Any, the value of the attribute
        """
        return getattr(self, key)

    def __setitem__(self, key: str, value: Any) -> None:
        """
        Set the value of the attribute by key.

        :param key: str, the attribute name
        :param value: Any, the value to set
        """
        setattr(self, key, value)
