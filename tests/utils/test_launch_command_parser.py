"""
Unit tests for the launch_command_parser module.

Tests the parsing of Steam-style %command% syntax including environment
variables, wrapper executables, and game arguments.
"""

from unittest.mock import patch

from app.utils.launch_command_parser import parse_launch_command


class TestParseCombinedUsage:
    """Tests for combined env vars, wrappers, and args."""

    def test_env_wrapper_and_args(self) -> None:
        result = parse_launch_command(
            "DXVK_HUD=1 gamemoderun %command% -logfile /tmp/log"
        )
        assert result.env_vars == {"DXVK_HUD": "1"}
        assert result.wrapper_commands == ["gamemoderun"]
        assert result.game_args == ["-logfile", "/tmp/log"]


class TestParseEdgeCases:
    """Tests for edge cases and error conditions."""

    def test_no_command_placeholder(self) -> None:
        """When no %command% is present, treat all tokens as game args."""
        result = parse_launch_command("-logfile /tmp/log")
        assert result.env_vars == {}
        assert result.wrapper_commands == []
        assert result.game_args == ["-logfile", "/tmp/log"]

    def test_unclosed_quotes(self) -> None:
        """Unclosed quotes should be handled gracefully."""
        result = parse_launch_command('VAR="unclosed %command%')
        # shlex will fail, fall back to treating as game args
        assert result.game_args == ['VAR="unclosed %command%']

    def test_complex_real_world_example(self) -> None:
        """Test a complex real-world Steam launch options example."""
        result = parse_launch_command(
            'PROTON_LOG=1 DXVK_HUD=fps mangohud gamemoderun %command% -logfile "/home/user/logs/rimworld.log" -popupwindow'
        )
        assert result.env_vars == {"PROTON_LOG": "1", "DXVK_HUD": "fps"}
        assert result.wrapper_commands == ["mangohud", "gamemoderun"]
        assert result.game_args == [
            "-logfile",
            "/home/user/logs/rimworld.log",
            "-popupwindow",
        ]


class TestParseWindowsBackslashPaths:
    """Tests for Windows backslash path handling (shlex fix)."""

    @patch("app.utils.launch_command_parser.sys")
    def test_backslash_path_preserved(self, mock_sys: object) -> None:
        """Backslash paths should not be mangled on Windows."""
        mock_sys.platform = "win32"  # type: ignore[attr-defined]
        result = parse_launch_command(
            r"-popupwindow -logfile C:\Users\lione\AppData\Local\RimSort"
        )
        assert result.game_args == [
            "-popupwindow",
            "-logfile",
            r"C:\Users\lione\AppData\Local\RimSort",
        ]

    def test_unix_not_affected(self) -> None:
        """Verify the fix is Windows-only and doesn't change Unix behavior."""
        result = parse_launch_command("-logfile /tmp/log -popupwindow")
        assert result.game_args == ["-logfile", "/tmp/log", "-popupwindow"]
