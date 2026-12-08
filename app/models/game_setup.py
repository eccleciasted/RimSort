from pathlib import Path

import msgspec

from app.utils.app_info import AppInfo
from app.utils.constants import DEFAULT_INSTANCE_NAME, INSTANCE_FOLDER_NAME


class GameSetup(msgspec.Struct):
    """Game locations and Steam options, shared by every instance."""

    game_folder: str = ""
    config_folder: str = ""
    local_folder: str = ""
    workshop_folder: str = ""
    run_args: str = ""
    steamcmd_auto_clear_depot_cache: bool = True
    steamcmd_install_path: str = str(
        Path(
            AppInfo().app_storage_folder / INSTANCE_FOLDER_NAME / DEFAULT_INSTANCE_NAME
        )
    )
    steamcmd_ignore: bool = False
    steam_client_integration: bool = False
    # Launch game via Steam protocol to enable Steam overlay
    launch_via_steam_protocol: bool = False
    initial_setup: bool = True
