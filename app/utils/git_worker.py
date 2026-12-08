import gc
from pathlib import Path
from typing import Any

from loguru import logger
from PySide6.QtCore import QObject, QRunnable, QThread, Signal, Slot

from app.utils import git_utils
from app.utils.git_utils import GitOperationConfig

# Base classes and common utilities


class BaseBatchSignals(QObject):
    """Base signals for batch operations"""

    finished = Signal(object)  # emits batch results

    def __init__(self) -> None:
        super().__init__()


class BatchOperationResult:
    """Base class for batch operation results"""

    def __init__(self, successful: list[Path], failed: list[tuple[Path, str]]):
        self.successful = successful
        self.failed = failed

    @property
    def success_count(self) -> int:
        return len(self.successful)


def handle_worker_error(operation_name: str, repo_path: str, error: Exception) -> str:
    """Common error handling for worker operations"""
    error_msg = f"Unexpected error during {operation_name}: {error!s}"
    logger.error(f"{error_msg} in {repo_path}")
    return error_msg


def process_batch_repository(
    repo_path: Path,
    config: GitOperationConfig,
    operation_func: Any,
    operation_name: str,
    **kwargs: Any,
) -> tuple[bool, str | None]:
    """Process a single repository in a batch operation"""
    try:
        with git_utils.git_repository(repo_path, config) as repo:
            if repo is None:
                return False, f"Invalid git repository for {operation_name}"

            result = operation_func(repo, **kwargs)
            if result.is_successful():
                return True, None
            else:
                return False, str(result)

    except Exception as e:
        logger.error(f"Failed {operation_name} {repo_path}: {e}")
        return False, str(e)


class BaseBatchWorker(QRunnable):
    """Base class for batch git operations"""

    def __init__(
        self, repos_paths: list[Path], config: GitOperationConfig | None = None
    ):
        super().__init__()
        self.repos_paths = repos_paths
        # Create config with reasonable timeouts for batch operations
        self.config = config or GitOperationConfig.create_with_timeout(
            fetch_timeout=30, connection_timeout=10
        )
        self.signals = BaseBatchSignals()


class BaseGitWorker(QThread):
    """Base class for single git operations"""

    # Common signals
    finished = Signal(bool, str, str)  # success, message, repo_path
    progress = Signal(str)  # status message
    error = Signal(str)  # error message

    def __init__(self, repo_path: str | Path, config: GitOperationConfig | None = None):
        super().__init__()
        self.repo_path = repo_path
        # Create config with reasonable timeouts
        self.config = config or GitOperationConfig.create_with_timeout(
            fetch_timeout=30, connection_timeout=10
        )
        self._is_cancelled = False

    def cancel(self) -> None:
        """Cancel the operation"""
        self._is_cancelled = True
        self.requestInterruption()

    def emit_progress(self, message: str) -> None:
        """Emit progress message"""
        if not self._is_cancelled:
            self.progress.emit(message)

    def emit_success(self, message: str) -> None:
        """Emit success result"""
        if not self._is_cancelled:
            logger.info(message)
            self.finished.emit(True, message, str(self.repo_path))

    def emit_error(self, message: str) -> None:
        """Emit error result"""
        if not self._is_cancelled:
            logger.error(message)
            self.error.emit(message)
            self.finished.emit(False, message, str(self.repo_path))

    def handle_exception(self, operation_name: str, e: Exception) -> None:
        """Handle exceptions with common error handling"""
        if not self._is_cancelled:
            error_msg = handle_worker_error(operation_name, str(self.repo_path), e)
            self.error.emit(error_msg)
            self.finished.emit(False, error_msg, str(self.repo_path))


class GitCloneWorker(BaseGitWorker):
    """Worker thread for git clone operations"""

    def __init__(
        self,
        repo_url: str,
        repo_path: str | Path,
        checkout_branch: str | None = None,
        depth: int = 1,
        force: bool = False,
        config: GitOperationConfig | None = None,
    ):
        super().__init__(repo_path, config)
        self.repo_url = repo_url
        self.checkout_branch = checkout_branch
        self.depth = depth
        self.force = force

    def run(self) -> None:
        """Execute the git clone operation in background"""
        repo: Any | None = None  # Initialize repo to None
        try:
            logger.info(
                f"Starting git clone in thread: {self.repo_url} to {self.repo_path}"
            )

            if self.isInterruptionRequested():
                return

            self.emit_progress(f"Cloning repository: {self.repo_url}")

            repo, result = git_utils.git_clone(
                repo_url=self.repo_url,
                repo_path=self.repo_path,
                checkout_branch=self.checkout_branch,
                depth=self.depth,
                force=self.force,
                config=self.config,
            )

            if self.isInterruptionRequested():
                return

            if result.is_successful():
                self.emit_success(
                    f"Repository cloned successfully to: {self.repo_path}"
                )
            else:
                self.emit_error(f"Clone failed: {result}")

        except Exception as e:
            if not self.isInterruptionRequested():
                self.handle_exception("clone", e)
        finally:
            if repo is not None:
                git_utils.git_cleanup(repo)
                try:
                    gc.collect()
                except Exception:  # noqa: S110
                    pass


def check_repository_updates(
    repo_path: Path, config: GitOperationConfig
) -> tuple[bool, list[str] | None, str | None]:
    """Check updates for a single repository"""
    try:
        with git_utils.git_repository(repo_path, config) as repo:
            if repo is None:
                return False, None, "Invalid git repository"

            walker = git_utils.git_check_updates(repo, config)
            if walker is not None:
                commit_msgs = [commit.message for commit in walker]
                return True, commit_msgs, None
            else:
                return True, [], None  # No updates found

    except Exception as e:
        error_msg = str(e)
        logger.error(f"Error checking updates for {repo_path}: {error_msg}")
        return False, None, error_msg


class GitCheckResults:
    """Data structure to hold check-updates results."""

    def __init__(
        self,
        updates: dict[Path, list[str]],
        invalid_paths: list[Path],
        error: dict[Path, str],
    ):
        self.updates = updates  # {repo_path: [commit messages]}
        self.invalid_paths = invalid_paths  # paths that were not valid repos
        self.errors = error  # {repo_path: error message}


class GitCheckUpdatesWorker(BaseBatchWorker):
    """Worker to check multiple git repositories for updates in parallel."""

    @Slot()
    def run(self) -> None:
        """
        Iterate all repos_paths concurrently and collect update messages.
        Emits GitCheckResults when done.
        """
        updates: dict[Path, list[str]] = {}
        invalid_paths: list[Path] = []
        errors: dict[Path, str] = {}

        for repo_path in self.repos_paths:
            success, commit_msgs, error_msg = check_repository_updates(
                repo_path, self.config
            )

            if not success:
                if "Invalid git repository" in (error_msg or ""):
                    invalid_paths.append(repo_path)
                else:
                    errors[repo_path] = error_msg or "Unknown error"
            elif commit_msgs:  # Only add if there are actual updates
                updates[repo_path] = commit_msgs

        results = GitCheckResults(
            updates=updates, invalid_paths=invalid_paths, error=errors
        )
        self.signals.finished.emit(results)


class GitBatchUpdateResults(BatchOperationResult):
    """Data structure to hold batch update (pull) results."""

    def __init__(
        self,
        successful: list[Path],
        failed: list[tuple[Path, str]],
        commit_info: dict[str, str],
    ):
        super().__init__(successful, failed)
        self.commit_info = commit_info


class GitBatchUpdateWorker(BaseBatchWorker):
    """Worker to pull (update) multiple git repositories in parallel."""

    @Slot()
    def run(self) -> None:
        """Pull updates for each repository, collect successes and failures."""
        successful: list[Path] = []
        failed: list[tuple[Path, str]] = []
        commit_info: dict[str, str] = {}

        for repo_path in self.repos_paths:
            success, error_msg = process_batch_repository(
                repo_path, self.config, git_utils.git_pull, "pull"
            )

            if success:
                successful.append(repo_path)
                commit_success, latest_commit, _commit_error = (
                    git_utils.get_repository_latest_commit(repo_path, self.config)
                )
                if commit_success and latest_commit:
                    commit_info[str(repo_path)] = latest_commit
                else:
                    commit_info[str(repo_path)] = "Latest commit info unavailable"
            else:
                failed.append((repo_path, error_msg or "Unknown error"))

        results = GitBatchUpdateResults(
            successful=successful, failed=failed, commit_info=commit_info
        )
        self.signals.finished.emit(results)
