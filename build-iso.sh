#!/usr/bin/env bash
# Build build/cloud-console-installer.iso: Ubuntu 26.04 LTS live-server + autoinstall + Cloud Console scripts.
# ISO surgery runs in a debian:trixie container (podman), so no host tooling is needed.
set -euo pipefail
cd "$(dirname "$0")"

WORK=build/iso-work
OUT=build/cloud-console-installer.iso
MIRROR=https://releases.ubuntu.com/26.04
mkdir -p "$WORK"

curl -fsSL "$MIRROR/SHA256SUMS" -o "$WORK/SHA256SUMS"
ISO_NAME=$(grep -o 'ubuntu-26\.04[.0-9]*-live-server-amd64\.iso' "$WORK/SHA256SUMS" | sort -V | tail -1)
[ -n "$ISO_NAME" ] || { echo "no live-server ISO listed at $MIRROR"; exit 1; }
if [ ! -f "$WORK/$ISO_NAME" ]; then
  curl -fL "$MIRROR/$ISO_NAME" -o "$WORK/$ISO_NAME.part" && mv "$WORK/$ISO_NAME.part" "$WORK/$ISO_NAME"
fi
(cd "$WORK" && grep " \*\?$ISO_NAME\$" SHA256SUMS | sha256sum -c -)

rm -rf "$WORK/payload" && mkdir -p "$WORK/payload"
cp -a payload "$WORK/payload/gfn"
cp VERSION "$WORK/payload/gfn/VERSION"
cp -a autoinstall "$WORK/payload/autoinstall"

podman run --rm -v "$PWD/$WORK:/w:Z" -e ISO="$ISO_NAME" docker.io/library/debian:trixie bash -euc '
  apt-get update -qq && apt-get install -y -qq xorriso >/dev/null
  cd /w && rm -rf x && mkdir x
  xorriso -osirrox on -indev "$ISO" -extract /boot/grub/grub.cfg x/grub.cfg 2>/dev/null
  chmod u+w x/grub.cfg
  # UEFI and BIOS both boot GRUB on Ubuntu ISOs: default straight into the autoinstall after 3s.
  { echo "set default=0"; echo "set timeout=3"
    echo "menuentry \"Install Cloud Console (you pick the disk)\" {"
    echo "  set gfxpayload=keep"
    echo "  linux /casper/vmlinuz quiet autoinstall \"ds=nocloud;s=/cdrom/autoinstall/\" ---"
    echo "  initrd /casper/initrd"; echo "}"
    grep -v "^set default\|^set timeout" x/grub.cfg; } > x/grub.new.cfg
  rm -f out.iso
  xorriso -indev "$ISO" -outdev out.iso \
    -map x/grub.new.cfg /boot/grub/grub.cfg \
    -map payload/gfn /gfn \
    -map payload/autoinstall /autoinstall \
    -boot_image any replay
'
mv "$WORK/out.iso" "$OUT"
ls -lh "$OUT"
echo "Write to USB: sudo dd if=$OUT of=/dev/sdX bs=4M status=progress conv=fsync"
