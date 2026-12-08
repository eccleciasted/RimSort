"""Tests for git URL parsing utilities."""

from app.utils.git_utils import git_get_repo_name, parse_git_url


class TestParseGitUrl:
    """Tests for parse_git_url."""

    def test_https_url_with_tree_branch(self) -> None:
        result = parse_git_url(
            "https://github.com/vjikholg/RimWorld-RocketMan/tree/development-1.6-alpha"
        )
        assert result is not None
        assert result.clone_url == "https://github.com/vjikholg/RimWorld-RocketMan"
        assert result.branch == "development-1.6-alpha"
        assert result.repo_name == "RimWorld-RocketMan"

    def test_ssh_url(self) -> None:
        result = parse_git_url("git@github.com:user/repo.git")
        assert result is not None
        assert result.clone_url == "git@github.com:user/repo.git"
        assert result.branch is None
        assert result.repo_name == "repo"

    def test_url_with_slash_in_branch(self) -> None:
        result = parse_git_url("https://github.com/user/repo/tree/feature/my-branch")
        assert result is not None
        assert result.clone_url == "https://github.com/user/repo"
        assert result.branch == "feature/my-branch"
        assert result.repo_name == "repo"

    def test_private_host_preserves_arbitrary_path_depth(self) -> None:
        result = parse_git_url("https://repo.host/mods/rimworld/my-mod.git")
        assert result is not None
        assert result.clone_url == "https://repo.host/mods/rimworld/my-mod.git"
        assert result.repo_name == "my-mod"


class TestGitGetRepoName:
    """Tests for git_get_repo_name."""

    def test_browse_url_returns_repo_not_branch(self) -> None:
        name = git_get_repo_name("https://github.com/user/MyMod/tree/some-branch")
        assert name == "MyMod"
