<img src="assets/prherd-mark.png" alt="" width="88" align="right">

# prherd
[![Release](https://github.com/pacnpal/prherd/actions/workflows/release.yml/badge.svg)](https://github.com/pacnpal/prherd/actions/workflows/release.yml)

Watch GitHub repos' open PRs and squash-merge each one Codex has cleared.

![The prherd window watching three demo repos: each pull request with its Codex verdict, author and state, over the activity log](docs/screenshots/main.png)

Codex (`chatgpt-codex-connector`) signals "reviewed, no findings" in one of two
ways, neither of which is a review or a status check:

- a `+1` reaction on the PR body, or
- its review receipt saying **"Codex Review: Didn't find any major issues"**.
  This counts only when the receipt's `Reviewed commit:` matches the PR's
  current head, so a clean review of an older commit can't merge newer pushes.
  A free-text Codex reply containing the same words doesn't count.

Both must be newer than the PR's current commit. The commit's arrival time is
the later of its newest check suite and the PR's latest force-push, both
timestamped by GitHub (git dates can be faked). A 👍 names no commit and stays
on the PR through pushes. If neither timestamp exists, nothing merges. A check
suite added after Codex's go-ahead (say, a re-triggered workflow) also voids
it. Request a new Codex review to get a fresh one.

A PR labeled `do-not-merge` is left alone (see [Don't merge](#dont-merge)).

## Install

prherd talks to GitHub's API itself, so it doesn't need the GitHub CLI. It needs a GitHub
account with merge rights on the repos, and you sign in once from the window (see
[Signing in](#signing-in)).

- **Windows:** `winget install pacnpal.prherd`, or download the installer from
  [Releases](https://github.com/pacnpal/prherd/releases/latest): `-setup.exe` for x64, ARM (`arm64`)
  or 32-bit (`x86`). It installs for just you, with no admin prompt, adds prherd to the Start menu and
  uninstalls from Settings > Apps. There's a `.zip` of each too, to run without installing. The app
  isn't code-signed, so a downloaded installer gets a SmartScreen prompt: choose **More info**, then
  **Run anyway**. winget skips that prompt.
- **Linux (x64 or arm64):**

  ```sh
  curl -fsSL https://github.com/pacnpal/prherd/releases/latest/download/install.sh | sh
  ```

  It installs the `.deb` (Debian, Ubuntu), `.rpm` (Fedora, RHEL, openSUSE) or `.pkg.tar.zst` (Arch)
  with your package manager, after checking it against the release's checksums, and asks for sudo to
  do it. On other distributions, or with `PRHERD_FORMAT=tar.gz`, it puts the app in `~/.local`
  without sudo. You can also download any of those files, or an `.AppImage`, from Releases yourself.
  They need glibc 2.31 or newer (Debian 11, Ubuntu 20.04, RHEL 9 and later). To uninstall, remove
  the `prherd` package, or delete `~/.local/share/prherd`, `~/.local/bin/prherd` and
  `~/.local/share/applications/prherd.desktop`.
- **macOS:** download the `.dmg` from [Releases](https://github.com/pacnpal/prherd/releases/latest),
  for Apple silicon (`arm64`) or Intel (`x64`).

  Each build is self-contained, so it needs no Python.
- **Docker (the web version):** prherd with a browser UI, to run all the time on a server or a NAS:

  ```sh
  docker run -d --name prherd -p 127.0.0.1:8080:8080 -v prherd-data:/data \
    -e PRHERD_TRUSTED_PROXIES=172.17.0.1/32 ghcr.io/pacnpal/prherd:latest
  ```

  Or `docker compose up -d` from a checkout. Then open <http://127.0.0.1:8080> and connect a GitHub
  account. It has the window's features, several GitHub accounts at once, and browser notifications. See
  [docs/web.md](docs/web.md) for reaching it from other devices and for its settings.
- **Run from source:** Python 3 with tkinter (the python.org macOS installer includes
  it), then `./prherd.py`.

Releases are built and published by GitHub Actions, with the macOS app signed and notarized; see
[docs/releasing.md](docs/releasing.md).

## Usage

```bash
./prherd.py [--force|--admin] [--interval N] [--headless] [repo ...]
```

```bash
./prherd.py                                 # open the window, add repos there
./prherd.py owner/a owner/b ../checkout     # open the window with repos preloaded
./prherd.py --headless --admin owner/a      # no window; log to stdout
```

A `repo` is `owner/repo` or a local checkout directory (GitHub Enterprise hosts
work too).

### Window

**Toolbar**

- **Search**: lists only the PRs whose number, title, branch or author has every word you type. ⌘K or ⌘F (Ctrl+K or Ctrl+F on
  Windows and Linux) puts the cursor there, and Escape clears it.
- **Queue / Force / Admin**: the merge mode (see Behavior). While it's Admin, a banner under the toolbar says that
  merges bypass branch protection.
- **Every N s**: the polling interval.
- **Auto-merge**: switch it off to watch without merging. Conflict comments are still posted. While it's off, a
  banner says so and has a **Resume merging** button.
- **Poll now**: poll immediately. Its label counts down to the next poll.

**Sidebar** (drag its edge to resize it)

- **Views**, each with its count: All open, Ready to merge (Thumbs up or No major issues), Codex reviewing, Needs
  attention (Merge conflict or Lookup failed), Awaiting Codex, and Don't merge. Click one to list only those PRs.
- **Repositories**: each watched repo with its number of open PRs. Its icon is a check when nothing is wrong, a
  warning sign when one of its PRs needs attention, a question mark when its last poll failed, a clock until its
  first poll, and a pause sign while it's inactive. Click a repo to list only its PRs, and again to list them all.
- **+**: opens a field. Type `owner/repo` or a path and press Enter. You can monitor any number of repos at once.
- **Right-click a repo** (here or in the list): Open in browser, Copy link, Refresh (without merging), Move up,
  Move down, Move to top, Move to bottom, Set inactive, Set active, and Remove repo. ⌘Z (Ctrl+Z on Windows and
  Linux) puts a removed repo back where it was.
- **Order**: drag a repo up or down the sidebar to put it somewhere else. A line shows where it will land, the list
  scrolls when you drag near its edge, and Escape puts it back. Alt+Up and Alt+Down (Option on macOS) move the
  focused repo one place, and the Move items in its menu do the same or send it to either end. The order is saved
  and is the order of the list's groups and of Settings. A repo moves within its own group, watched or inactive.
  With a view or search narrowing the list, a move still counts places in the sidebar's full list. ⌘Z (Ctrl+Z)
  undoes a move. If the settings file can't be written, the move is undone and the sidebar says why.
- **Inactive**: the repos you've set inactive, in a group of their own under the watched ones. An inactive repo
  stays in your list but isn't polled, merged or notified about, and its PRs leave the list and the counts. Click
  the group's heading to fold it away to that one line, and again to list them. To watch one again, right-click it
  and choose Set active, or click it and press **Set active**. It's polled right away. Adding an inactive repo by
  name does the same.
- At the bottom: the account you're signed in as, and the button that opens [Settings](#settings). If GitHub
  stops accepting the sign-in, a banner over the list says so with a **Sign in…** button, and that host's repos
  wait without polling until you sign in again.
- From the keyboard: Tab reaches the views and repos, Up and Down move between them, and Return or Space picks
  one. Shift+F10 or the Menu key opens a repo's menu.

**Pull requests**

The list groups each repo's open PRs under it. A newly added repo is shown right away. Merging starts on the next poll.
Over it, the heading names the view and has a count for Ready, Reviewing, Attention, and Merged today (the merges
prherd has seen since midnight). A narrow window leaves some of the counts out.

- **Pull request**: its number, title and branch. The icon beside it is Codex's verdict.
- **Codex**: Thumbs up (a 👍 reaction), No major issues (a clean review comment), Reviewing (Codex reacted 👀), Merge
  conflict, Don't merge, Awaiting Codex (no verdict yet), or Lookup failed. Merge conflict and Lookup failed rows are tinted.
- **Author**, and **State**: Open, Draft, or Queued if auto-merge is on.
- **Head**: the start of the commit the PR is at. **Age**: how long since the PR last changed. A narrow window
  leaves out Head, then Age.
- **Right-click a PR** (or Control-click on macOS): Open in browser, Copy link, Don't merge, Allow merge, Update
  branch, Request Codex review, and Merge now. These act on every selected PR. Double-click a PR, or press Return,
  to open it in the browser.
- **From the keyboard**: ⌘C (Ctrl+C) copies the selected PRs' links, ⌘A (Ctrl+A) selects every listed PR, Escape
  clears the selection, and Shift+F10 or the Menu key opens the menu. With a repo's row selected, Alt+Up and
  Alt+Down (Option on macOS) move that repo.
- **Select two or more PRs** and a bar over the heading offers Request Codex review, Don't merge, Allow merge, Update
  branch, and Merge now for all of them.
- **Select one PR** and a panel about it opens on the right (see below).

**Detail panel**

Shown while exactly one PR is selected. Drag its edge to resize it, and close it with its ×, which clears the
selection. From the top:

- The PR's repo, number, title, and its branch and base. The arrow button opens it on GitHub.
- A status card: what prherd will do with the PR, and why.
- **Merge readiness**: Codex's go-ahead on the current head, conflicts with the base, the `do-not-merge` label,
  draft or ready, and whether auto-merge is queued.
- **Timeline**: when this head was pushed, when Codex started reviewing it and cleared it, and when auto-merge was
  queued. Today's times are times of day. Older ones say how long ago. A held or conflicting PR has no times, because
  prherd doesn't look them up.
- **Merge now**, **Request review**, **Don't merge** or **Allow merge**, **Update branch**, and **Copy link**, for
  that PR. Merge now is off for a PR showing Don't merge or Merge conflict.

The list makes room for the panel by leaving out columns: after Head and Age it drops Author, State, then Codex,
whose verdict is still the icon on each row. A window too narrow to keep the Pull request column beside the panel
goes without it. The panel's width is saved with the window's other settings.

**Request Codex review** posts an `@codex review` comment on each selected PR. **Don't merge** and **Allow merge**
add or remove the `do-not-merge` label on each selected PR (see [Don't merge](#dont-merge)).

**Merge now** asks first, then squash-merges the selected PRs without waiting for
Codex, even with Auto-merge off. It asks with a sheet over the window that lists:

- each PR it will merge, with the commit it merges at. The merge is limited to that
  commit, so GitHub refuses it if someone has pushed since.
- each selected PR it skips, with why: those showing Don't merge or Merge conflict.
- how the mode treats branch protection. It uses `--admin` only when the window's
  mode is Admin. Otherwise it behaves like Force, so branch protection still applies.

A merge can't be undone, so **Cancel** is the default. Return and Escape cancel.
To merge, click the Merge button, or Tab to it and press Return or Space. It's left of Cancel on Windows and
right of it elsewhere.

**Update branch** merges the base branch into the PR. That's a new commit, so
Codex's go-ahead no longer counts until it reviews again.

**Activity**

The log, newest line first. Each line has its time and what kind it is: merge, codex (a go-ahead), conflict, review,
error, poll, or info. Click **Activity** to collapse or expand it. Its header shows Live, or Watching while Auto-merge
is off, and how long until the next poll.

**Notifications**

prherd posts a notification when a PR merges, when one starts conflicting, when its verdict lookup fails twice in
a row, and when Codex clears one. Each can be switched off in [Settings](#settings). Nothing is posted for what was
already so at launch, or for a repo just added.

**Menu bar** (macOS)

An item in the menu bar shows how many PRs are ready to merge and how many need attention. Its menu repeats those
counts and the merges today, and has Poll now, Auto-merge, Open prherd, Settings, and Quit. Choosing a count opens
the window on that view. Turn it off with **Show in menu bar** in Settings. Closing the window still quits prherd.

The window follows the system's light or dark appearance, and switches within a poll interval when the
system does. To pin it, choose Light or Dark in [Settings](#settings) (in the settings file below, that's
`"appearance"` set to `"light"` or `"dark"`; `"system"` is the default).

The window saves its repo list, which of them are inactive and whether that group is folded away, merge mode,
interval, Auto-merge setting,
appearance, size, chosen view, sidebar and detail panel widths, whether the activity log is
collapsed, the notification switches, and whether to show the menu bar item to `$XDG_CONFIG_HOME/prherd.json`
(default `~/.config/prherd.json`) whenever one changes and when you close it,
and restores them at the next launch. `repo` arguments are added to the saved
list. `--force`, `--admin`, and `--interval` apply to that run only: the saved mode and interval stay as they
were unless you change them in the window. A value in the file that isn't valid falls back to its default. If the
file can't be parsed, the tool exits instead of overwriting it. If only the old
`codex-automerge.json` exists there, it's renamed to `prherd.json`. `--headless` neither reads nor writes these files.

### Settings

The button at the foot of the sidebar opens Settings. So does ⌘, (Ctrl+, on Windows and Linux). Each change
applies and is saved as you make it, so there's no OK button. The merge mode, interval and Auto-merge here are
the toolbar's own controls: change either and the other follows.

- **General**: Light, Dark or Match system. The polling interval. **Open at login**, which only changes the next
  login (a LaunchAgent on macOS, an autostart entry on Linux, a Run key on Windows). **Show in menu bar** (macOS).
  And where the settings file
  is, with a button that shows it in Finder (in Explorer on Windows; on Linux it opens the folder).
- **Account**: one card per GitHub host you watch repos on, with who you're signed in as, where the sign-in
  came from and is kept, and the scopes prherd asks for and what each is for. **Sign in…**, **Paste a token…**,
  **Use gh's sign-in** (when `gh` is installed and signed in) and **Sign out**, which deletes the saved sign-in.
- **Repositories**: the watched repos, with add and remove. Each has a badge for whether the account you're
  signed in as can merge there (admin, maintain or write permission): Can merge, Can't merge, or Unknown if GitHub
  couldn't say. Each also has a switch: off sets the repo inactive and moves it to the Inactive card below, and on
  brings it back. Drag a repo by the handle on its left to reorder, or use Alt+Up and Alt+Down (Option on macOS)
  on the focused row. It's the same order as the sidebar's.
- **Merging**: the Auto-merge switch, the three merge modes with what each does, and the rules that aren't
  settings: squash pinned to the head commit, the `do-not-merge` label, one conflict comment per head commit.
- **Codex**: the account that counts as Codex, what counts as a go-ahead, and the `@codex review` comment that
  Request Codex review posts. Nothing here can be changed.
- **Notifications**: a switch for each thing to be notified of: a PR merges, a PR starts conflicting, a verdict
  lookup fails twice in a row, Codex clears a PR. The pane says so if this computer has nothing to show
  notifications with (macOS uses `osascript`, Linux `notify-send`).

### First run

With no repos to watch, the window is the toolbar over a first-run screen. The sidebar, the list and the log
come back as soon as a repo is added, and removing the last repo brings the screen back.

- **Repository**: type `owner/repo` or a path and press Return. If it can't be added, the reason is shown under
  the field.
- **Setup**: whether you're signed in to GitHub. If not, **Sign in with GitHub**, plus **Use gh's sign-in** when
  `gh` is installed and signed in. **Re-check** asks again.
- **What counts as a go-ahead**, in three points.

While it's up, the window can't be made too short to show all of it.

### Signing in

**Sign in with GitHub** shows a short code and opens github.com/login/device in your browser. Paste the code
there and approve prherd. The window shows a progress bar while it waits, with **Cancel**, and says in plain words
why it failed if it does, like the code expiring or the sign-in being declined. prherd asks for the `repo`
scope, to read, comment on, label and merge pull requests, and `workflow`, which GitHub requires before it lets
**Update branch** bring a workflow file change from the base into a branch.

A GitHub Enterprise Server or GHE.com host has no prherd app to approve, so it asks for a token instead, with a
link to create a classic token on that host with the right scopes. Fine-grained tokens won't work: GitHub doesn't
let them read check suites, which prherd needs to tell when a PR was pushed. You can paste a token for github.com
too, from Settings.

The sign-in is kept in the macOS Keychain, Windows Credential Manager, or on Linux the keyring through
`secret-tool`. Where none of those work, it goes in `prherd-signin.json` next to the settings file, readable only
by you. It's never written to the settings file or the log.

`GH_TOKEN` or `GITHUB_TOKEN` wins over a saved sign-in for github.com and GHE.com, and `GH_ENTERPRISE_TOKEN` or
`GITHUB_ENTERPRISE_TOKEN` for an Enterprise server, the same variables `gh` reads. That's how `--headless` signs
in on a machine with no window. Headless also uses a sign-in saved from the window.

## Options

| Option | Description |
| --- | --- |
| `repo ...` | Repos to monitor at startup. More can be added in the window. |
| `--force` | Merge without requesting auto-merge. This does not bypass branch protection. |
| `--admin` | Merge with administrator privileges and bypass branch protection. |
| `--interval N` | Positive polling interval in seconds. Defaults to `60`, or to the saved interval in the window. |
| `--headless` | Run without a window, logging to stdout. With no `repo`, uses `REPO` or the current directory's repository. |
| `--version` | Print the version. A source checkout says `0.0.0-dev`. |
| `-h`, `--help` | Print command usage. |

### Environment variables

| Variable | Default | Description |
| --- | --- | --- |
| `REPO` | Current directory's repository | Repo for `--headless` when no `repo` is given. |
| `GH_TOKEN`, `GITHUB_TOKEN` | | Token for github.com and GHE.com. Wins over a saved sign-in. |
| `GH_ENTERPRISE_TOKEN`, `GITHUB_ENTERPRISE_TOKEN` | | Token for a GitHub Enterprise Server. Wins over a saved sign-in. |
| `XDG_CONFIG_HOME` | `~/.config` | Directory holding the window's saved settings. |
| `BOT_ID` | `199175422` | GitHub user id whose 👍 or clean comment authorizes a merge. |

`199175422` is `chatgpt-codex-connector[bot]`. The tool matches the numeric id,
not the login, so no other account can pass as Codex.

## Hivemind

The included `Procfile` is for [Hivemind](https://github.com/darthsim/hivemind), a process manager for Procfile-based applications. Replace `owner/repo` with the repositories to monitor (space-separated), then run:

```sh
hivemind
```

## Behavior

Every interval it lists each repo's open PRs and checks each one for Codex's
go-ahead. For one that has it, prherd asks GitHub for the PR's merge state. If
nothing is pending, it squash merges right away and logs `merged now (checks
already passed)`. Otherwise it turns on auto-merge (squash), which queues the
merge behind the repo's required checks. Either way the merge is pinned to the
head commit the poll saw, so GitHub refuses it if someone pushed after the poll.

A PR GitHub reports as conflicting with its base isn't checked or merged.
Instead the tool comments on it once per head commit, even with merging off, saying it has merge
conflicts with the base branch. A hidden marker in that comment keeps it from
commenting again, including after a restart. Only the marker in a comment
from the account prherd is signed in as counts. GitHub works out whether a PR
conflicts in the background, so a fresh push can take one more poll to be
flagged.

Where auto-merge isn't allowed on the repo, GitHub refuses to turn it on, and
prherd merges right away instead. The fallback is gated on GitHub's auto-merge
error, so a conflict or a failing required check still logs `MERGE FAILED`
rather than merging.

`--force` skips auto-merge and merges immediately. It does **not** bypass branch
protection: on a repo with required checks, GitHub rejects the merge until they
are green, so a 👍'd PR logs `MERGE FAILED` each poll and merges once it is
mergeable.

On a branch with a **merge queue**, `--force` can't merge now at all. prherd
asks GitHub to add the PR to the queue once it's ready and logs `not merged`
with that. It only logs `merged now` when GitHub's answer says the PR merged.
Only `--admin` bypasses a merge queue.

`--admin` is `--force` without the merge queue or prherd's own check of whether
GitHub would block the merge. GitHub then lets an admin bypass branch
protection outright: required checks, required reviews, the merge queue and all.
It needs admin rights on the repo.

The two are mutually exclusive; the last one wins (`--admin --force` runs as
`--force`). Any other flag, a non-numeric interval, or `0` exits with usage.

> [!NOTE]
> On the fallback, `--force`, and `--admin` paths the merge happens
> **immediately**, not after CI. With `--admin` Codex's go-ahead is the *only*
> gate, apart from the `do-not-merge` label: PRs merge with CI red, CI still
> running, or other reviews outstanding.

Runs until you stop it. Everything is logged with timestamps.
If listing PRs or reading Codex's reactions or comments fails, it logs the failure and retries on
the next interval.

### Don't merge

A PR with the `do-not-merge` label (any case) is never merged, in any mode, even
with Codex's go-ahead. Because the mark is a label on GitHub, it applies to
`--headless` runs and survives restarts. Set it from the window's right-click
menu or **Don't merge** button, which create the label if the repo doesn't have
it, or from GitHub's web UI. Removing the label makes the PR eligible again on the next poll.

- Marking a PR that's already queued with `--auto` also cancels the queued
  auto-merge, which GitHub would otherwise finish on its own. The window does
  this right away. A label set anywhere else takes effect on the next poll, so a
  queued PR whose checks pass before then can still merge.
- Labels are re-read right before each merge. If that lookup fails, the PR isn't
  merged and the next poll retries.
- A marked PR is otherwise left alone: its Codex verdict isn't looked up, and
  it gets no merge conflict comment.
- A PR that has already entered a merge queue stays there. Remove it on GitHub.

## Check

```sh
python3 -m unittest test_prherd
```

The screenshot above is taken by the Screenshots workflow, which runs the real window
on a virtual display against demo data (`scripts/screenshots.sh`). It's refreshed on
every push to `main` that touches the app.

## Caveat

A 👍 or clean comment from Codex means Codex found nothing — it says nothing about other
reviewers or human approval. Point this at repos where that is the bar you want.

## License

MIT. See [LICENSE](LICENSE).
