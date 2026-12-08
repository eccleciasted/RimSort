from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.utils.generic import (
    apply_launch_prefix,
    platform_specific_open,
    restart_application,
)


class TestPlatformSpecificOpen:
    @pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
    @pytest.mark.parametrize("as_string", [False, True])
    def test_missing_path_warns_without_opening(
        self, tmp_path: Path, platform: str, as_string: bool
    ) -> None:
        missing = tmp_path / "missing" / "mods"
        path = str(missing) if as_string else missing
        with (
            patch("app.utils.generic.sys") as mock_sys,
            patch("app.utils.generic.os.startfile", create=True) as startfile,
            patch("app.utils.generic.subprocess.Popen") as popen,
            patch("app.utils.generic.dialogue.show_warning") as warning,
        ):
            mock_sys.platform = platform

            platform_specific_open(path)

            warning.assert_called_once_with(
                title="Path not found",
                text="The selected path does not exist.",
                details=str(missing),
            )
            startfile.assert_not_called()
            popen.assert_not_called()


class TestRestartApplication:
    def test_frozen_reuses_executable_directly(self) -> None:
        with (
            patch("app.utils.generic.sys") as mock_sys,
            patch("app.utils.generic.subprocess.Popen") as mock_popen,
            patch("app.utils.generic.QApplication") as mock_qapp,
        ):
            mock_sys.frozen = True
            mock_sys.executable = "C:\\RimSort\\RimSort.exe"
            mock_sys.argv = ["C:\\RimSort\\RimSort.exe", "--extra"]
            mock_qapp.instance.return_value = MagicMock()

            restart_application()

            mock_popen.assert_called_once_with(["C:\\RimSort\\RimSort.exe", "--extra"])


class TestApplyLaunchPrefix:
    """Cover RIMSORT_LAUNCH_PREFIX handling for packaged builds that must
    launch executables inside an FHS environment (e.g. Nix steam-run)."""

    def test_multiword_prefix_is_shell_split(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("RIMSORT_LAUNCH_PREFIX", "run --env='A B' --")
        monkeypatch.setattr("app.utils.generic.platform.system", lambda: "Linux")

        program, args = apply_launch_prefix("/games/RimWorld", [])

        assert program == "run"
        assert args == ["--env=A B", "--", "/games/RimWorld"]
