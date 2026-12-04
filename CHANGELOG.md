# Changelog

Format: [Keep a Changelog](https://keepachangelog.com), versions: [Semantic Versioning](https://semver.org).

## [Unreleased]

## [v1.1.0] - 2026-12-04

### Added

* **New Project…**: creates a new GitHub Light project and links a repository to a local folder within the project
* **Add Repository…**: links a repository to a local folder within the current project
* Several repositories in one project (`repositories` in the project settings)
* **Remove Repository…**: removes a repository and its local folder from the project
* **Rename Repo Folder…**: renames a repo folder and keeps the project in step
* **Sync**: transfers in both directions, with a three-way comparison per file (last sync, local, GitHub)
* Setting `conflict_and_delete_files`: how deletions and conflicts are treated
* Backup of overwritten and deleted local files in `_backup`
* **Diff GitHub and Local**: the local file against its version on GitHub in a diff tab
* **Diff Unsaved Changes…**: the unsaved changes of a file in a diff tab
* **Revert File** for the clicked tab or side bar file
* Promoted repo folder: the repo folder as its own entry in the side bar (`promote_repo_folder`, `promoted_folder_badge`)
* GitHub entries in the Project menu (shown in GitHub Light projects only)
* Context menu for tab headers
* **Settings** opens defaults, user settings and project file side by side
* Setting `output_results`: output to the console panel, a tab, or not shown
* In a Tabletop Simulator Editor project the transfer output goes to its TTS console
* `then` argument for **Commit** and **Add Repository**: a command run afterwards (for other packages)

### Changed

* **Status** is **Show Sync Status…**: what a Sync would do, per repository
* Right-click menus show only what applies to the clicked item; **File Review on GitHub** submenu
* `confirm_commit` renamed `confirm_file_transfer`; one confirmation dialog for every transfer
* `ask_release_details` takes "all", "notes" or "never"
* Release notes tab with a banner (Create release / Cancel); Ctrl+S creates the release as well as Ctrl+Enter

## [v1.0.0] - 2026-11-14

### First Release

- **Download**: the branch into the project folder
  - changes detected by git blob hashes, last sync in `.github-sync-hash.json`
  - local changes are never overwritten without asking
- **Commit Current File** / **Commit All**
  - one commit through the REST API, no git needed
  - refused when GitHub changed a file since the last sync: Commit / Open on GitHub / Cancel
  - messages in GitHub's wording ("Add x.md", "Update 2 files"), every file listed as OK or Error
- **Status**: unchanged, to commit, conflicts, untracked, new on GitHub, missing locally
- **View / Blame / History Online** for the current file, at the cursor line
- **Create Release**
  - next patch / minor / major from the latest tag, `v1.0.0` if none
  - notes in an editor tab (Markdown, word wrap), Ctrl+Enter creates the release
  - `release_notes_from_changelog`: notes from the Unreleased section of `CHANGELOG.md`, section closed and committed first
    - an empty section asks: release anyway (empty notes) or cancel
  - `sublime_version_files`: Package Control's `messages/<tag>.txt` with the same notes
- `release_label`: latest / pre-release / none, or asked each time
- **Move Tag** and `moving_tag`: a tag like `v1` that follows the releases (for GitHub Actions)
- Right-click menus
  - text area: View / Blame / History on GitHub, Commit File to GitHub
  - side bar: Commit File / Folder to GitHub, History on GitHub
  - shown only inside the sync folder; menu-bar entries greyed out outside it
- Settings: `repository`, `branch`, `folder` (empty = the project's first folder), `folder_map` (`dot-github` → `.github`), `ignore`, `token`, `confirm_commit`, `ask_commit_message`, `ask_release_details`, `tag_prefix`

