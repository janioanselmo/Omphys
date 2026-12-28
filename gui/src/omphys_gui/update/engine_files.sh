# Omphys: a look inside the WSL distribution of an engine, as root, before it is removed.
# Install-Omphys.ps1 has a copy of this text (it is one file, downloaded alone); a test compares
# the two. POSIX sh, on standard input, after the values of:
#   action  about: is it our engine, and which version;
#           trial: solve a small model;
#           busy: what is running in it, besides this;
#           files: the files that did not come with it;
#           copy: the same files, copied to $target and compared;
#   target  the folder of the copies, which must exist (made from the Windows side);
#   root    empty; the tests give the folder that stands for /.
# It answers with key=value lines, the last one done=1.
#
# The files of the user: all of the home folders and of any folder at the root that is not of the
# system, and what is newer than the engine in /opt and /usr/local. Left out: caches, the files a
# new home folder has, /tmp, /var, /etc, and other disks, which removing the engine does not touch.
set -u
LC_ALL=C
mark=$root/usr/share/omphys/licences.md
export LC_ALL action target root mark

each='
for file do
    name=${file##*/}
    case $name in
        .bashrc | .profile | .bash_logout)
            cmp -s "$file" "$root/etc/skel/$name" && continue
            case $file in "$root"/root/*) [ "$file" -nt "$mark" ] || continue ;; esac ;;
    esac
    size=$(stat -c %s "$file") || { echo "E $file"; continue; }
    if [ "$action" = copy ]; then
        copy=$target/${file#"$root"/}
        mkdir -p "${copy%/*}" || { echo "E $file"; continue; }
        # Two names that differ only in the case are one name on Windows.
        first=$copy
        n=2
        while [ -e "$copy" ]; do copy=$first~$n; n=$((n + 1)); done
        cp --preserve=timestamps "$file" "$copy" && cmp -s "$file" "$copy" ||
            { echo "E $file"; continue; }
    fi
    echo "F $size $file"
done'

look() { # look <place> [<condition>...]: the files of the user in a place
    place=$1
    shift
    find "$place" -xdev \( -name .cache -o -name __pycache__ -o -name .fltk \
        -o -path '*/.config/fltk.org' -o -path '*/.config/matplotlib' \
        -o -path "$root/opt/omphys/var/cache" \) -prune \
        -o -type f "$@" -exec sh -c "$each" sh {} + || echo "E $place"
}

all_files() {
    disk=$(stat -c %d "$root/") || echo "E /"
    for place in "$root"/* "$root"/.[!.]* "$root"/opt/*; do
        [ -e "$place" ] && [ ! -L "$place" ] || continue
        case ${place#"$root"/} in
            bin | boot | dev | etc | init | lib | lib32 | lib64 | libx32 | lost+found) continue ;;
            opt | opt/omphys | proc | run | sbin | sys | tmp | usr | var | .dockerenv) continue ;;
        esac
        [ "$(stat -c %d "$place")" = "$disk" ] || continue
        look "$place"
    done
    look "$root/opt/omphys" -newer "$mark"
    look "$root/usr/local" -newer "$mark"
}

case $action in
    about)
        if grep -q '^defaultName *= *Omphys *$' "$root/etc/wsl-distribution.conf" &&
            [ -x "$root/opt/omphys/bin/omphys" ]; then
            echo ours=1
        fi
        echo "version=$(cat "$root/usr/share/omphys/version")"
        ;;
    trial)
        folder=$(mktemp -d) && cd "$folder" || exit 1
        cat > model.yaml <<'END'
schema_version: 1
name: trial
geometry:
  space: 3d
  regions: [wall]
  boundaries: [hot, cold]
  source: {primitive: box, size: [1 cm, 1 cm, 1 cm], sides: {hot: xmin, cold: xmax}}
mesh: {max_size: 5 mm}
materials:
  steel:
    regions: wall
    properties:
      thermal_conductivity: {value: 15 W/(m*K), reference: made_up}
    references: {made_up: {citation: A round number for a trial of the program}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: hot, temperature: 100 degC}
      - {type: temperature, boundaries: cold, temperature: 20 degC}
studies:
  steady: {steps: [{type: stationary}]}
END
        if timeout 900 omphys run model.yaml -o results && [ -s results/manifest.json ]; then
            echo solved=1
        fi
        cd / && rm -rf "$folder"
        ;;
    busy)
        for process in "$root"/proc/[0-9]*; do
            program=$(readlink "$process/exe" 2>/dev/null) || continue
            [ "$program" != /init ] || continue # of WSL itself
            parent=$(sed -n 's/^PPid:[[:space:]]*//p' "$process/status" 2>/dev/null)
            case ${process##*/} in "$$" | "$PPID") continue ;; esac
            case $parent in "$$" | "$PPID") continue ;; esac
            echo "busy=$(tr '\0' ' ' 2>/dev/null < "$process/cmdline" | cut -c 1-100)"
        done
        ;;
    files | copy)
        if [ "$action" = copy ] && [ ! -d "$target" ]; then
            echo "error=no folder $target"
            exit 1
        fi
        all_files | awk '
            /^E / { errors++; if (errors <= 10) print "error=" substr($0, 3) }
            /^F / {
                files++; bytes += $2
                if (files <= 10) { sub(/^F [0-9]+ /, ""); print "file=" $0 }
            }
            END { printf "files=%d\nbytes=%.0f\nerrors=%d\n", files, bytes, errors }'
        ;;
    *) exit 1 ;;
esac
echo done=1
