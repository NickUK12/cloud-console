#!/usr/bin/env bash
# Test the installer ISO in a UEFI QEMU VM with a 32 GB disk (GFN runtime is large) (sparse). First run installs from the ISO;
# later runs (pass "boot") start the installed system. A window opens; SSH via: ssh -p 2223 gfn@localhost
# Vulkan (needed by GeForce NOW) is passed through with virtio-gpu Venus.
set -euo pipefail
cd "$(dirname "$0")"
DISK=build/iso-work/test-disk.img
VARS=build/iso-work/OVMF_VARS.fd
[ -f "$DISK" ] || truncate -s 32G "$DISK"
[ -f "$VARS" ] || cp /usr/share/edk2/ovmf/OVMF_VARS.fd "$VARS"
CD=(-cdrom build/cloud-console-installer.iso -boot d)
[ "${1:-}" = boot ] && CD=()
exec qemu-system-x86_64 -enable-kvm -machine q35,memory-backend=mem -cpu host -smp 4 -m 4096 \
  -object memory-backend-memfd,id=mem,size=4096M,share=on \
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/edk2/ovmf/OVMF_CODE.fd \
  -drive if=pflash,format=raw,file="$VARS" \
  -drive file="$DISK",format=raw,if=virtio \
  -device virtio-vga-gl,hostmem=4G,blob=true,venus=true -display gtk,gl=on \
  -nic user,model=virtio-net-pci,hostfwd=tcp::2223-:22 \
  -audiodev pipewire,id=a -device intel-hda -device hda-duplex,audiodev=a \
  "${CD[@]}"
