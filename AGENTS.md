# Agent notes for prherd

## Releasing

Publish a release **only when asked to** ("release 1.2.0", "cut a release", "ship it").
Never start one on your own: not after a merge, a version bump, or a passing build.

When asked, run the Release workflow by hand with the version:

```bash
gh workflow run release.yml --repo pacnpal/prherd --ref main -f version=1.2.0
```

- The version is `X.Y.Z`, or `X.Y.Z-rc.1` for a prerelease, with no leading `v`. If
  the request doesn't name a version, look at the latest release
  (`gh release view --repo pacnpal/prherd --json tagName`) and ask which one to use.
- The workflow tags `v<version>` on the commit it runs on, builds macOS (arm64, x64),
  Windows (x64, arm64, x86; installer and zip) and Linux (x64, arm64; tar.gz, deb, rpm, pacman,
  AppImage, plus install.sh), and the web version's Docker image (pushed to ghcr.io/pacnpal/prherd),
  signs and notarizes the macOS apps, writes the notes and publishes the release. The image
  then gets its own release, `docker-v<version>`, with notes about the web version only. It
  refuses a tag that already exists. It never runs on its own: not on a push, a tag or a
  merge.
- To check the builds without publishing, add `-f dry-run=true`. That's how to test a
  change to the workflow or `packaging/`; run it on the branch with `--ref <branch>`.
- Find the run with `gh run list --repo pacnpal/prherd --workflow release.yml --limit 1`.
  When it finishes, give the release URL from
  `gh release view v<version> --repo pacnpal/prherd --json url`.

See [docs/releasing.md](docs/releasing.md) for the secrets the workflow needs and what it
builds.

## The web version

`backend/` (FastAPI) and `frontend/` (SvelteKit) are the web version, built into one image by `Dockerfile`.
The backend imports `prherd.py` as its engine, so a change there can break it: `make test` runs all three
suites. See [docs/web.md](docs/web.md).

- Its image is published only by Docker Release (`docker-release.yml`), which Release calls and which can be run
  by hand for a version that's already out. Running Docker Image by hand makes a `dev-` or `beta-` image, never a
  release's tags. Run either only when asked, like a release.
- The UI copies mcpelevator's design: its layout, tokens, themes and components. Keep new pages in that style.
