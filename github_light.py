"""GitHub Light - a small GitHub client for Sublime Text that needs no git.

Keeps one folder of the project in sync with one branch of one GitHub repository through the REST API:
Sync, Download, Commit Current / Commit All, Status, View / Blame / History online, Create Release.
Change detection uses git's blob hash (sha1 of "blob <size>\\0" + content), computed locally and compared
with the branch tree; the hashes of the last sync live in <folder>/.github-sync-hash.json.
"""
import sublime, sublime_plugin
import os, re, sys, json, base64, hashlib, fnmatch, threading, webbrowser, datetime, calendar, time, urllib.request, urllib.error, urllib.parse

SETTINGS_FILE = "GitHub Light.sublime-settings"
PROJECT_KEY = "github_light"
STATE_FILE = ".github-sync-hash.json"
API = "https://api.github.com"
PANEL = "github_light"

DEFAULTS = {
    "repository": "",
    "branch": "main",
    "repo_folder": "",
    "promote_repo_folder": False,
    "promoted_folder_badge": "\u2605",
    "folder_map": {"dot-github": ".github"},
    "ignore": [STATE_FILE, "_backup", "*.sublime-workspace", "*.sublime-project", ".DS_Store", "Thumbs.db"],
    "token": "",
    "confirm_file_transfer": True,
    "conflict_and_delete_files": "ask",
    "ask_commit_message": True,
    "ask_release_details": "all",
    "tag_prefix": "v",
    "moving_tag": "ask",
    "release_label": "latest",
    "release_notes_from_changelog": False,
    "sublime_version_files": False,
    "output_results": "console",
}


# ---------------------------------------------------------------- settings and paths

PER_REPO_KEYS = ("repository", "repo_folder", "branch", "sublime_version_files", "release_label", "moving_tag", "ask_release_details")


def project_block(window):
    if window is None:
        return {}
    return ((window.project_data() or {}).get("settings") or {}).get(PROJECT_KEY) or {}


def setting(window, key, repo=None):
    """The repository's entry (repo: a dict of the project's "repositories" list), else the project's github_light block,
    else the package (user) settings, else the default."""
    if repo and key in repo:
        return repo[key]
    if window is not None:
        proj = project_block(window)
        if key in proj:
            return proj[key]
    s = sublime.load_settings(SETTINGS_FILE)
    if s.has(key):
        return s.get(key)
    return DEFAULTS.get(key)


def repos(window):
    """The project's repositories: the entries of the "repositories" list (each a dict of per-repository settings, any key
    allowed), else one entry - the block itself, the one-repository form. Sorted by repository name."""
    lst = project_block(window).get("repositories")
    entries = [e for e in lst if isinstance(e, dict)] if isinstance(lst, list) and lst else [{}]
    return sorted(entries, key=lambda e: str(setting(window, "repository", e) or setting(window, "repo_folder", e) or "").lower())


def multi(window):
    return len(repos(window)) > 1


def repo_name(window, repo):
    return str(setting(window, "repository", repo) or "").strip().strip("/") or os.path.basename(sync_folder(window, repo) or "") or "?"


def repo_for(window, path):
    """The repository whose folder holds path (the deepest one), else None."""
    best, best_len = None, -1
    for r in repos(window):
        folder = sync_folder(window, r)
        if folder and inside(folder, path) and len(folder) > best_len:
            best, best_len = r, len(folder)
    return best


def choose_repo(window, then, title="Repository:"):
    """then(repo) for the project's single repository, else after a quick panel listing them alphabetically."""
    rs = repos(window)
    if len(rs) == 1:
        return then(rs[0])
    items = [[repo_name(window, r), sync_folder(window, r) or ""] for r in rs]
    sublime.set_timeout(lambda: window.show_quick_panel(items, lambda i: then(rs[i]) if i >= 0 else None, placeholder=title), 0)


def repo_then(window, then, files=None, dirs=None, group=None, index=None):
    """The repository a command means: the one holding the clicked files / folder (side bar), the clicked tab or the
    active file; else the single one, else the quick panel. then(repo)."""
    path = None
    if files:
        path = files[0]
    elif dirs:
        path = dirs[0]
    else:
        path = menu_file(window, None, group, index)
    r = repo_for(window, path) if path else None
    if r is not None:
        return then(r)
    choose_repo(window, then)


def set_project_data_clean(window, pd):
    """window.set_project_data, then a cleanup of the project file: Sublime's writer pairs the old and the new entries
    by position and keeps the keys it cannot place as /* ... */ comment blocks (an entry inserted above the root
    entry leaves the root's old keys commented). The blocks that were not in the file before the write are removed
    again, with the whitespace-only lines they came with; comments of your own stay as they are."""
    def read_text(p):
        with open(p, "rb") as f:
            return f.read().decode("utf-8-sig")

    def write_text(p, text):
        with open(p, "wb") as f:
            f.write(text.encode("utf-8"))
    path = window.project_file_name()
    before = read_text(path) if path and os.path.isfile(path) else None
    window.set_project_data(pd)
    if before is None:
        return
    old = {}
    for b in re.findall(r"/\*.*?\*/", before, re.S):
        old[b] = old.get(b, 0) + 1

    def clean():
        try:
            text = read_text(path)
        except (IOError, OSError):
            return
        seen, changed = {}, False
        for b in re.findall(r"/\*.*?\*/", text, re.S):
            seen[b] = seen.get(b, 0) + 1
            if seen[b] > old.get(b, 0):                   # a block the write produced
                text = re.sub(r"[ \t]*" + re.escape(b) + r"[ \t]*\n?", "", text, count=1)
                changed = True
        if changed:
            text = re.sub(r"(?m)^[ \t]+\n", "", text)         # the whitespace-only lines left around them
            write_text(path, text)                             # Sublime reloads the project file from disk
    sublime.set_timeout(clean, 300)


def set_repo_setting(window, repo, key, value):
    """Writes one per-repository setting into the project file: into the repository's entry of the "repositories" list,
    or into the block itself in the one-repository form."""
    pd = window.project_data() or {}
    block = pd.setdefault("settings", {}).setdefault(PROJECT_KEY, {})
    lst = block.get("repositories")
    if isinstance(lst, list):
        for e in lst:
            if isinstance(e, dict) and e.get("repository") == repo.get("repository") and e.get("repo_folder") == repo.get("repo_folder"):
                e[key] = value
                break
    else:
        block[key] = value
    set_project_data_clean(window, pd)


def folder_setting(window, path):
    """The value for repo_folder: relative to the project file when the folder lies below it, else absolute."""
    base = os.path.dirname(window.project_file_name() or "")
    rel = os.path.relpath(path, base) if base else path
    return path if rel.startswith("..") or os.path.isabs(rel) else rel.replace(os.sep, "/")


def side_bar_entries(window, folder):
    """The project's top-level "folders" entries that are this folder (a promoted entry) and the root entries that
    exclude it, as (pd, entries, roots, base)."""
    pd = window.project_data() or {}
    base = os.path.dirname(window.project_file_name() or "")
    folders = pd.get("folders") or []

    def absolute(e):
        q = e.get("path") or ""
        return os.path.normcase(os.path.normpath(q if os.path.isabs(q) else os.path.join(base, q)))
    key = os.path.normcase(os.path.normpath(folder))
    return pd, [e for e in folders if absolute(e) == key], [e for e in folders if key.startswith(absolute(e) + os.sep)], base


def find_moved_folder(window, repo):
    """A folder that holds the state file of this repository (the repo folder renamed by hand): the siblings of the
    expected folder and the project's folders are looked at, one level deep. None when there is none."""
    name = (setting(window, "repository", repo) or "").strip().strip("/")
    expected = sync_folder(window, repo)
    places = []
    if expected:
        places.append(os.path.dirname(expected))
    places += list(window.folders() or [])
    seen = set()
    for place in places:
        if not place or not os.path.isdir(place) or os.path.normcase(place) in seen:
            continue
        seen.add(os.path.normcase(place))
        for fn in sorted(os.listdir(place)):
            d = os.path.join(place, fn)
            if os.path.isdir(d) and os.path.isfile(os.path.join(d, STATE_FILE)):
                if load_state(d).get("repository") == name:
                    return d
    return None


def repo_folder_ok(window, repo, ask=True):
    """True when the repository's folder exists. A missing one: the folder found by its state file is offered (the
    setting is updated on OK), else a dialog names the missing folder. ask=False: no dialogs, just the answer."""
    folder = sync_folder(window, repo)
    if folder and os.path.isdir(folder):
        return True
    if not ask:
        return False
    name = repo_name(window, repo)
    moved = find_moved_folder(window, repo)
    if moved:
        if sublime.ok_cancel_dialog("The repo folder of %s does not exist:\n%s\n\nThe folder\n%s\nholds this repository's state file - "
                                    "was the folder renamed? Use it as the repo folder (the setting is updated)?" % (name, folder, moved), "Use it"):
            set_repo_setting(window, repo, "repo_folder", folder_setting(window, moved))
            console(window, "Repository \"%s\": repo folder set to \"%s\"" % (name, moved))
            return True
        return False
    error_dialog("the repo folder of %s does not exist:\n%s\n\nRename it back, or set \"repo_folder\" in the project "
                          "settings (GitHub > Rename Repo Folder... renames and updates the setting in one go)." % (name, folder))
    return False


def sync_folder(window, repo=None):
    """The local working copy of a repository: its 'repo_folder' relative to the project file; empty = the first folder in
    the side bar. repo None: the project's first repository (the only one in the one-repository form)."""
    if repo is None:
        repo = repos(window)[0]
    f = setting(window, "repo_folder", repo) or ""
    if not f:
        if window is not None and window.folders():
            return os.path.normpath(window.folders()[0])
        return None
    f = os.path.expandvars(os.path.expanduser(f))
    if not os.path.isabs(f):
        base = None
        if window is not None and window.project_file_name():
            base = os.path.dirname(window.project_file_name())
        elif window is not None and window.folders():
            base = window.folders()[0]
        if base is None:
            return None
        f = os.path.join(base, f)
    return os.path.normpath(f)


def ignored(window, rel):
    """rel: remote-style relative path with '/'"""
    name = rel.rsplit("/", 1)[-1]
    for pat in setting(window, "ignore") or []:
        if fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(name, pat):
            return True
    return False


def to_remote(window, rel):
    """local relative path -> remote path (folder_map applied to the first segment)"""
    rel = rel.replace("\\", "/")
    fmap = setting(window, "folder_map") or {}
    first, _, rest = rel.partition("/")
    if first in fmap:
        return fmap[first] + ("/" + rest if rest else "")
    return rel


def to_local(window, remote):
    fmap = setting(window, "folder_map") or {}
    inv = {v: k for k, v in fmap.items()}
    first, _, rest = remote.partition("/")
    if first in inv:
        return inv[first] + ("/" + rest if rest else "")
    return remote


def local_files(window, folder):
    """{remote path: absolute local path} of every file in the folder that is not ignored"""
    out = {}
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d != ".git" and not (root == folder and d == BACKUP_DIR)]
        for fn in files:
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, folder).replace("\\", "/")
            remote = to_remote(window, rel)
            if ignored(window, remote) or ignored(window, rel) or DATED_COPY.search(fn):
                continue
            out[remote] = full
    return out


def blob_hash(data):
    h = hashlib.sha1()
    h.update(b"blob %d\0" % len(data))
    h.update(data)
    return h.hexdigest()


def file_hash(path):
    with open(path, "rb") as f:
        return blob_hash(f.read())


# ---------------------------------------------------------------- state

def load_state(folder):
    p = os.path.join(folder, STATE_FILE)
    if os.path.isfile(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                st = json.load(f)
            st.setdefault("files", {})
            return st
        except Exception:
            pass
    return {"head": "", "files": {}}


def save_state(folder, state):
    p = os.path.join(folder, STATE_FILE)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1, sort_keys=True)
        f.write("\n")


# ---------------------------------------------------------------- output

_anchor_next = [False]      # the next log() puts its first line at the top of the output (set when an action starts)
_anchor_pos = {}            # view id -> layout y of the current action's first line: the view is kept there while output grows
OUTPUT_TAB = "GitHub Light"


_panel_only = set()         # ids of windows whose running action (Create Release, Move Tag) writes to the console panel only


def output_mode(window):
    """output_results: "none" (written to the panel, never shown), "console" (the output panel is shown), "tab" (a scratch
    tab "GitHub Light" that stays until closed); the old key show_panel_on_output (true/false) is still read. Create
    Release and Move Tag ignore the setting: their report goes to the console panel (the setting is about the transfers)."""
    if window is not None and window.id() in _panel_only:
        return "console"
    if not has_setting(window, "output_results") and has_setting(window, "show_panel_on_output"):
        return "console" if setting(window, "show_panel_on_output") else "none"
    v = str(setting(window, "output_results") or "console").lower()
    return v if v in ("none", "console", "tab") else "console"


def output_tab(window):
    """the scratch tab that collects the output (output_results = "tab"), created when missing"""
    for v in window.views():
        if v.settings().get("ghl_output"):
            return v
    active = window.active_view()
    v = window.new_file()                                  # new_file brings its tab to the front ...
    v.set_name(OUTPUT_TAB)
    v.set_scratch(True)
    v.settings().set("ghl_output", True)
    v.settings().set("word_wrap", False)
    if active is not None and not _anchor_next[0]:         # ... which only an action start may do (log focuses it then)
        window.focus_view(active)
    return v


def tts_routed(window):
    """In a Tabletop Simulator Editor project (a "tts_editor" settings block in the project file) with that package
    installed, the transfer output goes to its TTS console (its output_results setting decides panel or tab), so the
    lines of a save file's resource update stay in one place; the status lines (console) stay here."""
    if window is None or not any(k.startswith("Tabletop Simulator Editor.") for k in sys.modules):
        return False
    pd = window.project_data() or {}
    return isinstance((pd.get("settings") or {}).get("tts_editor"), dict)


def tts_log(window, text, block=None):
    """The line through Tabletop Simulator Editor's tts_log command; block: "start" (the header of an action) or "end"."""
    tag = "ERR" if text.startswith("Error") else "XFER" if text.startswith("  ") else "INFO"
    sublime.set_timeout(lambda: window.run_command("tts_log", {"tag": tag, "text": text.strip(), "block": block}), 0)


def log(window, text, gap=False, block=None):
    """appends text to the console or the tab; gap: an empty line before it unless the output is still empty; block: see
    tts_log (the TTS console groups the lines of an action)"""
    if window is not None and window.id() not in _panel_only and tts_routed(window):
        return tts_log(window, text, block)

    def do():
        w = window or sublime.active_window()
        if w is None:
            return
        mode = output_mode(w)
        if mode == "tab":
            view = output_tab(w)
        else:
            view = w.find_output_panel(PANEL) or w.create_output_panel(PANEL)
        start = view.size()
        view.set_read_only(False)
        if gap and start:
            view.run_command("append", {"characters": "\n", "scroll_to_end": False})
            start = view.size()
        view.run_command("append", {"characters": text.rstrip("\n") + "\n", "scroll_to_end": False})
        view.set_read_only(True)
        if mode == "console" and w.active_panel() != "output." + PANEL:
            w.run_command("show_panel", {"panel": "output." + PANEL})
        if _anchor_next[0]:                                   # the start of an action: its first line at the top
            _anchor_next[0] = False
            _anchor_pos.clear()
            _anchor_pos[view.id()] = view.text_to_layout(start)[1]
            if mode == "tab":
                w.focus_view(view)
        y = _anchor_pos.get(view.id())
        if y is not None:                                     # showing the panel and appending may scroll: back to the anchor -
            def place():                                      # until the action's output outgrows the view, then the end stays visible
                end = view.text_to_layout(view.size())[1]
                h = view.viewport_extent()[1]
                view.set_viewport_position((0, y if end - y <= h - view.line_height() else end - h + view.line_height()), False)
            sublime.set_timeout(place, 20)
    sublime.set_timeout(do, 0)


def anchor():
    """the next line written to the panel becomes the first visible line (called when an action starts)"""
    _anchor_next[0] = True


def started(window, what, panel_only=False):
    """The header line of an action (what: the command and its inputs, None for none), only when the output is shown;
    either way the output of this action starts at the top of the panel or tab. panel_only: this action (and every log
    line until the next action starts) goes to the console panel whatever output_results says."""
    if window is not None:
        _panel_only.discard(window.id())
        if panel_only:
            _panel_only.add(window.id())
    anchor()
    if what and output_mode(window) != "none":
        log(window, what, gap=True, block="start")


def console(window, text):
    """A status line of something that is not a file transfer (project created, token saved, repository added): to the
    console panel whatever output_results says, no "started" line; the next transfer takes the output back."""
    if window is not None:
        _panel_only.add(window.id())
    log(window, text)


def error(text):
    sublime.set_timeout(lambda: error_dialog(text), 0)


def info(text):
    """An information dialog (OK), the way Sublime itself shows one; the text starts with a capital."""
    if text and text[0].islower():
        text = text[0].upper() + text[1:]
    sublime.message_dialog(text)


def error_dialog(text):
    """An error dialog (OK), the way Sublime itself shows one; the text starts with a capital."""
    if text and text[0].islower():
        text = text[0].upper() + text[1:]
    sublime.error_message(text)


# ---------------------------------------------------------------- API

class ApiError(Exception):
    def __init__(self, status, message, url):
        Exception.__init__(self, message)
        self.status, self.url = status, url


class Api(object):
    def __init__(self, window, entry=None, need_repo=True):
        self.window = window
        self.entry = entry if entry is not None else repos(window)[0]       # the repository's settings entry
        self.repo = (setting(window, "repository", self.entry) or "").strip().strip("/")
        self.branch = (setting(window, "branch", self.entry) or "main").strip()
        self.token = (setting(window, "token", self.entry) or "").strip()
        if need_repo and (not self.repo or "/" not in self.repo):
            raise ApiError(0, "No repository set - put \"repository\": \"owner/name\" into the project settings (or use Add Repository)", "")
        if not self.token:
            raise ApiError(0, "No token - put \"token\": \"<fine-grained personal access token>\" into the User settings "
                              "(Preferences > Package Settings > GitHub Light > Settings)", "")

    def call(self, method, path, body=None, raw=False):
        url = path if path.startswith("http") else API + path
        data = None
        headers = {"Authorization": "Bearer " + self.token, "X-GitHub-Api-Version": "2022-11-28",
                   "User-Agent": "sublime-github-light",
                   "Accept": "application/vnd.github.raw+json" if raw else "application/vnd.github+json"}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                content = resp.read()
        except urllib.error.HTTPError as e:
            msg = e.read().decode("utf-8", "replace")
            try:
                msg = json.loads(msg).get("message", msg)
            except Exception:
                pass
            if e.code in (401, 403):
                msg += " - check the token and its 'Contents: read and write' permission for this repository"
            raise ApiError(e.code, msg, url)
        except urllib.error.URLError as e:
            raise ApiError(0, "Network error: %s" % e.reason, url)
        if raw:
            return content
        return json.loads(content.decode("utf-8")) if content else {}

    def r(self, path):
        return "/repos/%s%s" % (self.repo, path)

    def head(self):
        """sha of the branch head commit"""
        return self.call("GET", self.r("/git/ref/heads/" + urllib.parse.quote(self.branch, safe="")))["object"]["sha"]

    def tree(self, head):
        """{remote path: blob sha} of the whole branch, plus the tree sha"""
        t = self.call("GET", self.r("/git/trees/%s?recursive=1" % head))
        if t.get("truncated"):
            raise ApiError(0, "The repository tree is too large for one request (GitHub truncated it)", "")
        files = {e["path"]: e["sha"] for e in t.get("tree", []) if e.get("type") == "blob"}
        return files, t["sha"]

    def blob(self, sha):
        return self.call("GET", self.r("/git/blobs/" + sha), raw=True)

    def last_commit_time(self, path):
        """Time (seconds since the epoch) of the last commit on the branch that touched the path, None if unknown."""
        q = "/commits?path=%s&sha=%s&per_page=1" % (urllib.parse.quote(path, safe=""), urllib.parse.quote(self.branch, safe=""))
        commits = self.call("GET", self.r(q))
        try:
            date = commits[0]["commit"]["committer"]["date"]            # e.g. 2026-11-15T10:49:32Z
            return calendar.timegm(time.strptime(date[:19], "%Y-%m-%dT%H:%M:%S"))
        except (IndexError, KeyError, TypeError, ValueError):
            return None

    def create_blob(self, data):
        return self.call("POST", self.r("/git/blobs"),
                         {"content": base64.b64encode(data).decode("ascii"), "encoding": "base64"})["sha"]

    def commit(self, head, base_tree, entries, message):
        """entries: [(remote path, blob sha)], sha None deletes the path -> new commit sha"""
        tree = self.call("POST", self.r("/git/trees"),
                         {"base_tree": base_tree, "tree": [{"path": p, "mode": "100644", "type": "blob", "sha": s} for p, s in entries]})
        commit = self.call("POST", self.r("/git/commits"), {"message": message, "tree": tree["sha"], "parents": [head]})
        self.call("PATCH", self.r("/git/refs/heads/" + urllib.parse.quote(self.branch, safe="")), {"sha": commit["sha"]})
        return commit["sha"]

    def tags(self):
        """[(name, commit sha)] of the newest 100 tags"""
        return [(t["name"], t["commit"]["sha"]) for t in self.call("GET", self.r("/tags?per_page=100"))]

    def tag_target(self, name):
        """sha the tag points to, or None if the tag does not exist"""
        try:
            return self.call("GET", self.r("/git/ref/tags/" + urllib.parse.quote(name, safe="")))["object"]["sha"]
        except ApiError as e:
            if e.status == 404:
                return None
            raise

    def move_tag(self, name, sha):
        """create the tag or move it to sha; returns the previous sha (None if new)"""
        old = self.tag_target(name)
        if old is None:
            self.call("POST", self.r("/git/refs"), {"ref": "refs/tags/" + name, "sha": sha})
        elif old != sha:
            self.call("PATCH", self.r("/git/refs/tags/" + urllib.parse.quote(name, safe="")), {"sha": sha, "force": True})
        return old

    def release(self, tag, name, body, label="latest"):
        """label: "latest" (marked as the latest release), "pre" (pre-release), "none" (neither)"""
        return self.call("POST", self.r("/releases"),
                         {"tag_name": tag, "target_commitish": self.branch, "name": name, "body": body or "",
                          "prerelease": label == "pre", "make_latest": "true" if label == "latest" else "false"})

    def web(self, kind, path="", line=None):
        base = "https://github.com/%s" % self.repo
        if kind == "compare":
            return base + "/compare/" + path          # path = "sha...branch"
        if kind == "history":
            return base + "/commits/%s/%s" % (self.branch, path)
        url = base + "/%s/%s/%s" % (kind, self.branch, path)    # blob | blame
        if line:
            url += "#L%d" % line
        return url


# ---------------------------------------------------------------- helpers

def ask_mode(window, repo=None):
    """ask_release_details: "all" (title and notes), "notes" (title = tag, notes tab), "never"; true/false of old files are accepted"""
    v = setting(window, "ask_release_details", repo)
    if v is True:
        return "all"
    if v is False or v is None:
        return "never"
    v = str(v).lower()
    return v if v in ("all", "notes", "never") else "all"


def ui_confirm(message, ok_title):
    """ok_cancel_dialog from a worker thread: run it on the UI thread and wait for the answer"""
    result = {}
    done = threading.Event()

    def ask():
        result["ok"] = sublime.ok_cancel_dialog(message, ok_title)
        done.set()
    sublime.set_timeout(ask, 0)
    done.wait()
    return result.get("ok", False)


def run_async(fn):
    threading.Thread(target=fn, daemon=True).start()


def ui(fn, *args):
    sublime.set_timeout(lambda: fn(*args), 0)


def prepare(window, repo=None):
    """(api, folder) of a repository (None: the project's first / only one) or None after an error message. A folder
    that exists but was never synced gets the state file with the repository's name (so a renamed folder can be found)."""
    folder = sync_folder(window, repo)
    if not folder:
        error("No repo folder - open a project or a folder first")
        return None
    if repo is not None and window is not None and window.project_file_name() and os.path.isdir(os.path.dirname(folder)) \
            and not repo_folder_ok(window, repo):
        return None
    folder = sync_folder(window, repo)                     # may have been updated by repo_folder_ok
    try:
        api = Api(window, repo)
    except ApiError as e:
        error(str(e))
        return None
    if os.path.isdir(folder):
        st = load_state(folder)
        if st.get("repository") != api.repo:
            st["repository"] = api.repo
            try:
                save_state(folder, st)
            except OSError:
                pass
    return api, folder


def inside(folder, path):
    """is path (file or folder) inside the repo folder (or the folder itself)?"""
    if not folder or not path:
        return False
    p, f = os.path.normcase(os.path.normpath(path)), os.path.normcase(folder)
    return p == f or p.startswith(f + os.sep)


def active_file(window):
    v = window.active_view()
    return v.file_name() if v else None


def menu_view(window, group=None, index=None):
    """The view a right-click menu means: the clicked tab (the tab header menu passes group and index), else the active
    view."""
    if group is not None and index is not None and group >= 0 and index >= 0:   # -1: the placeholder left unfilled
        views = window.views_in_group(group)
        if 0 <= index < len(views):
            return views[index]
    return window.active_view()


def menu_file(window, files=None, group=None, index=None):
    """The file a right-click menu means: the side bar's single file, the clicked tab's file or the active file."""
    if files is not None:
        return files[0] if len(files) == 1 else None
    v = menu_view(window, group, index)
    return v.file_name() if v else None


def project_window(window):
    """is this window a GitHub Light project (its project file has a "github_light" settings block)? The right-click menus
    show nothing otherwise."""
    if window is None:
        return False
    return ((window.project_data() or {}).get("settings") or {}).get(PROJECT_KEY) is not None


def compare_url(api, state):
    if state.get("head"):
        return api.web("compare", "%s...%s" % (state["head"][:12], api.branch))
    return "https://github.com/%s/commits/%s" % (api.repo, api.branch)


def describe(count, what):
    return "%d %s%s" % (count, what, "" if count == 1 else "s")


DIALOG_LINES = 12


def latest_version(api, prefix):
    """(major, minor, patch) of the highest version tag, or None"""
    versions = []
    for t, _ in api.tags():
        m = re.fullmatch(re.escape(prefix) + r"(\d+)\.(\d+)\.(\d+)", t)
        if m:
            versions.append(tuple(int(x) for x in m.groups()))
    return max(versions) if versions else None


def moving_tag_name(window, prefix, version, mode=None, repo=None):
    """the moving tag for a version per the moving_tag setting: "major" -> v1, "minor" -> v1.2, other text -> that name, "" -> None"""
    mode = setting(window, "moving_tag", repo) if mode is None else mode
    if not mode or mode == "ask":
        return None
    if mode == "major":
        return "%s%d" % (prefix, version[0])
    if mode == "minor":
        return "%s%d.%d" % (prefix, version[0], version[1])
    return mode


def default_message(items):
    """GitHub's own wording: "Add x.md" / "Update x.md" / "Delete x.md" / "Add 2 files, update 3 files, delete 1 file" """
    added = [it.path for it in items if it.action != "delete_remote" and it.new]
    updated = [it.path for it in items if it.action != "delete_remote" and not it.new]
    deleted = [it.path for it in items if it.action == "delete_remote"]
    if len(items) == 1:
        return ("Add " if added else "Delete " if deleted else "Update ") + items[0].path
    parts = []
    if added:
        parts.append("add " + describe(len(added), "file"))
    if updated:
        parts.append("update " + describe(len(updated), "file"))
    if deleted:
        parts.append("delete " + describe(len(deleted), "file"))
    text = ", ".join(parts)
    return text[0].upper() + text[1:]


def short_list(names):
    """the first few names for a dialog (message boxes have no scrollbar); the full list goes to the output panel"""
    if len(names) <= DIALOG_LINES:
        return "\n".join(names)
    return "\n".join(names[:DIALOG_LINES]) + "\n... and %d more (see the output panel)" % (len(names) - DIALOG_LINES)


# ---------------------------------------------------------------- commands

CLOCK_SLACK = 120          # seconds of tolerance between the local clock and GitHub's commit times
BACKUP_DIR = "_backup"     # beside the project file (else inside the repo folder); a local file is copied there before it is deleted or overwritten
MODES = ("never", "both", "ask", "sync", "always", "chaos")
DATED_COPY = re.compile(r" \(\d{4}-\d{2}-\d{2} \d{2}_\d{2}\)(\.[^./]+)?$")   # "name (2026-11-19 10_22).md": a kept older version, never synced


def local_newer(api, path, lp):
    """True if the local file was modified after the last commit that touched the path on GitHub, False if before,
    None when the commit time is not available."""
    try:
        ct = api.last_commit_time(path)
        if ct is None:
            return None
        return os.path.getmtime(lp) > ct + CLOCK_SLACK
    except (ApiError, OSError):
        return None


def has_setting(window, key):
    """is the key set explicitly (project file or settings file), not just a default?"""
    if window is not None:
        proj = ((window.project_data() or {}).get("settings") or {}).get(PROJECT_KEY) or {}
        if key in proj:
            return True
    return sublime.load_settings(SETTINGS_FILE).has(key)


def confirm_transfer(window):
    """confirm_file_transfer; the old key confirm_commit is still read when the new one is not set"""
    if not has_setting(window, "confirm_file_transfer") and has_setting(window, "confirm_commit"):
        return bool(setting(window, "confirm_commit"))
    return bool(setting(window, "confirm_file_transfer"))


def mode(window):
    """conflict_and_delete_files; the old key delete_files is still read when the new one is not set"""
    if not has_setting(window, "conflict_and_delete_files") and has_setting(window, "delete_files"):
        v = setting(window, "delete_files")
    else:
        v = setting(window, "conflict_and_delete_files")
    v = str(v or "ask").lower()
    return v if v in MODES else "ask"


def backup_root(window, folder):
    """The _backup folder: beside the project file, or inside the repo folder when there is no project file; with
    several repositories a subfolder named after the repo folder keeps them apart."""
    pf = window.project_file_name() if window is not None else None
    root = os.path.join(os.path.dirname(pf) if pf else folder, BACKUP_DIR)
    return os.path.join(root, os.path.basename(folder)) if (pf and multi(window)) else root


def backup(window, folder, lp):
    """Copy a local file into _backup/<relative path> (an earlier backup of the same file is replaced)."""
    rel = os.path.relpath(lp, folder)
    dest = os.path.join(backup_root(window, folder), rel)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(lp, "rb") as src, open(dest, "wb") as dst:
        dst.write(src.read())


def dated_name(lp, when):
    """'name (2026-11-19 10_22).ext' next to lp, for the older version of a conflict kept locally"""
    d, fn = os.path.split(lp)
    stem, ext = os.path.splitext(fn)
    return os.path.join(d, "%s (%s)%s" % (stem, time.strftime("%Y-%m-%d %H_%M", time.localtime(when)), ext))


class Item(object):
    """One path of a plan. cat: the category shown ("Download", "Commit (new)", "Conflict", "Unknown", "Commit (older)", ...);
    action: what will be done: "download", "commit", "delete_local", "delete_remote", "both" (newer keeps the name,
    the older version is kept locally as a dated copy), "skip"; ask: the item is a conflict the user may be asked about."""

    def __init__(self, path, lp, local, remote, base):
        self.path, self.lp = path, lp
        self.local, self.remote, self.base = local, remote, base
        self.cat, self.action, self.ask, self.newer, self.why = "", "skip", False, None, ""
        self.question = False      # asked per file (conflicts); an "(older)" item is only overridable by OK in the dialog
        self.hint = ""             # the suggestion text when it is not the action word ("keep GitHub (newer)")

    @property
    def new(self):
        return self.cat.endswith("(new)")

    def suggestion(self):
        if not self.ask:
            return ""
        if self.hint:
            return "-> suggested: " + self.hint
        words = {"download": "download", "commit": "commit", "both": "keep both", "skip": "skip"}
        why = {True: "local newer", False: "GitHub newer"}.get(self.newer, "no dates")
        return "-> suggested: %s (%s)" % (words[self.action], self.why or why)

    def text(self, width=0):
        """the plan line: category and path in fixed columns, the suggestion behind them"""
        line = "%-21s %s" % (self.cat + ":", self.path)
        sug = self.suggestion()
        return ("%-*s   %s" % (22 + width, line, sug)) if sug else line


class Plan(object):
    def __init__(self, op, head, base_tree, state, items, unchanged):
        self.op, self.head, self.base_tree, self.state, self.items, self.unchanged = op, head, base_tree, state, items, unchanged
        self.unchanged_paths = []
        self.then = None                                      # a command to run after success (see GhlCommitCommand)

    def counts(self):
        """[(category, n)] in the order of the categories, zeros omitted"""
        order = ["Conflict", "Unknown", "Both (new)", "Download", "Download (new)", "Download (older)", "Commit", "Commit (new)",
                 "Commit (older)", "Delete local", "Delete GitHub", "Keep local (prefs)", "Keep GitHub (prefs)"]
        c = {}
        for it in self.items:
            c[it.cat] = c.get(it.cat, 0) + 1
        out = [(k, c[k]) for k in order if c.get(k)]
        if self.unchanged:
            out.append(("Unchanged", self.unchanged))
        return out


OP_TITLE = {"sync": "Sync", "download": "Download", "commit": "Commit", "status": "Status"}
HEADERS = {"sync": "Sync with %s@%s", "download": "Download from %s@%s", "commit": "Commit to %s@%s"}


def conflict_rule(it, op, m):
    """Category "Conflict" (or "Unknown"): action and suggestion per conflict_and_delete_files."""
    it.ask, it.question = True, True
    if m == "never":
        it.action, it.why = "skip", "prefs"
        return
    if m == "both":
        it.action, it.why = "both", "prefs"
        return
    # ask / sync / always / chaos: the newer side wins; a one-way operation only in its direction
    if it.newer is None:
        it.action = "skip"
    elif it.newer:
        it.action = "commit" if op != "download" else "skip"
    else:
        it.action = "download" if op != "commit" else "skip"
    if m in ("always", "chaos"):
        it.ask, it.question = False, False                    # decided by the setting, nothing to ask


def make_plan(window, api, folder, op, limit=None):
    """Compare the folder, the branch and the last sync (three-way, per path) and decide the action per path.
    op: "sync" (both directions), "download" (GitHub -> local only), "commit" (local -> GitHub only).
    limit: a predicate on the remote path restricting the run to chosen files or folders. Raises ApiError."""
    head = api.head()
    remote, base_tree = api.tree(head)
    state = load_state(folder)
    stored = state["files"]
    local = local_files(window, folder)
    m = mode(window)
    may_delete = m not in ("never", "both")
    paths = set(local) | set(remote) | set(stored)
    items, unchanged, unchanged_paths = [], 0, []
    for path in sorted(paths):
        if ignored(window, path):
            continue
        lp = local.get(path) or os.path.join(folder, to_local(window, path).replace("/", os.sep))
        if limit and not limit(path, lp):
            continue
        L = file_hash(lp) if os.path.isfile(lp) else None
        R, B = remote.get(path), stored.get(path)
        if L is None and R is None:
            del stored[path]                                  # gone on both sides: stale entry
            continue
        if L is not None and L == R:
            stored[path] = L                                  # identical: nothing to do, adopt
            unchanged += 1
            unchanged_paths.append(path)
            continue
        it = Item(path, lp, L, R, B)
        if L is not None and R is not None:
            it.newer = local_newer(api, path, lp)
            if B is None:                                     # never synced: nobody knows who changed it
                it.cat = "Both (new)" if m == "both" else "Unknown"
                conflict_rule(it, op, m)
                if m == "both":
                    it.ask = False                            # both are kept, nothing to suggest
            elif B == L:                                      # unchanged here, changed on GitHub
                if op == "commit":                            # nothing to upload unless forced: GitHub's version is the newer
                    it.cat, it.ask, it.hint = "Commit (older)", True, "keep GitHub (newer)"
                else:
                    it.cat, it.action = "Download", "download"
            elif B == R:                                      # changed here, unchanged on GitHub
                if op == "download":
                    it.cat, it.ask, it.hint = "Download (older)", True, "keep local (newer)"
                else:
                    it.cat, it.action = "Commit", "commit"
            else:                                             # changed on both sides
                it.cat = "Conflict"
                conflict_rule(it, op, m)
        elif L is not None:                                   # only here
            if B is None:
                if op == "download":
                    continue                                  # a new local file is not Download's business
                it.cat, it.action = "Commit (new)", "commit"
            else:                                             # deleted on GitHub since the last sync
                if op == "commit":
                    continue
                it.cat, it.action = ("Delete local", "delete_local") if may_delete else ("Keep local (prefs)", "skip")
        else:                                                 # only on GitHub
            if B is None:
                if op == "commit":
                    continue
                it.cat, it.action = "Download (new)", "download"
            else:                                             # deleted here since the last sync
                if op == "download":
                    continue
                it.cat, it.action = ("Delete GitHub", "delete_remote") if may_delete else ("Keep GitHub (prefs)", "skip")
        items.append(it)
    plan = Plan(op, head, base_tree, state, items, unchanged)
    plan.unchanged_paths = unchanged_paths
    return plan


def plan_text(api, plan):
    """the console text of a plan: the summary line and one line per file, the compare link below when GitHub holds other versions"""
    counts = plan.counts()
    summary = ", ".join("%s: %d" % (k, n) for k, n in counts)
    width = max([len(it.path) for it in plan.items] + [0])
    order = [k for k, _ in plan.counts()]
    key = lambda it: (order.index(it.cat) if it.cat in order else 99, it.path)
    asks = sorted([it for it in plan.items if it.ask], key=key)      # the files with a suggestion first, then the compare page
    rest = sorted([it for it in plan.items if not it.ask], key=key)
    lines = ["  " + it.text(width) for it in asks + rest]
    if plan.unchanged:
        lines.append("  %-21s %d" % ("Unchanged:", plan.unchanged))
    text = "%s %s@%s: %s\n%s" % (OP_TITLE[plan.op], api.repo, api.branch, summary, "\n".join(lines))
    diffs = [k for k, _ in counts if k in ("Conflict", "Unknown", "Download", "Commit (older)")]
    if diffs and plan.state.get("head") and plan.head != plan.state.get("head"):   # files changed on GitHub since the last sync: its comparison of the two commits
        text += "\nView diffs for %s on GitHub\n%s" % (", ".join(diffs), compare_url(api, plan.state))
    return text


def review(window, api, folder, plan):
    """UI thread. Writes the plan to the panel; shows the confirmation dialog (counts only) when confirm_file_transfer
    is on or the setting wants deletions or conflicts confirmed; then asks per conflict where the setting says so,
    then the commit message, then applies the plan."""
    op, items, m = plan.op, plan.items, mode(window)
    title = OP_TITLE[op]
    if not items:
        console(window, "%s: nothing to do, the folder matches %s@%s" % (title, api.repo, api.branch))
        run_then(window, plan)
        return sublime.status_message("GitHub Light: nothing to %s" % op)
    started(window, HEADERS[op] % (api.repo, api.branch))
    counts = plan.counts()
    asks = [it for it in items if it.ask]                     # items with a suggestion: conflicts and "(older)" items
    questions = [it for it in asks if it.question and m in ("ask", "sync")]   # conflicts asked per file
    older = [it for it in asks if not it.question]            # "(older)" items: overridable by OK in the dialog only
    deletions = [it for it in items if it.action in ("delete_local", "delete_remote")]
    log(window, plan_text(api, plan))
    forced = (bool(deletions) and (m == "ask" or (m == "sync" and op != "sync"))) or bool(questions)
    if confirm_transfer(window) or forced:
        verb = {"commit": "Commit to", "download": "Download from", "sync": "Sync with"}.get(op, title)
        msg = "%s \"%s@%s\"?\n\nSummary:\n%s" % (verb, api.repo, api.branch, "\n".join("%s: %d" % (k, n) for k, n in counts))
        if questions or older:
            r = sublime.yes_no_cancel_dialog(msg, "OK", "As Suggested")
            if r == sublime.DIALOG_CANCEL:
                return log(window, "%s cancelled" % title, block="end")
            if r == sublime.DIALOG_NO:                        # As Suggested: the suggestions stand
                return message_then_apply(window, api, folder, plan)
            if op != "sync":                                  # OK: the operation's direction for every conflict and "(older)" item
                for it in questions + older:
                    it.action = "download" if op == "download" else "commit"
                return message_then_apply(window, api, folder, plan)
            return ask_conflicts(window, api, folder, plan, questions, 0, None)
        if not sublime.ok_cancel_dialog(msg, "OK"):
            return log(window, "%s cancelled" % title, block="end")
        return message_then_apply(window, api, folder, plan)
    if m in ("always", "chaos") and op != "sync":             # no dialog, no asking: "(older)" items go as requested
        for it in older:
            it.action = "download" if op == "download" else "commit"
    if questions:                                             # no dialog: ask per file
        return ask_conflicts(window, api, folder, plan, questions, 0, None)
    message_then_apply(window, api, folder, plan)


def conflict_choices(op):
    """(label, action) pairs of the per-file question; the dialog adds "for all remaining" variants."""
    if op == "sync":
        return [("Keep local version (commit)", "commit"), ("Keep GitHub version (download)", "download"),
                ("Keep both (the older as a dated copy)", "both"), ("Skip", "skip")]
    if op == "download":
        return [("Overwrite the local file", "download"), ("Keep the local file", "skip")]
    return [("Overwrite the GitHub version", "commit"), ("Keep the GitHub version", "skip")]


def ask_conflicts(window, api, folder, plan, conflicts, i, for_all):
    """One quick panel per conflict; each offers "for all remaining conflicts" as well."""
    if for_all is not None:
        for it in conflicts[i:]:
            it.action = for_all
        i = len(conflicts)
    if i >= len(conflicts):
        return message_then_apply(window, api, folder, plan)
    it = conflicts[i]
    choices = conflict_choices(plan.op)
    rows = [[label, it.path] for label, _ in choices]
    rest = len(conflicts) - i - 1
    if rest:
        rows += [[label + " – for all remaining conflicts", describe(rest + 1, "file")] for label, _ in choices]

    def done(index):
        if index < 0:
            return log(window, "%s cancelled" % OP_TITLE[plan.op], block="end")
        label, action = choices[index % len(choices)]
        if index >= len(choices):
            return ask_conflicts(window, api, folder, plan, conflicts, i, action)
        it.action = action
        ask_conflicts(window, api, folder, plan, conflicts, i + 1, None)
    sublime.set_timeout(lambda: window.show_quick_panel(rows, done), 150)


def commit_items(plan):
    """the items that end in a commit: uploads, deletions on GitHub, and "both" where the local file is the newer"""
    return [it for it in plan.items if it.action in ("commit", "delete_remote") or (it.action == "both" and it.newer and plan.op != "download")]


def message_then_apply(window, api, folder, plan):
    commits = commit_items(plan)
    if not commits:
        return run_async(lambda: apply_plan(window, api, folder, plan, None))
    default = default_message(commits)
    if not setting(window, "ask_commit_message"):
        return run_async(lambda: apply_plan(window, api, folder, plan, default))
    # a moment later: an input panel opened in the same tick as a closing dialog loses focus at once (= cancel)
    sublime.set_timeout(lambda: window.show_input_panel(
        "Commit message:", default,
        lambda msg: run_async(lambda: apply_plan(window, api, folder, plan, msg.strip() or default)),
        None, lambda: log(window, "%s cancelled (no message)" % OP_TITLE[plan.op], block="end")), 150)


def apply_plan(window, api, folder, plan, message):
    """Worker thread: downloads, dated copies and local deletions first, then one commit with the uploads and the
    deletions on GitHub. Lists every transferred and deleted file as it is done ("Uploaded" when the blob is on GitHub,
    the commit at the end puts them all on the branch), and what went wrong at the end."""
    w, state, stored = window, plan.state, plan.state["files"]
    title = OP_TITLE[plan.op]
    keep_backup = mode(w) != "chaos"
    errors = []

    def did(what, it, note=""):
        log(w, "  %-21s %s%s" % (what + ":", it.path, note))   # as it happens, so a long transfer shows progress

    def write_local(it, data):
        if it.local is not None and keep_backup:
            backup(w, folder, it.lp)
        os.makedirs(os.path.dirname(it.lp), exist_ok=True)
        with open(it.lp, "wb") as f:
            f.write(data)
        stored[it.path] = it.remote

    for it in plan.items:
        try:
            if it.action == "download":
                write_local(it, api.blob(it.remote))
                did("Downloaded", it)
            elif it.action == "delete_local":
                if keep_backup:
                    backup(w, folder, it.lp)
                os.remove(it.lp)
                stored.pop(it.path, None)
                did("Deleted local", it)
            elif it.action == "both":
                data = api.blob(it.remote)
                if it.newer:                                  # local is the newer: GitHub's version becomes the dated copy
                    copy = dated_name(it.lp, api.last_commit_time(it.path) or time.time())
                    with open(copy, "wb") as f:
                        f.write(data)
                    did("Downloaded", it, " (GitHub's version as %s)" % os.path.basename(copy))
                else:                                         # GitHub's is the newer: the local file becomes the dated copy
                    copy = dated_name(it.lp, os.path.getmtime(it.lp))
                    os.replace(it.lp, copy)
                    it.local = None
                    write_local(it, data)
                    did("Downloaded", it, " (local version kept as %s)" % os.path.basename(copy))
        except (ApiError, OSError) as e:
            errors.append("  %s: %s" % (it.path, e))
    commits = commit_items(plan)
    new_head = None
    if commits:
        entries = []
        for it in commits:
            if it.action == "delete_remote":
                entries.append((it.path, None))
                continue
            try:
                with open(it.lp, "rb") as f:
                    data = f.read()
                sha = api.create_blob(data)
                if sha != it.local:
                    raise ApiError(0, "hash mismatch (local %s, GitHub %s)" % (it.local[:7], sha[:7]), "")
            except (ApiError, OSError) as e:
                errors.append("  %s: %s (commit aborted, nothing was committed)" % (it.path, e))
                entries = None
                break
            did("Uploaded", it)                               # the blob is on GitHub; the commit at the end makes it part of the branch
            entries.append((it.path, sha))
        if entries:
            try:
                new_head = api.commit(plan.head, plan.base_tree, entries, message)
            except ApiError as e:
                errors.append("  commit: %s (nothing was committed)" % e)
            else:
                for it in commits:
                    if it.action == "delete_remote":
                        stored.pop(it.path, None)
                        did("Deleted GitHub", it)
                    else:
                        stored[it.path] = it.local
    if not errors:
        state["head"] = new_head or plan.head                 # the folder now matches this head (except skipped files)
    save_state(folder, state)
    if errors:
        log(w, "Error:\n" + "\n".join(errors), block="end")
        error("%s: %s failed, see the console" % (title, describe(len(errors), "action")))
        ui(run_then, w, plan, False)
    else:
        log(w, "Finished" + (", committed as %s" % new_head[:7] if new_head else ""), block="end")
        ui(run_then, w, plan)
    ui(sublime.status_message, "%s %s" % (title.lower(), "failed" if errors else "finished"))


def run_then(window, then, ok=True):
    """UI thread: the command a caller asked to run afterwards ({"command": ..., "args": {...}}); ghl_ok in its args tells
    whether the operation succeeded."""
    t = getattr(then, "then", then)
    if isinstance(t, dict) and t.get("command"):
        args = dict(t.get("args") or {})
        args["ghl_ok"] = bool(ok)
        window.run_command(str(t["command"]), args)


def start(window, op, limit=None, repo=None, then=None):
    p = prepare(window, repo)
    if not p:
        return
    api, folder = p

    def work():
        try:
            plan = make_plan(window, api, folder, op, limit)
        except ApiError as e:
            return error(str(e))
        plan.then = then
        save_state(folder, plan.state)                        # adopted identical files, dropped stale entries
        ui(review, window, api, folder, plan)
    os.makedirs(folder, exist_ok=True)
    started(window, None)                                     # the header comes with the plan (review), or "nothing to do"
    run_async(work)


def side_bar_limit(window, files=None, dirs=None, folder=None):
    """A predicate on (remote path, local path) for the files or the folder clicked in the side bar; None for the whole
    folder. Compares local absolute paths, case-normalised (the same test is_visible uses). Returns (limit, error text)."""
    folder = folder or sync_folder(window)
    if files:
        chosen = set(os.path.normcase(os.path.normpath(f)) for f in files if f and folder and inside(folder, f) and os.path.isfile(f))
        if not chosen:
            return None, "The file is not inside the repo folder \"%s\"" % folder
        return (lambda path, lp: os.path.normcase(os.path.normpath(lp)) in chosen), None
    if dirs:
        sub = os.path.normpath(dirs[0])
        if not folder or not inside(folder, sub):
            return None, "The folder is not inside the repo folder \"%s\"" % folder
        if os.path.normcase(sub) == os.path.normcase(folder):
            return None, None
        prefix = os.path.normcase(sub) + os.sep
        return (lambda path, lp: os.path.normcase(os.path.normpath(lp)).startswith(prefix)), None
    return None, None


def side_bar_visible(window, files=None, dirs=None):
    # side bar: Sublime fills "files": [] / "dirs": [] with the clicked items - an EMPTY list on the other kind of item;
    # the items must all lie in one repository's folder
    if (files is not None or dirs is not None) and not project_window(window):
        return False
    items = files if files is not None else dirs
    if items is None:
        return True
    if not items:
        return False
    r = repo_for(window, items[0])
    if r is None:
        return False
    folder = os.path.normcase(sync_folder(window, r) or "")     # the entries are fresh copies on every call: compare folders
    return all(os.path.normcase(sync_folder(window, repo_for(window, p) or {}) or "x") == folder for p in items)


class GhlSyncCommand(sublime_plugin.WindowCommand):
    """Both directions: what changed on GitHub comes down, what changed here goes up, deletions on either side since
    the last sync are carried over (per delete_files), conflicts are asked. From the side bar (dirs=[...]) limited
    to that folder."""

    def run(self, files=None, dirs=None, hide_outside=False):
        def go(repo):
            limit, err = side_bar_limit(self.window, files, dirs, sync_folder(self.window, repo))
            if err:
                return error(err)
            start(self.window, "sync", limit, repo)
        repo_then(self.window, go, files, dirs)

    # hide_outside: a menu entry (Project menu) that disappears outside a GitHub Light project instead of greying out
    def is_visible(self, files=None, dirs=None, hide_outside=False):
        if hide_outside and not project_window(self.window):
            return False
        return side_bar_visible(self.window, files, dirs)

    def is_enabled(self, files=None, dirs=None, hide_outside=False):
        return project_window(self.window)


class GhlDownloadCommand(sublime_plugin.WindowCommand):
    """GitHub -> folder: changed and new files of the branch; files deleted on GitHub since the last sync per
    delete_files; a file changed on both sides is asked for (suggested: the newer version). From the side bar
    (files=[...] / dirs=[...]) limited to those files or that folder."""

    def run(self, scope="all", files=None, dirs=None, context=False, group=None, index=None, hide_outside=False, one=None, many=None):
        if scope == "current" and not files and not dirs:
            files = [menu_file(self.window, None, group, index)]

        def go(repo):
            limit, err = side_bar_limit(self.window, files, dirs, sync_folder(self.window, repo))
            if err:
                return error(err)
            start(self.window, "download", limit, repo)
        repo_then(self.window, go, files, dirs)

    def is_enabled(self, scope="all", files=None, dirs=None, context=False, group=None, index=None, hide_outside=False, one=None, many=None):
        if not project_window(self.window):
            return False
        if scope == "current" and not files and not dirs:
            return repo_for(self.window, menu_file(self.window, None, group, index)) is not None
        return True

    def is_visible(self, scope="all", files=None, dirs=None, context=False, group=None, index=None, hide_outside=False, one=None, many=None):
        if hide_outside and not project_window(self.window):
            return False
        if files is not None or dirs is not None:
            return side_bar_visible(self.window, files, dirs)
        if context:
            return project_window(self.window) and self.is_enabled(scope, group=group, index=index)
        return True

    def description(self, scope="all", files=None, dirs=None, context=False, group=None, index=None, hide_outside=False,
                    one="GitHub: Download File", many="GitHub: Download Files"):
        # the caption for one / several clicked files comes from the menu entry's args ("one" / "many"), these are the fallback
        if files is not None:
            return one if len(files) <= 1 else many
        return None


class GhlCommitCommand(sublime_plugin.WindowCommand):
    """Folder -> GitHub: the current file (scope "current"), every changed file of the folder (scope "all"), the files
    given by the side bar (files=[...]) or the files below a side bar folder (dirs=[...]), in one commit; files
    deleted here since the last sync per delete_files; a file changed on both sides is asked for."""

    def run(self, scope="all", files=None, dirs=None, context=False, group=None, index=None, hide_outside=False, one=None, many=None,
            then=None):
        # then: {"command": ..., "args": {...}} run in this window after the commit (also when nothing had to be committed),
        # with ghl_ok true/false in its args; not after a cancel - for other packages building on a commit
        w = self.window
        if scope == "current" and not files and not dirs:
            files = [menu_file(w, None, group, index)]

        def go(repo):
            folder = sync_folder(w, repo)
            if files:
                chosen = [f for f in files if f and folder and inside(folder, f) and os.path.isfile(f)]
                dirty = [v for v in w.views() if v.is_dirty() and v.file_name() in chosen]
                if dirty:
                    if not sublime.ok_cancel_dialog("%s not saved. Save and commit?" % ("The file is" if len(dirty) == 1 else "%d files are" % len(dirty)), "Save and commit"):
                        return
                    for v in dirty:
                        v.run_command("save")
            limit, err = side_bar_limit(w, files, dirs, folder)
            if err:
                return error(err)
            start(w, "commit", limit, repo, then)
        repo_then(w, go, files, dirs)

    def is_enabled(self, scope="all", files=None, dirs=None, context=False, group=None, index=None, hide_outside=False, one=None, many=None):
        if not project_window(self.window):
            return False
        if scope == "current" and not files and not dirs:
            return repo_for(self.window, menu_file(self.window, None, group, index)) is not None
        return True

    # side bar: Sublime fills "files": [] / "dirs": [] with the clicked items - an EMPTY list on the other kind of item
    def is_visible(self, scope="all", files=None, dirs=None, context=False, group=None, index=None, hide_outside=False, one=None, many=None):
        if hide_outside and not project_window(self.window):
            return False
        if files is not None or dirs is not None:
            return side_bar_visible(self.window, files, dirs)
        if context:
            return project_window(self.window) and self.is_enabled(scope, group=group, index=index)
        return True

    def description(self, scope="all", files=None, dirs=None, context=False, group=None, index=None, hide_outside=False,
                    one="GitHub: Commit File", many="GitHub: Commit Files"):
        # the caption for one / several clicked files comes from the menu entry's args ("one" / "many"), these are the fallback
        if files is not None:
            return one if len(files) <= 1 else many
        return None




class GhlStatusCommand(sublime_plugin.WindowCommand):
    """What a Sync would do, in the same categories, without doing anything. Right-click menus: in the side bar on any
    item of a project window, in the text area and on a tab only for a file inside the repo folder."""

    def is_visible(self, context=False, side_bar=False, group=None, index=None, hide_outside=False):
        if side_bar or hide_outside:
            return project_window(self.window)
        if context:
            return project_window(self.window) and repo_for(self.window, menu_file(self.window, None, group, index)) is not None
        return True

    def is_enabled(self, context=False, side_bar=False, group=None, index=None, hide_outside=False):
        return project_window(self.window)

    def run(self, context=False, side_bar=False, group=None, index=None, hide_outside=False):
        pairs = []                                            # every repository of the project, one block each
        for repo in repos(self.window):
            p = prepare(self.window, repo)
            if not p:
                return
            pairs.append(p)

        def work():
            for api, folder in pairs:
                try:
                    plan = make_plan(self.window, api, folder, "sync")
                except ApiError as e:
                    return error(str(e))
                plan.op = "status"
                head_note = "" if plan.head == plan.state.get("head") else "   (last sync %s)" % (plan.state.get("head", "")[:7] or "never")
                first, _, rest = plan_text(api, plan).partition("\n")
                log(self.window, first + head_note + ("\n" + rest if rest else ""))
        started(self.window, "Status: %s" % ", ".join(api.repo for api, _ in pairs))
        run_async(work)


class GhlOpenOnlineCommand(sublime_plugin.WindowCommand):
    """Open the current file on GitHub: kind = "blob" (view), "blame" or "history"."""

    def run(self, kind="blob", files=None, context=False, group=None, index=None, hide=False):
        v = None if files else menu_view(self.window, group, index)
        fn = menu_file(self.window, files, group, index)
        repo = repo_for(self.window, fn)
        if repo is None or not os.path.isfile(fn):
            return error("The file is not inside a repo folder")
        p = prepare(self.window, repo)
        if not p:
            return
        api, folder = p
        path = to_remote(self.window, os.path.relpath(fn, folder))
        line = None
        if kind in ("blob", "blame") and v and v.sel():
            line = v.rowcol(v.sel()[0].begin())[0] + 1
        webbrowser.open(api.web(kind, urllib.parse.quote(path), line))

    # in the File Review submenu (which Sublime cannot hide) the items are disabled when they do not apply; as plain
    # entries of a menu they take "hide": true and disappear instead
    def is_enabled(self, kind="blob", files=None, context=False, group=None, index=None, hide=False):
        return project_window(self.window) and repo_for(self.window, menu_file(self.window, files, group, index)) is not None

    def is_visible(self, kind="blob", files=None, context=False, group=None, index=None, hide=False):
        return self.is_enabled(kind, files, context, group, index) if hide else True


def syntax_for(scope, fallback, sample=None):
    """The path of the syntax Sublime would use for a file named sample (the user's own choice for that extension),
    else an installed syntax for the scope (the default package may be disabled in favour of another one, e.g. Markdown
    for MarkdownEditing), else fallback."""
    try:
        if sample:
            found = sublime.find_syntax_for_file(sample)
            if found:
                return found.path
        found = sublime.find_syntax_by_scope(scope)
        return found[0].path if found else fallback
    except Exception:
        return fallback


def diff_tab(window, fn, suffix, text):
    """A read-only scratch tab with Diff syntax named after the file: "<name> <suffix>", with the parent folder behind it
    when another open file of the window has the same name (as Sublime disambiguates its tabs)."""
    name = os.path.basename(fn)
    same = [v for v in window.views() if v.file_name() and os.path.basename(v.file_name()) == name
            and os.path.normcase(v.file_name()) != os.path.normcase(fn)]
    title = "%s %s" % (name, suffix) + ((" \u2014 " + os.path.basename(os.path.dirname(fn))) if same else "")
    view = window.new_file()
    view.set_name(title)
    view.set_scratch(True)
    view.run_command("append", {"characters": text + "\n"})
    view.assign_syntax("Packages/Diff/Diff.sublime-syntax")
    view.set_read_only(True)
    return view


def unified(a, b, a_name, b_name):
    import difflib
    return "\n".join(difflib.unified_diff(a, b, a_name, b_name, lineterm=""))


class GhlDiffCommand(sublime_plugin.WindowCommand):
    """The difference between the local file (current or clicked) and its version on the branch head, as a unified diff
    in a scratch tab. A file with unsaved changes asks whether the current (unsaved) or the saved state is compared."""

    def run(self, files=None, context=False, group=None, index=None, hide=False):
        fn = menu_file(self.window, files, group, index)
        repo = repo_for(self.window, fn)
        if repo is None or not os.path.isfile(fn):
            return error("The file is not inside a repo folder")
        p = prepare(self.window, repo)
        if not p:
            return
        api, folder = p
        view = self.window.find_open_file(fn)
        mine = None
        if view is not None and view.is_dirty():
            r = sublime.yes_no_cancel_dialog("Compare the current, unsaved state, or the saved state with the state on GitHub?\n\n"
                                             + os.path.basename(fn), "Current", "Saved")
            if r == sublime.DIALOG_CANCEL:
                return
            if r == sublime.DIALOG_YES:
                mine = view.substr(sublime.Region(0, view.size())).splitlines()
        if mine is None:
            with open(fn, "rb") as f:
                mine = f.read().decode("utf-8", "replace").splitlines()
        path = to_remote(self.window, os.path.relpath(fn, folder))
        started(self.window, None, panel_only=True)   # not a transfer: its lines go to the console panel
        run_async(lambda: self.work(api, fn, path, mine))

    def work(self, api, fn, path, mine):
        try:
            head = api.head()
            remote, _ = api.tree(head)
            sha = remote.get(path)
            if not sha:
                log(self.window, "Diff %s: not on GitHub" % path)
                return error("%s was not found on GitHub!" % os.path.basename(fn))
            theirs = api.blob(sha).decode("utf-8", "replace").splitlines()
        except ApiError as e:
            return error(str(e))
        diff = unified(theirs, mine, "GitHub: " + path, "local: " + path)
        text = diff if diff else "No difference: %s is the same locally and on GitHub" % path
        ui(self.show, fn, path, text)

    def show(self, fn, path, text):
        diff_tab(self.window, fn, "(GitHub diff)", text)
        log(self.window, "Diff %s: %s" % (path, "no difference" if text.startswith("No difference") else "shown in a tab"))

    # in the File Review submenu the items are disabled when they do not apply; with "hide": true they disappear instead
    def is_enabled(self, files=None, context=False, group=None, index=None, hide=False):
        return project_window(self.window) and repo_for(self.window, menu_file(self.window, files, group, index)) is not None

    def is_visible(self, files=None, context=False, group=None, index=None, hide=False):
        return self.is_enabled(files, context, group, index) if hide else True


class GhlRevertFileCommand(sublime_plugin.WindowCommand):
    """Sublime's File > Revert for the clicked tab or side bar file, else the active file; enabled only when that file is
    the active one, has unsaved changes and exists on disk. Any file, no project needed."""

    def target(self, files=None, group=None, index=None):
        fn = menu_file(self.window, files, group, index)
        v = self.window.find_open_file(fn) if fn else None
        active = self.window.active_view()
        if v is None or active is None or v.id() != active.id():
            return None
        return v if v.is_dirty() and os.path.isfile(fn) else None

    def run(self, files=None, context=False, group=None, index=None, hide_outside=False):
        v = self.target(files, group, index)
        if v is not None:
            v.run_command("revert")

    def is_enabled(self, files=None, context=False, group=None, index=None, hide_outside=False):
        return self.target(files, group, index) is not None

    def is_visible(self, files=None, context=False, group=None, index=None, hide_outside=False):
        if hide_outside and not project_window(self.window):
            return False
        return self.target(files, group, index) is not None   # hidden wherever it does not apply, instead of greyed out


class GhlDiffUnsavedCommand(sublime_plugin.WindowCommand):
    """The unsaved changes of an open file (current, clicked tab or side bar's file) against its saved state, as a unified
    diff in a scratch tab - Sublime's "Show Unsaved Changes" in a tab. Any file, no project needed."""

    def target(self, files=None, group=None, index=None):
        fn = menu_file(self.window, files, group, index)
        v = self.window.find_open_file(fn) if fn else None
        return v if v is not None and v.is_dirty() and os.path.isfile(fn) else None

    def run(self, files=None, context=False, group=None, index=None):
        v = self.target(files, group, index)
        if v is None:
            return sublime.status_message("GitHub Light: no unsaved changes")
        fn = v.file_name()
        with open(fn, "rb") as f:
            saved = f.read().decode("utf-8", "replace").splitlines()
        current = v.substr(sublime.Region(0, v.size())).splitlines()
        name = os.path.basename(fn)
        diff = unified(saved, current, "saved: " + name, "unsaved: " + name)
        diff_tab(self.window, fn, "(unsaved changes)", diff or "No difference: the unsaved changes are only in line endings or encoding")

    def is_enabled(self, files=None, context=False, group=None, index=None):
        return self.target(files, group, index) is not None

    def is_visible(self, files=None, context=False, group=None, index=None):
        return bool(files) if files is not None else True    # side bar: on a file (or several), not on a folder


CHANGELOG = "CHANGELOG.md"
UNRELEASED_RE = re.compile(r"^## \[?Unreleased\]?[ \t]*\n", re.M | re.I)
NEXT_H2_RE = re.compile(r"^## ", re.M)


def read_unreleased(folder):
    """(section text without its heading, stripped) of CHANGELOG.md, or None when there is no file or no section"""
    path = os.path.join(folder, CHANGELOG)
    if not os.path.isfile(path):
        return None
    text = open(path, "r", encoding="utf-8").read()
    m = UNRELEASED_RE.search(text)
    if not m:
        return None
    rest = text[m.end():]
    n = NEXT_H2_RE.search(rest)
    return (rest[:n.start()] if n else rest).strip()


def release_changelog(folder, tag, notes=None):
    """Rename the Unreleased section to the tag (v1.2.0, as the release is named) with today's date; new empty Unreleased
    on top. With notes, the section body is replaced by them (the text as confirmed in the release dialog)."""
    path = os.path.join(folder, CHANGELOG)
    text = open(path, "r", encoding="utf-8").read()
    m = UNRELEASED_RE.search(text)
    today = datetime.date.today().isoformat()
    rest = text[m.end():]
    if notes is not None:
        n = NEXT_H2_RE.search(rest)
        rest = "\n" + notes.strip() + "\n\n" + (rest[n.start():] if n else "")
    new = text[:m.start()] + "## [Unreleased]\n\n## [%s] - %s\n" % (tag, today) + rest
    open(path, "w", encoding="utf-8").write(new)
    return path


def write_version_message(folder, version, tag, notes):
    """messages/<tag>.txt with the notes and its entry in messages.json (Package Control shows it after an upgrade).
    The json key must be the bare version: Package Control looks the note up by the version parsed from the tag."""
    mdir = os.path.join(folder, "messages")
    os.makedirs(mdir, exist_ok=True)
    txt = os.path.join(mdir, tag + ".txt")
    open(txt, "w", encoding="utf-8").write("%s\n\n%s\n" % (tag, notes))
    mjson = os.path.join(folder, "messages.json")
    data = {}
    if os.path.isfile(mjson):
        try:
            data = json.loads(open(mjson, "r", encoding="utf-8").read())
        except ValueError:
            data = {}
    data[version] = "messages/%s.txt" % tag
    open(mjson, "w", encoding="utf-8").write(json.dumps(data, indent=4) + "\n")
    return [txt, mjson]


def commit_files(window, api, folder, paths, message):
    """Commit the given local files as they are (no conflict check - they were just written); returns the new head."""
    state = load_state(folder)
    head = api.head()
    _, base_tree = api.tree(head)
    entries = []
    for lp in paths:
        with open(lp, "rb") as f:
            data = f.read()
        remote = to_remote(window, os.path.relpath(lp, folder))
        entries.append((remote, api.create_blob(data), blob_hash(data)))
    new = api.commit(head, base_tree, [(r, sha) for r, sha, _ in entries], message)
    for r, _, h in entries:
        state["files"][r] = h
    state["head"] = new
    save_state(folder, state)
    log(window, "Commit to %s@%s: %s\n%s\n  Committed as %s" % (api.repo, api.branch, message, "\n".join("  - %s: OK" % r for r, _, _ in entries), new[:7]))
    return new


class GhlSettingsCommand(sublime_plugin.WindowCommand):
    """Settings: default settings (read-only) | user settings | project file, when a project is open; else Sublime's two panes."""

    def is_visible(self, hide_outside=False):
        return project_window(self.window) if hide_outside else True

    def run(self, hide_outside=False):
        open_settings(self.window, "GitHub Light", SETTINGS_FILE)


def open_settings(window, package, settings_file):
    base = "${packages}/%s/%s" % (package, settings_file)
    project = window.project_file_name()
    if not project:
        return window.run_command("edit_settings", {"base_file": base, "default": "{\n\t$0\n}\n"})
    user = os.path.join(sublime.packages_path(), "User", settings_file)
    if not os.path.isfile(user):
        with open(user, "w", encoding="utf-8") as f:
            f.write("{\n}\n")
    default = os.path.join(sublime.packages_path(), package, settings_file)
    if not os.path.isfile(default):                   # installed as .sublime-package: unpack the default file into a view
        sublime.run_command("new_window")
        w = sublime.active_window()
        w.set_layout({"cols": [0.0, 0.34, 0.67, 1.0], "rows": [0.0, 1.0], "cells": [[0, 0, 1, 1], [1, 0, 2, 1], [2, 0, 3, 1]]})
        v = w.new_file()
        v.set_name(settings_file + " (default)")
        v.set_scratch(True)
        v.run_command("append", {"characters": sublime.load_resource("Packages/%s/%s" % (package, settings_file))})
        v.assign_syntax("Packages/JavaScript/JSON.sublime-syntax")
        v.set_read_only(True)
        w.set_view_index(v, 0, 0)
        w.focus_group(1)
        w.open_file(user)
        w.focus_group(2)
        w.open_file(project)
        return
    sublime.run_command("new_window")
    w = sublime.active_window()
    w.set_layout({"cols": [0.0, 0.34, 0.67, 1.0], "rows": [0.0, 1.0], "cells": [[0, 0, 1, 1], [1, 0, 2, 1], [2, 0, 3, 1]]})
    w.focus_group(0)
    v = w.open_file(default)
    make_read_only(v)
    w.focus_group(1)
    w.open_file(user)
    w.focus_group(2)
    w.open_file(project)


def make_read_only(view, tries=50):
    if view.is_loading():
        if tries > 0:
            sublime.set_timeout(lambda: make_read_only(view, tries - 1), 50)
        return
    view.set_read_only(True)



_new_project = {}   # New Project: per window the folder chosen in the dialog while the command input asks the rest


class ProjectNameInputHandler(sublime_plugin.TextInputHandler):
    """New Project: the name of the project file, prefilled with the folder's name; then the Add Repository steps."""

    def __init__(self, ctx):
        self.ctx = ctx

    def name(self):
        return "project"

    def placeholder(self):
        return "the project name"

    def initial_text(self):
        return os.path.basename(self.ctx["root"])

    def validate(self, text, *rest):
        t = text.strip()
        return bool(t) and not re.search(r"[<>:\"/\\|?*\x00-\x1f]", t)

    def preview(self, text):
        return "Project file: %s" % os.path.join(self.ctx["root"], (text.strip() or "?") + ".sublime-project")

    def description(self, text):
        return ""                                          # the next step stands on its own

    def next_input(self, args):
        if self.ctx.get("api") is None:
            return TokenInputHandler(self.ctx)
        return OwnerInputHandler(self.ctx)


class GhlNewProjectCommand(sublime_plugin.WindowCommand):
    """Menu bar: a project file for GitHub Light in a folder chosen (or created) in the system's folder dialog; the command
    input then asks the project name (the folder's name) and the Add Repository steps (token when there is none, owner,
    repository, repo folder); only at the end the project file is written, with the repository in it, and opened - a
    cancel leaves nothing. The repository on GitHub is not created. Sublime 3 has no folder dialog: an input panel asks
    for the path."""

    def is_visible(self, hide_outside=False, project=None, token=None, owner=None, repo=None, name=None, folder=None):
        return project_window(self.window) if hide_outside else True

    def input(self, args):
        ctx = _new_project.get(self.window.id())
        if not ctx:
            return None
        if "project" not in args:
            return ProjectNameInputHandler(ctx)
        if "token" not in args and ctx.get("api") is None and "owner" not in args:
            return TokenInputHandler(ctx)
        if "owner" not in args:
            return OwnerInputHandler(ctx)
        return None

    def run(self, hide_outside=False, project=None, token=None, owner=None, repo=None, name=None, folder=None):
        w = self.window
        if project is None:                                # from the menu: the folder first, then the command input
            _new_project.pop(w.id(), None)
            if hasattr(sublime, "select_folder_dialog"):
                sublime.select_folder_dialog(lambda f: f and self.start(f))
            else:
                w.show_input_panel("Folder of the new GitHub project (created if missing):", "",
                                   lambda f: f.strip() and self.start(f.strip()), None, None)
            return
        ctx = _new_project.pop(w.id(), None)
        if not ctx:
            return
        self.create(ctx, project.strip(), (owner or "").strip(), repo, name, (folder or "").strip())

    def start(self, root):
        root = os.path.normpath(root)
        if not os.path.basename(root):
            return error_dialog("a drive root cannot be the project folder")
        api = None
        if (setting(None, "token") or "").strip():
            try:
                api = Api(None, {}, need_repo=False)
            except ApiError:
                api = None
        _new_project[self.window.id()] = {"root": root, "api": api, "owner": "", "login": "", "repos": {}, "base": root}
        self.window.run_command("show_overlay", {"overlay": "command_palette", "command": "ghl_new_project"})

    def create(self, ctx, project_name, owner, repo, name, repo_folder):
        root = ctx["root"]
        project = os.path.join(root, project_name + ".sublime-project")
        if os.path.exists(project):
            return error_dialog("%s exists already" % project)
        manual = ctx.get("api") is None
        new = not repo and not manual
        full = "%s/%s" % (owner, (repo or name or "").strip())
        os.makedirs(os.path.join(root, repo_folder), exist_ok=True)
        entry = '            "repository": %s,\n            "repo_folder": %s,\n' % (json.dumps(full), json.dumps(repo_folder.replace(os.sep, "/")))
        with open(project, "w", encoding="utf-8") as f:
            f.write(PROJECT_TEMPLATE.replace("            %(repository)s\n", entry))
        sublime.run_command("new_window")
        w = sublime.active_window()
        w.run_command("open_project_or_workspace", {"file": project})

        def go(tries=20):
            if not w.project_file_name():
                if tries > 0:
                    sublime.set_timeout(lambda: go(tries - 1), 100)
                return
            console(w, "Project %s created with repository \"%s\" (local folder \"%s\")" % (project, full, os.path.join(root, repo_folder)))
            check_promoted_folder(w)
            if manual:                                     # no token: nothing works without one; the settings open when there are none yet
                sublime.status_message("GitHub Light: %s added - put the token into the user settings before the first transfer" % full)
                if not os.path.isfile(os.path.join(sublime.packages_path(), "User", SETTINGS_FILE)):
                    w.run_command("ghl_settings")
                return
            if new:
                sublime.set_clipboard(full.split("/", 1)[1])
                if sublime.ok_cancel_dialog("The repository %s is written to the project settings and its name copied to the clipboard.\n\n"
                                            "GitHub Light does not create repositories: the page for creating one is opened in the browser now - "
                                            "paste the name there and create it (empty or with a README), then Commit from here.\n\nProceed?"
                                            % full, "Proceed"):
                    webbrowser.open("https://github.com/new")
                return
            if sublime.ok_cancel_dialog("Do you want to download the repository\n%s\nto folder\n%s\nnow?" % (full, os.path.join(root, repo_folder)), "Download"):
                start(w, "download", None, repos(w)[0])
        sublime.set_timeout(go, 200)

PROJECT_TEMPLATE = """{
    "folders":
    [
        { "path": "." }
    ],
    "settings":
    {
        // Settings of GitHub Light for this project.
        // Any setting can be set here and overrides the package settings.
        "github_light":
        {
            // "repository" and "repo_folder" as normal properties for a single repository, or as sub-tables of
            // "repositories" for multiple repositories.
            %(repository)s
        }
    }
}
"""

_add = {}        # Add Repository: per window the token's login and the repositories GitHub lists, fetched before the input opens


def fetch_login(ctx):
    """The token's login (once per add)."""
    if ctx.get("api") is not None and not ctx.get("login"):
        try:
            ctx["login"] = ctx["api"].call("GET", "/user").get("login") or ""
        except ApiError:
            pass
    return ctx.get("login") or ""


def fetch_repos(ctx):
    """{owner: [names]} of every repository the token sees (once per add)."""
    if ctx.get("api") is not None and not ctx.get("fetched"):
        ctx["fetched"] = True
        sublime.status_message("GitHub Light: fetching your repositories…")
        try:
            for page in range(1, 6):
                chunk = ctx["api"].call("GET", "/user/repos?per_page=100&page=%d&sort=full_name" % page)
                for r in chunk:
                    o = (r.get("owner") or {}).get("login") or ""
                    ctx["repos"].setdefault(o.lower(), []).append(r.get("name") or "")
                if len(chunk) < 100:
                    break
        except ApiError as e:
            error(str(e))
    return ctx["repos"]


class TokenInputHandler(sublime_plugin.TextInputHandler):
    """The first step when the user settings hold no token. Optional; the breadcrumb never shows the token."""

    def __init__(self, ctx):
        self.ctx = ctx

    def name(self):
        return "token"

    def placeholder(self):
        return "GitHub token (optional)"

    def preview(self, text):
        return ("Provide GitHub Token to choose an existing repository and to download it afterwards. "
                "Optional (proceed with empty to enter data manually).")

    def validate(self, text, *rest):
        return True

    def description(self, text):
        return ""                                          # never the token; nothing at all

    def next_input(self, args):
        text = (args.get("token") or "").strip()
        if text:                                           # into the user settings, never into the project file
            us = sublime.load_settings(SETTINGS_FILE)
            us.set("token", text)
            sublime.save_settings(SETTINGS_FILE)
            console(sublime.active_window(), "Token saved to package settings")
            try:
                self.ctx["api"] = Api(None, {"token": text}, need_repo=False)
            except ApiError:
                self.ctx["api"] = None
        return OwnerInputHandler(self.ctx)


class OwnerInputHandler(sublime_plugin.TextInputHandler):
    def __init__(self, ctx):
        self.ctx = ctx

    def name(self):
        return "owner"

    def placeholder(self):
        return "the repository's owner (user or organisation)"

    def initial_text(self):
        return self.ctx.get("owner") or fetch_login(self.ctx)

    def validate(self, text, *rest):
        return bool(text.strip()) and "/" not in text

    def preview(self, text):
        login = fetch_login(self.ctx)
        return "Owner of the repository on GitHub - a user or an organisation%s" % ((" (your login: %s)" % login) if login else "")

    def description(self, text):
        return text.strip() + " /"

    def next_input(self, args):
        if self.ctx.get("api") is None:                    # no token: nothing to list, the name is typed
            return RepoNameInputHandler(self.ctx, args["owner"].strip())
        return RepoListInputHandler(self.ctx, args["owner"].strip())


class RepoListInputHandler(sublime_plugin.ListInputHandler):
    def __init__(self, ctx, owner):
        self.ctx, self.owner = ctx, owner

    def name(self):
        return "repo"

    def placeholder(self):
        return "the repository, or a new one"

    def list_items(self):
        names = fetch_repos(self.ctx).get(self.owner.lower())
        if names is None:                                  # an owner the token's list does not cover: its public repositories
            names = []
            try:
                for page in range(1, 4):
                    chunk = self.ctx["api"].call("GET", "/users/%s/repos?per_page=100&page=%d" % (urllib.parse.quote(self.owner), page))
                    names += [r["name"] for r in chunk if r.get("name")]
                    if len(chunk) < 100:
                        break
            except ApiError:
                pass
            self.ctx["repos"][self.owner.lower()] = names
        return [("NEW Repository…", "")] + [(n, n) for n in sorted(names, key=str.lower)]

    def preview(self, value):
        if value is None or value == "":
            return "A repository of %s to add to the project, or a new one (its name is asked next)" % self.owner
        return "Add %s/%s to the project" % (self.owner, value)

    def description(self, value, text):
        return (short_crumb(value) + " <=>") if value else ""

    def next_input(self, args):
        if not args.get("repo"):
            return NewRepoNameInputHandler(self.ctx)
        return RepoFolderInputHandler(self.ctx.get("folder") or args["repo"], self.ctx.get("base", ""))


class RepoNameInputHandler(sublime_plugin.TextInputHandler):
    """Without a token: the repository's name typed in (existing or new, the package cannot tell)."""

    def __init__(self, ctx, owner):
        self.ctx, self.owner = ctx, owner

    def name(self):
        return "repo"

    def placeholder(self):
        return "the repository's name"

    def validate(self, text, *rest):
        t = text.strip()
        return bool(t) and re.fullmatch(r"[\w.-]+", t) is not None

    def preview(self, text):
        return "Name of the repository (no token: it cannot be looked up on GitHub; create it there yourself if it is new)"

    def description(self, text):
        return short_crumb(text) + " <=>"

    def next_input(self, args):
        return RepoFolderInputHandler(self.ctx.get("folder") or args["repo"].strip(), self.ctx.get("base", ""))


class NewRepoNameInputHandler(sublime_plugin.TextInputHandler):
    def __init__(self, ctx):
        self.ctx = ctx

    def name(self):
        return "name"

    def placeholder(self):
        return "the new repository's name"

    def validate(self, text, *rest):
        t = text.strip()
        return bool(t) and re.fullmatch(r"[\w.-]+", t) is not None

    def preview(self, text):
        return "Name of the new repository (letters, digits, - _ .); it is created on GitHub by you afterwards"

    def description(self, text):
        return short_crumb(text) + " <=>"

    def next_input(self, args):
        return RepoFolderInputHandler(self.ctx.get("folder") or args["name"].strip(), self.ctx.get("base", ""))


class RepoFolderInputHandler(sublime_plugin.TextInputHandler):
    def __init__(self, default, base=""):
        self.default, self.base = default, base

    def name(self):
        return "folder"

    def placeholder(self):
        return "the repo folder, relative to the project file"

    def initial_text(self):
        return self.default

    def validate(self, text, *rest):
        return bool(text.strip())

    def preview(self, text):
        t = text.strip()
        where = os.path.normpath(os.path.join(self.base, t)) if (t and self.base) else t
        return "Repo folder - the local copy of the repository, relative to the project file: %s" % (where or "?")

    def description(self, text):
        return short_crumb(text)


class GhlAddRepositoryCommand(sublime_plugin.WindowCommand):
    """Add Repository...: a repository of the project through the command input - the token when the user settings have
    none (optional; without it the name is typed and nothing is downloaded), owner, repository (the owner's repositories
    on GitHub, or a new one), its name for a new one, the repo folder. Writes the settings, creates the folder; an
    existing repository offers a Download, a new one is created on GitHub by the user (the page is opened); without a
    token the settings open at the end."""

    def is_enabled(self, hide_outside=False, token=None, owner=None, repo=None, name=None, folder=None, then=None):
        return self.window.project_file_name() is not None

    def is_visible(self, hide_outside=False, token=None, owner=None, repo=None, name=None, folder=None, then=None):
        return project_window(self.window) if hide_outside else True

    def context(self):
        """The add in progress for this window, started here: the api when the user settings hold a token, the owner of
        the project's first repository as the suggestion."""
        w = self.window
        ctx = _add.get(w.id())
        if ctx is None:
            api = None
            if (setting(w, "token") or "").strip():
                try:
                    api = Api(w, {}, need_repo=False)
                except ApiError:
                    api = None
            first = repos(w)[0]
            owner = (setting(w, "repository", first) or "").split("/")[0].strip()
            ctx = _add[w.id()] = {"api": api, "owner": owner, "login": "", "repos": {}, "base": os.path.dirname(w.project_file_name() or "")}
        elif ctx.get("api") is None and (setting(w, "token") or "").strip():   # left over from an escaped add: the token came since
            try:
                ctx["api"] = Api(w, {}, need_repo=False)
            except ApiError:
                pass
        return ctx

    def input(self, args):
        if not self.window.project_file_name():
            return None
        ctx = self.context()
        if "token" not in args and ctx.get("api") is None and "owner" not in args:
            return TokenInputHandler(ctx)
        if "owner" not in args:
            return OwnerInputHandler(ctx)
        return None

    def run(self, hide_outside=False, token=None, owner=None, repo=None, name=None, folder=None, then=None):
        # from code: folder presets the repo folder step, then = {"command": ..., "args": {...}} runs once the repository
        # is written (ghl_ok: true in its args) - for other packages building on a repository (the TTS Editor package)
        w = self.window
        if not w.project_file_name():
            return error("Add Repository needs an open project (a .sublime-project file)")
        ctx = _add.get(w.id())
        if owner is None or not ctx:                       # called from code without the input: open it
            _add.pop(w.id(), None)
            ctx = self.context()
            ctx["folder"], ctx["then"] = (folder or "").strip(), then
            return w.run_command("show_overlay", {"overlay": "command_palette", "command": "ghl_add_repository"})
        _add.pop(w.id(), None)
        then = ctx.get("then")
        manual = ctx.get("api") is None
        owner, folder = owner.strip(), (folder or "").strip()
        new = not repo and not manual
        full = "%s/%s" % (owner, (repo or name or "").strip())
        base = os.path.dirname(w.project_file_name())
        entry = {"repository": full, "repo_folder": folder}
        pd = w.project_data() or {}
        block = pd.setdefault("settings", {}).setdefault(PROJECT_KEY, {})
        if isinstance(block.get("repositories"), list):
            block["repositories"].append(entry)
        elif (block.get("repository") or "").strip():       # the second repository: the block becomes the list
            first = {k: block.pop(k) for k in PER_REPO_KEYS if k in block}
            block["repositories"] = [first, entry]
        else:                                               # the first repository: the simple form
            block.update(entry)
        set_project_data_clean(w, pd)
        os.makedirs(os.path.join(base, folder), exist_ok=True)
        check_promoted_folder(w)                           # the project data came through the API: no load/save event
        w.run_command("refresh_folder_list")
        console(w, "Repository \"%s\" added with local folder \"%s\"" % (full, os.path.join(base, folder)))
        if manual:                                         # no token: nothing works without one, so the settings open
            sublime.status_message("GitHub Light: %s added - put the token into the user settings before the first transfer" % full)
            return w.run_command("ghl_settings")
        if then:                                           # the caller goes on (a commit, say): the repository must exist first
            if new:
                sublime.set_clipboard(full.split("/", 1)[1])
                webbrowser.open("https://github.com/new")
                sublime.ok_cancel_dialog("The repository %s is written to the project settings and its name copied to the clipboard.\n\n"
                                         "GitHub Light does not create repositories: the page for creating one is open in the browser - "
                                         "paste the name there and create it (empty), then press OK here." % full, "OK")
            return run_then(w, then)
        if new:
            sublime.set_clipboard(full.split("/", 1)[1])
            if sublime.ok_cancel_dialog("The repository %s is written to the project settings and its name copied to the clipboard.\n\n"
                                        "GitHub Light does not create repositories: the page for creating one is opened in the browser now - "
                                        "paste the name there and create it (empty or with a README), then Commit from here.\n\nProceed?"
                                        % full, "Proceed"):
                webbrowser.open("https://github.com/new")
            return
        if sublime.ok_cancel_dialog("Do you want to download the repository\n%s\nto folder\n%s\nnow?" % (full, os.path.join(base, folder)), "Download"):
            for r in repos(w):
                if setting(w, "repository", r) == full and setting(w, "repo_folder", r) == folder:
                    return start(w, "download", None, r)


class GhlRenameRepoFolderCommand(sublime_plugin.WindowCommand):
    """Side bar on a repo folder: rename the folder and keep the project in step - the repo_folder setting, a promoted
    side-bar entry and its exclude pattern, the _backup subfolder, open tabs."""

    def repo_of(self, dirs):
        if not dirs or len(dirs) != 1:
            return None
        for r in repos(self.window):
            f = sync_folder(self.window, r)
            if f and os.path.normcase(os.path.normpath(dirs[0])) == os.path.normcase(f):
                return r
        return None

    def is_visible(self, dirs=None):
        return project_window(self.window) and self.repo_of(dirs) is not None

    def run(self, dirs=None):
        repo = self.repo_of(dirs)
        if repo is None:
            return
        old = sync_folder(self.window, repo)
        self.window.show_input_panel("New name of the repo folder:", os.path.basename(old),
                                     lambda name: self.rename(repo, old, name.strip()), None, None)

    def rename(self, repo, old, name):
        w = self.window
        if not name or name == os.path.basename(old) or os.sep in name or "/" in name:
            return
        new = os.path.join(os.path.dirname(old), name)
        if os.path.exists(new):
            return error("%s exists already" % new)
        try:
            os.rename(old, new)
        except OSError as e:
            return error("the folder could not be renamed: %s" % e)
        set_repo_setting(w, repo, "repo_folder", folder_setting(w, new))
        pd, entries, roots, base = side_bar_entries(w, old)
        badge = str(setting(w, "promoted_folder_badge", repo) or "").strip()
        for e in entries:                                  # a promoted entry follows the folder
            e["path"] = folder_setting(w, new)
            if e.get("name"):
                e["name"] = "%s %s" % (name, badge) if badge else name
        for root in roots:                                 # ... and so does the root's exclude pattern
            pats = root.get("folder_exclude_patterns") or []
            if pats:
                rb = os.path.normpath(os.path.join(base, root.get("path") or "")) if not os.path.isabs(root.get("path") or "") else root["path"]
                for rel_old, rel_new in [(os.path.relpath(old, rb).replace(os.sep, "/"), os.path.relpath(new, rb).replace(os.sep, "/"))]:
                    for i, pat in enumerate(pats):
                        if pat in (rel_old, "*/" + rel_old):
                            pats[i] = rel_new if "/" not in rel_new else "*/" + rel_new
        if entries or any(root.get("folder_exclude_patterns") for root in roots):
            set_project_data_clean(w, pd)
        ob = os.path.join(backup_root(w, old), "")      # _backup/<old name>/ with several repositories
        if multi(w) and os.path.isdir(ob):
            try:
                os.rename(ob.rstrip(os.sep), os.path.join(os.path.dirname(ob.rstrip(os.sep)), name))
            except OSError:
                pass
        for v in w.views():                                # open tabs follow their files
            fn = v.file_name()
            if fn and inside(old, fn):
                v.retarget(os.path.join(new, os.path.relpath(fn, old)))
        w.run_command("refresh_folder_list")
        console(w, "Repo folder \"%s\" renamed to \"%s\" (%s)" % (old, new, repo_name(w, repo)))


class GhlRemoveRepositoryCommand(sublime_plugin.WindowCommand):
    """Remove Repository...: the entry leaves the project settings (the "repositories" list stays a list, also with one
    entry left), a promoted side-bar entry goes, then Sublime's own Delete Folder takes the folder to the trash after
    its question. From the side bar (dirs) the clicked repo folder, else the repository is chosen."""

    def is_enabled(self, dirs=None, hide_outside=False):
        return project_window(self.window)

    def is_visible(self, dirs=None, hide_outside=False):
        if dirs is not None:
            return project_window(self.window) and GhlRenameRepoFolderCommand(self.window).repo_of(dirs) is not None
        return project_window(self.window) if hide_outside else True

    def run(self, dirs=None, hide_outside=False):
        if dirs:
            repo = GhlRenameRepoFolderCommand(self.window).repo_of(dirs)
            if repo is not None:
                return self.remove(repo)
        choose_repo(self.window, self.remove, "Repository to remove:")

    def remove(self, repo):
        w = self.window
        name, folder = repo_name(w, repo), sync_folder(w, repo)
        full, rf = setting(w, "repository", repo), setting(w, "repo_folder", repo)   # resolved: the one-repository form has an empty entry
        if folder and os.path.isdir(folder):
            if not sublime.ok_cancel_dialog("Remove the repository %s from the project and move its folder\n%s\nto the trash?"
                                            % (name, folder), "Remove"):
                return
            try:
                from Default.send2trash import send2trash  # the module Sublime's own Delete Folder uses
                send2trash(folder)
            except Exception as e:                         # no module, or the move failed: Sublime's command does it (its own dialog)
                console(w, "Remove Repository: the folder could not be moved to the trash directly (%s) - Sublime's Delete Folder is asked" % e)
                w.run_command("delete_folder", {"dirs": [folder]})
                if os.path.isdir(folder):
                    return console(w, "Remove Repository: the folder %s is still there, the project is unchanged" % folder)
        elif not sublime.ok_cancel_dialog("Remove the repository %s from the project?\n\nIts folder\n%s\ndoes not exist."
                                          % (name, folder), "Remove"):
            return
        self.remove_entry(repo, name, folder, full, rf)

    def remove_entry(self, repo, name, folder, full, rf):
        """The repository leaves the project settings, its promoted side-bar entry and the exclude pattern of the root."""
        w = self.window
        pd = w.project_data() or {}
        block = pd.setdefault("settings", {}).setdefault(PROJECT_KEY, {})
        lst = block.get("repositories")
        if not isinstance(lst, list):                      # the one-repository form becomes the list, then the entry goes
            lst = block["repositories"] = [{k: block.pop(k) for k in PER_REPO_KEYS if k in block}]
        lst[:] = [e for e in lst if not (isinstance(e, dict) and e.get("repository") == full and e.get("repo_folder") == rf)]
        _, entries, roots, base = side_bar_entries(w, folder)
        pd["folders"] = [e for e in (pd.get("folders") or []) if e not in entries]
        for root in [e for e in pd["folders"] if e in roots]:   # the root entries hid the folder: the exclude pattern goes too
            rel = os.path.relpath(folder, os.path.normpath(os.path.join(base, root.get("path") or ""))).replace(os.sep, "/")
            pats = root.get("folder_exclude_patterns") or []
            root["folder_exclude_patterns"] = [q for q in pats if q not in (rel, "*/" + rel)]
            if not root["folder_exclude_patterns"]:
                del root["folder_exclude_patterns"]
        set_project_data_clean(w, pd)
        console(w, "Repository \"%s\" removed from the project (folder \"%s\")" % (name, folder))
        w.run_command("refresh_folder_list")


_pending_release = None      # the release waiting for its notes tab (one at a time)


class GhlReleaseNotesDoneCommand(sublime_plugin.TextCommand):
    """Ctrl+Enter in the release notes tab: take the text and create the release."""

    def run(self, edit):
        global _pending_release
        p = _pending_release
        if not p or p["view"] != self.view.id():
            return
        notes = self.view.substr(sublime.Region(0, self.view.size()))
        _pending_release = None
        self.view.set_scratch(True)
        self.view.close()
        run_async(lambda: p["cmd"].create(p["api"], p["prefix"], p["version"], p["tag"], p["title"], notes))

    def is_enabled(self):
        return bool(_pending_release) and _pending_release["view"] == self.view.id()


# ------------------------------------------------------------ promoted folder --
# promote_repo_folder: the repo folder as a top-level entry of the side bar (true: the root folder hides it,
# "duplicate": the root shows it too); checked when a project loads, when the project file is saved and at plugin load.
# Existing entries are never moved or removed - false means hands off.

def promote_folder(window, folder, mode, badge, top):
    """Ensures a top-level "folders" entry for folder (absolute path) in the project file: inserted at the top (top=True)
    or directly above the root entry that contains it (GitHub Light: above the root, the TTS editor puts its folder on top); with mode true the root entry excludes it. Writes the project
    file only when something changes. Returns True when it did."""
    if not mode or window is None or not folder or not window.project_file_name():
        return False
    pd = window.project_data() or {}
    folders = pd.get("folders") or []
    base = os.path.dirname(window.project_file_name())
    folder = os.path.normpath(folder)

    def absolute(entry):
        p = entry.get("path") or ""
        return os.path.normpath(p if os.path.isabs(p) else os.path.join(base, p))
    key = os.path.normcase(folder)
    exists = any(os.path.normcase(absolute(e)) == key for e in folders)
    roots = [e for e in folders if key.startswith(os.path.normcase(absolute(e)) + os.sep)]
    changed = False
    if not exists:
        rel = os.path.relpath(folder, base)
        entry = {"path": folder if rel.startswith("..") or os.path.isabs(rel) else rel.replace(os.sep, "/")}
        if badge:
            entry["name"] = "%s %s" % (os.path.basename(folder), badge)
        at = 0 if top or not roots else folders.index(roots[0])
        folders.insert(at, entry)
        changed = True
    if mode is True:
        for root in roots:
            rel = os.path.relpath(folder, absolute(root)).replace(os.sep, "/")
            pattern = rel if "/" not in rel else "*/" + rel      # a direct child by name, a nested one by its path
            pats = root.setdefault("folder_exclude_patterns", [])
            if pattern not in pats:
                pats.append(pattern)
                changed = True
    if changed:
        pd["folders"] = folders
        set_project_data_clean(window, pd)
    return changed


def check_promoted_folder(window):
    if window is None or not project_window(window):
        return
    for repo in repos(window):
        mode = setting(window, "promote_repo_folder", repo)
        if mode not in (True, "duplicate"):
            continue
        if promote_folder(window, sync_folder(window, repo), mode, str(setting(window, "promoted_folder_badge", repo) or "").strip(), top=False):
            log(window, "Project: the repo folder %s was added to the side bar's folders (promote_repo_folder)" % os.path.basename(sync_folder(window, repo)))


class GhlProjectListener(sublime_plugin.EventListener):
    def on_query_context(self, view, key, operator, operand, match_all):
        """Key-binding context "ghl_project": the view's window is a GitHub Light project."""
        if key != "ghl_project":
            return None
        value = project_window(view.window())
        if operator == sublime.OP_EQUAL:
            return value == bool(operand)
        if operator == sublime.OP_NOT_EQUAL:
            return value != bool(operand)
        return None

    def on_load_project_async(self, window):
        check_promoted_folder(window)
        if project_window(window):

            def check():
                for repo in repos(window):
                    if sync_folder(window, repo) and (setting(window, "repository", repo) or "").strip():
                        repo_folder_ok(window, repo)
            sublime.set_timeout(check, 500)

    def on_post_save_async(self, view):
        w = view.window()
        if w is not None and view.file_name() and w.project_file_name() \
                and os.path.normcase(view.file_name()) == os.path.normcase(w.project_file_name()):
            check_promoted_folder(w)


def plugin_loaded():
    sublime.set_timeout(lambda: [check_promoted_folder(w) for w in sublime.windows()], 500)


class GhlReleaseNotesListener(sublime_plugin.EventListener):
    def on_pre_close(self, view):
        global _pending_release
        if _pending_release and _pending_release["view"] == view.id():
            tag = _pending_release["tag"]
            _pending_release = None
            log(view.window(), "Release %s cancelled (notes tab closed)" % tag)


SEMVER_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")
_release = {}            # the release being prepared: api, prefix, current, notes, folder (between the fetch and the command input)
_movetag = {}            # likewise for Move Tag: api, prefix, current, sha


def short_crumb(text, keep=15):
    text = (text or "").strip()
    return text if len(text) <= keep else text[:keep] + "…"


class VersionInputHandler(sublime_plugin.ListInputHandler):
    """Create Release: the next version as patch / minor / major, or a tag typed in."""

    def __init__(self, ctx):
        self.ctx = ctx

    def name(self):
        return "version"

    def placeholder(self):
        return "the version to release"

    def list_items(self):
        prefix, current = self.ctx["prefix"], self.ctx["current"]
        if current is None:
            options = [("1.0.0", "First release (no version tag yet)")]
        else:
            ma, mi, pa = current
            options = [("%d.%d.%d" % (ma, mi, pa + 1), "Patch - backward compatible bug fixes"),
                       ("%d.%d.0" % (ma, mi + 1), "Minor - new functionality, backward compatible"),
                       ("%d.0.0" % (ma + 1), "Major - incompatible changes")]
        note = "" if current is None else "  (current %s%d.%d.%d)" % ((prefix,) + current)
        if hasattr(sublime, "ListInputItem"):
            return [sublime.ListInputItem(prefix + v, v, details=d + note) for v, d in options] + \
                   [sublime.ListInputItem("Specify a different tag…", "")]
        return [(prefix + v, v) for v, d in options] + [("Specify a different tag…", "")]

    def preview(self, value):
        current = self.ctx["current"]
        cur = "no version tag yet" if current is None else "current %s%d.%d.%d" % ((self.ctx["prefix"],) + current)
        if not value:
            return "Release with a tag of your own (%s)" % cur
        return "Release %s%s (%s)" % (self.ctx["prefix"], value, cur)

    def description(self, value, text):
        return (self.ctx["prefix"] + value) if value else "Specify tag"

    def next_input(self, args):
        return TagInputHandler(self.ctx["prefix"], "version") if not args.get("version") else None


class TagInputHandler(sublime_plugin.TextInputHandler):
    """A tag typed in, prefilled with the prefix."""

    def __init__(self, prefix, name="tag"):
        self.prefix, self._name = prefix, name

    def name(self):
        return self._name

    def placeholder(self):
        return "the tag"

    def initial_text(self):
        return self.prefix

    def validate(self, text, *rest):
        t = text.strip()
        return bool(t) and t != self.prefix and " " not in t

    def preview(self, text):
        t = text.strip()
        v = SEMVER_RE.fullmatch(t[len(self.prefix):] if t.startswith(self.prefix) else t)
        return "The tag, typed in - a version (%s1.2.3) gets the moving tag and the message file as usual%s" \
               % (self.prefix, "" if v or not t or t == self.prefix else "; \"%s\" is not a version" % t)

    def description(self, text):
        return short_crumb(text)


class LabelInputHandler(sublime_plugin.ListInputHandler):
    def name(self):
        return "label"

    def placeholder(self):
        return "the release's label"

    def list_items(self):
        return [("Latest release", "latest"), ("Pre-release", "pre"), ("No label", "none")]

    def preview(self, value):
        return {"latest": "Marked as the latest release of the repository", "pre": "Marked as a pre-release; the latest release stays as it is",
                "none": "Neither latest nor pre-release"}.get(value, "Label of the release")

    def description(self, value, text):
        return {"latest": "latest", "pre": "pre-release", "none": "no label"}.get(value, text)


class TitleInputHandler(sublime_plugin.TextInputHandler):
    def __init__(self, tag):
        self.tag = tag

    def name(self):
        return "title"

    def placeholder(self):
        return "the release's title"

    def initial_text(self):
        return self.tag

    def preview(self, text):
        return "Title of the release on GitHub (the tag when left as it is); the notes come next in a tab"

    def description(self, text):
        return short_crumb(text)


class GhlReleaseCommand(sublime_plugin.WindowCommand):
    """Create a tag and a release on the branch head. The repository is chosen (or the file's), the current version
    fetched, then the command input asks: version (patch / minor / major, or a tag typed in), label, title - the
    last two only when the settings do not fix them; the notes are edited in a tab."""

    def is_enabled(self, hide_outside=False, version=None, label=None, title=None):
        return project_window(self.window)

    def is_visible(self, hide_outside=False, version=None, label=None, title=None):
        return project_window(self.window) if hide_outside else True

    def input(self, args):
        ctx = _release.get(self.window.id())
        if not ctx:
            return None                                    # nothing prepared yet: run() fetches first, then opens the input
        if "version" not in args:
            return VersionInputHandler(ctx)
        tag = self.tag_of(ctx, args["version"])[1]
        if "label" not in args and (setting(self.window, "release_label", ctx["api"].entry) or "ask") not in ("latest", "pre", "none"):
            return LabelInputHandler()
        if "title" not in args and ask_mode(self.window, ctx["api"].entry) == "all":
            return TitleInputHandler(tag)
        return None

    def tag_of(self, ctx, value):
        """(version tuple or None, tag) of the input's value: "1.2.3" (a chosen version) or a typed tag."""
        prefix = ctx["prefix"]
        value = (value or "").strip()
        m = SEMVER_RE.fullmatch(value) or SEMVER_RE.fullmatch(value[len(prefix):] if value.startswith(prefix) else "")
        if m:
            v = tuple(int(x) for x in m.groups())
            return v, prefix + "%d.%d.%d" % v
        return None, value

    def run(self, hide_outside=False, version=None, label=None, title=None):
        ctx = _release.get(self.window.id())
        if version is None or not ctx:
            return repo_then(self.window, self.begin)
        _release.pop(self.window.id(), None)
        api, prefix = ctx["api"], ctx["prefix"]
        self.folder, self.notes = ctx["folder"], ctx["notes"]
        version, tag = self.tag_of(ctx, version)
        self.label = label or setting(self.window, "release_label", api.entry) or "latest"
        if self.label not in ("latest", "pre", "none"):
            self.label = "latest"
        title = (title or "").strip() or tag
        mode = ask_mode(self.window, api.entry)
        if mode == "never":
            return run_async(lambda: self.create(api, prefix, version, tag, title, None))
        sublime.set_timeout(lambda: self.body(api, prefix, version, tag, title), 150)

    def begin(self, repo):
        p = prepare(self.window, repo)
        if not p:
            return
        api, folder = p
        notes = None                                       # the Unreleased section (release_notes_from_changelog)
        if setting(self.window, "release_notes_from_changelog", api.entry):
            notes = read_unreleased(folder)
            if notes is None:
                return error("No \"Unreleased\" section found in %s (expected a heading \"## [Unreleased]\")" % os.path.join(folder, CHANGELOG))
        started(self.window, "Create Release: %s" % api.repo, panel_only=True)
        if notes is not None:
            if not notes:
                if not sublime.ok_cancel_dialog("The \"Unreleased\" section of %s is empty.\n\nRelease anyway (empty notes%s)?"
                                                % (CHANGELOG, "" if ask_mode(self.window, api.entry) != "never" else ", the section is closed empty"), "Release anyway"):
                    return log(self.window, "Release cancelled: the Unreleased section of %s is empty" % CHANGELOG)
            else:
                log(self.window, "Release notes from %s:\n%s" % (CHANGELOG, "\n".join("  " + l for l in notes.splitlines())))
        prefix = setting(self.window, "tag_prefix", api.entry) or ""

        def work():
            try:
                current = latest_version(api, prefix)
            except ApiError as e:
                return error(str(e))
            _release[self.window.id()] = {"api": api, "prefix": prefix, "current": current, "notes": notes, "folder": folder}
            ui(self.window.run_command, "show_overlay", {"overlay": "command_palette", "command": "ghl_release"})
        run_async(work)

    def body(self, api, prefix, version, tag, title):
        """The notes are edited in a scratch tab (Markdown, word wrap): Ctrl+Enter creates the release, closing the tab cancels."""
        global _pending_release
        v = self.window.new_file()
        v.set_scratch(True)
        v.set_name("Release notes %s" % tag)
        v.assign_syntax(syntax_for("text.html.markdown", "Packages/Markdown/Markdown.sublime-syntax", "notes.md"))
        v.settings().set("word_wrap", True)
        v.settings().set("ghl_release_notes", True)
        v.run_command("append", {"characters": "\n" + (self.notes or "")})   # line 1 stays empty: the banner hangs below it, above the notes
        _pending_release = {"view": v.id(), "cmd": self, "api": api, "prefix": prefix, "version": version, "tag": tag, "title": title}
        key = "\u2318" if sublime.platform() == "osx" else "Ctrl"
        html = ('<body id="ghl-release"><style>body {padding: 0.3rem 0.6rem; margin-bottom: 0.4rem; background-color: color(var(--background) blend(var(--foreground) 92%%)); '
                'border-left: 0.25rem solid var(--bluish);} a {text-decoration: none;} .k {color: var(--foreground); opacity: 0.6;}</style>'
                '<b>Release notes for %s</b> &nbsp; <a href="done">Create release</a> &nbsp;|&nbsp; <a href="cancel">Cancel</a> '
                '&nbsp; <span class="k">%s+Enter or %s+S creates the release, closing the tab cancels</span></body>' % (tag, key, key))
        v.add_phantom("ghl_release", sublime.Region(0, 0), html, sublime.LAYOUT_BLOCK, on_navigate=lambda href: self.phantom_click(v, href))
        sublime.status_message("GitHub Light: edit the release notes, then %s+Enter or %s+S to create %s (close the tab to cancel)" % (key, key, tag))
        log(self.window, "Release %s: edit the notes in the tab \"%s\", then %s+Enter or %s+S creates the release; close the tab to cancel." % (tag, v.name(), key, key))
        sublime.set_timeout(lambda: self.window.focus_view(v), 50)   # in front of the output tab, whatever the log did

    def phantom_click(self, v, href):
        if href == "done":
            v.run_command("ghl_release_notes_done")
        elif href == "cancel":
            v.close()

    def create(self, api, prefix, version, tag, title, entered):
        """entered: the text of the notes panel, or None when the panel was not shown.
        Release notes = the entered text, else the changelog section (release_notes_from_changelog), else empty;
        sublime_version_files writes messages/<tag>.txt with the same notes."""
        vstr = "%d.%d.%d" % version if version else None
        section = self.notes or ""
        typed = entered.strip() if entered is not None else None
        notes = typed if typed is not None else section
        label = getattr(self, "label", "latest")
        log(self.window, "Release %s%s, title \"%s\"%s\n%s" % (
            tag, {"pre": " (pre-release)", "none": " (no label)", "latest": " (latest release)"}.get(label, ""), title.strip() or tag,
            "" if typed is None else " (notes edited in the tab)" if typed != section.strip() else " (notes as in the changelog)",
            "\n".join("  " + l for l in notes.splitlines()) if notes else "  (no notes)"))
        try:
            # the changelog and the Package Control message file must be in the release: commit them first
            paths = []
            if self.notes is not None:
                if not notes and section:
                    # the prefilled notes were deleted in the tab: ask, do not just drop the section text
                    if not ui_confirm("The release notes are empty (the changelog section was deleted in the tab).\n\nRelease anyway?", "Release anyway"):
                        return log(self.window, "Release cancelled: empty notes")
                paths.append(release_changelog(self.folder, tag, notes if notes != section.strip() else None))
            if setting(self.window, "sublime_version_files", api.entry):
                if vstr:
                    paths += write_version_message(self.folder, vstr, tag, notes)
                else:
                    log(self.window, "No Package Control message file: %s is not a version tag" % tag)
            if paths:
                commit_files(self.window, api, self.folder, paths, "Release %s" % tag)
            rel = api.release(tag, title.strip() or tag, notes, getattr(self, "label", "latest"))
            sha = api.head()
        except ApiError as e:
            log(self.window, "Error: %s" % e)
            return error(str(e))
        except OSError as e:
            log(self.window, "Error: could not write the release files: %s" % e)
            return error("Could not write the release files: %s" % e)
        log(self.window, "Finished, release %s created: %s" % (tag, rel.get("html_url", "")))
        ui(sublime.status_message, "release %s created" % tag)
        mode = setting(self.window, "moving_tag", api.entry)
        if not version and mode in ("major", "minor"):            # a fixed tag name ("latest") is moved all the same
            return log(self.window, "No moving tag: %s is not a version tag" % tag)
        if not version and mode == "ask":                         # no version to derive v1 / v1.2 from: the Move Tag input instead
            try:
                current = latest_version(api, prefix)
            except ApiError as e:
                return error(str(e))
            _movetag[self.window.id()] = {"api": api, "prefix": prefix, "current": current, "sha": sha}
            return ui(self.window.run_command, "show_overlay", {"overlay": "command_palette", "command": "ghl_move_tag"})
        if mode == "ask":
            ui(self.ask_moving, api, prefix, version, sha)
        else:
            name = moving_tag_name(self.window, prefix, version, mode, api.entry)
            if name:
                run_async(lambda: move_tag(self.window, api, name, sha))

    def ask_moving(self, api, prefix, version, sha):
        items = [["Move %s" % moving_tag_name(None, prefix, version, "major"), "The moving tag of the major version follows this release"],
                 ["Move %s" % moving_tag_name(None, prefix, version, "minor"), "The moving tag of the minor version follows this release"],
                 ["No moving tag", "Leave the tags as they are"]]

        def picked(i):
            if i in (0, 1):
                name = items[i][0][5:]
                run_async(lambda: move_tag(self.window, api, name, sha))
        sublime.set_timeout(lambda: self.window.show_quick_panel(items, picked), 150)


def move_tag(window, api, name, sha):
    try:
        old = api.move_tag(name, sha)
        tags = api.tags()
    except ApiError as e:
        return error(str(e))
    prefix = setting(window, "tag_prefix", api.entry) or ""
    version_re = re.compile(re.escape(prefix) + r"\d+\.\d+\.\d+")

    def label(commit):
        """the commit's version tags, e.g. "v1.0.2 (62ee521)", else the short sha"""
        names = [t for t, c in tags if c == commit and t != name and version_re.fullmatch(t)]
        return "%s (%s)" % (", ".join(names), commit[:7]) if names else commit[:7]
    if old is None:
        log(window, "Tag %s created at %s" % (name, label(sha)))
    elif old == sha:
        log(window, "Tag %s already points to %s" % (name, label(sha)))
    else:
        log(window, "Tag %s moved from %s to %s" % (name, label(old), label(sha)))
    ui(sublime.status_message, "tag %s -> %s" % (name, label(sha)))


class MoveTagInputHandler(sublime_plugin.ListInputHandler):
    """Move Tag: the moving tag of the major or minor version, or a tag typed in."""

    def __init__(self, ctx):
        self.ctx = ctx

    def name(self):
        return "tag"

    def placeholder(self):
        return "the tag to create or move"

    def list_items(self):
        prefix, current = self.ctx["prefix"], self.ctx["current"]
        items = []
        if current:
            items = [(moving_tag_name(None, prefix, current, "major"), moving_tag_name(None, prefix, current, "major")),
                     (moving_tag_name(None, prefix, current, "minor"), moving_tag_name(None, prefix, current, "minor"))]
        else:
            items = [(prefix + "1", prefix + "1")]
        return items + [("Specify a different tag…", "")]

    def preview(self, value):
        sha = self.ctx["sha"][:7]
        return ("Create or move %s to the branch head %s" % (value, sha)) if value else "A tag of your own, created or moved to the branch head %s" % sha

    def description(self, value, text):
        return value or "Specify tag"

    def next_input(self, args):
        return TagInputHandler(self.ctx["prefix"], "tag") if not args.get("tag") else None


class GhlMoveTagCommand(sublime_plugin.WindowCommand):
    """Create or move a tag (such as v1) to the branch head: the repository is chosen (or the file's), then the command
    input offers the moving tags of the current version or a tag typed in."""

    def is_enabled(self, hide_outside=False, tag=None):
        return project_window(self.window)

    def is_visible(self, hide_outside=False, tag=None):
        return project_window(self.window) if hide_outside else True

    def input(self, args):
        ctx = _movetag.get(self.window.id())
        if ctx and "tag" not in args:
            return MoveTagInputHandler(ctx)
        return None

    def run(self, hide_outside=False, tag=None):
        ctx = _movetag.get(self.window.id())
        if tag is None or not ctx:
            return repo_then(self.window, self.begin)
        _movetag.pop(self.window.id(), None)
        name = tag.strip()
        if name:
            run_async(lambda: move_tag(self.window, ctx["api"], name, ctx["sha"]))

    def begin(self, repo):
        p = prepare(self.window, repo)
        if not p:
            return
        api, folder = p
        started(self.window, None, panel_only=True)
        prefix = setting(self.window, "tag_prefix", api.entry) or ""

        def work():
            try:
                current = latest_version(api, prefix)
                sha = api.head()
            except ApiError as e:
                return error(str(e))
            _movetag[self.window.id()] = {"api": api, "prefix": prefix, "current": current, "sha": sha}
            ui(self.window.run_command, "show_overlay", {"overlay": "command_palette", "command": "ghl_move_tag"})
        run_async(work)
