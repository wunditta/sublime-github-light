# GitHub Light

A small GitHub client for Sublime Text 4 that needs **no git installation**. It keeps one folder of your Sublime project in sync with one branch of one GitHub repository through GitHub's REST API. Obviously meant for small projects of any sorts, where git would be a burden. Features:

Repository: https://github.com/wunditta/sublime-github-light

## Features

* Sync, download or commit one or all files
* Create a release (including moving tag)
* View a file's history or blame in the browser
* Diff a file between local and repo, also between unsaved and saved status
* Assists with project maintenance (new GitHub Light projects, adding/removing/renaming repos)
* Nothing more — no real branching, no merging, no full history on local disk (but backups for deleted files).

## Usage

### Commands

| Command | What it does |
|---|---|
| **Sync Repository…** | Syncs in both directions by comparing the hash values since the last sync, so a conflict (both sides changed) or file deletions (an already synced file is missing) can be detected reliably. Without the hash values you need to decide which side prevails (either for all files, or per file). Note: if or when a confirmation dialog is shown, and how unclear situations should be resolved, depend on the settings `conflict_and_delete_files` and `confirm_file_transfer`. |
| **Commit Current File…**<br>**Commit Repository…** | Commits the current file or all files in the repo folder in the same way as download works (you will be asked to save unsaved files first). With `ask_commit_message` you can provide one. |
| **Download Repository…** | Works similar to "Sync" but only downloads files from GitHub to the repo folder. Pressing "OK" in the confirmation dialog downloads forcefully, regardless of which file is newer, or if there is an unresolved conflict (however, setting `conflict_and_delete_files` is still honored); for a safer way use "As suggested". |
| **Show Sync Status…** | Is basically a simulated Sync and lists the files and the actions, which a sync would use in the output panel. This functions is useful to get an overview of what are the differences between GitHub and your local files. |
| **Create Release** | See **How to Release** for details. |
| **Move Tag** | Creates or updates a pointer tag to the current branch head (see **Moving Tag**). |
| **Diff Unsaved Changes…** | The diff of an unsaved file against its saved state in a full size tab (Sublime's "Show Unsaved Changes…" does the same, but in the console). |
| **Diff GitHub and Local**<sup>1)</sup> | The diff between the local file (choose between unsaved and saved state) and its version on GitHub. |
| **View on GitHub**<sup>1)</sup><br>**Blame on GitHub**<sup>1)</sup> | Opens the current file on GitHub at the line the cursor is on. |
| **History on GitHub**<sup>1)</sup> | Opens the commit history of the current file on GitHub. |
| **New Project…** | Creates a GitHub Light project in a folder of your choice (see **New Project** below). |
| **Add Repository…** | Adds a new or existing repository to the project (see **Add Repository** below). |
| **Remove Repository…** | Removes a repository and its local folder from the project (deletes folder and removes settings). |
| **Rename Repo Folder…** | Renames the folder and updates the project settings accordingly. Always use this for repo folders instead of Sublime's Rename. |
<sup>1)</sup> Found below menu item "File Review on GitHub".

### Accessing Commands

* **Tools › GitHub Light**: main menu
* **Project**: most important commands are appended to the Project menu (only within GitHub Light project windows)
* **Command Palette**: shows as "GitHub Light: …".
* **Context menus** (right-click menus on **side bar**, **text area**, and **tabs**): depending on context and where you clicked some of the commands below are shown. Most of them only apply to files and folders in the project or repo folder.

### How to Release

#### Create Release

1. **Repository**: in a project with several repositories the one of the active file is taken, else a quick panel asks (see **Multiple Repositories**).
2. **Release tag**: Choose or enter a release tag. The latest version tag of the repository is read and these default options are offered: according to semantic versioning, each increasing one level:
    * "patch" (typically for bug fixing; e.g. vx.x.1 -> vx.x.2)
    * "minor" (backwards compatible changes; e.g. vx.3.8 -> vx.4.0)
    * "major" (incompatible changes; e.g. v1.3.8 -> v2.0.0)
    * for the first release "v1.0.0" is offered
    * **Specify a different tag…**: type the tag yourself (prefilled with `tag_prefix`). Note: also see settings `moving_tag` and `sublime_version_files`.
3. **Release title** (depends on `ask_release_details`): Prefilled with the tag
4. **Release notes** (depends on `ask_release_details`): Can be written in an editor tab with Markdown highlighting.
    * **CHANGELOG.md**: If you maintain a CHANGELOG.md file (in the root of the repo folder) the editor tab is prefilled with the text from it. See below **Release Notes from Changelog**.
    * The top of the panel shows how to confirm the release (buttons, **Ctrl+S**, etc).
5. **Release label** (only when `release_label` is "ask"): latest / pre-release / none
6. Tag and release are created on the branch head. Note: publishing on the marketplace cannot be done that way, so you would need to enable this manually (only once, further releases keep it).
7. If you use moving/reference tags see section **Moving Tag**.

#### Moving Tag

A **moving tag** is a tag, which is redirected to another tag. It is called moving as in most cases it is updated to point to the latest release tag, or to the latest stable release. Normally it only shows the first or first two levels, such as `v1` or `v1.2`. Thus, a reference with a moving tag always points to the latest compatible version without the need to change the reference. Note: Some projects offer a `latest` tag in the same spirit.

Moving tags are especially common for **GitHub Actions**, which users reference exactly this way (`uses: owner/action@v1`).  

Sublime's Package Control and most other package managers read the real version tags, so for a Sublime package or an ordinary repository you may not need this function.

#### Release Notes from Changelog

This package supports a `CHANGELOG.md` in the ["Keep a Changelog"](https://keepachangelog.com) form. The changes, which are yet unreleased, are written under section `## [Unreleased]` (tied to heading level 2). When `release_notes_from_changelog` is enabled, the release notes are taken from this section (as suggestion). After the release, the section is automatically renamed to `## [vx.y.z] - <today>` and adds a new heading `## [Unreleased]` above. If this section is not available a reminder dialog is shown.

When `sublime_version_files` is enabled, the same information is written to Package Control's `messages/v1.2.0.txt` (with a reference in `messages.json`).

```md
# Changelog

## [Unreleased]

### Added

* ...

### Changed

* ...

## [v1.0.2] - 2026-11-14

### Fixed
```

### Projects and Repositories

* A project usually is kept within one folder and has a local copy of one repo in a subfolder (`repo_folder`). In the project root the central project files, e.g. the specs, roadmap, are stored, which are not synced with GitHub.
* For each new repo on GitHub create a new project within Sublime: See **New Project** below.
* However, sometimes the task is bigger and for example the central documents cover multiple repositories. GitHub Light supports this. Each repo will stay in its own subfolder. See **Add Project** below.

#### New Project

**Tools > GitHub Light > New Project...**: Creates a new GitHub Light project:
1. Choose (or create) the **project folder** in the dialog. The project file `<folder name>.sublime-project` is written into it. Note: if you want a different file name you can use **Project > Save as...** (and delete the old files).
2. The following steps are equal to **Add Repository** below.

#### Add Repository

**Tools > GitHub Light > Add Repository...**: Adds a repository to the current project:
1. **Token**: If there is no token set for the package, you are asked to provide one, which is saved to the package settings. If you proceed without some of the following steps are skipped.
2. **GitHub Owner**: Enter the owner of the repo (typically your name on GitHub).
3. **Repository**: Select an existing repo of the owner (note: only if you specified a token), or choose to create a new one. In the latter case you then asked to enter a name for the new repo.
4. **Local Repository Folder**: Specify the name (default: name of the repo) of the local folder, which is created below the project folder (you can also provide a relative or absolute path).
5. If you chose an existing repo: You are asked if the repo should be downloaded now.
6. If you chose a new repo: You need to create it manually on GitHub. The repo name you chose is copied to the clipboard and you are asked if the create repo page on GitHub should be opened.

#### Branches

The only support is that you can specify the branch to which to commit with setting `"branch"` (set in project settings).

However, you can actually maintain multiple branches with this package. Just add each branch as new repository and set the specific `"branch"` in each repository entry. The consequences are:
* Each local repo will hold the full branch, i.e. most files will be identical between branches but still stored multiple times
* All package functions stay consistent. Committing each branch alternatingly will be fine as the files are compared by hash values and committed only if different in content (against their branch).
* Merging and keeping the branches in Sublime consistent has to be done manually. Therefore, after a merge make sure to **Download** the branch, which received the merge (and if you deleted the merged branch on GitHub you may also want to delete the repo in Sublime with **Remove Repository**).

## Installation & Setup

Install via [Package Control](https://packagecontrol.io): `Package Control: Install Package` › `GitHub Light`. By hand: copy this repository into a folder `GitHub Light` inside Sublime's `Packages` folder (open with: Preferences › Browse Packages…).

### Getting Started

1. Generate a repo access **Token**:
    * GitHub › User menu (top right) › Settings › Credentials › Fine-grained personal access tokens › Generate new token:
      * Resource owner: you
      * Repository access: whatever suits you
      * Permissions: Add > **Contents**, then change to **Read and write** (nothing else).
    * Copy the token (and save it somewhere safe immediately, as you cannot get the token string again later).
2. Create new project, either by:
    * **New Project...**: See *New Project* above. This will also add a repository and download its files.
    * **Manually**: Create the repo folder in your chosen project folder where you also save the Sublime project (Project > Save Project as...). In the settings you have to set at least `token` and `repository`.
3. Edit settings: Preferences > Package Settings > GitHub Light > Settings. You will see a 3 column layout:
    * Default settings (left; read only)
    * User settings (middle): copy from default and edit your settings, which should be applied to all projects
    * Project settings (right; same as Project > Edit Project): copy from default and edit your settings, which should be project specific
4. **Package settings**: Settings apply to all projects:
```jsonc
  {
   "token": "github_pat_XXXXXXXXXXXXXXXXXXXXXXXXXXXXX"
  }
```
5. **Project settings**: Project specific settings are typically the repository.
```jsonc
{
    "folders": [
        { "path": "." }
    ],
    "settings": {
        "github_light": {
            // The repository with which the repo folder is synced with,
            // as "owner/name" (e.g. "wunditta/sublime-github-light")
            "repository": "owner/repo_name",
            // Local working copy of the repository (which is synced), relative to the project file (or absolute).
            "repo_folder": "repo_name",
            // Show the script folder as its own entry at the top of the side bar (see "Settings")
            "promote_repo_folder": false,
            "moving_tag": "major",
        },
    }
}
```
   Without `repo_folder` the first added folder of the project is the repo folder.
6. **Initial download**: **Tools › GitHub Light › Download Repository…**

### Multiple Repositories

#### Setup

The recommended setup is one repository per project (see **Projects and Repositories**). However, a project can hold several repositories. To add a repo you can:
* **Add Repository...** (**Tools > GitHub Light >**): A guided procedure (see **Add Repository**).
* **Manually** (**Project > Edit Project**): The `github_light` block of the project file gets a list entry `"repositories"` with an item per repo, which holds the repo specific settings.
* Any settings can be defined on a per repo level, or per project here. This results in the following hierarchy of settings:
  1. Repo (`.sublime-project` in project folder): A setting is looked up in the repository specific section,
  2. Project (`.sublime-project` in project folder): then in the project specific entries (children of `github_light`),
  3. User (`.sublime-settings` in user folder): the package specific settings,
  4. Defaults (`.sublime-settings` in package folder): Defaults, read only.
```jsonc
{
    "github_light": {
        "repositories": [
            {   
                "repository": "owner/mod",
                "repo_folder": "mod",
                "sublime_version_files": true
            },
            {
                "repository": "owner/mod-images",
                "repo_folder": "images",
                "ask_release_details": "never"
            },
        ],
        "moving_tag": "major",
    },
}
```

#### What Changes

* **How commands choose the repo**:
  * The repo of the active file (if none a dialog will ask for one).
  * If issued from the sidebar, tab header, or text area context menu, the repo of the chosen file or folder. the one whose folder holds the clicked file or folder (side bar, tab, text area) or the active file.
  * A project with one repository does not ask.
* **Show Sync Status…** reports every repository, one block each.
* Backups go to `_backup/<repo folder name>/` (with one repository to `_backup/`, as before); the state file lives in each repo folder.

### Key bindings

* No keys are bound by default (except see below). **Preferences › Package Settings › GitHub Light › Key Bindings** shows all available commands (commented out). Copy the ones you want to the right-hand side. All key bindings only work within a GitHub Light project (except for **Diff Unsaved Changes**, **New project**, and **Settings**). Note: `primary` is Ctrl on Windows and Linux, ⌘ on macOS.
* The only defined keys are for confirming the release notes (Ctrl/Cmd+S, Ctrl/Cmd+Enter) and only work in this special context, so they will not cause any conflicts.

### Default Settings

```JSONC
{
    // Settings for GitHub Light package Every setting here can be overridden for all projects in the **package settings**, or per
    // project in the **project settings** (Edit Project) under the key "github_light" (below "settings"). One project may hold
    // several repositories: its github_light block then has a list "repositories", one entry per repository, and an entry may
    // carry any setting of this file for that repository. The recommended ones are grouped at the beginning. Settings for a repo
    // are taken from per repo > project > package > default.

    // -------------------------------------------- Recommended per Repository --------------------------------------------

    // The repository the repo folder is synced with, as "owner/name" (e.g. "wunditta/sublime-github-light")
    "repository": "",

    // Local working copy of the repository (which is synced), relative to the project file (or absolute).
    // Empty = the first folder of the project (the top one in the side bar).
    "repo_folder": "",

    // The branch for file transfer.
    "branch": "main",

    // What the "Create Release" function asks for:
    //   "all":   manually specify the title and the notes
    //   "notes": the tag is used as title; the notes can be edited (default depends on release_notes_from_changelog)
    //   "never": the default values from "notes" are taken without asking
    // The notes open in an editor tab (Markdown, word wrap) with a banner:
    // Ctrl+Enter, Ctrl+S or the banner's link creates the release; to cancel close the tab (ESC).
    "ask_release_details": "all",

    // Label of a new release (the options provided on the GitHub page for a new release):
    // * "latest": marked as the latest release
    // * "pre": pre-release
    // * "none": neither
    // * "" or "ask": a dropdown asks each time
    "release_label": "latest",

    // Adds or updates a moving tag. If you use this you need to update this after each new release! A moving tag is a long time
    // support tag, which points to a real release and does not change with each new release (e.g. v1 that always points to the
    // latest v1.x.x release). Especially GitHub Actions are referenced that way to stay valid for a longer time
    // (e.g. `uses: owner/action@v1`).
    //   "ask":   ask after each release whether to move the major (v1) or minor (v1.2) tag
    //   "major": move the major tag (v1) without asking (e.g. v1.1.1 -> v1; v2.0.1 -> v2).
    //            If the current tag has another pattern the moving tag is not updated/added.
    //   "minor": move the minor tag (v1.2) without asking (e.g. v1.2.3 >>> v1.2; v1.3.4 >>> v1.3); like major only this pattern.
    //   "":      do not create or update a moving tag
    //   any other value: a fixed tag name that is moved to every release (e.g. "latest")
    "moving_tag": "",

    // For Sublime Packages: True: works like "release_notes_from_changelog" but writes the text into `messages/<tag>.txt` and
    // binds it to messages.json. Sublime's Package Control shows this to users of a Sublime Text package after an upgrade. Note:
    // The message file is only created if the tag follows the semantic versioning pattern (e.g. v1.2.3), as a sublime package
    // has to follow it (not matching releases are ignored or risk a warning)).
    "sublime_version_files": false,

    // ------------------------------------------ Recommended per Repository - End ------------------------------------------

    // Personal access token (GitHub > Settings › Credentials › Fine-grained personal access tokens › Generate new token, limited
    // to the repository, with the permission "Contents: Read and write".
    "token": "",

    // The repo folder as its own entry in the side bar (above the project folder), so it stands out:
    //     false = nothing is touched
    //     true = the entry is added and the project folder hides the repo folder (folder_exclude_patterns)
    //     "duplicate" = like above, but the project folder shows it too.
    // This does not take effect immediately in some cases. Just restart Sublime to update.
    // No files or folders are renamed or moved.
    "promote_repo_folder": false,
    // Appended to the promoted folder's name (default: "\u2605" is ★ star).
    "promoted_folder_badge": "\u2605",

    // Local folder names, which stand for differently named folders on GitHub (only first folder level).
    // This is e.g. necessary if you use an AI agent, which is not allowed to write to a local folder `.github`.
    "folder_map": {"dot-github": ".github"},

    // Files never downloaded or committed (glob patterns, matched against the full relative path and the file name).
    "ignore": [".github-sync-hash.json", "_backup", "*.sublime-workspace", "*.sublime-project", ".DS_Store", "Thumbs.db"],

    // Shows a confirmation dialog with a summary of what will be done (number of files to write, skip, delete, conflicts, etc).
    // The output panel shows the full list of files with their actions (in case of ambiguity a suggestion is shown if possible).
    // Confirming with "OK" will do as requested (i.e. uploading or downloading, ignoring suggested actions, so e.g. an upload
    // will upload even if the file on GitHub is newer); a sync needs to ask per conflict. The button "As suggested" (only
    // appears if necessary) will follow the suggested actions as shown in the output panel. Note: the suggested actions depend
    // on the setting "conflict_and_delete_files". So, for example, if this setting is false, no confirmation dialog is shown,
    // except if the setting "conflict_and_delete_files" wants deletions or conflicts confirmed.
    "confirm_file_transfer": true,

    // Any file transfer is written to a state file, which allows to detect conflicts (both sides changed) and if a file was
    // deleted on one side (i.e. a file that exists on one side only, although it was synced before). This allows safely syncing
    // both sides. However, while this is the expected behavior for syncing, it may not be the case for a one way transfer (up
    // or down) and a file deletion may come unexpected. Therefore, this setting allows to finetune the behavior for deletions
    // and conflicts (file changed on both sides):
    //   "never":  If a file was deleted on one side, it will not be deleted on the other. Conflict files are left alone.
    //   "both":   Deleted files like above. Conflict: Both files are kept (older one with modification date) locally only (dated
    //             copies are never synced).
    //   "ask":    Deletions and conflicts trigger the confirmation dialog (confirm_file_transfer=true) or will ask for each
    //             file (for conflict: keep local, GitHub, both). Deleted and overwritten conflict files are backed-up.
    //   "sync":   Sync deletes without asking (for conflicts like "ask"), a Download/Commit like "ask". Backup: yes
    //   "always": Sync, Download and Commit delete and overwrite without asking. In case of a conflict the newer is kept, the
    //             older is deleted. Backup: yes
    //   "chaos":  Like "always". No backup!
    // Backup: a local file is copied into the folder "_backup" beside the project file (without a project file: inside the
    // repo folder) before it is deleted or overwritten
    // (on GitHub the history is the backup). Files never synced are never deleted. The old name "delete_files" is still read.
    "conflict_and_delete_files": "ask",

    // Ask for the commit message. false: the default message is used ("Add x.md", "Update x.md", "Add 2 files, update 3 files").
    "ask_commit_message": true,

    // Prefix of the version tags when creating a release ("v" -> v1.2.3, "" -> 1.2.3).
    "tag_prefix": "v",

    // If you maintain a `CHANGELOG.md` file (in root), setting this to true will take the release notes from there: use
    // `## [Unreleased]` (tied to level 2) for the section with the changes of the new release. The section text is taken as
    // release notes. After releasing, this heading is renamed to the new version with date, e.g. `## [v1.0.2] - 2026-11-14`, and
    // a new section "## [Unreleased]" is added at the top. If this section is empty or missing a confirmation dialog comes up to
    // continue or cancel.
    "release_notes_from_changelog": false,

    // Where GitHub Light writes its output (Sync, Download, Commit, Show Sync Status):
    //   "console": the output panel, shown when something is written (default)
    //   "tab":     a scratch-buffer tab "GitHub Light" until you close it (will not ask for save)
    //   "none":    nothing is shown (the output still goes to the panel, open it by hand if needed)
    // Note: it is strongly recommended to keep the output visible, as it is the only source of detailed information about the
    // status of the files.
    "output_results": "console",
}
```

## Limits of this Package

* One folder, one repository, one branch per project. No branches, merges, rebases, stashes.
* The repository's wiki is a separate git repository that the API does not expose; GitHub Light cannot sync it. If you want your GitHub wiki uptodate with every commit you can write the wiki as markdown files and put them in a separate folder (e.g. `docs`) and use a GitHub action to automatically convert those files into the wiki (e.g. [publish-wiki-badges-action](https://github.com/wunditta/publish-wiki-badges-action)).
* Repositories whose tree does not fit into one API response (tens of thousands of files) are not supported.

## Misc

* GNU General Public License v3.0 or later — see LICENSE.
* Issues and suggestions: https://github.com/wunditta/sublime-github-light/issues
