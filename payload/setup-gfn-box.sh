#!/usr/bin/env bash
# Cloud Console: turns an Ubuntu 26.04 LTS server install into a cloud/PC game-streaming box. Boots
# straight into GeForce NOW, Boosteroid, Moonlight or Steam (whichever was used last), full-screen
# under sway.
# Bluetooth: gamepads auto-pair when none is connected; F12 / hold View+Menu opens a pairing menu.
# Runs from the installer (curtin in-target) or by hand on an installed box.
# Usage (as root): ./setup-gfn-box.sh   (run from the folder holding the other payload files)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
USER_NAME=gfn

[[ $EUID -eq 0 ]] || { echo "run as root"; exit 1; }
export DEBIAN_FRONTEND=noninteractive
REPO=NickUK12/cloud-console
VERSION=$(cat "$HERE/VERSION" 2>/dev/null || cat "$HERE/../VERSION" 2>/dev/null || echo 0)

# Thin installer: if GitHub has a newer release than the copy on this disc, run that instead, so
# an old USB stick still installs the current appliance. Falls back to the bundled copy offline.
if [ -z "${GFN_NO_FETCH:-}" ]; then
  if json=$(curl -fsSL -m 20 "https://api.github.com/repos/$REPO/releases/latest" 2>/dev/null); then
    tag=$(python3 -c 'import json,sys;print(json.load(sys.stdin)["tag_name"])' <<<"$json" 2>/dev/null)
    url=$(python3 -c 'import json,sys;print(json.load(sys.stdin)["tarball_url"])' <<<"$json" 2>/dev/null)
    latest=${tag#v}
    if [ -n "$latest" ] && [ "$latest" != "$VERSION" ] && \
       [ "$(printf '%s\n%s\n' "$latest" "$VERSION" | sort -V | tail -1)" = "$latest" ]; then
      echo "Newer appliance release on GitHub ($latest, disc has $VERSION): using it"
      tmp=$(mktemp -d)
      if curl -fsSL -m 120 "$url" | tar xz -C "$tmp" --strip-components=1; then
        GFN_NO_FETCH=1 exec bash "$tmp/payload/setup-gfn-box.sh"
      fi
      echo "Download failed; installing the bundled $VERSION"
    fi
  fi
fi
echo "Installing GFN appliance $VERSION"

apt-get update
apt-get install -y --no-install-recommends \
  curl python3 \
  sway swaybg xwayland x11-xserver-utils seatd locales \
  linux-firmware mesa-va-drivers mesa-vulkan-drivers libgl1-mesa-dri vainfo radeontop \
  pipewire pipewire-pulse wireplumber pipewire-audio libspa-0.2-bluetooth \
  xdg-utils flatpak xdg-desktop-portal xdg-desktop-portal-wlr xdg-desktop-portal-gtk xdg-user-dirs \
  bluez python3-dbus python3-gi python3-evdev python3-pygame \
  dbus-user-session fonts-noto-core fonts-noto-color-emoji \
  steam-devices iwd python3-qrcode iw \
  rtkit ethtool mako-notifier libnotify-bin librsvg2-bin v4l-utils inputattach \
  ca-certificates sudo openssh-server avahi-daemon libnss-mdns

# GFN reads the system locale from /etc/default/locale.
locale-gen en_GB.UTF-8 >/dev/null || true
update-locale LANG=en_GB.UTF-8

# Intel graphics too, so the same ISO works on an Intel box.
if lspci -nn 2>/dev/null | grep -Ei 'vga|display' | grep -qi intel; then
  apt-get install -y --no-install-recommends intel-media-va-driver-non-free || apt-get install -y intel-media-va-driver
fi

# Nothing in the background: no snaps, no cloud-init on every boot.
apt-get purge -y snapd 2>/dev/null || true
touch /etc/cloud/cloud-init.disabled 2>/dev/null || true

# Flathub first: the GeForce NOW app's runtime (org.freedesktop.Platform) comes from there.
flatpak remote-add --system --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
# Official GeForce NOW app, system-wide (so root can update it).
flatpak remote-add --system --if-not-exists GeForceNOW \
  https://international.download.nvidia.com/GFNLinux/flatpak/geforcenow.flatpakrepo
flatpak install --system -y --noninteractive GeForceNOW com.nvidia.geforcenow
# Steam (Flathub), run in Big Picture mode: Remote Play from your own PC. The full client rather
# than the Steam Link app, because Valve's Pyrowave codec (high-bandwidth, low-latency, LAN) is
# only in the Steam client beta. Switch apps from the system menu.
flatpak install --system -y --noninteractive flathub com.valvesoftware.Steam
# Extra game disks (Menu > Settings > Storage) are mounted under /mnt/games-*: let Steam see them.
flatpak override --system --filesystem=/mnt com.valvesoftware.Steam
# A browser for NVIDIA's sign-in page: GFN opens it with xdg-open and gets the result back on
# http://localhost:2259. Opens full-screen over GFN; Alt+F4 closes it after signing in.
flatpak install --system -y --noninteractive flathub org.mozilla.firefox
# Moonlight: streams from Sunshine on your PC. Works where Steam Remote Play can't capture
# (KDE Wayland + NVIDIA hosts give Steam a black screen).
flatpak install --system -y --noninteractive flathub com.moonlight_stream.Moonlight
# Boosteroid: official Linux client, a .deb (not on Flathub). Uses a copy placed next to this script
# (payload/extras/boosteroid*.deb) if there is one, else tries Boosteroid's own download. Skipped,
# not fatal, if neither works: it can be added later the same way, then re-run this script.
BOOST_DEB=$(ls "$HERE"/extras/boosteroid*.deb 2>/dev/null | head -1 || true)
if [ -z "$BOOST_DEB" ]; then
  BOOST_DEB=/tmp/boosteroid-install-x64.deb
  curl -fsSL -m 120 -o "$BOOST_DEB" https://boosteroid.com/linux/installer/boosteroid-install-x64.deb 2>/dev/null || BOOST_DEB=""
fi
if [ -n "$BOOST_DEB" ] && dpkg-deb -I "$BOOST_DEB" >/dev/null 2>&1; then
  apt-get install -y "$BOOST_DEB" || echo "Boosteroid: install failed, skipped"
else
  echo "Boosteroid: no installer available (put boosteroid*.deb in payload/extras/), skipped"
fi
# Greenlight (Xbox Cloud Gaming) is not part of the appliance for now: remove it if an older version installed it.
flatpak uninstall --system -y --noninteractive io.github.unknownskl.greenlight 2>/dev/null || true

id "$USER_NAME" &>/dev/null || useradd -m -s /bin/bash "$USER_NAME"
for g in video render input audio bluetooth sudo; do getent group $g >/dev/null || groupadd -r $g; done
usermod -aG video,render,input,audio,bluetooth,sudo "$USER_NAME"

# Scripts and config.
install -d /usr/local/lib/gfn /etc/gfn
install -m 644 "$HERE/gfnbt.py" "$HERE/btmenu.py" "$HERE/powermenu.py" "$HERE/splash.py" /usr/local/lib/gfn/
install -m 755 "$HERE/gfn-btpair" "$HERE/gfn-btmenu" "$HERE/gfn-overlay" "$HERE/gfn-hotkeys" "$HERE/gfn-bt" "$HERE/gfn-kiosk" "$HERE/gfn-app-loop" "$HERE/gfn-update" "$HERE/gfn-admin" "$HERE/gfn-switch" "$HERE/gfn-tune" "$HERE/gfn-cec" "$HERE/gfn-type" /usr/local/bin/
install -D -m 644 "$HERE/branding/wordmark.png" /usr/share/gfn/branding/wordmark.png
install -D -m 644 "$HERE/branding/logo-512.png" /usr/share/gfn/branding/logo-512.png
# app logo shapes for the menu cards (Simple Icons, CC0); fetched rather than shipped in the repo
mkdir -p /usr/share/gfn/glyphs
for g in nvidia steam; do
  [ -s /usr/share/gfn/glyphs/$g.svg ] || curl -fsSL --max-time 20 -o /usr/share/gfn/glyphs/$g.svg \
    "https://cdn.jsdelivr.net/npm/simple-icons@13/icons/$g.svg" || rm -f /usr/share/gfn/glyphs/$g.svg
done
rm -rf /home/$USER_NAME/.cache/gfn-appliance/icons
rm -rf /home/$USER_NAME/.cache/gfn-appliance/splash-*.png  # loading screens redraw with the new look
install -m 644 "$HERE/sway.config" /etc/gfn/sway.config
install -m 644 "$HERE/mako.config" /etc/gfn/mako.config
install -m 755 "$HERE/xdg-open" /usr/local/bin/xdg-open
# Sound out of HDMI (the TV) by default, not the analogue jack.
install -D -m 644 "$HERE/51-gfn-hdmi-audio.conf" /etc/wireplumber/wireplumber.conf.d/51-gfn-hdmi-audio.conf

echo "$VERSION" > /etc/gfn/version
# The on-screen Settings menu runs updates as the kiosk user: allow just that, without a password.
# Same for gfn-admin: Wi-Fi, saving logs to USB, factory reset.
echo "$USER_NAME ALL=(root) NOPASSWD: /usr/local/bin/gfn-update, /usr/local/bin/gfn-admin" > /etc/sudoers.d/gfn-update
chmod 440 /etc/sudoers.d/gfn-update

# Let the kiosk user drive BlueZ (pair/trust/remove) from the menu.
cat > /etc/dbus-1/system.d/gfn-bluetooth.conf <<EOF
<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <policy user="$USER_NAME">
    <allow send_destination="org.bluez"/>
  </policy>
</busconfig>
EOF

# BlueZ: power on at boot, reconnect fast, accept re-pairing of pads that forget their bond.
BTCONF=/etc/bluetooth/main.conf
set_bt() { # key value section
  if grep -qE "^#?\s*$1\s*=" "$BTCONF"; then sed -i -E "s|^#?\s*$1\s*=.*|$1 = $2|" "$BTCONF"
  else sed -i "/^\[$3\]/a $1 = $2" "$BTCONF"; fi
}
grep -q '^\[Policy\]' "$BTCONF" || printf '\n[Policy]\n' >> "$BTCONF"
set_bt ControllerMode dual General
set_bt FastConnectable true General
set_bt JustWorksRepairing always General
set_bt AutoEnable true Policy

# Wi-Fi (Settings > Network > Wi-Fi): iwd handles DHCP for Wi-Fi itself and leaves the wired
# connection (netplan/networkd) alone.
mkdir -p /etc/iwd
printf '[General]\nEnableNetworkConfiguration=true\n\n[DriverQuirks]\nPowerSaveDisable=*\n' > /etc/iwd/main.conf

# ---- Performance
# CPU governor, Energy-Efficient Ethernet off, wake-from-sleep sources: at every boot.
cat > /etc/systemd/system/gfn-tune.service <<'EOT'
[Unit]
Description=GFN appliance: performance tuning (CPU governor, network, wake sources)
After=network-pre.target

[Service]
Type=oneshot
ExecStart=/usr/local/bin/gfn-tune

[Install]
WantedBy=multi-user.target
EOT
# Bigger network buffers: fewer dropped packets in high-bitrate streams (Moonlight at 100+ Mb/s).
cat > /etc/sysctl.d/60-gfn-streaming.conf <<'EOT'
net.core.rmem_max = 33554432
net.core.wmem_max = 33554432
net.core.rmem_default = 4194304
net.core.netdev_max_backlog = 5000
# zram swap (below): compressed RAM is cheap to swap to, so let the kernel use it early instead of
# dropping file cache; no read-ahead clustering for a RAM device.
vm.swappiness = 150
vm.page-cluster = 0
EOT
# zram: half the RAM as compressed swap (zstd). The 2200G shares RAM with its GPU, so a memory
# spike from the app (Chromium-based GFN, Steam) gets squeezed into zram instead of stuttering.
if apt-get install -y --no-install-recommends systemd-zram-generator; then
  cat > /etc/systemd/zram-generator.conf <<'EOT'
[zram0]
zram-size = ram / 2
compression-algorithm = zstd
EOT
  systemctl daemon-reload
  systemctl start systemd-zram-setup@zram0.service 2>/dev/null || true
elif apt-get install -y --no-install-recommends zram-tools; then
  printf 'ALGO=zstd\nPERCENT=50\n' > /etc/default/zramswap
  systemctl restart zramswap 2>/dev/null || true
else
  echo "zram not available: skipped"
fi
sysctl -q --system || true
# The streaming app runs at nice -5 (gfn-app-loop); audio threads get real-time priority via rtkit.
printf '%s - nice -10\n%s - rtprio 20\n' "$USER_NAME" "$USER_NAME" > /etc/security/limits.d/gfn.conf
# Nothing waking up mid-game: no apt/motd/man-db timers (updates are run from Settings instead), no
# waiting for the network at boot.
for t in apt-daily.timer apt-daily-upgrade.timer motd-news.timer man-db.timer dpkg-db-backup.timer \
         fwupd-refresh.timer e2scrub_all.timer xfs_scrub_all.timer; do
  systemctl disable --now "$t" 2>/dev/null || true
done
for u in unattended-upgrades.service ModemManager.service multipathd.service multipathd.socket; do
  systemctl disable --now "$u" 2>/dev/null || true
done
systemctl mask systemd-networkd-wait-online.service 2>/dev/null || true
sed -i 's/^ENABLED=1/ENABLED=0/' /etc/default/motd-news 2>/dev/null || true

# ---- TV remote / power over HDMI-CEC (only does anything with a Pulse-Eight USB-CEC adapter)
cat > /etc/systemd/system/gfn-cec.service <<'EOT'
[Unit]
Description=GFN appliance: HDMI-CEC (TV on at start, standby at shutdown, remote control)
After=systemd-udev-settle.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/bin/gfn-cec start
ExecStop=/usr/local/bin/gfn-cec stop

[Install]
WantedBy=multi-user.target
EOT
# Plugged in later: start it then too.
echo 'ACTION=="add", SUBSYSTEM=="tty", ATTRS{idVendor}=="2548", ATTRS{idProduct}=="1002", TAG+="systemd", ENV{SYSTEMD_WANTS}+="gfn-cec.service"' \
  > /etc/udev/rules.d/70-gfn-cec.rules

# Auto-pair agent + gamepad pairing daemon.
cat > /etc/systemd/system/gfn-btpair.service <<'EOF'
[Unit]
Description=GFN appliance: Bluetooth agent and gamepad auto-pairing
After=bluetooth.service
Requires=bluetooth.service

[Service]
ExecStart=/usr/bin/python3 /usr/local/bin/gfn-btpair
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

# Keep the app current: weekly at 04:00.
cat > /etc/systemd/system/gfn-update.service <<'EOF'
[Unit]
Description=Update GeForce NOW, Steam and Moonlight Flatpaks
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/bin/flatpak update --system -y --noninteractive
EOF
cat > /etc/systemd/system/gfn-update.timer <<'EOF'
[Unit]
Description=Weekly GeForce NOW update

[Timer]
OnCalendar=Mon *-*-* 04:00:00
Persistent=true

[Install]
WantedBy=timers.target
EOF

# Autologin on tty1; the kiosk starts only there (SSH logins get a normal shell).
mkdir -p /etc/systemd/system/getty@tty1.service.d
cat > /etc/systemd/system/getty@tty1.service.d/autologin.conf <<EOF
[Service]
ExecStart=
ExecStart=-/sbin/agetty --autologin $USER_NAME --noclear %I \$TERM
EOF
cat > "/home/$USER_NAME/.bash_profile" <<'EOF'
[ -f ~/.bashrc ] && . ~/.bashrc
if [ -z "$WAYLAND_DISPLAY" ] && [ -z "$DISPLAY" ] && [ "$(tty)" = "/dev/tty1" ]; then
  exec /usr/local/bin/gfn-kiosk
fi
EOF
chown "$USER_NAME:$USER_NAME" "/home/$USER_NAME/.bash_profile"
su - "$USER_NAME" -c xdg-user-dirs-update || true
# Web links (GFN's sign-in) open in Firefox.
install -d -o "$USER_NAME" -g "$USER_NAME" "/home/$USER_NAME/.config"
cat > "/home/$USER_NAME/.config/mimeapps.list" <<'EOM'
[Default Applications]
x-scheme-handler/http=org.mozilla.firefox.desktop
x-scheme-handler/https=org.mozilla.firefox.desktop
text/html=org.mozilla.firefox.desktop
EOM
chown "$USER_NAME:$USER_NAME" "/home/$USER_NAME/.config/mimeapps.list"
# Opt Steam into the client beta (Pyrowave) before its first start. The file name is Steam's own.
SB="/home/$USER_NAME/.var/app/com.valvesoftware.Steam/.local/share/Steam/package"
mkdir -p "$SB" && echo publicbeta > "$SB/beta"
chown -R "$USER_NAME:$USER_NAME" "/home/$USER_NAME/.var"

# The power button opens the on-screen power menu (via sway) instead of cutting power straight away.
mkdir -p /etc/systemd/logind.conf.d
printf '[Login]\nHandlePowerKey=ignore\n' > /etc/systemd/logind.conf.d/gfn.conf

# Quiet, instant boot. disable_ertm helps older Xbox One controller firmware over Bluetooth.
if [ -f /etc/default/grub ]; then
  sed -i 's/^GRUB_TIMEOUT=.*/GRUB_TIMEOUT=0/' /etc/default/grub
  sed -i 's/^GRUB_TIMEOUT_STYLE=.*/GRUB_TIMEOUT_STYLE=hidden/' /etc/default/grub
  sed -i 's/^GRUB_CMDLINE_LINUX_DEFAULT=.*/GRUB_CMDLINE_LINUX_DEFAULT="quiet splash loglevel=3 bluetooth.disable_ertm=1 mitigations=off preempt=full btusb.enable_autosuspend=0"/' /etc/default/grub
  update-grub || true
fi
echo 'options bluetooth disable_ertm=1' > /etc/modprobe.d/gfn-bluetooth.conf

systemctl enable bluetooth ssh avahi-daemon iwd rtkit-daemon gfn-tune gfn-cec gfn-btpair.service gfn-update.timer
systemctl set-default multi-user.target

echo "Cloud Console set up. Reboot to start."
