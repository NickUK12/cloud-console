# GFN Appliance

Turns a small PC into a living-room game-streaming box. It boots straight into a full-screen,
controller-driven app, with no desktop.

- **GeForce NOW**: NVIDIA's official Linux app.
- **Moonlight**: stream games from your own PC running [Sunshine](https://github.com/LizardByte/Sunshine).
- **Steam**: Big Picture mode (client beta, for Remote Play / Pyrowave).

Built on Ubuntu Server 26.04 LTS and sway. Tested on an AMD Ryzen 3 2200G (Vega 8). Intel graphics
are detected and set up too.

## Controller shortcuts

| Action | Controller | Keyboard |
|---|---|---|
| System menu: switch app, Bluetooth, Settings/updates, restart, shut down | Hold the **Xbox button 3 s** | Ctrl+Alt+Del or the power button |
| Bluetooth pairing menu | Hold **View + Menu 2 s** | F12 |
| Close a window (e.g. the sign-in browser) | | Alt+F4 |

Gamepads in pairing mode are paired automatically whenever no controller is connected.

## Make the installer

You build the ISO yourself (it is 2.8 GB, too big for GitHub Releases). You need Linux with
`podman` and `curl` (the ISO tools run inside a container):

```bash
git clone https://github.com/NickUK12/gfn-appliance
cd gfn-appliance
./build-iso.sh                 # downloads Ubuntu 26.04 server, writes build/gfn-installer.iso
sudo dd if=build/gfn-installer.iso of=/dev/sdX bs=4M status=progress conv=fsync
```

Boot the target PC from the USB stick, with **wired Ethernet** plugged in. The only question is which
disk to install to, and **that disk is erased**. Everything else is automatic and takes a while,
because the apps (several GB) are downloaded.

The installer is thin: if this repository has a newer release than the one on your stick, it
installs that instead. An old stick always installs the current version.

## Updates

**System menu → Settings → Check for updates** updates the appliance (from this repo's latest release),
the apps and Ubuntu's packages, then offers a restart if one is needed. Apps also update by themselves
every Monday at 04:00. Over SSH: `sudo gfn-update all` (or `code`, `apps`, `system`).

## After installing

- SSH: `ssh gfn@gfn.local`, password `gfn`. **Change it** with `passwd`: the default is public.
- GeForce NOW signs in through a browser window, so plug in a keyboard once. Steam can sign in with a QR code.
- Moonlight: if your PC isn't found automatically, choose *Add PC manually* and enter its IP address.

## Testing in a VM

`./test-vm.sh` installs into a QEMU VM; `./test-vm.sh boot` starts the installed system. GeForce NOW
needs Vulkan Video decoding, which the VM doesn't provide, so it only runs on real hardware.

## Releasing (maintainers)

Bump `VERSION`, commit, then `gh release create vX.Y.Z`. Boxes pick it up on their next update.
