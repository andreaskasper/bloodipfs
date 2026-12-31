#!/bin/sh
# Installs bloodipfs from the latest release on GitHub, after checking its hash.
#
#   curl -fsSL https://raw.githubusercontent.com/andreaskasper/bloodipfs/main/install.sh | sh
#
# BIPFS_VERSION=0.4.0 picks a version, PREFIX=/usr/local another place than ~/.local.
set -eu

repo=https://github.com/andreaskasper/bloodipfs
prefix=${PREFIX:-$HOME/.local}

die() { echo "install: $*" >&2; exit 1; }

[ "$(uname -s)" = Linux ] || die "the ready-made programs are for Linux. Docker works elsewhere: $repo#quick-start"
case $(uname -m) in
    x86_64) arch=amd64 ;;
    aarch64 | arm64) arch=arm64 ;;
    *) die "there is no program for $(uname -m)" ;;
esac
for tool in curl tar sha256sum; do command -v $tool >/dev/null || die "needs $tool"; done

version=${BIPFS_VERSION:-}
if [ -z "$version" ]; then
    # The address of the latest release ends in its tag.
    version=$(curl -fsSLI -o /dev/null -w '%{url_effective}' "$repo/releases/latest")
    version=${version##*/v}
fi
name=bloodipfs-$version-linux-$arch
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
curl -fsSL -o "$tmp/$name.tar.gz" "$repo/releases/download/v$version/$name.tar.gz" || die "cannot download version $version"
curl -fsSL -o "$tmp/sums" "$repo/releases/download/v$version/SHA256SUMS" || die "cannot download the checksums"
(cd "$tmp" && grep " [*]*$name.tar.gz\$" sums | sha256sum -c - >/dev/null) || die "the archive does not have the hash it should have"
tar -xzf "$tmp/$name.tar.gz" -C "$tmp"
"$tmp/$name/bloodipfs" version >/dev/null || die "the program does not run here; it needs glibc 2.34 or newer"
mkdir -p "$prefix/bin"
# A new file in place of the old one, so that a running node is not disturbed.
cp "$tmp/$name/bloodipfs" "$prefix/bin/.bloodipfs.new"
mv -f "$prefix/bin/.bloodipfs.new" "$prefix/bin/bloodipfs"
ln -sf bloodipfs "$prefix/bin/bipfs"
ln -sf bloodipfs "$prefix/bin/bloodfs"
echo "bloodipfs $version is in $prefix/bin, also as bipfs and bloodfs"
case ":$PATH:" in *":$prefix/bin:"*) ;; *) echo "add it to your PATH: export PATH=\"$prefix/bin:\$PATH\"" ;; esac
