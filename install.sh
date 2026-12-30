#!/usr/bin/env bash
# Installs the FreeCAD workbenches in this folder (Linux: native, AppImage, Flatpak).
#   ./install.sh                 asks which ones to install
#   ./install.sh all             installs everything
#   ./install.sh Analysis ...    installs the named ones
# Each pack may carry defaults/, applied only where the user has no value yet:
#   defaults/data/*    -> <FreeCAD user data>/<pack>/
#   defaults/user.cfg  -> merged into FreeCAD's user.cfg
set -euo pipefail
shopt -s nullglob
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
die() { echo "Error: $*" >&2; exit 1; }

packs=()
for f in "$here"/*/package.xml; do packs+=("$(basename "$(dirname "$f")")"); done
((${#packs[@]})) || die "no packs found next to install.sh"

# --- which packs ---
if (($#)); then
    answer="$*"
else
    echo "Available packs:"
    for i in "${!packs[@]}"; do
        desc=$(sed -n 's:.*<description>\([^<]*\).*:\1:p' "$here/${packs[i]}/package.xml" | head -n1)
        printf '  %d) %-20s %.90s\n' $((i + 1)) "${packs[i]}" "$desc"
    done
    read -rp "Which ones? (numbers or names separated by spaces, or 'all'): " answer || true
fi
chosen=()
read -ra words <<<"${answer//,/ }"
for w in "${words[@]}"; do
    found=
    for i in "${!packs[@]}"; do
        if [[ $w == all || $w == "$((i + 1))" || $w == "${packs[i]}" ]]; then
            found=1
            [[ " ${chosen[*]} " == *" ${packs[i]} "* ]] || chosen+=("${packs[i]}")
        fi
    done
    [[ $found ]] || die "unknown pack '$w'"
done
((${#chosen[@]})) || { echo "Nothing selected."; exit 0; }

# --- which FreeCAD ---
# FreeCAD rewrites user.cfg when it closes, which would drop the defaults.
if pgrep -xi 'freecad.*' >/dev/null; then die "FreeCAD is running, close it first"; fi

# FreeCAD 1.1+ keeps one vX-Y folder per version, older ones use the base folder.
targets=() # "data dir|config dir"
flatpak="$HOME/.var/app/org.freecad.FreeCAD"
for pair in "${XDG_DATA_HOME:-$HOME/.local/share}/FreeCAD|${XDG_CONFIG_HOME:-$HOME/.config}/FreeCAD" \
            "$flatpak/data/FreeCAD|$flatpak/config/FreeCAD"; do
    data=${pair%%|*} conf=${pair##*|}
    for d in "$data"/v[0-9]*-[0-9]*/; do
        v=$(basename "$d")
        targets+=("$data/$v|$conf/$v")
    done
    if [[ -d $data/Mod || -f $conf/user.cfg ]]; then targets+=("$data|$conf"); fi
done
((${#targets[@]})) || die "no FreeCAD user folder found. Start FreeCAD once, close it, and run this again"

merge_cfg() { # defaults/user.cfg, FreeCAD's user.cfg: adds missing entries only
    python3 -I - "$1" "$2" <<'PY'
import os, shutil, sys
import xml.etree.ElementTree as ET

src, dst = sys.argv[1:]

def merge(a, b):
    added = 0
    for child in a:
        same = [c for c in b if c.get("Name") == child.get("Name")
                and (c.tag == "FCParamGroup") == (child.tag == "FCParamGroup")]
        if not same:
            b.append(child)
            added += 1
        elif child.tag == "FCParamGroup":
            added += merge(child, same[0])
    return added

exists = os.path.exists(dst)
root = ET.parse(dst).getroot() if exists else ET.Element("FCParameters")
if merge(ET.parse(src).getroot(), root):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if exists:
        shutil.copy2(dst, dst + ".bak")
    ET.indent(root)
    ET.ElementTree(root).write(dst + ".tmp", encoding="UTF-8", xml_declaration=True)
    os.replace(dst + ".tmp", dst)
PY
}

# --- install ---
stamp=$(date +%Y%m%d-%H%M%S)
for target in "${targets[@]}"; do
    data=${target%%|*} conf=${target##*|}
    echo "FreeCAD folder: $data"
    mkdir -p "$data/Mod"
    for p in "${chosen[@]}"; do
        dest="$data/Mod/$p"
        if [[ -L $dest ]]; then
            echo "  $p: is a link to $(readlink "$dest"), left alone"
        else
            tmp="$data/.install-$p.$$"
            cp -r "$here/$p" "$tmp"
            if [[ -e $dest ]]; then
                mkdir -p "$data/ModBackup"
                mv "$dest" "$data/ModBackup/$p-$stamp"
                echo "  $p: old version kept in $data/ModBackup/$p-$stamp"
            fi
            mv "$tmp" "$dest"
            echo "  $p: installed"
        fi
        for f in "$here/$p"/defaults/data/*; do
            to="$data/$p/$(basename "$f")"
            if [[ -e $to ]]; then
                echo "  $p: kept your $(basename "$f")"
            else
                mkdir -p "$data/$p"
                cp "$f" "$to"
            fi
        done
        if [[ -f $here/$p/defaults/user.cfg ]]; then
            merge_cfg "$here/$p/defaults/user.cfg" "$conf/user.cfg" ||
                echo "  $p: could not apply default preferences (needs python3 3.9+), continuing" >&2
        fi
    done
done
echo "Done. Start FreeCAD."
