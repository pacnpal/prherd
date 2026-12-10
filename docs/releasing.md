# Releasing prherd

The **Release** workflow (`.github/workflows/release.yml`) builds prherd for macOS,
Windows and Linux, signs and notarizes the macOS app, writes the release notes, and
publishes a GitHub release, then updates the winget package (see [winget](#winget)). The
Windows build is not code-signed (see [Windows](#windows-isnt-code-signed)).

## Cutting a release

The workflow runs only when started by hand, never on a push, a tag or a merge:
**Actions → Release → Run workflow**, or

```sh
gh workflow run release.yml --repo pacnpal/prherd --ref main -f version=1.2.0
```

| Input | What it does |
| --- | --- |
| `version` | Like `1.2.0`. The run tags `v1.2.0` on the commit it ran on, and refuses a tag that already exists. A suffix, like `1.3.0-rc.1`, makes a prerelease. |
| `dry-run` | Builds, signs and notarizes everything and writes the notes to the run summary, but publishes nothing and makes no tag. Add `-f dry-run=true`. The builds are the run's artifacts. |

The version goes into the app (`prherd --version`), the macOS `Info.plist`
(`CFBundleShortVersionString` takes the `x.y.z` part, `CFBundleVersion` the run number),
the Windows file properties, the Linux packages' versions, and the file names.

Pull requests run only the tests (`.github/workflows/test.yml`).

## What gets built

| Platform | Runner | Files |
| --- | --- | --- |
| macOS, Apple silicon | `macos-latest` | `prherd-<version>-macos-arm64.dmg`, signed, notarized and stapled |
| macOS, Intel | `macos-15-intel` | `prherd-<version>-macos-x64.dmg`, the same |
| Windows, x64 | `windows-latest` | `prherd-<version>-windows-x64-setup.exe` and `.zip`, not code-signed |
| Windows, ARM | `windows-11-arm` | `prherd-<version>-windows-arm64-setup.exe` and `.zip`, the same |
| Windows, 32-bit | `windows-latest`, 32-bit Python | `prherd-<version>-windows-x86-setup.exe` and `.zip`, the same |
| Linux, x64 | `ubuntu-24.04` | `prherd-<version>-linux-x64` as `.tar.gz`, `.deb`, `.rpm`, `.pkg.tar.zst` and `.AppImage` |
| Linux, ARM | `ubuntu-24.04-arm` | `prherd-<version>-linux-arm64`, the same five |
| Linux, either | the release job | `install.sh`, with the release's version written in |
| Docker | `ubuntu-latest`, arm64 by QEMU | the web version's image, `ghcr.io/pacnpal/prherd`, for linux/amd64 and linux/arm64 |

Release calls Docker Release (`docker-release.yml`) once the desktop release is published. It builds the image
with `docker-image.yml`, where Hadolint lints the Dockerfile first. The image is tagged `X.Y.Z`, then scanned with Trivy. `X.Y`, `X` (from 1.0 on) and
`latest`, or `beta` for a prerelease, move only when it's the newest published release in that line, so a
backport like 1.2.4 after 1.3.0 moves `1.2` and nothing else. Releases run one at a time so two can't race
those tags. A dry run builds both architectures, pushes nothing, and lists the tags it would have pushed in
its summary. It needs no secrets: GHCR takes the workflow's own token.

Then the image gets its own GitHub release, `docker-v<version>`. A free model writes
its notes from the same commits as the desktop release, covering only the web version: the backend, the frontend,
the image and its `PRHERD_` settings. The desktop notes leave those changes out and link to it. The desktop
release keeps GitHub's "Latest release" badge, because the README's `releases/latest/download/install.sh` needs
the release with `install.sh` attached. That badge has nothing to do with the image's `latest` tag.

To build and publish the image for a version that's already out, run Docker Release by hand. It builds the commit
`v<version>` is tagged on, pushes the image and writes the Docker notes, or rewrites them if that release exists.
It refuses a version with no `v<version>` tag:

```sh
gh workflow run docker-release.yml --repo pacnpal/prherd -f version=1.3.0
```

To try an image without releasing, run Docker Image by hand on a branch and pick dev or beta. It's tagged
`dev-<version>` (or `beta-<version>`) and never touches a release's tags:

```sh
gh workflow run docker-image.yml --repo pacnpal/prherd --ref <branch> -f channel=dev -f version=1.3.0
```

`SHA256SUMS.txt` covers them all.

**Windows** gets an installer from `packaging/windows.iss`, built with [Inno
Setup](https://jrsoftware.org/isinfo.php) 7.1.1. The workflow downloads it and checks it against a
pinned SHA-256, so moving to a new version means updating `INNO_URL` and `INNO_SHA256` together. The
installer installs for the current user (`%LOCALAPPDATA%\Programs\prherd`, no admin prompt) and offers
all users instead. It adds a Start menu entry, an optional desktop shortcut and an uninstaller, and
an upgrade replaces the old version in place. Its `AppId` must never change, since Windows matches
upgrades and the uninstaller to it. Each Windows build installs its own installer silently and
uninstalls it again before the run goes on. To build one locally, after `build.py`:

```sh
ISCC /DVersion=1.2.0 /DArch=x64 packaging\windows.iss
```

**`install.sh`** (`packaging/install.sh`) is the Linux one-liner, `curl -fsSL
https://github.com/pacnpal/prherd/releases/latest/download/install.sh | sh`. It picks the `.deb`,
`.rpm` or Arch package for the machine's architecture and package manager, checks it against
`SHA256SUMS.txt`, and installs it with `apt-get`, `dnf`, `zypper`, `yum` or `pacman`. Anywhere else,
or with `PRHERD_FORMAT=tar.gz`, it unpacks the `.tar.gz` into `~/.local` with a menu entry, without
sudo. The release job writes the version into the copy it attaches, so each release's script installs
that release; `PRHERD_VERSION` picks another. It was run against 1.2.0 on Ubuntu 24.04 (`.deb` and
`.tar.gz`), Fedora (`.rpm`) and Arch.

**Linux** builds inside the `python:3.13-bullseye` image, so the app links against Debian 11's
glibc (2.31). That's the oldest glibc of the distributions still in use with Python 3.13 to
hand: the builds run on Debian 11+, Ubuntu 20.04+, RHEL/Rocky/Alma 9+, Fedora, openSUSE and
Arch. `packaging/linux.sh` then packages that one build each way on the runner, with
[fpm](https://fpm.readthedocs.io) and [appimagetool](https://github.com/AppImage/appimagetool):

| File | For | Installs to |
| --- | --- | --- |
| `.deb` | Debian, Ubuntu, Mint, Pop!_OS | `/opt/prherd`, with `prherd` on the PATH and a menu entry |
| `.rpm` | Fedora, RHEL, Rocky, Alma, openSUSE | the same |
| `.pkg.tar.zst` | Arch, Manjaro, EndeavourOS (`pacman -U`) | the same |
| `.AppImage` | any other distribution | nowhere: `chmod +x` it and run it |
| `.tar.gz` | anywhere | nowhere: unpack it and run `prherd/prherd` |

The app carries its own Tk and X11 libraries, but not `libxcb` or fonts, which every desktop
has. The `.deb`, `.rpm` and Arch packages depend on them, so a minimal install fetches them.
Each package was installed on a fresh Debian 11, Ubuntu 24.04, Rocky 9, Fedora or Arch and
opened its window.

`packaging/build.py` does the build on each runner, the same way it runs locally:

```sh
python3 -m pip install -r packaging/requirements.txt
python3 packaging/build.py --version 1.2.0
```

On Linux, `bash packaging/linux.sh 1.2.0` then makes the packages in `out/`.

It writes the version into a copy of `prherd.py`, makes the platform's icon from
`assets/prherd.png` (`.icns` on macOS, `.ico` on Windows), and runs PyInstaller. The
icon also goes inside the app, so the window shows it.

## Signing secrets

Add these under **Settings → Secrets and variables → Actions → Secrets**. A release
fails without the macOS ones, unless the repository variable `ALLOW_UNSIGNED_RELEASES` is
`true`. In that case the macOS build is ad-hoc signed, with a warning. Pull request builds
are never signed. [Setting up macOS signing](#setting-up-macos-signing) walks through
getting each one.

| Secret | What it is |
| --- | --- |
| `MACOS_CERTIFICATE_P12` | Your **Developer ID Application** certificate and its private key, exported from Keychain Access as `.p12`, then `base64 -i cert.p12 \| pbcopy` |
| `MACOS_CERTIFICATE_PASSWORD` | The password you set on that export |
| `MACOS_SIGNING_IDENTITY` | The certificate's name, like `Developer ID Application: Your Name (TEAMID1234)` (`security find-identity -v -p codesigning`) |
| `APPLE_API_KEY` | An App Store Connect API key's `.p8` file, as its text, for notarization |
| `APPLE_API_KEY_ID` | That key's ID |
| `APPLE_API_ISSUER_ID` | The issuer ID shown above the keys in App Store Connect |
| `OPENROUTER_API_KEY` | Required. Lets a free model write the release notes (below) |

The macOS certificate goes into a temporary keychain that's deleted when the job ends.
The app is signed with the hardened runtime and `packaging/entitlements.plist`, then the
DMG is signed, notarized with `notarytool` and stapled. Notarization signs in with the
API key, so no Apple ID or app-specific password is involved. The key is written to a
file only for the `notarytool` call and deleted after.

## Setting up macOS signing

Once, by the developer account's **Account Holder**. It takes about half an hour, plus
Apple's approval of the membership.

1. **Join the Apple Developer Program** at
   [developer.apple.com/programs](https://developer.apple.com/programs/enroll/) ($99 a year).
   An individual membership signs as your name; an organization one needs a D-U-N-S
   number and signs as the company.
2. **Make a certificate signing request** on your Mac: Keychain Access → **Keychain
   Access** menu → **Certificate Assistant** → **Request a Certificate From a Certificate
   Authority**. Enter your email, choose **Saved to disk**, and save the `.certSigningRequest`.
3. **Create the certificate**: [Certificates, IDs &
   Profiles](https://developer.apple.com/account/resources/certificates/list) → **+** →
   **Developer ID Application** → the **G2 Sub-CA** → upload the request → **Download**.
   Double-click the `.cer` so it joins your login keychain, next to the private key the
   request made. (Xcode can do steps 2 and 3 in one: **Settings → Accounts → Manage
   Certificates → + → Developer ID Application**.)
4. **Check it and copy its name**:
   ```sh
   security find-identity -v -p codesigning
   ```
   The line that says `Developer ID Application: Your Name (TEAMID1234)` is the identity.
   Everything inside the quotes is `MACOS_SIGNING_IDENTITY`. If you already have one,
   start here.
5. **Export it with its key**: Keychain Access → **login** → **My Certificates**, expand
   the Developer ID Application certificate so its private key shows, select both,
   **File → Export Items…**, save as `prherd.p12`, and set a password. That password is
   `MACOS_CERTIFICATE_PASSWORD`.
6. **Make an API key for notarization**: [App Store Connect](https://appstoreconnect.apple.com)
   → **Users and Access** → **Integrations** → **App Store Connect API** → **Team Keys**.
   The first time, request access, which is granted straight away. Then **+**, name it
   `prherd notarization`, give it the **Developer** role, and **Generate**.
   - **Download** the `.p8` file. Apple lets you download it only once.
   - The key's ID is in its row: `APPLE_API_KEY_ID`.
   - The **Issuer ID** above the list is `APPLE_API_ISSUER_ID`.
7. **Add the six secrets** (`gh secret set` asks for each value when it isn't piped in):
   ```sh
   base64 -i prherd.p12 | gh secret set MACOS_CERTIFICATE_P12 -R pacnpal/prherd
   gh secret set MACOS_CERTIFICATE_PASSWORD -R pacnpal/prherd
   gh secret set MACOS_SIGNING_IDENTITY -R pacnpal/prherd
   gh secret set APPLE_API_KEY -R pacnpal/prherd < AuthKey_XXXXXXXXXX.p8
   gh secret set APPLE_API_KEY_ID -R pacnpal/prherd
   gh secret set APPLE_API_ISSUER_ID -R pacnpal/prherd
   ```
   Then delete `prherd.p12`, the `.certSigningRequest` and the `.p8`. The certificate
   stays in your keychain, and a lost key can be revoked and replaced in App Store Connect.
8. **Try it with a prerelease**: run the workflow by hand with a version like
   `1.0.0-rc.1`. In the macOS job's log, `notarytool` should end with `status: Accepted`,
   and `spctl` should say `source=Notarized Developer ID`. Then open the DMG from the
   release on a Mac: it should open with no warning.

The certificate lasts five years. When it's renewed, repeat steps 2 to 5 and update
`MACOS_CERTIFICATE_P12`, `MACOS_CERTIFICATE_PASSWORD` and `MACOS_SIGNING_IDENTITY`.
If notarization fails, the log names the file Apple rejected; `xcrun notarytool log
<submission id> --key AuthKey.p8 --key-id … --issuer …` gives the full reasons.

## Windows isn't code-signed

The Windows build ships unsigned, on purpose. A Windows code-signing certificate costs
hundreds of dollars a year, and since mid-2023 it has to live on a hardware token or a
cloud HSM, so it can't simply be stored as a secret. Signing also wouldn't stop the first
warning: SmartScreen trusts a new certificate only after enough people have run what it
signed.

So when someone runs a downloaded installer or `prherd.exe`, Windows says it "protected your
PC". Choose **More info**, then **Run anyway**. Each release's notes say this, and
`SHA256SUMS.txt` lets anyone check a file is the one the workflow built. `winget install
pacnpal.prherd` doesn't get the prompt, since winget downloads the installer itself and Windows
doesn't mark it as coming from the internet.

The free route to signing is [SignPath Foundation](https://signpath.org), which signs open source
projects' release builds with its own certificate. It needs the MIT license prherd has now, a
"Code signing policy" section in the README naming who commits, reviews and approves releases, and
an approval in SignPath for each release. The cheapest paid route is Certum's Open Source Code
Signing certificate in the cloud, about €49 a year. Either way, sign `dist\prherd\prherd.exe` in a
step before **Package (Windows)**, and the installer after it, so both carry the signature.

## winget

The `winget` job runs after a release that isn't a prerelease. It downloads Microsoft's
[wingetcreate](https://github.com/microsoft/winget-create), checks it's signed by Microsoft, and opens
a pull request on [microsoft/winget-pkgs](https://github.com/microsoft/winget-pkgs) that moves the
`pacnpal.prherd` package to the new version's three installers. Microsoft's bots validate it and a
moderator merges it, usually within a few days. Until then `winget install` gets the old version.

It needs two things done once:

1. **Submit the first version by hand.** `wingetcreate update` only updates a package that's already
   in winget-pkgs. On a Windows machine, with the first release that has the `-setup.exe` files:

   ```powershell
   winget install wingetcreate
   wingetcreate new https://github.com/pacnpal/prherd/releases/download/v<version>/prherd-<version>-windows-x64-setup.exe https://github.com/pacnpal/prherd/releases/download/v<version>/prherd-<version>-windows-arm64-setup.exe https://github.com/pacnpal/prherd/releases/download/v<version>/prherd-<version>-windows-x86-setup.exe
   ```

   Use `pacnpal.prherd` as the package identifier, MIT as the license, and let it submit the pull
   request. It signs you in to GitHub in the browser.
2. **Add the `WINGET_TOKEN` secret**: a classic personal access token with the `public_repo` scope,
   from the GitHub account that should open the pull requests. wingetcreate forks winget-pkgs into
   that account the first time.

Without the secret the job skips itself with a notice, so releases work either way.

## Signing in to GitHub

Every build signs in through the same GitHub OAuth app, whose client ID is `CLIENT_ID` in
`prherd.py`. A client ID isn't a secret, and the device flow prherd uses has no client
secret, so nothing about it goes in the workflow's secrets. The app needs **Enable Device
Flow** checked in its settings on GitHub (Settings → Developer settings → OAuth Apps). If it's
ever unchecked, sign-in fails with "prherd's GitHub app can't sign in this way right now" and
people have to paste a token.

The packaged apps carry their own OpenSSL, which looks for CA certificates where the build
machine kept them. On macOS and on other Linux distributions that's nowhere, so `tls()` in
`prherd.py` loads the system's roots from the usual places instead. If a release can't reach
GitHub at all on some system, check that first.

## Release notes

[`pacnpal/free-ai-release-notes`](https://github.com/marketplace/actions/free-ai-release-notes)
writes the title and notes from every commit since the previous `v*` tag (merge commits
left out). It uses free OpenRouter models with `OPENROUTER_API_KEY`:

- The title is `v1.2.0 - ` plus a short summary of the release.
- **Breaking changes come first.** Commits marked `feat!:` or carrying a
  `BREAKING CHANGE:` footer are sent to the model as ones it must list there, with what
  to do when upgrading. If it leaves one out, the action only logs a warning, so check
  the run's log for it and that each flagged change made it into the notes.
- Then come New Features, Bug Fixes, Performance, Documentation and Maintenance, as they
  apply, and the Full Changelog link.
- The workflow adds the download table under the notes.

A release fails without the key. If every model fails, the notes fall back to GitHub's
generated notes or a plain commit list, titled with the tag. Check the notes on the release page after
publishing, since a model wrote them.

Each pull request's run previews the notes its changes would get, in the **Preview
release notes** job's summary.
