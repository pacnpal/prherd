# The web version

The web version is prherd in a container with a browser UI. It runs the same engine as the desktop app,
`prherd.py`, so it judges Codex's go-ahead and merges the same way. The difference is where it lives. It runs
all the time on a server or a NAS, and you check on it from any browser, your phone included.

It's a FastAPI backend and a SvelteKit app, built into one image. Its settings, repos and GitHub sign-ins are
kept in SQLite on the `/data` volume.

## Run it

With Docker Compose, from a checkout:

```sh
docker compose up -d
```

Then open <http://127.0.0.1:8080>. The compose file publishes the port on this machine's loopback only, so
nothing else on the network can reach it yet. See [Reaching it from elsewhere](#reaching-it-from-elsewhere) for
that.

Released images are on GHCR as `ghcr.io/pacnpal/prherd`, tagged with the version (`1.4.0`, `1.4`, `1`) and
`latest`, each pointing at the newest release it covers. A prerelease moves `beta`. To run one without the compose file:

```sh
docker run -d --name prherd -p 127.0.0.1:8080:8080 -v prherd-data:/data \
  -e PRHERD_TRUSTED_PROXIES=172.17.0.1/32 ghcr.io/pacnpal/prherd:latest
```

`PRHERD_TRUSTED_PROXIES` is Docker's default bridge gateway. A request from your browser reaches the container
from that address, so without it the container sees a stranger and answers 403. Trust only that one address,
and only while the port is published on `127.0.0.1`. If your Docker network uses a different gateway,
`docker network inspect bridge` shows it.

## First run

Connect a GitHub account, then add repos.

**GitHub accounts** has a code to approve at github.com/login/device, the same sign-in the desktop app uses. It
asks for the `repo` and `workflow` scopes. For GitHub Enterprise, open **Use a token, or GitHub Enterprise**,
give the host and paste a classic token with those scopes. Fine-grained tokens can't read check suites, so
they don't work.

You can connect as many accounts as you like, on as many hosts. Each repo is watched as the connected account
with the most access there (admin, then maintain, then write), and you can switch it per repo in
**Repositories**. Every poll, label, comment and merge for that repo goes out as that account. Disconnect one
and its repos move to another account that can see them.

`GH_TOKEN` (or `GH_ENTERPRISE_TOKEN` with `GH_HOST`) works too. It shows up as the host's default account and
can't be disconnected from the UI.

**Repositories** takes `owner/repo` or a URL. A local checkout path only works in the desktop app, since the
path would name the server's disk.

## What it does that the desktop app does

All of the window's features are here, in a browser's form:

- The pull request list, with the same six views, search, a repo filter, and counts for each. Show it as one
  list or in two columns, and fold any repo or all of them. This browser remembers both.
- A page for each pull request, with its status, merge readiness checks and timeline.
- Merge now, Request review, Don't merge, Allow merge, Update branch and Copy link, on one pull request or a
  selection. Merge now confirms first and merges only the head commit you saw.
- Repositories: add, picked from each account's repos or typed, remove and undo it, reorder, set inactive or
  active, Refresh (poll now without merging).
- Merging: Auto-merge, the Queue, Force and Admin modes, and the polling interval.
- A countdown to the next poll, in the top bar and on Poll now. Each browser can turn it off, under Merging.
- Activity, the log, with a filter by kind.
- A live log on Pull requests, like the window's Activity pane. It starts folded, and each browser remembers
  whether it's open. It follows new lines unless you scroll up, and has Pause, a filter by kind or text, Copy,
  Download and Clear.
- Notifications, shown by the browser for a merge, a new conflict, a failed lookup or Codex clearing a pull
  request. Each browser picks which ones it wants. Browsers only show notifications on https or localhost.
- A banner when GitHub stops taking an account's token. Its repos wait for it to be connected again, and the
  rest keep going.
- Light, dark or the system's theme, and the window's keys: ⌘K, Ctrl+K or / to search, Esc to clear, ⌘A or
  Ctrl+A to select every pull request listed.
- An optional MCP server, so an AI client can do all of this too. See [The MCP server](#the-mcp-server).

What stays in the desktop app is what only makes sense on your own computer: opening at login, the macOS menu
bar item, adding a local checkout and using gh's sign-in.

## Reaching it from elsewhere

The safe way is a tunnel or reverse proxy that does its own sign-in, like Tailscale or Cloudflare Tunnel. Name
the hostname it uses in `PRHERD_ALLOWED_HOSTS`. Once prherd can be reached from off this machine, it asks for
a sign-in token as well.

For a box on your home network (Unraid, a NAS), use host networking and `PRHERD_ALLOW_PRIVATE_LAN=true`. The
compose file has both, commented out. With host networking the container sees each client's real address, so
only devices with a private address get in, and only with the token. Bridge networking with a published port
can't tell a LAN device from anything else, since Docker hands the container its gateway's address for every
client.

Don't change the compose file's port to `8080:8080` while `PRHERD_TRUSTED_PROXIES` is set. That setting treats
everything arriving through the gateway as this machine, so an off-host request would get in without a token.

## The sign-in token

When the UI needs a token, the first start makes one and prints it to the log:

```sh
docker compose logs prherd | grep token
```

It's shown that once. If it's lost, mint another as the user that owns `/data`:

```sh
docker exec -u 10001 prherd python -m app.mint
```

`PRHERD_ADMIN_TOKEN` sets one that always works, for setups that can't read the log.

## The MCP server

prherd can serve its features as MCP tools, so a client like Claude Code can check on pull requests and act on
them. It's off until you turn it on in **MCP server**. That page has the address and the config to copy. It's
streamable HTTP, at `/mcp` on the same port:

```sh
claude mcp add --transport http prherd http://127.0.0.1:8080/mcp
```

It's reached the same way as the UI, so `PRHERD_ALLOWED_HOSTS` and the rest apply to it. When the UI needs a
sign-in token, so does `/mcp`, sent as `Authorization: Bearer <token>`. Make one for each client on the **MCP
server** page, and revoke it there when you're done with it. A token signs in to the UI too, so treat it like a
password. Clients that only sign in with OAuth can't connect when a token is needed.

The tools cover pull requests, repositories, merging, polling, activity and GitHub accounts. A client can change
the merge mode and merge a pull request, which can't be undone, so have it ask before it runs those. Merge now
needs the head commit the client saw, and acting on a pull request only works in a repo prherd watches. No tool
makes a sign-in token or turns the MCP server on or off.

## Settings

Everything you change in the UI is saved in `/data`. These are fixed when the container starts:

| Variable | Default | Description |
| --- | --- | --- |
| `PRHERD_REPOS` | | Repos to watch from the start, space- or comma-separated. Each is watched as the connected account that can merge there. One no account can see yet is added once one can. |
| `GH_TOKEN`, `GITHUB_TOKEN` | | A token for github.com or GHE.com, used as the default account. |
| `GH_ENTERPRISE_TOKEN`, `GITHUB_ENTERPRISE_TOKEN` | | A token for GitHub Enterprise Server. `GH_HOST` names the host. |
| `PRHERD_ALLOWED_HOSTS` | | Hostnames the UI may be reached by, comma-separated, like a tunnel's name. |
| `PRHERD_ALLOW_PRIVATE_LAN` | `false` | Let devices on the local network in by a private IP address. |
| `PRHERD_TRUSTED_PROXIES` | | Addresses treated as this machine, as CIDRs: the Docker gateway. Never a whole network. |
| `PRHERD_AUTH` | `auto` | When the sign-in token is required. `auto` is once the UI can be reached off this machine. `always` and `off` are as named. |
| `PRHERD_ADMIN_TOKEN` | | A sign-in token that always works. |
| `PRHERD_HOST`, `PRHERD_PORT` | `0.0.0.0`, `8080` in the image | Where the server listens. |
| `PUID`, `PGID` | `10001` | The user and group that own `/data`. On Unraid, 99 and 100. |
| `BOT_ID` | `199175422` | The GitHub user id whose go-ahead counts, as in the desktop app. |

## How the container is put together

The image is Debian slim with Python, a non-root `prherd` user (10001) and tini. The entrypoint starts as root
only long enough to give `/data` to that user and make it private (0700, files 0600), then drops root to run the
server. A healthcheck asks `/api/health`.

Every request has to name a host prherd knows in its Host header, and a browser's request has to come from one.
That stops a web page you visit from reaching prherd through DNS rebinding. Nothing that changes GitHub runs
without the sign-in token once one is required.

## Developing it

```sh
make dev-backend    # the API on 127.0.0.1:8080, reloading on change
make dev-frontend   # the UI on localhost:5173, sending /api to :8080
make test           # the desktop app's, the backend's and the frontend's tests
make docker         # build the image and run it with the compose file
```

The backend needs [uv](https://docs.astral.sh/uv/), the frontend Node 26.
