"""This module contains a collection of utility functions for working with git repositories."""

import datetime
import threading
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlparse

from loguru import logger
from PySide6.QtWidgets import QMessageBox

from app.utils.generic import check_internet_connection, delete_files_with_condition

# Import pygit2 (and its submodules) through the SSL-safe loader so libgit2's
# TLS certificate locations are initialized correctly in bundled builds. See
# app/utils/pygit2_loader.py and https://github.com/RimSort/RimSort/issues/2234.
from app.utils.pygit2_loader import (
    CheckoutStrategy,
    Repository,
    ResetMode,
    SortMode,
    pygit2,
)
from app.views.dialogue import InformationBox


class GitError(Exception):
    """Base exception for git operations."""

    def __init__(self, message: str, details: str | None = None):
        super().__init__(message)
        self.message = message
        self.details = details

    def __str__(self) -> str:
        if self.details:
            return f"{self.message}: {self.details}"
        return self.message


class GitOperationType(Enum):
    """Types of git operations for better error categorization."""

    DISCOVER = "discover"
    CLONE = "clone"
    PULL = "pull"
    STATUS = "status"
    COMMIT_INFO = "commit_info"


@dataclass
class GitOperationConfig:
    """Configuration for git operations."""

    notify_errors: bool = True
    fetch_timeout: int = 30  # Timeout for fetch operations in seconds
    connection_timeout: int = 10  # Timeout for connection checks in seconds

    @classmethod
    def create_silent(cls) -> GitOperationConfig:
        """Create a config that suppresses error notifications."""
        return cls(notify_errors=False)

    @classmethod
    def create_with_timeout(
        cls, fetch_timeout: int = 30, connection_timeout: int = 10
    ) -> GitOperationConfig:
        """Create a config with custom timeout values."""
        return cls(fetch_timeout=fetch_timeout, connection_timeout=connection_timeout)


def _fetch_with_timeout(repo: Repository, remote: pygit2.Remote, timeout: int) -> bool:
    """Fetch from remote with timeout handling.

    Args:
        repo: The git repository object.
        remote: The pygit2 remote object.
        timeout: Timeout in seconds.

    Returns:
        True if fetch was successful, False if timeout or error occurred.

    Raises:
        Exception: If the fetch operation fails with an error.
    """
    result: dict[str, Any] = {"success": False, "error": None}

    def fetch_target() -> None:
        try:
            remote.fetch()
            result["success"] = True
        except Exception as e:
            result["error"] = e

    fetch_thread = threading.Thread(target=fetch_target)
    fetch_thread.daemon = True
    fetch_thread.start()
    fetch_thread.join(timeout)

    if fetch_thread.is_alive():
        # Timeout occurred
        logger.warning(f"Fetch operation timed out after {timeout} seconds")
        # Prevent the repository from being freed while the C-level fetch is still running
        repo._has_hanging_threads = True  # type: ignore[attr-defined]
        return False

    if result["error"]:
        raise result["error"]

    return bool(result["success"])


def _handle_git_error(
    operation: GitOperationType,
    error: Exception,
    config: GitOperationConfig,
    context: str = "",
) -> None:
    error_msg = str(error)
    logger.error(
        f"Git {operation.value} operation failed{f' ({context})' if context else ''}: {error_msg}"
    )

    if config.notify_errors:
        title_map = {
            GitOperationType.DISCOVER: "Git Repository Discovery Error",
            GitOperationType.CLONE: "Git Clone Error",
            GitOperationType.PULL: "Git Pull Error",
            GitOperationType.STATUS: "Git Status Error",
            GitOperationType.COMMIT_INFO: "Git Commit Info Error",
        }

        InformationBox(
            title=title_map.get(operation, "Git Operation Error"),
            text=f"Failed to {operation.value} {context}".strip(),
            icon=QMessageBox.Icon.Critical,
            details=error_msg,
        ).exec()


@contextmanager
def git_repository(
    path: str | Path, config: GitOperationConfig | None = None
) -> Generator[Repository | None]:
    """Context manager for automatic repository cleanup.

    Args:
        path: Path to the git repository.
        config: Configuration for the operation.

    Yields:
        Repository object if found, otherwise None.
    """
    repo = git_discover(path, config)
    try:
        yield repo
    finally:
        if repo is not None:
            git_cleanup(repo)


class GitCloneResult(Enum):
    """Enumeration of possible results of a git clone operation."""

    CLONED = "Repository cloned successfully."
    PATH_NOT_DIR = "Failed to clone repository. The path is not a directory."
    PATH_NOT_EMPTY = "Failed to clone repository. The path is not empty."
    PATH_DELETE_ERROR = "Failed to delete the local directory."
    GIT_ERROR = "Failed to clone repository."

    def __str__(self) -> str:
        return self.value

    def __repr__(self) -> str:
        return self.value

    def is_successful(self) -> bool:
        """Check if the clone result indicates a successful operation."""
        return self == GitCloneResult.CLONED

    def is_error(self) -> bool:
        """Check if the clone result indicates an error."""
        return not self.is_successful()


class GitPullResult(Enum):
    """Enumeration of possible results of a git pull operation."""

    UP_TO_DATE = "Repository is already up to date."
    FAST_FORWARD = "Repository updated successfully with fast-forward merge."
    FORCE_CHECKOUT = "Repository updated successfully with force checkout."
    MERGE = "Repository updated successfully with merge."
    CONFLICT = "Conflicts encountered during merge."
    UNKNOWN = "Unknown merge analysis result."
    UNKNOWN_REMOTE = "Remote not found in the repository."
    GIT_ERROR = "Failed to pull updates from the repository."

    def __str__(self) -> str:
        return self.value

    def __repr__(self) -> str:
        return self.value

    def is_successful(self) -> bool:
        """Check if the pull result indicates a successful operation."""
        return self in {
            GitPullResult.UP_TO_DATE,
            GitPullResult.FAST_FORWARD,
            GitPullResult.FORCE_CHECKOUT,
            GitPullResult.MERGE,
        }

    def is_error(self) -> bool:
        """Check if the pull result indicates an error."""
        return self in {
            GitPullResult.CONFLICT,
            GitPullResult.UNKNOWN,
            GitPullResult.UNKNOWN_REMOTE,
            GitPullResult.GIT_ERROR,
        }


def get_config(config: GitOperationConfig | None) -> GitOperationConfig:
    """Helper to get or create a default GitOperationConfig."""
    if config is None:
        return GitOperationConfig()
    return config


def git_discover(
    path: str | Path, config: GitOperationConfig | None = None
) -> Repository | None:
    """Discover a git repository at a given path.

    Args:
        path: The path to discover the git repository.
        config: Configuration for the operation.

    Returns:
        The repository object if found, otherwise None.
    """
    config = get_config(config)

    path_str = str(path)
    logger.info(f"Attempting to discover git repository at: {path_str}")

    try:
        repo_path = pygit2.discover_repository(path_str)
        if repo_path is None:
            logger.info(f"No git repository found at: {path_str}")
            return None

        logger.info(f"Git repository found at: {repo_path}")
        return Repository(repo_path)

    except pygit2.GitError as e:
        _handle_git_error(
            GitOperationType.DISCOVER, e, config, context=f"repository at: {path_str}"
        )
        return None


@dataclass
class ParsedGitUrl:
    """Parsed components of a git URL.

    :param clone_url: The URL suitable for git clone (browse suffixes stripped).
    :param branch: The branch name extracted from the URL, or None.
    :param repo_name: The repository folder name (without .git suffix).
    """

    clone_url: str
    branch: str | None
    repo_name: str


_TWO_SEGMENT_BROWSE_HOSTS = {
    "github.com",
    "www.github.com",
    "gitlab.com",
    "www.gitlab.com",
}


def parse_git_url(repo_url: str) -> ParsedGitUrl | None:
    """Parse a git URL, handling GitHub/GitLab browse URLs.

    Extracts the clone URL, optional branch, and repository name from URLs
    that may include browse-path suffixes like ``/tree/<branch>``.

    :param repo_url: A git remote URL or hosting-site browse URL.
    :return: Parsed components, or None if the URL is invalid.

    Examples:
        >>> parse_git_url("https://github.com/user/repo.git")
        ParsedGitUrl(clone_url='https://github.com/user/repo.git', branch=None, repo_name='repo')
        >>> parse_git_url("https://github.com/user/repo/tree/dev-1.6")
        ParsedGitUrl(clone_url='https://github.com/user/repo', branch='dev-1.6', repo_name='repo')
        >>> parse_git_url("git@github.com:user/repo.git")
        ParsedGitUrl(clone_url='git@github.com:user/repo.git', branch=None, repo_name='repo')
        >>> parse_git_url("invalid-url") is None
        True
    """
    if not repo_url or not isinstance(repo_url, str):
        return None

    try:
        if repo_url.startswith(("git://", "http://", "https://")):
            return _parse_https_git_url(repo_url)
        elif repo_url.startswith("git@"):
            return _parse_ssh_git_url(repo_url)
        else:
            return None
    except Exception as e:
        logger.warning(f"Failed to parse git URL '{repo_url}': {e}")
        return None


def _parse_https_git_url(repo_url: str) -> ParsedGitUrl | None:
    """Parse a URL-style git remote, stripping known browse-path suffixes."""
    parsed = urlparse(repo_url)
    segments = [s for s in parsed.path.strip("/").split("/") if s]

    if not parsed.hostname or not segments:
        return None

    is_browse_host = parsed.hostname.lower() in _TWO_SEGMENT_BROWSE_HOSTS
    if is_browse_host:
        # GitHub-style browse URLs identify the repository as owner/repo.
        if len(segments) < 2:
            return None
        clone_segments = segments[:2]
    else:
        # Plain git servers may mount repositories at any path depth.
        clone_segments = segments

    repo_with_ext = clone_segments[-1]
    repo_name = repo_with_ext.removesuffix(".git")

    branch: str | None = None
    if is_browse_host and len(segments) >= 4 and segments[2] in ("tree", "blob"):
        branch = "/".join(segments[3:])

    clone_path = f"/{'/'.join(clone_segments)}"
    clone_url = parsed._replace(path=clone_path, query="", fragment="").geturl()

    return ParsedGitUrl(clone_url=clone_url, branch=branch, repo_name=repo_name)


def _parse_ssh_git_url(repo_url: str) -> ParsedGitUrl | None:
    """Parse an SSH git URL (git@host:user/repo.git)."""
    if ":" not in repo_url:
        return None

    path = repo_url.split(":")[-1]
    if not path:
        return None

    repo_name = Path(path).name.removesuffix(".git")
    if not repo_name:
        return None

    return ParsedGitUrl(clone_url=repo_url, branch=None, repo_name=repo_name)


def git_get_repo_name(repo_url: str) -> str:
    """Gets the repository folder name from a git URL.

    Handles GitHub/GitLab browse URLs that include ``/tree/<branch>``
    path segments, extracting the actual repository name rather than the
    branch name.

    :param repo_url: The URL of the repository.
    :return: The repository folder name, or an empty string if invalid.

    Examples:
        >>> git_get_repo_name("https://github.com/user/repo.git")
        'repo'
        >>> git_get_repo_name("git@github.com:user/repo.git")
        'repo'
        >>> git_get_repo_name("https://github.com/user/repo/tree/dev-1.6")
        'repo'
        >>> git_get_repo_name("invalid-url")
        ''
    """
    result = parse_git_url(repo_url)
    if result is None:
        logger.warning(f"Invalid repository URL: {repo_url}")
        return ""

    logger.debug(f"Extracted repository name '{result.repo_name}' from URL: {repo_url}")
    return result.repo_name


def git_clone(
    repo_url: str,
    repo_path: str | Path,
    checkout_branch: str | None = None,
    depth: int = 1,
    force: bool = False,
    config: GitOperationConfig | None = None,
) -> tuple[Repository | None, GitCloneResult]:
    """Clone a git repository.

    Args:
        repo_url: The URL of the repository to clone.
        repo_path: The path to clone the repository to.
        checkout_branch: The branch to checkout if any.
        depth: The clone depth.
        force: Whether to force the clone operation, even if the path is not empty.
        config: Configuration for the operation.

    Returns:
        Tuple of (repository object if successful, result enum).
    """
    config = get_config(config)

    logger.info(f"Attempting git cloning: {repo_url} to {repo_path}")
    repo_path_str = str(repo_path)
    repo_path_obj = Path(repo_path_str)

    # Validate path
    if repo_path_obj.exists() and not repo_path_obj.is_dir():
        error_msg = "The path is not a directory."
        logger.error(
            f"Failed to clone repository: {repo_url} to {repo_path} - {error_msg}"
        )
        _handle_git_error(
            GitOperationType.CLONE,
            ValueError(error_msg),
            config,
            context=f"cloning {repo_url} to {repo_path}",
        )
        return None, GitCloneResult.PATH_NOT_DIR

    # Check if directory is empty
    if repo_path_obj.exists() and any(repo_path_obj.iterdir()):
        if not force:
            error_msg = f"The path is not empty: {repo_path}"
            logger.error(
                f"Failed to clone repository: {repo_url} to {repo_path} - {error_msg}"
            )
            _handle_git_error(
                GitOperationType.CLONE,
                ValueError(error_msg),
                config,
                context=f"cloning {repo_url} to {repo_path}",
            )
            return None, GitCloneResult.PATH_NOT_EMPTY
        else:
            # Force the clone operation by deleting the directory
            logger.warning(
                f"Force cloning repository by deleting the local directory: {repo_path}"
            )

            # Attempt deletion
            success = delete_files_with_condition(
                repo_path_str, lambda file: not file.endswith(".dds")
            )

            if not success:
                logger.error(f"Failed to delete the local directory: {repo_path}")

                return None, GitCloneResult.PATH_DELETE_ERROR

    try:
        repo = pygit2.clone_repository(
            repo_url, repo_path_str, checkout_branch=checkout_branch, depth=depth
        )
        # Wrap the returned repo in the Python wrapper class for type consistency
        repo = Repository(repo_path_str)
        return repo, GitCloneResult.CLONED
    except pygit2.GitError as e:
        _handle_git_error(
            GitOperationType.CLONE,
            e,
            config,
            context=f"cloning {repo_url} to {repo_path}",
        )
        return None, GitCloneResult.GIT_ERROR


def git_check_updates(
    repo: Repository, config: GitOperationConfig | None = None
) -> pygit2.Walker | None:
    """Check for updates in a git repository in the current branch.

    Args:
        repo: The repository to check for updates in.
        config: Configuration for the operation.

    Returns:
        A walker object if updates are found, otherwise None.
    """
    config = get_config(config)

    logger.info(f"Checking for updates in git repository: {repo.path}")

    try:
        # Check if we have a valid HEAD
        if repo.head_is_unborn:
            logger.info("Repository has no commits, cannot check for updates")
            return None

        # Get the origin remote
        try:
            remote = repo.remotes["origin"]
        except KeyError:
            logger.warning("No 'origin' remote found in repository")
            return None  # Fetch updates from remote with timeout
        try:
            if not _fetch_with_timeout(repo, remote, config.fetch_timeout):
                logger.error(
                    f"Fetch operation timed out after {config.fetch_timeout} seconds"
                )
                return None
        except Exception as e:
            logger.error(f"Fetch operation failed: {e!s}")
            return None

        # Get current branch
        current_branch = repo.head.shorthand
        remote_ref = f"refs/remotes/origin/{current_branch}"

        # Check if remote branch exists
        try:
            remote_oid = repo.references[remote_ref].resolve().target
        except KeyError:
            logger.info(f"Remote branch 'origin/{current_branch}' not found")
            return None

        local_oid = repo.head.target

        if local_oid == remote_oid:
            logger.info("No updates found in the repository.")
            return None

        logger.info("Updates found in the repository.")
        walker = repo.walk(remote_oid, SortMode.TOPOLOGICAL)
        walker.hide(local_oid)
        return walker

    except pygit2.GitError as e:
        _handle_git_error(
            GitOperationType.PULL,
            e,
            config,
            context=f"updates check for repository: {repo.path}",
        )
        return None


def git_pull(
    repo: Repository,
    remote_name: str = "origin",
    branch: str | None = None,
    reset_working_tree: bool = True,
    force: bool = False,
    config: GitOperationConfig | None = None,
) -> GitPullResult:
    """Pull updates from a git repository.

    Args:
        repo: The repository to pull updates from.
        remote_name: The name of the remote to pull from.
        branch: The branch to pull from.
        reset_working_tree: Whether to discard uncommitted changes.
        force: Whether to force the pull operation via forced checkout.
        config: Configuration for the operation.

    Returns:
        Result of the pull operation.
    """
    config = get_config(config)

    logger.info(f"Pulling updates from git repository: {repo.path}")

    if branch is None:
        try:
            branch = repo.head.shorthand
        except pygit2.GitError:
            logger.error("No active branch found or repository is empty")
            return GitPullResult.GIT_ERROR  # Find the specified remote
    remote = None
    for r in repo.remotes:
        if r.name == remote_name:
            remote = r
            break

    if remote is None:
        logger.error(f"Remote '{remote_name}' not found in the repository: {repo.path}")
        return GitPullResult.UNKNOWN_REMOTE

    try:
        # Check network connectivity first
        if not check_internet_connection(timeout=config.connection_timeout):
            logger.warning("No network connectivity detected")
            return GitPullResult.GIT_ERROR

        # Fetch updates from remote with timeout
        try:
            if not _fetch_with_timeout(repo, remote, config.fetch_timeout):
                logger.error(
                    f"Fetch operation timed out after {config.fetch_timeout} seconds"
                )
                return GitPullResult.GIT_ERROR
        except Exception as e:
            _handle_git_error(
                GitOperationType.PULL,
                e,
                config,
                context=f"fetch for repository: {repo.path}",
            )
            return GitPullResult.GIT_ERROR

        # Get remote branch reference
        remote_ref = f"refs/remotes/{remote.name}/{branch}"
        try:
            remote_master_id = repo.lookup_reference(remote_ref).resolve().target
        except KeyError:
            logger.error(f"Remote branch '{remote.name}/{branch}' not found")
            return GitPullResult.GIT_ERROR

        # Analyze merge situation
        merge_result, _ = repo.merge_analysis(remote_master_id)

        if merge_result & pygit2.enums.MergeAnalysis.UP_TO_DATE:
            if reset_working_tree:
                logger.debug(
                    "Working tree is up to date, but reset requested — performing hard reset"
                )
                repo.reset(repo.head.target, ResetMode.HARD)
            logger.info("Repository is already up to date.")
            return GitPullResult.UP_TO_DATE

        repo_get = repo.get(remote_master_id)
        if repo_get is None:
            raise pygit2.GitError("Failed to get remote commit object.")

        if force:
            logger.debug("Forcing merge operation.")
            repo.checkout_tree(repo_get, strategy=CheckoutStrategy.FORCE)
            repo.head.set_target(remote_master_id)
            logger.info("Repository updated successfully with force checkout.")
            return GitPullResult.FORCE_CHECKOUT

        if reset_working_tree:
            logger.debug("Resetting working tree.")
            repo.reset(repo.head.target, ResetMode.HARD)

        if merge_result & pygit2.enums.MergeAnalysis.FASTFORWARD:
            repo.checkout_tree(repo_get)
            repo.head.set_target(remote_master_id)
            logger.info("Repository updated successfully with fast-forward merge.")
            return GitPullResult.FAST_FORWARD

        elif merge_result & pygit2.enums.MergeAnalysis.NORMAL:
            repo.merge(remote_master_id)

            # Check for conflicts
            if repo.index.conflicts is not None:
                logger.warning("Conflicts encountered during merge.")

                conflict_files = []
                for conflict in repo.index.conflicts:
                    try:
                        conflict_file = conflict[0]
                        path_value = getattr(conflict_file, "path", None)
                        if path_value:
                            conflict_files.append(path_value)
                            logger.warning(f"Conflict found in: {path_value}")
                        else:
                            logger.warning("Conflict found in unknown file")
                    except Exception:
                        logger.warning("Conflict found in unknown file")

                if config.notify_errors:
                    if conflict_files:
                        logger.error(
                            f"Git merge conflicts in files: {', '.join(conflict_files)}"
                        )
                    else:
                        logger.error("Multiple git merge conflicts detected")

                # Abort the merge to reset repository state
                try:
                    repo.state_cleanup()
                    repo.checkout_head(strategy=CheckoutStrategy.FORCE)
                    logger.info(
                        "Aborted merge due to conflicts and reset repository state."
                    )
                except Exception:
                    logger.exception("Failed to abort merge and reset state")

                return GitPullResult.CONFLICT
            else:
                # No conflicts - complete the merge
                user = repo.default_signature
                tree = repo.index.write_tree()
                repo.create_commit(
                    "HEAD",
                    user,
                    user,
                    f"Merge branch '{branch}' from {remote.name}",
                    tree,
                    [repo.head.target, remote_master_id],
                )
                logger.info("Repository updated successfully with merge.")

            repo.state_cleanup()
            return GitPullResult.MERGE
        else:
            logger.error("Unknown merge analysis result.")
            return GitPullResult.UNKNOWN

    except pygit2.GitError as e:
        _handle_git_error(
            GitOperationType.PULL, e, config, context=f"repository: {repo.path}"
        )
        return GitPullResult.GIT_ERROR


def git_get_commit_info(
    repo: Repository,
    commit_id: str | None = None,
    config: GitOperationConfig | None = None,
) -> dict[str, Any] | None:
    """Get information about a specific commit.

    Args:
        repo: The repository to get commit info from.
        commit_id: The commit ID to get info for. If None, uses HEAD.
        config: Configuration for the operation.

    Returns:
        Dictionary containing commit information:
        {
            "id": str,
            "short_id": str,
            "message": str,
            "subject": str,  # First line of commit message
            "body": str,     # Rest of commit message
            "author": dict,
            "committer": dict,
            "parents": List[str],
            "timestamp": int
        }
        Returns None if error occurs.
    """
    config = get_config(config)

    try:
        if commit_id is None:
            if repo.head_is_unborn:
                logger.info("Repository has no commits yet")
                return None
            commit = cast(pygit2.Commit, repo[repo.head.target])
        else:
            commit = cast(pygit2.Commit, repo[commit_id])

        message_lines = commit.message.strip().split("\n", 1)
        subject = message_lines[0]
        body = message_lines[1].strip() if len(message_lines) > 1 else ""

        commit_info = {
            "id": str(commit.id),
            "short_id": str(commit.id)[:7],
            "message": commit.message.strip(),
            "subject": subject,
            "body": body,
            "author": {
                "name": commit.author.name,
                "email": commit.author.email,
                "time": commit.author.time,
            },
            "committer": {
                "name": commit.committer.name,
                "email": commit.committer.email,
                "time": commit.committer.time,
            },
            "parents": [str(parent) for parent in commit.parent_ids],
            "timestamp": commit.commit_time,
        }

        logger.debug(f"Retrieved commit info for: {commit_info['short_id']}")
        return commit_info

    except (pygit2.GitError, KeyError, ValueError) as e:
        _handle_git_error(
            GitOperationType.COMMIT_INFO,
            e,
            config,
            context=f"commit {commit_id or 'HEAD'}",
        )
        return None


def git_cleanup(repo: Repository) -> None:
    """Clean up the repository state and free resources.

    Args:
        repo: The repository to clean up.
    """
    if getattr(repo, "_has_hanging_threads", False):
        logger.warning(
            f"Skipping repo.free() for {repo.path} because of hanging fetch thread"
        )
        return

    repo.state_cleanup()
    repo.free()
    logger.debug(f"Git repository cleaned up: {repo.path}")


def get_latest_commit_info(repo: Repository, short_format: bool = True) -> str:
    """
    Get the latest commit information from a git repository.
    Args:
        repo: pygit2.Repository Object
        short_format: Whether to use short format (only show hash and message)

    Returns:
        str: Formatted commit information
    """
    try:
        # Get the HEAD commit
        head = repo.head
        commit = repo[head.target]

        # Check if the returned object is a Commit type
        if isinstance(commit, pygit2.Commit):
            if short_format:
                short_hash = str(commit.id)[:7]
                message = commit.message.split("\n")[
                    0
                ]  # Only the first line of the message
                return f"{short_hash} {message}"
            else:
                short_hash = str(commit.id)[:7]
                message = commit.message.split("\n")[0]
                author = commit.author.name
                commit_time = datetime.datetime.fromtimestamp(commit.commit_time)  # noqa: DTZ006
                time_str = commit_time.strftime("%Y-%m-%d %H:%M")
                return f"{short_hash} - {message} ({author}, {time_str})"
        else:
            return "The HEAD is not a commit."

    except Exception as e:
        return f"Latest commit info unavailable: {e!s}"


def get_repository_latest_commit(
    repo_path: Path, config: GitOperationConfig
) -> tuple[bool, str | None, str | None]:
    try:
        with git_repository(repo_path, config) as repo:
            if repo is None:
                return False, None, "Invalid git repository"

            commit_info = get_latest_commit_info(repo, short_format=True)
            return True, commit_info, None

    except Exception as e:
        error_msg = str(e)
        logger.error(f"Error getting latest commit for {repo_path}: {error_msg}")
        return False, None, error_msg


__all__ = [
    "ParsedGitUrl",
    "get_latest_commit_info",
    "get_repository_latest_commit",
    "git_check_updates",
    "git_cleanup",
    "git_get_commit_info",
    "git_pull",
    "git_repository",
    "parse_git_url",
    "pygit2",
]
