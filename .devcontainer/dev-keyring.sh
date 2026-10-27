#!/usr/bin/env bash
# Start an isolated Secret Service (gnome-keyring) on a private session bus inside the
# devcontainer, for live testing only. Idempotent and safe to run concurrently.
# Never touches the host keyring. Prints the DBUS_SESSION_BUS_ADDRESS to use.
# Dev-only: the unlock password lives on the same volume as the keyring, so this is NOT a
# security boundary. Never store production credentials here.
set -euo pipefail

RUN_DIR="/tmp/hoot-dev-runtime-$(id -u)"
BUS_SOCKET="$RUN_DIR/bus"
KEYRING_DIR="$HOME/.local/share/keyrings"
PASS_FILE="$KEYRING_DIR/.hoot-dev-password"
export DBUS_SESSION_BUS_ADDRESS="unix:path=$BUS_SOCKET"
export XDG_RUNTIME_DIR="$RUN_DIR" # gnome-keyring control socket lives here

mkdir -p "$RUN_DIR" "$KEYRING_DIR"
if [[ ! -O "$RUN_DIR" || -L "$RUN_DIR" ]]; then
    echo "dev-keyring: $RUN_DIR is not owned by $(id -un) or is a symlink" >&2
    exit 1
fi
chmod 700 "$RUN_DIR" "$KEYRING_DIR"

# Daemons started below must not inherit fd 9 (they would hold the lock forever): `9>&-`.
exec 9>"$RUN_DIR/lock"
flock 9

# Dev-only random password (no trailing newline), 0600, next to the keyring on the volume.
if [[ ! -s "$PASS_FILE" ]]; then
    (umask 077 && head -c 32 /dev/urandom | base64 | tr -d '\n' > "$PASS_FILE")
fi

bus_up() {
    dbus-send --session --dest=org.freedesktop.DBus --type=method_call --print-reply \
        /org/freedesktop/DBus org.freedesktop.DBus.ListNames >/dev/null 2>&1
}
secrets_owned() {
    dbus-send --session --dest=org.freedesktop.DBus --type=method_call --print-reply \
        /org/freedesktop/DBus org.freedesktop.DBus.NameHasOwner string:org.freedesktop.secrets \
        2>/dev/null | grep -q "boolean true"
}
login_unlocked() {
    dbus-send --session --dest=org.freedesktop.secrets --type=method_call --print-reply \
        /org/freedesktop/secrets/collection/login org.freedesktop.DBus.Properties.Get \
        string:org.freedesktop.Secret.Collection string:Locked 2>/dev/null | grep -q "boolean false"
}
start_keyring() {
    gnome-keyring-daemon --unlock --components=secrets < "$PASS_FILE" >/dev/null 9>&-
    gnome-keyring-daemon --start --components=secrets >/dev/null 2>&1 9>&-
}

if ! bus_up; then
    rm -f "$BUS_SOCKET"
    dbus-daemon --session --address="$DBUS_SESSION_BUS_ADDRESS" --fork --nopidfile >/dev/null 9>&-
fi

if ! secrets_owned; then
    start_keyring
elif ! login_unlocked; then
    pkill -u "$(id -u)" -x gnome-keyring-d || true
    sleep 0.5
    start_keyring
fi

if ! login_unlocked; then
    echo "dev-keyring: login keyring is locked; reset by removing the dev keyring volume (see CC-dev-environment)" >&2
    exit 1
fi

echo "$DBUS_SESSION_BUS_ADDRESS"
