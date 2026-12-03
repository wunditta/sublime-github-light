# Changelog

Format: [Keep a Changelog](https://keepachangelog.com), versions: [Semantic Versioning](https://semver.org).

## [Unreleased]

### Added

* Several repositories in one project (`repositories` list in the project settings, settings per repository; the repository a command acts on follows the clicked or active file, else a quick panel asks)
* **Add Repository…**: adds a repository to the project through the command input (token, owner, repository from your GitHub list or a new one, repo folder), writes the settings and creates the folder; an existing repository can be downloaded at once, for a new one GitHub's page is opened
* **Remove Repository…**: one question, then the repo folder goes to the trash and the repository leaves the project settings, side bar and exclude patterns
* **Commit** and **Add Repository** take a `then` argument: a command run afterwards, with `ghl_ok` telling whether it succeeded; Add Repository also a `folder` preset (used by the TTS Editor package)
* **Rename Repo Folder…** (side bar on a repo folder): renames the folder and keeps the setting, a promoted side-bar entry and open tabs in step
* A repo folder renamed by hand is found again by its state file and offered when the project loads or a command runs
* **Create Release…** and **Move Tag…** ask in the command input (version, label, title); a tag of your own can be typed
* **GitHub: Diff File**: the local file against its version on GitHub as a diff in a tab
* **Diff Unsaved Changes…**: the unsaved changes of a file as a diff in a tab
* **Revert File** for the clicked tab or side bar file
* Promoted repo folder: the repo folder as its own entry in the side bar (`promote_repo_folder`, `promoted_folder_badge`)
* A block of GitHub entries in the Project menu, shown only in a GitHub Light project
* Side bar: Sync Folder, Download Folder and Download File(s), limited to the clicked items
* Setting `output_results` (replaces `show_panel_on_output`): console, tab or none
* **Sync** with a three-way comparison per file (last sync, local, GitHub); Download and Commit use the same comparison one way
* File categories in the console plan (Unchanged, Download, Commit, Conflict, Unknown, Delete, Keep, "(older)"), conflicts with a suggestion
* Setting `conflict_and_delete_files` (replaces `delete_files`): never, both, ask, sync, always, chaos
* Confirmation dialog with the counts per category: OK, Cancel, As Suggested; conflicts asked per file where the setting says so
* Console: the plan and the result one line per file, the GitHub compare link, `Finished` or `Error`
* Backup of overwritten and deleted local files in `_backup` beside the project file
* Tab header menu with the entries of the text-area menu

### Changed

* Information and error dialogs all use the same dialog style
* Output: a transfer starts with a header line (`Commit to owner/repo@main`, the plan follows) instead of "started..." and "Starting transfer now..."; "nothing to do" goes to the console panel only; Diff and Move Tag have no header, Status and Create Release keep one
* In a Tabletop Simulator Editor project (with that package installed) the transfer output goes to its TTS console (`tts_log`), so a save file's resource update reads as one; the status lines stay in GitHub Light's panel
* Project file writes clean up the comment blocks Sublime's writer leaves behind when an entry moves
* Status is **Show Project Changes…** and shows what a Sync would do; with several repositories one block per repository
* Actions write "… started…" to the console at once; the output starts at the top of the panel
* Right-click menus restructured: captions with the prefix "GitHub: ", each menu shows only what applies to the clicked item; **File Review** submenu (Diff, View, Blame, History)
* Outside a GitHub Light project the commands are disabled instead of failing
* `confirm_commit` renamed `confirm_file_transfer`; it replaces the former commit and download dialogs
* A file changed on both sides is also recognised by the dates, not only by the state file
* `Default.sublime-keymap` lists every command, those without a default key commented out
* Release notes tab with a banner (Create release / Cancel); Ctrl+S creates the release as well as Ctrl+Enter
* Create Release and Move Tag always report to the console panel
* **New Project…** uses the system's folder dialog, then the command input asks the project name and the Add Repository steps; the project file is written with the repository at the end, nothing before
* **Settings** opens three columns in a project: defaults, user settings, project file
* `ask_release_details` takes "all", "notes" or "never"
* Key Bindings menu entry writes to the platform's user keymap

### Fixed

* Side bar: the clicked files or folder are matched case-insensitively (a run found nothing although Status listed files)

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

