"""Shared BlueZ (D-Bus) helpers for the GFN appliance's Bluetooth daemon and menu."""
import dbus

BUS = "org.bluez"
ADAPTER = "org.bluez.Adapter1"
DEVICE = "org.bluez.Device1"
PROPS = "org.freedesktop.DBus.Properties"
GAMEPAD_APPEARANCES = {0x03C4, 0x03C3}  # BLE gamepad, joystick


def bus():
    return dbus.SystemBus()


def objects(b):
    om = dbus.Interface(b.get_object(BUS, "/"), "org.freedesktop.DBus.ObjectManager")
    return om.GetManagedObjects(timeout=5)


def adapter_path(b):
    for path, ifaces in objects(b).items():
        if ADAPTER in ifaces:
            return path
    return None


def set_adapter(b, path, name, value):
    dbus.Interface(b.get_object(BUS, path), PROPS).Set(ADAPTER, name, value)


def is_gamepad(props):
    return str(props.get("Icon", "")) == "input-gaming" or int(props.get("Appearance", 0)) in GAMEPAD_APPEARANCES


def kind(props):
    if is_gamepad(props):
        return "gamepad"
    icon = str(props.get("Icon", ""))
    if icon.startswith("audio"):
        return "audio"
    if icon.startswith("input"):
        return "input"
    return "other"


def devices(b):
    """List of dicts: path, mac, name, kind, paired, connected, trusted. Unnamed devices skipped."""
    out = []
    for path, ifaces in objects(b).items():
        p = ifaces.get(DEVICE)
        if not p or "Name" not in p:
            continue
        out.append({
            "path": str(path),
            "mac": str(p.get("Address", "")),
            "name": str(p.get("Alias", p.get("Name"))),
            "kind": kind(p),
            "paired": bool(p.get("Paired", False)),
            "connected": bool(p.get("Connected", False)),
            "trusted": bool(p.get("Trusted", False)),
            "rssi": int(p.get("RSSI", -999)),
        })
    order = {"gamepad": 0, "input": 1, "audio": 2, "other": 3}
    out.sort(key=lambda d: (order[d["kind"]], -d["rssi"], d["name"].lower()))
    return out


def device(b, path):
    return dbus.Interface(b.get_object(BUS, path), DEVICE)


def trust(b, path):
    dbus.Interface(b.get_object(BUS, path), PROPS).Set(DEVICE, "Trusted", dbus.Boolean(True))


def pair_trust_connect(b, path, timeout=40):
    """Blocking. Raises dbus.DBusException on failure (the agent lives in gfn-btpair)."""
    d = device(b, path)
    try:
        d.Pair(timeout=timeout)
    except dbus.DBusException as e:
        if "AlreadyExists" not in e.get_dbus_name():
            raise
    trust(b, path)
    try:
        d.Connect(timeout=timeout)
    except dbus.DBusException:
        pass  # many pads connect themselves right after pairing


def remove(b, path):
    ap = path.rsplit("/", 1)[0]
    dbus.Interface(b.get_object(BUS, ap), ADAPTER).RemoveDevice(path)
