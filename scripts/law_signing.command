#!/bin/bash
# Double-click on a Mac to create the law signing key, or to sign a release.
#
# For the key holder only. Run the copy in ~/law-signing (see "Signing a real release" in README.md).
# The key's password is asked for by the signing tool itself: this file never reads, shows or saves it.
# It never erases a drive and never overwrites a key.
set -u

DRIVE_1=/Volumes/LAW-KEY-1
DRIVE_2=/Volumes/LAW-KEY-2
PRIVATE=authority_private.pem
PUBLIC=authority_public.pem
MAC_PUBLIC="$HOME/Documents/law-public-key.pem"
RELEASES="$HOME/Documents/GitHub/national-law-service/dist"
HERE="$(cd "$(dirname "$0")/.." && pwd -P)"
# A double-clicked file may not get the PATH of a normal Terminal window
export PATH="$PATH:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin"

say() { printf '\n%s\n' "$*"; }
stop() { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }
wait_for_return() { printf '\n%s ' "$1"; read -r _ || exit 1; }
lawpy() { uv run --quiet --no-project --python 3.12 --with cryptography --with numpy python "$@"; }

finish() {
    local status=$?
    for drive in "$DRIVE_1" "$DRIVE_2"; do
        if is_mounted "$drive"; then
            if diskutil eject "$drive" > /dev/null 2>&1; then
                echo "Ejected $(basename "$drive")."
            else
                echo "Could not eject $(basename "$drive"). Eject it in Finder before you open Claude."
            fi
        fi
    done
    printf '\nPress Return to finish. '
    read -r _
    exit "$status"
}

is_mounted() { mount | grep -qF " on $1 ("; }

need_drive() {
    local name
    name="$(basename "$1")"
    is_mounted "$1" || stop "The drive $name isn't there. Plug it in, unlock it and start again."
    diskutil info "$1" | grep -Eq 'FileVault: +Yes' \
        || stop "The drive $name isn't encrypted. Format it as APFS (Encrypted) in Disk Utility first."
}

update_code() {
    [ "$HERE" = "$(cd "$HOME" && pwd -P)/law-signing" ] \
        || stop "Run the copy in the law-signing folder in your home folder, as the guide says."
    command -v uv > /dev/null || stop "The program uv isn't installed on this Mac."
    [ -z "$(git -C "$HERE" status --porcelain)" ] \
        || stop "Files in $HERE were changed. Don't sign with them. Ask for help."
    if [ -z "${LAW_SIGNING_UPDATED:-}" ]; then
        say "Getting the approved code..."
        git -C "$HERE" fetch --quiet origin main && git -C "$HERE" checkout --quiet --detach origin/main \
            || stop "Couldn't get the approved code. Check that you are online."
        LAW_SIGNING_UPDATED=1 exec "$HERE/scripts/law_signing.command"
    fi
    cd "$HERE" || exit 1
    lawpy scripts/sign_law_snapshot.py --help > /dev/null || stop "The signing tool doesn't start."
    # Everything after this works without the internet
    export UV_OFFLINE=1
}

close_claude() {
    say "Now turn off Wi-Fi, quit the Claude app, and stop any Claude Code session."
    wait_for_return "Press Return when that is done."
    if pgrep -ix claude > /dev/null; then
        say "Claude is still running, and it could read an open key drive."
        printf 'Quit it and press Return, or type "continue" to go on anyway: '
        read -r answer || exit 1
        if [ "$answer" != continue ] && pgrep -ix claude > /dev/null; then
            stop "Claude is still running."
        fi
    fi
}

copy_key() { # from, to
    cp -n "$1/$PRIVATE" "$1/$PUBLIC" "$2/"
    cmp -s "$1/$PRIVATE" "$2/$PRIVATE" && cmp -s "$1/$PUBLIC" "$2/$PUBLIC" \
        || stop "The copy on $(basename "$2") doesn't match. The key on $(basename "$1") is fine. Start again and choose 3."
    sync
    echo "The copies match."
}

create_key() {
    [ ! -e "$MAC_PUBLIC" ] \
        || stop "$MAC_PUBLIC already exists, so a key was created before. Nothing was changed."
    close_claude
    wait_for_return "Plug in and unlock LAW-KEY-1 and LAW-KEY-2, then press Return."
    need_drive "$DRIVE_1"
    need_drive "$DRIVE_2"
    for file in "$DRIVE_1/$PRIVATE" "$DRIVE_1/$PUBLIC" "$DRIVE_2/$PRIVATE" "$DRIVE_2/$PUBLIC"; do
        [ ! -e "$file" ] || stop "$file already exists. Nothing was changed."
    done

    say "Choose a key password of at least 16 characters, such as six random words."
    echo "Nothing shows while you type it."
    lawpy scripts/create_signing_key.py --output-dir "$DRIVE_1" || stop "No key was created."
    cp -n "$DRIVE_1/$PUBLIC" "$MAC_PUBLIC"
    cmp -s "$DRIVE_1/$PUBLIC" "$MAC_PUBLIC" || stop "Couldn't save the public key in Documents."
    copy_key "$DRIVE_1" "$DRIVE_2"

    say "DONE. Write the Key ID above on paper, and lock LAW-KEY-2 in another place."
    echo "Send only this file: $MAC_PUBLIC"
}

copy_again() {
    close_claude
    wait_for_return "Plug in and unlock LAW-KEY-1 and LAW-KEY-2, then press Return."
    need_drive "$DRIVE_1"
    need_drive "$DRIVE_2"
    if [ -e "$DRIVE_1/$PRIVATE" ] && [ ! -e "$DRIVE_2/$PRIVATE" ]; then
        copy_key "$DRIVE_1" "$DRIVE_2"
    elif [ -e "$DRIVE_2/$PRIVATE" ] && [ ! -e "$DRIVE_1/$PRIVATE" ]; then
        copy_key "$DRIVE_2" "$DRIVE_1"
    else
        stop "Exactly one of the two drives must hold the key. Nothing was changed."
    fi
    say "DONE."
}

sign_release() {
    local folder release expected actual number count=0 names=()
    [ -e "$MAC_PUBLIC" ] || stop "$MAC_PUBLIC isn't there. Create your key first."
    for folder in "$RELEASES"/*/; do
        if [ -e "$folder/release_manifest.json" ] && [ ! -e "$folder/release_manifest.json.sig" ]; then
            count=$((count + 1))
            names[count]="$(basename "$folder")"
            [ "$count" -gt 1 ] || say "Releases waiting for a signature:"
            echo "  $count. ${names[count]}"
        fi
    done
    [ "$count" -gt 0 ] || stop "No release is waiting for a signature in $RELEASES."
    printf '\nNumber of the release to sign: '
    read -r number || exit 1
    case "$number" in '' | 0* | *[!0-9]* | ?????*) stop "That isn't one of the numbers." ;; esac
    [ "$number" -le "$count" ] || stop "That isn't one of the numbers."
    release="$RELEASES/${names[number]}"

    printf '\nPaste the fingerprint (manifest_sha256) you were given for it: '
    read -r expected || exit 1
    expected="$(printf '%s' "$expected" | tr -d '[:space:]' | tr 'A-F' 'a-f')"
    actual="$(shasum -a 256 "$release/release_manifest.json" | cut -d ' ' -f 1)"
    [ "$expected" = "$actual" ] || stop "The fingerprint is different. Don't sign this release."
    echo "The fingerprint matches."

    close_claude
    wait_for_return "Plug in and unlock LAW-KEY-1, then press Return."
    need_drive "$DRIVE_1"
    [ -e "$DRIVE_1/$PRIVATE" ] || stop "There is no key on LAW-KEY-1."
    say "Check the name and the number of laws, then type the key password. Control-C stops without signing."
    until lawpy scripts/sign_law_snapshot.py --snapshot-dir "$release" \
        --private-key "$DRIVE_1/$PRIVATE" --public-key "$MAC_PUBLIC"; do
        wait_for_return "Not signed. Press Return to try again, or Control-C to stop."
    done
    diskutil eject "$DRIVE_1" > /dev/null 2>&1 && echo "Ejected LAW-KEY-1."

    lawpy scripts/verify_law_snapshot.py --snapshot-dir "$release" --public-key "$MAC_PUBLIC" \
        || stop "The signature check failed. Don't share this release."
    say "DONE. You can share this folder, and keep a copy of it for good:"
    echo "$release"
}

main() {
    trap finish EXIT
    trap 'echo; echo "Stopped by you."; exit 130' INT
    if [ -z "${LAW_SIGNING_UPDATED:-}" ]; then
        # The updated copy starts its own ending, so the first one must not eject or wait
        trap - EXIT
    fi
    update_code
    say "What do you want to do?"
    echo "  1. Create my signing key and its second copy (once)"
    echo "  2. Sign a release and check it"
    echo "  3. Copy the key again, after replacing a broken drive"
    printf 'Type 1, 2 or 3: '
    read -r choice || exit 1
    case "$choice" in
        1) create_key ;;
        2) sign_release ;;
        3) copy_again ;;
        *) stop "Please type 1, 2 or 3." ;;
    esac
}

main
exit
