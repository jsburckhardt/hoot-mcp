#!/usr/bin/env bash
# Start an isolated Secret Service (gnome-keyring) on a private session bus inside the
# devcontainer, for live testing only. Idempotent. Never touches the host keyring.
# Prints the DBUS_SESSION_BUS_ADDRESS to use.
set -euo pipefail

RUN_DIR="/tmp/hoot-dev-runtime-$(id -u)"
BUS_SOCKET="$RUN_DIR/bus"
KEYRING_DIR="$HOME/.local/share/keyrings"
PASS_FILE="$KEYRING_DIR/.hoot-dev-password"
export DBUS_SESSION_BUS_ADDRESS="unix:path=$BUS_SOCKET"

mkdir -p "$RUN_DIR" "$KEYRING_DIR"
chmod 700 "$RUN_DIR" "$KEYRING_DIR"

# Dev-only random password, stored next to the keyring on the named volume (0600).
if [[ ! -s "$PASS_FILE" ]]; then
    (umask 077 && head -c 32 /dev/urandom | base64 > "$PASS_FILE")
fi

bus_up() {
    dbus-send --session --dest=org.freedesktop.DBus --type=method_call --print-reply \
        /org/freedesktop/DBus org.freedesktop.DBus.ListNames >/dev/null 2>&1
}
secrets_up() {
    dbus-send --session --dest=org.freedesktop.DBus --type=method_call --print-reply \
        /org/freedesktop/DBus org.freedesktop.DBus.NameHasOwner string:org.freedesktop.secrets \
        2>/dev/null | grep -q "boolean true"
}

if ! bus_up; then
    rm -f "$BUS_SOCKET"
    dbus-daemon --session --address="$DBUS_SESSION_BUS_ADDRESS" --fork --nopidfile >/dev/null
fi

if ! secrets_up; then
    gnome-keyring-daemon --unlock --components=secrets < "$PASS_FILE" >/dev/null
    gnome-keyring-daemon --start --components=secrets >/dev/null
fi

echo "$DBUS_SESSION_BUS_ADDRESS"
