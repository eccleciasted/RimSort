from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from loguru import logger
from PySide6.QtCore import QObject, QThreadPool, Slot
from PySide6.QtWidgets import QInputDialog, QMessageBox

from app.controllers.metadata_controller import MetadataController
from app.controllers.metadata_db_controller import AuxMetadataController
from app.models.metadata.metadata_db import Base
from app.models.metadata.metadata_structure import ModType
from app.models.settings import Settings
from app.utils import git_utils
from app.utils.app_info import AppInfo
from app.utils.constants import DATABASE_DISPLAY_NAMES
from app.utils.event_bus import EventBus
from app.utils.generic import (
    check_internet_connection,
    extract_git_dir_name,
)
from app.utils.git_utils import GitOperationConfig
from app.utils.git_worker import (
    GitBatchUpdateResults,
    GitBatchUpdateWorker,
    GitCheckResults,
    GitCheckUpdatesWorker,
    GitCloneWorker,
)
from app.utils.github.models import CacheBase, GitHubModEntry
from app.utils.github.provider import (
    GitHubProvider,
    GitHubRateLimitError,
    ReleaseAsset,
    ReleaseInfo,
    parse_github_url,
)
from app.utils.github.worker import (
    GitHubInstallWorker,
    GitHubUpdateCheckWorker,
    GitHubVersionSwitchWorker,
)
from app.utils.http_downloader import (
    DatabaseDownloadTask,
    DownloadResult,
    HttpDownloadWorker,
)
from app.views.dialogue import (
    BinaryChoiceDialog,
    InformationBox,
    show_dialogue_conditional,
)
from app.views.main_content_panel import MainContent

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.utils.github.updater import UpdateAvailable
    from app.windows.github_mods_panel import GitHubModsPanel


class MainContentController(QObject):
    """Controller with concurrent checking/updating and improved structure."""

    def __init__(
        self,
        view: MainContent,
        settings: Settings,
        metadata_controller: MetadataController,
    ) -> None:
        super().__init__()
        self.view = view
        self.settings = settings
        self.metadata_controller = metadata_controller
        self._git_clone_worker: GitCloneWorker | None = None
        self._http_download_worker: HttpDownloadWorker | None = None
        self._github_install_worker: GitHubInstallWorker | None = None
        self._github_version_switch_worker: GitHubVersionSwitchWorker | None = None
        self._github_update_check_worker: GitHubUpdateCheckWorker | None = None
        self._github_mods_panel: GitHubModsPanel | None = None

        # Thread pool for concurrent tasks
        self.thread_pool = QThreadPool.globalInstance()

        # Map download signals to (base_path, repo_getter, url_getter, source_getter, display_name)
        self.download_signals = {
            EventBus().do_download_community_rules_db_from_github: (
                AppInfo().databases_folder,
                lambda: self.settings.external_community_rules_repo,
                lambda: self.settings.external_community_rules_url,
                lambda: self.settings.external_community_rules_metadata_source,
                DATABASE_DISPLAY_NAMES["community_rules"],
            ),
            EventBus().do_download_steam_workshop_db_from_github: (
                AppInfo().databases_folder,
                lambda: self.settings.external_steam_metadata_repo,
                lambda: self.settings.external_steam_metadata_url,
                lambda: self.settings.external_steam_metadata_source,
                DATABASE_DISPLAY_NAMES["steam_workshop"],
            ),
            EventBus().do_download_use_this_instead_db_from_github: (
                AppInfo().databases_folder,
                lambda: self.settings.external_use_this_instead_repo_path,
                lambda: self.settings.external_use_this_instead_url,
                lambda: self.settings.external_use_this_instead_metadata_source,
                DATABASE_DISPLAY_NAMES["use_this_instead"],
            ),
            EventBus().do_download_no_version_warning_db_from_github: (
                AppInfo().databases_folder,
                lambda: self.settings.external_no_version_warning_repo_path,
                lambda: self.settings.external_no_version_warning_url,
                lambda: self.settings.external_no_version_warning_metadata_source,
                DATABASE_DISPLAY_NAMES["no_version_warning"],
            ),
            EventBus().do_download_rimworld_versions_db_from_github: (
                AppInfo().databases_folder,
                lambda: self.settings.external_rimworld_versions_repo_path,
                lambda: self.settings.external_rimworld_versions_url,
                lambda: self.settings.external_rimworld_versions_metadata_source,
                DATABASE_DISPLAY_NAMES["rimworld_versions"],
            ),
        }

        self._connect_signals()
        self._start_github_update_check()

    def _start_github_update_check(self) -> None:
        """Run a background GitHub update check if enabled in settings."""
        settings = self.settings
        if not settings.github_update_check_enabled:
            return

        try:
            aux_controller = AuxMetadataController.get_or_create_cached_instance(
                settings.aux_db_path
            )
            Base.metadata.create_all(aux_controller.engine)

            with aux_controller.Session() as session:
                count = session.query(GitHubModEntry).count()
            if count == 0:
                return
        except Exception:
            return

        cache_session = self._get_github_cache_session()
        provider = GitHubProvider(
            github_token=settings.github_token or None,
            cache_session=cache_session,
        )

        self._github_update_check_worker = GitHubUpdateCheckWorker(
            provider=provider,
            instance_session_factory=aux_controller.Session,
            check_interval_hours=settings.github_update_check_interval_hours,
        )
        self._github_update_check_worker.finished.connect(
            self._on_github_update_check_finished
        )
        self._github_update_check_worker.error.connect(
            lambda msg: logger.warning(f"GitHub update check failed: {msg}")
        )
        self._github_update_check_worker.start()
        logger.info(f"Started background GitHub update check for {count} mod(s)")

    def _on_github_update_check_finished(self, updates: list[UpdateAvailable]) -> None:
        """Handle results from background GitHub update check."""
        if not updates:
            logger.info("All GitHub mods are up to date")
            return

        auto = [u for u in updates if u.auto_update]
        manual = [u for u in updates if not u.auto_update]

        if manual:
            names = ", ".join(u.owner_repo for u in manual[:5])
            suffix = f" and {len(manual) - 5} more" if len(manual) > 5 else ""
            logger.info(f"GitHub updates available (manual): {names}{suffix}")
            InformationBox(
                title=self.tr("GitHub Mod Updates Available"),
                text=self.tr("{count} GitHub mod(s) have updates available.").format(
                    count=len(manual)
                ),
                information=self.tr(
                    "Use Download → GitHub Mods to view and install updates."
                ),
            ).exec()

        if auto:
            logger.info(
                f"Auto-updating {len(auto)} GitHub mod(s): "
                + ", ".join(u.owner_repo for u in auto)
            )
            self._github_auto_update_queue = list(auto)
            self._github_auto_update_results: list[tuple[str, bool]] = []
            self._process_next_auto_update()
        elif not manual:
            logger.info("All GitHub mods are up to date")

    def _process_next_auto_update(self) -> None:
        """Process the next mod in the auto-update queue."""
        if not self._github_auto_update_queue:
            self._on_auto_updates_complete()
            return

        update = self._github_auto_update_queue.pop(0)
        release = update.latest_release
        if release is None:
            self._github_auto_update_results.append((update.owner_repo, False))
            self._process_next_auto_update()
            return

        target_asset = None
        custom_zips = release.get_custom_zip_assets()
        if len(custom_zips) >= 1:
            target_asset = custom_zips[0]

        repo_url = f"https://github.com/{update.owner_repo}.git"
        worker = GitHubVersionSwitchWorker(
            mod_path=update.mod_path,
            owner_repo=update.owner_repo,
            repo_url=repo_url,
            target_release=release if target_asset else None,
            target_asset=target_asset,
        )
        owner_repo = update.owner_repo
        worker.finished.connect(
            lambda ok, ver, path: self._on_auto_update_one_finished(
                ok, ver, path, owner_repo
            )
        )
        self._github_version_switch_worker = worker
        worker.start()

    def _on_auto_update_one_finished(
        self, success: bool, new_version: str, mod_path: str, owner_repo: str
    ) -> None:
        """Handle completion of a single auto-update, then process the next."""
        self._github_auto_update_results.append((owner_repo, success))

        if success:
            # jscpd:ignore-start
            settings = self.settings
            aux_controller = AuxMetadataController.get_or_create_cached_instance(
                settings.aux_db_path
            )
            version = "HEAD" if new_version.startswith("HEAD") else new_version
            with aux_controller.Session() as session:
                entry = (
                    session.query(GitHubModEntry)
                    .filter_by(owner_repo=owner_repo, mod_path=mod_path)
                    .first()
                )
                if entry is not None:
                    entry.installed_version = version
                    session.commit()
            # jscpd:ignore-end
            logger.info(f"Auto-updated {owner_repo} to {version}")
        else:
            logger.warning(f"Auto-update failed for {owner_repo}: {new_version}")

        self._process_next_auto_update()

    def _on_auto_updates_complete(self) -> None:
        """Show results after all auto-updates finish and offer to refresh."""
        results = self._github_auto_update_results
        succeeded = [r for r, ok in results if ok]
        failed = [r for r, ok in results if not ok]

        summary_parts = []
        if succeeded:
            summary_parts.append(
                self.tr("Updated: {mods}").format(mods=", ".join(succeeded))
            )
        if failed:
            summary_parts.append(
                self.tr("Failed: {mods}").format(mods=", ".join(failed))
            )

        refresh_now = show_dialogue_conditional(
            title=self.tr("GitHub Auto-Update Complete"),
            text=self.tr(
                "{count} mod(s) were auto-updated.<br><br>{summary}<br><br>"
                "The updated versions won't appear until you refresh. "
                "Refresh now?"
            ).format(count=len(succeeded), summary="<br>".join(summary_parts)),
        )
        if refresh_now == QMessageBox.StandardButton.Yes:
            EventBus().do_refresh_mods_lists.emit()

    def _connect_signals(self) -> None:
        # Bind install mod signal
        EventBus().do_add_git_mod.connect(self._do_git_install_mod)
        EventBus().do_download_rimworld_version.connect(
            self._do_download_rimworld_version
        )
        EventBus().do_open_github_mods_panel.connect(self._on_open_github_mods_panel)

        # Bind update check signals
        update_targets = [
            self.view.mods_panel.active_mods_list.update_git_mods_signal,
            self.view.mods_panel.inactive_mods_list.update_git_mods_signal,
        ]
        for signal in update_targets:
            signal.connect(self._on_check_updates_requested)

        EventBus().do_check_for_git_updates.connect(self._on_update_all_git_mods)

        # Bind download signals
        for event_signal, (
            base_path_obj,
            repo_getter,
            url_getter,
            source_getter,
            display_name,
        ) in self.download_signals.items():
            event_signal.connect(
                lambda repo_getter=repo_getter, url_getter=url_getter, source_getter=source_getter, base_path_obj=base_path_obj, display_name=display_name: (
                    self._do_download_database(
                        base_path=base_path_obj,
                        repo_url=repo_getter(),
                        url=url_getter(),
                        source=source_getter(),
                        display_name=display_name,
                    )
                )
            )

        EventBus().github_version_switch_requested.connect(
            self._on_github_version_switch
        )

    def _get_github_cache_session(self) -> Session:
        """Create a session for the global GitHub release cache DB."""
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker

        cache_db = AppInfo().app_storage_folder / "github_release_cache.db"
        engine = create_engine(f"sqlite+pysqlite:///{cache_db}")
        CacheBase.metadata.create_all(engine)
        return sessionmaker(bind=engine)()

    def _on_open_github_mods_panel(self) -> None:
        """Open the GitHub Mods panel, reusing the existing window if open."""
        from app.windows.github_mods_panel import (
            GitHubModsPanel,  # Deferred: window import is heavy
        )

        if self._github_mods_panel is not None and self._github_mods_panel.isVisible():
            self._github_mods_panel.raise_()
            self._github_mods_panel.activateWindow()
            return

        if self._github_mods_panel is not None:
            self._github_mods_panel.close()
            self._github_mods_panel.deleteLater()

        self._github_mods_panel = GitHubModsPanel(
            metadata_controller=self.metadata_controller
        )
        self.view.window_manager.register(self._github_mods_panel)
        self._github_mods_panel.show()

    def _on_update_all_git_mods(self) -> None:
        """Collect all git mod paths from metadata and check for updates."""
        git_paths: list[Path] = []
        for mod_data in self.metadata_controller.mods_metadata.values():
            if mod_data.mod_type == ModType.GIT and mod_data.mod_path:
                git_paths.append(mod_data.mod_path)

        # GitHub-managed mods have their own release-based update flow
        git_paths = self._filter_non_github_repos(git_paths)

        if not git_paths:
            InformationBox(
                title=self.tr("No Git Mods Found"),
                text=self.tr("No git-based mods were found in your local mods folder."),
            ).exec()
            return

        self._on_check_updates_requested(git_paths)

    @Slot(list)
    def _on_check_updates_requested(self, repos_paths: list[Path]) -> None:
        """Schedule concurrent update checks for given repositories."""
        if not repos_paths:
            InformationBox(
                title=self.tr("No Repositories"),
                text=self.tr("No repositories provided for update check."),
                information=self.tr("Please select at least one repository to check."),
            ).exec()
            return
        logger.debug(
            f"Scheduling concurrent check for {len(repos_paths)} repositories."
        )
        config = GitOperationConfig(notify_errors=True)
        worker = GitCheckUpdatesWorker(repos_paths, config=config)
        worker.signals.finished.connect(self._handle_check_updates_results)
        self.thread_pool.start(worker)

    @Slot(object)
    def _handle_check_updates_results(self, results: GitCheckResults) -> None:
        """Process results from GitCheckUpdatesWorker."""
        # Handle invalid paths
        for invalid_path in results.invalid_paths:
            InformationBox(
                title=self.tr("Invalid git repository"),
                text=self.tr("Could not find a valid git repository."),
                information=str(invalid_path),
            ).exec()

        updates = results.updates
        logger.debug(f"Found {len(updates)} repositories with updates.")

        if results.errors:
            msg = "<br>".join(f"{path}: {err}" for path, err in results.errors.items())
            InformationBox(
                title=self.tr("Errors during update check"),
                text=self.tr("Some repositories encountered errors."),
                information=self.tr(
                    "Errors occurred while checking for updates:<br>{errors}"
                ).format(errors=msg),
            ).exec()
            return

        if not updates:
            InformationBox(
                title=self.tr("No updates found"),
                text=self.tr("All repositories are up to date."),
                information=self.tr("No new commits were found on remote branches."),
            ).exec()
            return

        # Build details for user
        details_msg = ""
        for repo_path, messages in updates.items():
            details_msg += f"{repo_path}<br>"
            for msg in messages:
                details_msg += f"\t{msg}<br>"

        binary_diag = BinaryChoiceDialog(
            title=self.tr("Git Updates Found"),
            text=self.tr("{len} repositories have updates available.").format(
                len=len(updates)
            ),
            information=self.tr("Would you like to update them now?"),
            details=details_msg,
            positive_text=self.tr("Update All"),
            negative_text=self.tr("Cancel"),
        )
        if binary_diag.exec_is_positive():
            self._on_update_repos(list(updates.keys()))
        else:
            logger.debug("User declined batch update.")

    def _filter_non_github_repos(self, repos_paths: list[Path]) -> list[Path]:
        """Filter out paths tracked as GitHub mods in the current instance."""
        settings = self.settings
        try:
            aux_controller = AuxMetadataController.get_or_create_cached_instance(
                settings.aux_db_path
            )
            with aux_controller.Session() as session:
                github_paths = {
                    entry.mod_path for entry in session.query(GitHubModEntry).all()
                }
        except Exception as e:
            logger.debug(f"Could not check GitHub mods table: {e}")
            return list(repos_paths)

        return [p for p in repos_paths if str(p) not in github_paths]

    def _on_update_repos(self, repos_paths: list[Path]) -> None:
        """Schedule concurrent batch pull for multiple repositories."""
        filtered_paths = self._filter_non_github_repos(repos_paths)
        if not filtered_paths:
            logger.debug("All repos are GitHub mods, skipping batch update.")
            return
        logger.debug(
            f"Scheduling concurrent update for {len(filtered_paths)} repositories "
            f"({len(repos_paths) - len(filtered_paths)} GitHub mods excluded)."
        )
        config = GitOperationConfig(notify_errors=True)
        worker = GitBatchUpdateWorker(filtered_paths, config=config)
        worker.signals.finished.connect(self._handle_batch_update_results)
        self.thread_pool.start(worker)

    @Slot(object)
    def _handle_batch_update_results(self, results: GitBatchUpdateResults) -> None:
        """Process results from GitBatchUpdateWorker."""
        successful = results.successful
        failed = results.failed
        total = len(successful) + len(failed)

        if not failed:
            details_msg = ""
            for repo_path in successful:
                repo_name = Path(repo_path).name
                commit_info = getattr(results, "commit_info", {}).get(
                    str(repo_path), "No commit info"
                )
                details_msg += f"✓ {repo_name}<br>  └─ {commit_info}<br><br>"

            InformationBox(
                title=self.tr("Updates Completed"),
                text=self.tr("All repositories updated successfully!"),
                information=self.tr(
                    "{count} repositories were updated with their latest commits:"
                ).format(count=len(successful)),
                details=details_msg.strip(),
            ).exec()
        elif not successful:
            details_msg = ""
            for repo_path, err in failed:
                details_msg += f"{Path(repo_path).name}: {err}<br>"

            InformationBox(
                title=self.tr("Failed to update repo!"),
                text=self.tr("All pull operations failed."),
                information=self.tr(
                    "{count} repositories could not be updated."
                ).format(count=len(failed)),
                details=details_msg,
            ).exec()
        else:
            details_msg = self.tr("Successful updates:<br>")
            for repo_path in successful:
                repo_name = Path(repo_path).name
                commit_info = getattr(results, "commit_info", {}).get(
                    str(repo_path), "No commit info"
                )
                details_msg += f"  ✓ {repo_name}<br>    └─ {commit_info}<br>"

            details_msg += f"<br>{self.tr('Failed updates:')}<br>"
            for repo_path, err in failed:
                details_msg += f"  ✗ {Path(repo_path).name}: {err}<br>"

            InformationBox(
                title=self.tr("Partial Updates Completed"),
                text=self.tr("Some repositories updated successfully."),
                information=self.tr(
                    "{success} succeeded, {failed} failed out of {total}."
                ).format(success=len(successful), failed=len(failed), total=total),
                details=details_msg,
            ).exec()

    @Slot(str, str)
    def _do_git_clone(self, base_path: str, repo_url: str) -> None:
        """Handle clone request: ask user before starting."""
        # Check internet connection before attempting task
        if not check_internet_connection():
            return

        parsed = git_utils.parse_git_url(repo_url)
        if parsed is None:
            logger.error(f"Invalid git URL: {repo_url}")
            return

        clone_url = parsed.clone_url
        checkout_branch = parsed.branch
        full_repo_path = Path(base_path) / parsed.repo_name

        # Always ask user before starting clone
        binary_diag = BinaryChoiceDialog(
            title=self.tr("Clone Repository"),
            text=self.tr("Do you want to clone this repository?"),
            information=self.tr("Repository: {repo_url}<br>Destination: {dest}").format(
                repo_url=repo_url, dest=str(full_repo_path)
            ),
            positive_text=self.tr("Clone"),
            negative_text=self.tr("Cancel"),
        )
        if not binary_diag.exec_is_positive():
            logger.debug("User cancelled clone operation.")
            return

        if full_repo_path.exists():
            answer = show_dialogue_conditional(
                title=self.tr("Existing repository found"),
                text=self.tr(
                    "An existing local repo that matches this repository was found:"
                ),
                information=self.tr(
                    "{repo_folder}<br/>"
                    + "How would you like to handle? Choose option:<br/>"
                    + "<br/>1) Clone new repository (deletes existing and replaces)"
                    + "<br/>2) Update existing repository (in-place force-update)"
                ).format(repo_folder=full_repo_path.name),
                button_text_override=[self.tr("Clone new"), self.tr("Update existing")],
            )
            if answer == self.tr("Clone new"):
                self._start_git_clone_worker(
                    clone_url,
                    str(full_repo_path),
                    force=True,
                    checkout_branch=checkout_branch,
                )
            elif answer == self.tr("Update existing"):
                self._on_update_repos([full_repo_path])
            else:
                logger.debug("User cancelled clone operation.")
        else:
            self._start_git_clone_worker(
                clone_url,
                str(full_repo_path),
                force=False,
                checkout_branch=checkout_branch,
            )

    def _update_databases_on_startup_if_enabled_silent(self) -> None:
        """
        Silently update databases on startup if enabled.
        Dispatches to HTTP or git depending on each database's configured source.
        """
        if not self.settings.update_databases_on_startup:
            logger.info("Update databases on startup is disabled.")
            return

        settings = self.settings
        http_tasks: list[DatabaseDownloadTask] = []

        db_configs = [
            (
                settings.external_community_rules_metadata_source,
                settings.external_community_rules_repo,
                settings.external_community_rules_url,
                DATABASE_DISPLAY_NAMES["community_rules"],
            ),
            (
                settings.external_steam_metadata_source,
                settings.external_steam_metadata_repo,
                settings.external_steam_metadata_url,
                DATABASE_DISPLAY_NAMES["steam_workshop"],
            ),
            (
                settings.external_no_version_warning_metadata_source,
                settings.external_no_version_warning_repo_path,
                settings.external_no_version_warning_url,
                DATABASE_DISPLAY_NAMES["no_version_warning"],
            ),
            (
                settings.external_use_this_instead_metadata_source,
                settings.external_use_this_instead_repo_path,
                settings.external_use_this_instead_url,
                DATABASE_DISPLAY_NAMES["use_this_instead"],
            ),
            (
                settings.external_rimworld_versions_metadata_source,
                settings.external_rimworld_versions_repo_path,
                settings.external_rimworld_versions_url,
                DATABASE_DISPLAY_NAMES["rimworld_versions"],
            ),
        ]

        for source, repo_url, url, display_name in db_configs:
            if source == "Configured URL" and url:
                repo_name = (
                    extract_git_dir_name(repo_url)
                    if repo_url
                    else display_name.replace(" ", "-")
                )
                http_tasks.append(
                    DatabaseDownloadTask(
                        url=url,
                        target_dir=AppInfo().databases_folder,
                        repo_name=repo_name,
                        display_name=display_name,
                    )
                )
            elif source == "Configured git repository" and repo_url:
                logger.info(f"Auto-updating {display_name} database via git.")
                self._do_auto_database_update(str(AppInfo().databases_folder), repo_url)

        if http_tasks:
            self._start_http_download(http_tasks, self._notify_http_result_silent)

    def _do_auto_database_update(self, base_path: str, repo_url: str) -> None:
        """Handle automatic database update: silently update existing or clone new."""
        logger.info(f"Starting automatic database update: {repo_url}")

        parsed = git_utils.parse_git_url(repo_url)
        if parsed is None:
            logger.error(f"Invalid git URL for database update: {repo_url}")
            return

        full_repo_path = Path(base_path) / parsed.repo_name

        self.view.status_signal.emit(self.tr("Updating databases..."))
        if full_repo_path.exists():
            logger.info(f"Updating existing database repository: {full_repo_path}")
            self._on_update_repos_silent([full_repo_path])
        else:
            logger.info(f"Cloning new database repository to: {full_repo_path}")
            self._start_git_clone_worker(
                parsed.clone_url,
                str(full_repo_path),
                force=False,
                checkout_branch=parsed.branch,
            )

    def _on_update_repos_silent(self, repos_paths: list[Path]) -> None:
        """Schedule concurrent batch pull for multiple repositories silently."""
        filtered_paths = self._filter_non_github_repos(repos_paths)
        if not filtered_paths:
            return
        logger.debug(
            f"Scheduling silent concurrent update for {len(filtered_paths)} repositories."
        )
        config = GitOperationConfig(notify_errors=False)
        worker = GitBatchUpdateWorker(filtered_paths, config=config)
        worker.signals.finished.connect(self._handle_batch_update_results_silent)
        self.thread_pool.start(worker)

    def _do_download_database(
        self, base_path: Path, repo_url: str, url: str, source: str, display_name: str
    ) -> None:
        """Dispatch a database download via HTTP or git based on the configured source."""
        if not check_internet_connection():
            return

        if source == "Configured URL" and url:
            repo_name = (
                extract_git_dir_name(repo_url)
                if repo_url
                else display_name.replace(" ", "-")
            )
            task = DatabaseDownloadTask(
                url=url,
                target_dir=base_path,
                repo_name=repo_name,
                display_name=display_name,
            )
            self._start_http_download([task], self._notify_http_result_interactive)
        elif source == "Configured git repository" and repo_url:
            self._do_git_clone(base_path=str(base_path), repo_url=repo_url)
        else:
            logger.debug(f"Download not applicable for source type: {source}")

    def _cleanup_http_download_worker(self) -> None:
        """Disconnect signals, stop, and discard the current HTTP download worker."""
        if self._http_download_worker is not None:
            try:
                self._http_download_worker.download_finished.disconnect()
                self._http_download_worker.quit()
                self._http_download_worker.wait()
            except Exception as e:
                logger.debug(f"Error during HTTP worker cleanup: {e}")
            self._http_download_worker = None

    def _start_http_download(
        self,
        tasks: list[DatabaseDownloadTask],
        notify: Callable[[list[str], list[str], list[str]], None],
    ) -> None:
        """Start an HTTP download worker, calling *notify* with results."""
        self._cleanup_http_download_worker()

        self._http_download_worker = HttpDownloadWorker(tasks)
        self._http_download_worker.download_finished.connect(
            lambda results: self._on_http_download_finished(results, notify)
        )
        self._http_download_worker.progress.connect(
            lambda msg: logger.info(f"HTTP DB download: {msg}")
        )
        self.view.status_signal.emit(self.tr("Updating databases..."))
        logger.info(f"Starting HTTP download for {len(tasks)} database(s)")
        self._http_download_worker.start()

    def _on_http_download_finished(
        self,
        results: dict[str, DownloadResult],
        notify: Callable[[list[str], list[str], list[str]], None],
    ) -> None:
        # jscpd:ignore-start
        """Handle HTTP download completion."""
        updated = [name for name, r in results.items() if r == DownloadResult.UPDATED]
        up_to_date = [
            name for name, r in results.items() if r == DownloadResult.UP_TO_DATE
        ]
        failed = [name for name, r in results.items() if r == DownloadResult.FAILED]
        # jscpd:ignore-end
        notify(updated, up_to_date, failed)
        self._cleanup_http_download_worker()

    def _notify_http_result_silent(
        self, updated: list[str], up_to_date: list[str], failed: list[str]
    ) -> None:
        """Log HTTP download results (silent mode)."""
        if updated:
            logger.info(
                f"HTTP DB update: {len(updated)} database(s) updated: {', '.join(updated)}"
            )
        if failed:
            logger.warning(
                f"HTTP DB update: {len(failed)} database(s) failed: {', '.join(failed)}"
            )
        self.view.status_signal.emit(
            self.tr("Failed to update databases")
            if failed
            else self.tr("Database updates finished")
        )

    def _notify_http_result_interactive(
        self, updated: list[str], up_to_date: list[str], failed: list[str]
    ) -> None:
        """Show HTTP download results via user-facing dialogs."""
        if failed:
            InformationBox(
                title=self.tr("Download failed"),
                text=self.tr("Failed to download database(s): {names}").format(
                    names=", ".join(failed)
                ),
                information=self.tr(
                    "Please check your internet connection and the configured URL."
                ),
            ).exec()
        elif updated:
            InformationBox(
                title=self.tr("Download complete"),
                text=self.tr("Database(s) downloaded successfully: {names}").format(
                    names=", ".join(updated)
                ),
            ).exec()
        elif up_to_date:
            InformationBox(
                title=self.tr("Already up to date"),
                text=self.tr("Database(s) are already up to date: {names}").format(
                    names=", ".join(up_to_date)
                ),
            ).exec()

    def _start_git_clone_worker(
        self,
        repo_url: str,
        base_path: str,
        force: bool,
        checkout_branch: str | None = None,
    ) -> None:
        """Initialize and start GitCloneWorker."""
        if self._git_clone_worker is not None:
            try:
                self._git_clone_worker.finished.disconnect()
                self._git_clone_worker.progress.disconnect()
                self._git_clone_worker.error.disconnect()
                self._git_clone_worker.quit()
                self._git_clone_worker.wait()
            except Exception:  # noqa: S110
                pass
            self._git_clone_worker = None

        config = GitOperationConfig(notify_errors=False)
        self._git_clone_worker = GitCloneWorker(
            repo_url=repo_url,
            repo_path=base_path,
            checkout_branch=checkout_branch,
            force=force,
            config=config,
        )
        self._git_clone_worker.finished.connect(self._on_git_clone_finished)
        self._git_clone_worker.progress.connect(self._on_git_clone_progress)
        self._git_clone_worker.error.connect(self._on_git_clone_error)
        logger.info(f"Starting git clone worker for: {repo_url}")
        self._git_clone_worker.start()

    @Slot(str)
    def _on_git_clone_progress(self, message: str) -> None:
        logger.debug(f"Git clone progress: {message}")

    @Slot(bool, str, str)
    def _on_git_clone_finished(self, success: bool, message: str, path: str) -> None:
        logger.info(
            f"Git clone finished: success={success}, message={message}, path={path}"
        )
        if success:
            InformationBox(
                title=self.tr("Repo retrieved"),
                text=self.tr("The configured repository was cloned!"),
                information=self.tr("Cloned to: {path}").format(path=path),
            ).exec()
        if self._git_clone_worker:
            try:
                self._git_clone_worker.finished.disconnect()
                self._git_clone_worker.progress.disconnect()
                self._git_clone_worker.error.disconnect()
            except Exception:  # noqa: S110
                pass
            self._git_clone_worker = None

    @Slot(str)
    def _on_git_clone_error(self, error_message: str) -> None:
        logger.error(f"Git clone error: {error_message}")
        InformationBox(
            title=self.tr("Failed to clone repo!"),
            text=self.tr(
                "The configured repo failed to clone/initialize!<br><br>"
                + "Are you connected to the Internet?<br><br>"
                + "Is your configured repo valid?"
            ),
            information=error_message,
        ).exec()

    @Slot()
    def _do_git_install_mod(self) -> None:
        """Prompt user for repo URL and trigger clone or GitHub install."""
        args, ok = QInputDialog().getText(
            self.view.mods_panel,
            self.tr("Enter git repo"),
            self.tr("Enter a git repository url (http/https) to clone to local mods:"),
        )
        if not ok or not args:
            logger.debug("Cancelled git install mod.")
            return

        base_path = str(self.settings.game.local_folder)

        parsed = parse_github_url(args)
        if parsed is not None:
            owner, repo = parsed
            self._do_github_install_flow(f"{owner}/{repo}", args, base_path)
        else:
            self._do_git_clone(base_path=base_path, repo_url=args)

    def _do_github_install_flow(
        self, owner_repo: str, repo_url: str, base_path: str
    ) -> None:
        """Handle GitHub URL: query releases, offer choice dialog, install."""
        if not check_internet_connection():
            return

        settings = self.settings
        cache_session = self._get_github_cache_session()
        provider = GitHubProvider(
            github_token=settings.github_token or None,
            cache_session=cache_session,
        )

        try:
            releases = provider.get_releases(owner_repo, force_refresh=True)
        except GitHubRateLimitError as e:
            InformationBox(
                title=self.tr("GitHub Rate Limit"),
                text=str(e),
            ).exec()
            releases = []
        except Exception as e:
            logger.error(f"Failed to query GitHub releases: {e}")
            releases = []

        if releases:
            dialog_text = self.tr(
                "This repository is hosted on GitHub. You can install it as a "
                "GitHub Mod to track releases and manage versions, or clone it "
                "directly as a standard git mod."
            )
        else:
            dialog_text = self.tr(
                "No releases found for this repository. You can install it as a "
                "GitHub Mod tracking the latest commit (you'll be notified if "
                "releases are published in the future), or clone it directly "
                "as a standard git mod."
            )

        choice = BinaryChoiceDialog(
            title=self.tr("GitHub Repository Detected"),
            text=dialog_text,
            information=self.tr("Repository: {owner_repo}").format(
                owner_repo=owner_repo
            ),
            positive_text=self.tr("Install as GitHub Mod"),
            negative_text=self.tr("Clone as Git Mod"),
        )

        if not choice.exec_is_positive():
            self._do_git_clone(base_path=base_path, repo_url=repo_url)
            return

        version_labels: list[str] = []
        releases_by_label: dict[str, ReleaseInfo | None] = {}

        for r in releases:
            label = f"{r.tag} (pre-release)" if r.prerelease else r.tag
            version_labels.append(label)
            releases_by_label[label] = r

        version_labels.append("HEAD (latest commit)")
        releases_by_label["HEAD (latest commit)"] = None

        stable = [r for r in releases if not r.prerelease]
        if stable:
            default_label = stable[0].tag
        elif releases:
            default_label = version_labels[0]
        else:
            default_label = "HEAD (latest commit)"

        chosen_label, ok = QInputDialog().getItem(
            self.view.mods_panel,
            self.tr("Select Version"),
            self.tr("Choose a version to install:"),
            version_labels,
            version_labels.index(default_label),
            False,
        )
        if not ok:
            return

        target_release = releases_by_label.get(chosen_label)
        target_asset: ReleaseAsset | None = None

        # jscpd:ignore-start
        if target_release is not None:
            custom_zips = target_release.get_custom_zip_assets()
            if len(custom_zips) == 1:
                target_asset = custom_zips[0]
            elif len(custom_zips) > 1:
                asset_names = [a.name for a in custom_zips]
                chosen_asset, ok = QInputDialog().getItem(
                    self.view.mods_panel,
                    self.tr("Select Asset"),
                    self.tr("Multiple release assets found. Choose one:"),
                    asset_names,
                    0,
                    False,
                )
                if not ok:
                    return
                target_asset = custom_zips[asset_names.index(chosen_asset)]
            else:
                answer = show_dialogue_conditional(
                    title=self.tr("No Release ZIP Found"),
                    text=self.tr(
                        # jscpd:ignore-end
                        "Release {tag} has no ZIP assets. "
                        "Install from HEAD (latest commit) instead?"
                    ).format(tag=target_release.tag),
                    information=self.tr(
                        "The release only contains source archives, which may "
                        "not work as a RimWorld mod."
                    ),
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
                target_release = None

        repo_name = owner_repo.split("/")[1]
        target_dir = str(Path(base_path) / repo_name)

        if Path(target_dir).exists():
            answer = show_dialogue_conditional(
                title=self.tr("Existing mod found"),
                text=self.tr(
                    "A mod folder already exists at this location: {path}"
                ).format(path=target_dir),
                information=self.tr("Replace it with the GitHub mod?"),
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            import shutil

            shutil.rmtree(target_dir, ignore_errors=True)

        self._github_install_worker = GitHubInstallWorker(
            owner_repo=owner_repo,
            release=target_release,
            asset=target_asset,
            repo_url=repo_url,
            target_dir=target_dir,
        )
        self._github_install_worker.finished.connect(
            lambda ok, msg, path: self._on_github_install_finished(
                ok, msg, path, owner_repo, target_release, target_asset
            )
        )
        self._github_install_worker.start()

    def _on_github_install_finished(
        self,
        success: bool,
        message: str,
        mod_path: str,
        owner_repo: str,
        release: ReleaseInfo | None,
        asset: ReleaseAsset | None,
    ) -> None:
        """Handle completed GitHub mod install -- record metadata and refresh."""
        if not success:
            InformationBox(
                title=self.tr("GitHub Install Failed"),
                text=self.tr("Failed to install GitHub mod: {error}").format(
                    error=message
                ),
            ).exec()
            return

        settings = self.settings
        aux_controller = AuxMetadataController.get_or_create_cached_instance(
            settings.aux_db_path
        )

        # Ensure the github_mods table exists (GitHubModEntry shares
        # the same Base as AuxMetadataEntry, but the controller may
        # have been created before this model was imported).
        Base.metadata.create_all(aux_controller.engine)

        with aux_controller.Session() as session:
            AuxMetadataController.get_or_create(session, mod_path)
            session.commit()

            version = "HEAD" if release is None else release.tag
            asset_name = asset.name if asset else None

            existing = (
                session.query(GitHubModEntry)
                .filter_by(owner_repo=owner_repo, mod_path=mod_path)
                .first()
            )
            if existing is not None:
                existing.installed_version = version
                existing.installed_asset_name = asset_name
            else:
                entry = GitHubModEntry(
                    owner_repo=owner_repo,
                    mod_path=mod_path,
                    installed_version=version,
                    installed_asset_name=asset_name,
                )
                session.add(entry)
            session.commit()

        InformationBox(
            title=self.tr("GitHub Mod Installed"),
            text=self.tr("Successfully installed {owner_repo} ({version})").format(
                owner_repo=owner_repo, version=version
            ),
        ).exec()

        EventBus().do_refresh_mods_lists.emit()

    @Slot(str, str)
    def _on_github_version_switch(self, mod_path: str, selected_tag: str) -> None:
        """Handle version switch request from the mod info panel combo box."""
        settings = self.settings
        aux_controller = AuxMetadataController.get_or_create_cached_instance(
            settings.aux_db_path
        )
        Base.metadata.create_all(aux_controller.engine)

        with aux_controller.Session() as session:
            entry = session.query(GitHubModEntry).filter_by(mod_path=mod_path).first()
            if entry is None:
                logger.warning(f"No GitHub mod entry for {mod_path}")
                return
            owner_repo = entry.owner_repo

        cache_session = self._get_github_cache_session()
        provider = GitHubProvider(
            github_token=settings.github_token or None,
            cache_session=cache_session,
        )
        releases = provider.get_releases(owner_repo)

        target_release = None
        target_asset = None

        if selected_tag != "HEAD (latest commit)":
            target_release = next((r for r in releases if r.tag == selected_tag), None)
            if target_release is not None:
                custom_zips = target_release.get_custom_zip_assets()
                if len(custom_zips) == 1:
                    target_asset = custom_zips[0]
                elif len(custom_zips) > 1:
                    asset_names = [a.name for a in custom_zips]
                    chosen_asset, ok = QInputDialog().getItem(
                        self.view.mods_panel,
                        self.tr("Select Asset"),
                        self.tr("Multiple release assets found. Choose one:"),
                        asset_names,
                        0,
                        False,
                    )
                    if not ok:
                        return
                    target_asset = custom_zips[asset_names.index(chosen_asset)]
                else:
                    answer = show_dialogue_conditional(
                        title=self.tr("No Release ZIP Found"),
                        text=self.tr(
                            "Release {tag} has no ZIP assets. Switch to HEAD instead?"
                        ).format(tag=selected_tag),
                    )
                    if answer != QMessageBox.StandardButton.Yes:
                        return
                    target_release = None

        repo_url = f"https://github.com/{owner_repo}.git"

        self._github_version_switch_worker = GitHubVersionSwitchWorker(
            mod_path=mod_path,
            owner_repo=owner_repo,
            repo_url=repo_url,
            target_release=target_release,
            target_asset=target_asset,
        )
        self._github_version_switch_worker.finished.connect(
            lambda ok, ver, path: self._on_github_version_switch_finished(
                ok, ver, path, owner_repo
            )
        )
        self._github_version_switch_worker.start()

    def _on_github_version_switch_finished(
        self, success: bool, new_version: str, mod_path: str, owner_repo: str
    ) -> None:
        """Handle completed version switch."""
        if not success:
            InformationBox(
                title=self.tr("Version Switch Failed"),
                text=self.tr("Failed to switch version: {error}").format(
                    error=new_version
                ),
            ).exec()
            return

        settings = self.settings
        aux_controller = AuxMetadataController.get_or_create_cached_instance(
            settings.aux_db_path
        )

        version = "HEAD" if new_version.startswith("HEAD") else new_version
        with aux_controller.Session() as session:
            entry = (
                session.query(GitHubModEntry)
                .filter_by(owner_repo=owner_repo, mod_path=mod_path)
                .first()
            )
            if entry is not None:
                entry.installed_version = version
                session.commit()

        InformationBox(
            title=self.tr("Version Switched"),
            text=self.tr("Switched {owner_repo} to {version}").format(
                owner_repo=owner_repo, version=version
            ),
        ).exec()

        EventBus().do_refresh_mods_lists.emit()

    @Slot(object)
    def _handle_batch_update_results_silent(
        self, results: GitBatchUpdateResults
    ) -> None:
        """Process results from GitBatchUpdateWorker silently."""
        successful = results.successful
        failed = results.failed

        if successful:
            logger.info(
                f"Silently updated {len(successful)} database repositories successfully"
            )

        if failed:
            logger.warning(
                f"Failed to update {len(failed)} database repositories: {[str(p) for p, e in failed]}"
            )

    @Slot()
    def _do_download_rimworld_version(self) -> None:
        from app.views.download_rimworld_dialog import DownloadRimWorldDialog

        dialog = DownloadRimWorldDialog()
        dialog.exec()
