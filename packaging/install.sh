#!/bin/sh
# Install prherd on Linux, from a GitHub release:
#
#   curl -fsSL https://github.com/pacnpal/prherd/releases/latest/download/install.sh | sh
#
# Picks the release's .deb, .rpm or Arch package for this machine, checks it against
# SHA256SUMS.txt and installs it with the system's package manager, which asks for sudo.
# Anywhere else, or with PRHERD_FORMAT=tar.gz, it unpacks the .tar.gz into ~/.local without sudo.
#
# The copy attached to a release installs that release; PRHERD_VERSION=1.2.0 picks another.
# Run from a checkout, it installs the latest release.
set -eu

repo=https://github.com/pacnpal/prherd
version="${PRHERD_VERSION:-@VERSION@}"  # the release workflow writes its version here
die() { echo "prherd: $*" >&2; exit 1; }
command -v curl >/dev/null || die "needs curl"

case "$version" in
  @*) version=$(curl -fsSLI -o /dev/null -w '%{url_effective}' "$repo/releases/latest") || die "can't reach GitHub"
      version="${version##*/v}" ;;
esac
case "$(uname -s)" in Linux) ;; *) die "this installs the Linux build; see $repo/releases for others" ;; esac
case "$(uname -m)" in
  x86_64 | amd64) arch=x64 ;;
  aarch64 | arm64) arch=arm64 ;;
  *) die "no build for $(uname -m); prherd ships for x86_64 and aarch64" ;;
esac

kind="${PRHERD_FORMAT:-}"
if [ -z "$kind" ]; then
  if command -v apt-get >/dev/null; then kind=deb
  elif command -v dnf >/dev/null || command -v zypper >/dev/null || command -v yum >/dev/null; then kind=rpm
  elif command -v pacman >/dev/null; then kind=pkg.tar.zst
  else kind=tar.gz
  fi
fi
case "$kind" in deb | rpm | pkg.tar.zst | tar.gz) ;; *) die "PRHERD_FORMAT is deb, rpm, pkg.tar.zst or tar.gz, not $kind" ;; esac

file="prherd-${version}-linux-${arch}.${kind}"
url="$repo/releases/download/v${version}"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
echo "Downloading $file"
curl -fL --progress-bar -o "$tmp/$file" "$url/$file" || die "no $file in release v$version"
curl -fsSL -o "$tmp/SHA256SUMS.txt" "$url/SHA256SUMS.txt" || die "no SHA256SUMS.txt in release v$version"
(cd "$tmp" && grep "  $file\$" SHA256SUMS.txt | sha256sum -c --quiet -) || die "$file doesn't match SHA256SUMS.txt"

sudo=""
[ "$(id -u)" = 0 ] || [ "$kind" = tar.gz ] || sudo=sudo
case "$kind" in
  deb) $sudo apt-get install -y "$tmp/$file" ;;
  rpm)
    if command -v dnf >/dev/null; then $sudo dnf install -y "$tmp/$file"
    elif command -v zypper >/dev/null; then $sudo zypper --non-interactive install --allow-unsigned-rpm "$tmp/$file"
    else $sudo yum install -y "$tmp/$file"
    fi ;;
  pkg.tar.zst) $sudo pacman -U --noconfirm "$tmp/$file" ;;
  tar.gz)
    share="${XDG_DATA_HOME:-$HOME/.local/share}"
    mkdir -p "$share/applications" "$HOME/.local/bin"
    rm -rf "$share/prherd"
    (cd "$share" && tar -xzf "$tmp/$file")  # GNU tar reads escapes in a -C path
    ln -sf "$share/prherd/prherd" "$HOME/.local/bin/prherd"
    # Exec takes a quoted path, escaped per the Desktop Entry spec, so a space in it still works.
    exe=$(printf '%s' "$share/prherd/prherd" | sed -e 's/\\/\\\\\\\\/g' -e 's/["`$]/\\\\&/g')
    { grep -v -e '^Exec=' -e '^Icon=' "$share/prherd/prherd.desktop"
      printf 'Exec="%s"\nIcon=%s\n' "$exe" "$share/prherd/prherd.png"
    } > "$share/applications/prherd.desktop"
    case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "Add ~/.local/bin to your PATH to run prherd from a terminal." ;; esac ;;
esac
echo "Installed prherd $version. Open it from your app menu, or run prherd."
