"""RimWorld instances.

Each instance owns a RimWorld user data folder (Config, Saves, Scenarios...)
and a local Mods folder. The active instance's folders sit where RimWorld
expects them; the others are stored in RimSort's instances folder. Switching
moves the folders, which is a rename when both are on the same disk.
"""

import shutil
import subprocess
import sys
from pathlib import Path

import psutil
from loguru import logger
from PySide6.QtCore import QCoreApplication

from app.models.settings import Settings
from app.utils.app_info import AppInfo
from app.utils.constants import INSTANCE_FOLDER_NAME

USER_DATA = "UserData"
MODS = "Mods"
AUX_DB = "aux_metadata.db"
_CARRIED_PREFS = ("Prefs.xml", "KeyPrefs.xml")


class InstanceError(Exception):
    pass


def _tr(text: str) -> str:
    return QCoreApplication.translate("InstanceService", text)


def instance_folder(name: str) -> Path:
    return AppInfo().app_storage_folder / INSTANCE_FOLDER_NAME / name


def _live_folders(settings: Settings) -> dict[str, Path]:
    """Where RimWorld reads the active instance's folders from."""
    folders = {}
    if settings.game.config_folder:
        folders[USER_DATA] = Path(settings.game.config_folder).parent
    if settings.game.local_folder:
        folders[MODS] = Path(settings.game.local_folder)
    return folders


def _game_running() -> bool:
    for process in psutil.process_iter(attrs=["name"]):
        if (process.info["name"] or "").lower().startswith("rimworld"):
            return True
    return False


def _clone(src: Path, dst: Path) -> None:
    if sys.platform == "darwin":
        # APFS clone: instant and shares disk blocks until a file changes
        subprocess.run(["cp", "-cR", str(src), str(dst)], check=True)
    else:
        shutil.copytree(src, dst, symlinks=True)


def _move(src: Path, dst: Path) -> None:
    if dst.exists():
        raise InstanceError(_tr("{path} already exists.").format(path=dst))
    shutil.move(src, dst)


def _make_empty(key: str, dst: Path, settings: Settings) -> None:
    dst.mkdir(parents=True)
    if key != USER_DATA:
        return
    config = dst / "Config"
    config.mkdir()
    current_config = Path(settings.game.config_folder)
    for name in _CARRIED_PREFS:
        if (current_config / name).is_file():
            shutil.copy2(current_config / name, config / name)


def validate_name(settings: Settings, name: str) -> str | None:
    """Return why `name` can't be used, or None if it can."""
    if not name:
        return _tr("Enter a name.")
    if name.startswith(".") or any(c in name for c in "/\\:"):
        return _tr("Names can't start with a dot or contain / \\ or :")
    if any(n.lower() == name.lower() for n in settings.instances):
        return _tr("An instance with that name already exists.")
    return None


def create_instance(settings: Settings, name: str, copy_current: bool) -> None:
    folder = instance_folder(name)
    folder.mkdir(parents=True, exist_ok=True)
    for key, live in _live_folders(settings).items():
        if copy_current and live.exists():
            _clone(live, folder / key)
        else:
            _make_empty(key, folder / key, settings)
    if copy_current and settings.aux_db_path.exists():
        shutil.copy2(settings.aux_db_path, folder / AUX_DB)
    settings.instances.append(name)
    settings.save()
    logger.info(f"Created instance {name} (copy of current: {copy_current})")


def switch_instance(settings: Settings, name: str) -> None:
    if _game_running():
        raise InstanceError(_tr("Close RimWorld before switching instances."))
    current = instance_folder(settings.current_instance)
    target = instance_folder(name)
    current.mkdir(parents=True, exist_ok=True)
    done: list[tuple[Path, Path]] = []
    created: list[Path] = []
    try:
        for key, live in _live_folders(settings).items():
            if live.exists():
                _move(live, current / key)
                done.append((live, current / key))
            stored = target / key
            if stored.exists():
                _move(stored, live)
                done.append((stored, live))
            else:
                _make_empty(key, live, settings)
                created.append(live)
    except Exception:
        for path in created:
            shutil.rmtree(path)
        for src, dst in reversed(done):
            shutil.move(dst, src)
        raise
    settings.current_instance = name
    settings.save()
    logger.info(f"Switched to instance {name}")


def rename_instance(settings: Settings, old: str, new: str) -> None:
    src = instance_folder(old)
    dst = instance_folder(new)
    dst.mkdir(parents=True, exist_ok=True)
    for item in (USER_DATA, MODS, AUX_DB):
        if (src / item).exists():
            _move(src / item, dst / item)
    if not any(src.iterdir()):
        src.rmdir()
    settings.instances[settings.instances.index(old)] = new
    if settings.current_instance == old:
        settings.current_instance = new
    settings.save()


def delete_instance(settings: Settings, name: str) -> None:
    folder = instance_folder(name)
    for item in (USER_DATA, MODS):
        if (folder / item).exists():
            shutil.rmtree(folder / item)
    (folder / AUX_DB).unlink(missing_ok=True)
    if folder.exists() and not any(folder.iterdir()):
        folder.rmdir()
    settings.instances.remove(name)
    settings.save()
    logger.info(f"Deleted instance {name}")
