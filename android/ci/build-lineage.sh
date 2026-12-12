#!/usr/bin/env bash
# Build LineageOS snowcastle (Apple A10 devices) with this fork's iPad 6
# (Wi-Fi, j71b) kernel DTS + driver compatibles, in ./lineage.
#
# Env:
#   LINEAGE_BRANCH              lineage branch to sync (default lineage-24.0)
#   SNOWCASTLE_PARTITION_SCHEME normal|apfs (default normal)
#   JOBS                        parallel jobs (default: nproc)
#   PREBUILD_GUARD_GB           abort before compile below this free space
#                               (default: 30; CI sets 18 on the 145G runner)
#
# This is a from-scratch LineageOS build: expect a multi-GB shallow sync and
# hours of compile on a cold tree. It is meant for CI (see
# .github/workflows/android.yml) or a big workstation; it will not fit in a
# small checkout. Apple firmware/syscfg are NOT included (per-device, from
# the user's own iPad); see android/BRINGUP.md.
set -euo pipefail

LINEAGE_BRANCH=${LINEAGE_BRANCH:-lineage-24.0}
SNOWCASTLE_PARTITION_SCHEME=${SNOWCASTLE_PARTITION_SCHEME:-normal}
export SNOWCASTLE_PARTITION_SCHEME
JOBS=${JOBS:-$(nproc)}
PREBUILD_GUARD_GB=${PREBUILD_GUARD_GB:-30}
HERE=$(cd "$(dirname "$0")" && pwd)
PROJECT=$(cd "$HERE/../.." && pwd)
WORK=${LINEAGE_WORK:-"$PROJECT/lineage"}
export USE_CCACHE=1
export CCACHE_EXEC=${CCACHE_EXEC:-ccache}
export CCACHE_MAXSIZE=${CCACHE_MAXSIZE:-4G}

log() { printf '\n==> %s\n' "$*"; }

if command -v apt-get >/dev/null && [[ ${SKIP_APT:-0} != 1 ]]; then
  log "installing build dependencies"
  SUDO=$(id -u -eq 0 && echo "" || echo sudo)
  $SUDO apt-get update
  $SUDO apt-get install -y \
    bc bison build-essential ccache curl flex \
    git gnupg gperf imagemagick \
    lib32ncurses-dev lib32z1-dev liblz4-tool libncurses-dev libssl-dev \
    libxml2 libxml2-utils lzop pngcrush rsync squashfs-tools xsltproc zip \
    zlib1g-dev python3 device-tree-compiler xz-utils pkg-config libelf-dev
  # Cross compiler for m1n1 only (the kernel uses clang). Meta-package first
  # (it provides the unversioned aarch64-linux-gnu-gcc name m1n1 invokes);
  # in a combined transaction with g++-multilib it conflicts on Ubuntu
  # runners, hence separate. Symlink fallback for versioned-only installs.
  $SUDO apt-get install -y gcc-aarch64-linux-gnu g++-aarch64-linux-gnu \
    binutils-aarch64-linux-gnu \
    || $SUDO apt-get install -y gcc-13-aarch64-linux-gnu g++-13-aarch64-linux-gnu \
       binutils-aarch64-linux-gnu \
    || echo "WARNING: aarch64 cross compiler unavailable; m1n1 step will fail" >&2
  if ! command -v aarch64-linux-gnu-gcc >/dev/null && command -v aarch64-linux-gnu-gcc-13 >/dev/null; then
    $SUDO ln -sf "$(command -v aarch64-linux-gnu-gcc-13)" /usr/local/bin/aarch64-linux-gnu-gcc
  fi
  if ! command -v aarch64-linux-gnu-g++ >/dev/null && command -v aarch64-linux-gnu-g++-13 >/dev/null; then
    $SUDO ln -sf "$(command -v aarch64-linux-gnu-g++-13)" /usr/local/bin/aarch64-linux-gnu-g++
  fi
fi

mkdir -p "$WORK" ~/bin
if ! command -v repo >/dev/null; then
  log "installing repo tool"
  curl -fsSL https://storage.googleapis.com/git-repo-downloads/repo -o ~/bin/repo
  chmod +x ~/bin/repo
fi
export PATH="$HOME/bin:$PATH"

cd "$WORK"
if [[ ! -d .repo ]]; then
  log "repo init ($LINEAGE_BRANCH, shallow)"
  # --depth belongs to init (repo sync has no such flag in 2.74); a full-depth
  # sync is ~100 GB and fills the runner.
  repo init -u https://github.com/LineageOS/android.git -b "$LINEAGE_BRANCH" --depth 1 \
    || repo init -u https://github.com/LineageOS/android.git -b "$LINEAGE_BRANCH"
fi
echo "manifest clone-depth attrs: $(grep -rho 'clone-depth="1"' .repo/manifests/ 2>/dev/null | wc -l)"

# Chunked sync with a disk guard between chunks: a single repo sync that
# fills the disk loses the runner logs entirely, so stop cleanly (with a
# du breakdown) while there is still space to write them.
command -v git-lfs >/dev/null && git lfs install || true
# A killed repopick/cherry-pick can leave a project mid-rebase, which makes
# the next sync fail its checkout ("rebase still in progress"). Abort any
# stale rebase up front; repopick re-applies its change later in the run.
if [[ -d .repo ]]; then
  # Targeted cleanup only (a blanket checkout -f rewrites every tree):
  # abort any stale rebase (killed repopick leaves one behind, which then
  # blocks sync checkout), and remove projects whose HEAD object is missing
  # (object stores dropped by an earlier CI-mode run) so sync fresh-clones
  # them instead of failing checkout with "bad object HEAD".
  repo forall -c 'd=$(git rev-parse --git-dir 2>/dev/null); if [ -d "$d/rebase-merge" ] || [ -d "$d/rebase-apply" ]; then git rebase --abort >/dev/null 2>&1; git checkout -f HEAD >/dev/null 2>&1; fi; git cat-file -e "HEAD^{commit}" 2>/dev/null || { echo "repairing broken project $REPO_PATH"; rm -rf "$REPO_PATH" "$d"; }' 2>/dev/null || true
fi
log "repo sync (chunked, guarded)"
python3 - <<'PY' > /tmp/projects.txt
import pathlib, sys, xml.etree.ElementTree as ET
# Only projects in the merged manifest (follow <include> from default.xml);
# parsing every XML under .repo/manifests picks up unincluded snippets
# whose projects repo sync then rejects as not found. Projects in the
# notdefault group (the darwin prebuilts) are likewise rejected when named
# explicitly without -g notdefault, and a plain sync skips them anyway.
root = pathlib.Path(".repo/manifests")
seen, stack, paths = set(), [root / "default.xml"], set()
while stack:
    f = stack.pop()
    if f in seen or not f.exists():
        continue
    seen.add(f)
    try:
        tree = ET.parse(f)
    except Exception:
        continue
    for el in tree.iter():
        if el.tag == "include" and el.get("name"):
            stack.append(f.parent / el.get("name"))
        elif el.tag == "project" and el.get("path"):
            groups = [g.strip() for g in (el.get("groups") or "").split(",")]
            if "notdefault" not in groups:
                paths.add(el.get("path"))
# Exclusions limited to families whose absence produced no undefined-module
# errors in earlier analysis passes, and whose bp files bloat the graph
# enough to OOM an 11G host (full-tree analysis was killed at 11-14 min
# twice; the excluded-set analysis completed in minutes). Everything that
# provides a referenced module stays: cmdline-tools (lint_api), gcc
# prebuilts (libwinpthread), kernel/abi prebuilts, suite_harness/vts/mlts
# (csuite_test, vts-tradefed, benchmark libs), all clang versions.
EXCLUDE_PREFIXES = (
    "external/emulator", "prebuilts/qemu-kernel",
    "test/cts-root", "test/catbox", "test/dittosuite",
)
paths = {p for p in paths if not p.startswith(EXCLUDE_PREFIXES)}
print(f"{len(paths)} merged projects (notdefault excluded)", file=sys.stderr)
print("\n".join(sorted(paths)))
PY
rm -f /tmp/chunk-*
split -l 100 /tmp/projects.txt /tmp/chunk-
# Fast resume: a completed sync for this exact project list is recorded in
# a marker; later runs skip straight to prune/breakfast/compile (~2 min
# instead of re-verifying 1,200 projects on a slow disk).
sync_marker="$WORK/.synced-ok"
list_hash=$(sha256sum /tmp/projects.txt | cut -d' ' -f1)
if [[ -f $sync_marker && $(cat "$sync_marker") == "$list_hash" ]]; then
  log "sync already complete for this project list; skipping chunk sync"
else
for chunk in /tmp/chunk-*; do
  echo "sync chunk $chunk ($(wc -l < "$chunk") projects)"
  # shellcheck disable=SC2046
  repo sync -c --prune --optimized-fetch --no-tags --no-clone-bundle -j"$JOBS" $(cat "$chunk")
  # CI disk diet: drop this chunk's object packs now (worktrees stay; the
  # build tolerates missing history). Without it, sync peak (worktrees +
  # objects) fills the 145G runner disk during the prebuilts chunks.
  if [[ ${DELETE_REPO_OBJECTS:-0} == 1 ]]; then
    find .repo/project-objects .repo/projects -name '*.pack' -delete 2>/dev/null || true
  fi
  df -h "$WORK" | tail -n 1
  avail_gb=$(df --output=avail -BG "$WORK" | tail -n 1 | tr -dc '0-9')
  if [[ ${avail_gb:-0} -lt ${DISK_GUARD_GB:-35} ]]; then
    echo "DISK GUARD after sync chunk $chunk: only ${avail_gb}G free" >&2
    du -sh ./* .repo 2>/dev/null | sort -h | tail -n 20 >&2 || true
    exit 1
  fi
done
echo "$list_hash" > "$sync_marker"
fi
du -sh .repo 2>/dev/null || true
du -sh kernel/prebuilts prebuilts/clang prebuilts/gcc prebuilts/ndk external/emulator test/platform 2>/dev/null || true

if [[ ${DELETE_REPO_OBJECTS:-0} == 1 ]]; then
  # CI disk diet: the build needs ~25G for out/ and sync leaves ~17G.
  # Drop Clang versions nothing references (keep soong's pinned default —
  # prebuilts/clang's Android.bp globs only that version's lib/clang tree —
  # and the newest bin/clang the kernel detection below picks) and
  # non-arm64 webview prebuilts. keep_versions must be space-separated:
  # the case test below matches " $v " with literal spaces.
  keep_versions=$( { grep -o 'ClangDefaultVersion = "[^"]*"' build/soong/cc/config/global.go 2>/dev/null | cut -d'"' -f2;
                     ls -d prebuilts/clang/host/linux-x86/*/bin/clang 2>/dev/null | sort | tail -n 1 | cut -d/ -f5; } | sort -u | tr '\n' ' ' )
  echo "keeping clang versions:$keep_versions"
  for d in prebuilts/clang/host/linux-x86/clang-r*/; do
    [[ -d $d ]] || continue
    v=$(basename "$d")
    case " $keep_versions " in *" $v "*) ;;
      *) # Gut, don't delete: trusty_dirgroup in prebuilts/clang's
         # Android.bp stats every version dir during analysis.
         if [[ -L ${d%/} ]]; then rm -f "${d%/}"; mkdir "$d";
         else find "$d" -mindepth 1 -delete 2>/dev/null || true; fi ;;
    esac
  done
  default_clang=$(grep -o 'ClangDefaultVersion = "[^"]*"' build/soong/cc/config/global.go 2>/dev/null | cut -d'"' -f2)
  if [[ -n $default_clang ]] && ! ls -d prebuilts/clang/host/linux-x86/"$default_clang"/lib/clang/*/lib/linux >/dev/null 2>&1; then
    echo "WARNING: default clang $default_clang lib/clang/*/lib/linux missing after diet; soong analysis will fail" >&2
  fi
  rm -rf external/chromium-webview/prebuilt/arm external/chromium-webview/prebuilt/x86 \
    external/chromium-webview/prebuilt/x86_64 2>/dev/null || true
fi

df -h "$WORK" | tail -n 1
# (No tree deletions here: excluded-module roulette beneath — soong's
# global analysis needs every project's Android.bp present. Only the
# device-tree and old-NDK prunes below remain, proven safe: no kept
# Android.bp references modules from other vendors' device trees.)
df -h "$WORK" | tail -n 1
# No other post-sync pruning: soong analysis loads every Android.bp in the tree
# and resolves module references globally, so deleting "unused" dirs
# (development/samples held aconfig_demo_flags_java_lib; test/suite_harness
# held csuite_test; prebuilts/cmdline-tools held lint_api) breaks the build
# with undefined-module errors far from the deletion. Disk-constrained CI
# relied on this prune plus object dropping; it never fit, and correctness
# wins. The df guard below still refuses to start a build that cannot fit.
avail_gb=$(df --output=avail -BG "$WORK" | tail -n 1 | tr -dc '0-9')
if [[ ${avail_gb:-0} -lt $PREBUILD_GUARD_GB ]]; then
  echo "ERROR: only ${avail_gb}G free before build (guard ${PREBUILD_GUARD_GB}G); refusing to fill the disk and lose the log" >&2
  exit 1
fi
echo "free before build: ${avail_gb}G"

if [[ ${ANDROID_SKIP_PREP:-0} != 1 ]]; then
# BoardConfig refuses to parse without linux-apfs-rw present, and
# breakfast's lunch parses it: clone + adapt it before breakfast, not after.
if [[ ! -d kernel/apple/HoolockLinux-modules/linux-apfs-rw ]]; then
  mkdir -p kernel/apple/HoolockLinux-modules
  git clone --depth 1 https://github.com/linux-apfs/linux-apfs-rw \
    kernel/apple/HoolockLinux-modules/linux-apfs-rw
  sed -i 's|KERNEL_DIR|KERNEL_SRC|g;s|make |$(MAKE) |g;s|install:|modules_install:|g' \
    kernel/apple/HoolockLinux-modules/linux-apfs-rw/Makefile
fi

log "selecting snowcastle (clones device tree + deps)"
set +u
# shellcheck disable=SC1091
source build/envsetup.sh
# envsetup/breakfast reference optional args ($2) that nounset rejects;
# keep set +u until after lunch below.
breakfast snowcastle
df -h "$WORK" | tail -n 1
avail_gb=$(df --output=avail -BG "$WORK" | tail -n 1 | tr -dc '0-9')
if [[ ${avail_gb:-0} -lt $PREBUILD_GUARD_GB ]]; then
  echo "DISK GUARD after breakfast: only ${avail_gb}G free (guard ${PREBUILD_GUARD_GB}G)" >&2
  du -sh ./* .repo 2>/dev/null | sort -h | tail -n 20 >&2 || true
  exit 1
fi
if [[ ! -d device/apple/snowcastle ]]; then
  echo "device/apple/snowcastle missing after breakfast" >&2
  exit 1
fi

# Kernel v7.2+ needs this Lineage change (see snowcastle README).
git config --global user.email "build@testomarch.local" || true
git config --global user.name "Testomarch Build" || true
log "repopick 496351 (kernel 7.2 fix; tolerated if it does not apply)"
repopick -f 496351 || echo "WARNING: repopick 496351 failed; continuing" >&2

log "kernel: Pauli1Go HoolockLinux"
if [[ ! -d kernel/apple/HoolockLinux ]]; then
  mkdir -p kernel/apple
  git clone --depth 1 --branch hoolock \
    https://github.com/Pauli1Go/HoolockLinux kernel/apple/HoolockLinux
fi
KDIR=kernel/apple/HoolockLinux

apply_patch_url() {
  # NAME URL: android.googlesource ?format=TEXT is base64.
  local name=$1 url=$2
  log "kernel patch: $name"
  if grep -q "$(basename "$url" .patch | sed 's/^ANDROID-//')" "$KDIR/.applied-patches" 2>/dev/null; then
    return 0
  fi
  curl -fsSL "$url?format=TEXT" | base64 -d > "/tmp/$name.patch" || return 1
  patch -p1 --forward --batch --fuzz=3 -d "$KDIR" < "/tmp/$name.patch" || {
    echo "WARNING: $name did not apply cleanly; continuing (check kernel features)" >&2
    return 1
  }
  md5sum "/tmp/$name.patch" >> "$KDIR/.applied-patches" 2>/dev/null || true
}
apply_patch_url usb-gadget-uevent \
  "https://android.googlesource.com/kernel/common-patches/+/refs/heads/main-kernel/android-mainline/ANDROID-usb-gadget-configfs-Add-Uevent-to-notify-userspace.patch" || true
apply_patch_url memfd-ashmem-shim \
  "https://android.googlesource.com/kernel/common-patches/+/refs/heads/main-kernel/android-mainline/ANDROID-mm-memfd-ashmem-shim-Introduce-shim-layer.patch" || true
apply_patch_url shmem-memfd-ashmem \
  "https://android.googlesource.com/kernel/common-patches/+/refs/heads/main-kernel/android-mainline/ANDROID-mm-shmem-Use-memfd-ashmem-shim-ioctl-handler.patch" || true
log "kernel patch: selinux permissive hack"
curl -fsSL "https://github.com/LineageOS/android_kernel_virt_virtio/commit/a723c1431987aec6e44f5ef20c9424a95727adf8.patch" \
  | patch -p1 --forward --batch --fuzz=3 -d "$KDIR" \
  || echo "WARNING: selinux hack patch did not apply; continuing" >&2

# The shim patch adds MEMFD_ASHMEM_SHIM depending on ASHMEM_C, which this
# kernel does not have (snowcastle README: drop that dependency).
python3 - "$KDIR/mm/Kconfig" <<'PY'
import pathlib, re, sys
p = pathlib.Path(sys.argv[1])
t = p.read_text()
m = re.search(r'(config MEMFD_ASHMEM_SHIM.*?)(?=\nconfig |\nendmenu|\Z)', t, re.S)
if not m:
    print("MEMFD_ASHMEM_SHIM not in mm/Kconfig (shim patch not applied?)", file=sys.stderr)
    sys.exit(0)
block = m.group(1)
new = re.sub(r'.*depends on ASHMEM_C.*\n', '', block)
if new != block:
    p.write_text(t[:m.start(1)] + new + t[m.end(1):])
    print("dropped ASHMEM_C dependency from MEMFD_ASHMEM_SHIM")
else:
    print("MEMFD_ASHMEM_SHIM has no ASHMEM_C dependency to drop")
PY

log "kernel: this fork's j71b patches + DTS"
# Idempotent: a resumed run must not re-apply onto an already-patched tree.
if git -C "$KDIR" apply --reverse --check "$PROJECT/android/kernel/patches/0001-j71b-z2-and-bt-compatibles.patch" 2>/dev/null; then
  echo "j71b driver patch already applied; skipping"
else
  git -C "$KDIR" apply --3way "$PROJECT/android/kernel/patches/0001-j71b-z2-and-bt-compatibles.patch" \
    || patch -p1 -d "$KDIR" < "$PROJECT/android/kernel/patches/0001-j71b-z2-and-bt-compatibles.patch"
fi
cp "$PROJECT/android/kernel/t8010-j71b.dts" "$KDIR/arch/arm64/boot/dts/apple/t8010-j71b.dts"

log "kernel module: linux-apfs-rw (required by BoardConfig)"
if [[ ! -d kernel/apple/HoolockLinux-modules/linux-apfs-rw ]]; then
  mkdir -p kernel/apple/HoolockLinux-modules
  git clone --depth 1 https://github.com/linux-apfs/linux-apfs-rw \
    kernel/apple/HoolockLinux-modules/linux-apfs-rw
  sed -i 's|KERNEL_DIR|KERNEL_SRC|g;s|make |$(MAKE) |g;s|install:|modules_install:|g' \
    kernel/apple/HoolockLinux-modules/linux-apfs-rw/Makefile
fi

log "device utilities + ipsw prebuilt"
DT=device/apple/snowcastle
curl -fsSL https://raw.githubusercontent.com/corellium/projectsandcastle/master/hcdpack/hcdpack.c \
  -o "$DT/utilities/hcdpack/hcdpack.c"
if [[ ! -d "$DT/utilities/hKernelFWExtractor/hKernelFWExtractor" ]]; then
  git clone --depth 1 --recursive https://github.com/HoolockLinux/hKernelFWExtractor \
    "$DT/utilities/hKernelFWExtractor/hKernelFWExtractor"
fi
if [[ ! -d "$DT/utilities/makez2fw/makez2fw" ]]; then
  rm -rf /tmp/hoolock-fw
  git clone --depth 1 --filter=blob:none --sparse \
    https://github.com/Pauli1Go/HoolockLinux-linux-firmware /tmp/hoolock-fw
  git -C /tmp/hoolock-fw sparse-checkout set makez2fw
  mkdir -p "$DT/utilities/makez2fw"
  cp -R /tmp/hoolock-fw/makez2fw "$DT/utilities/makez2fw/makez2fw"
fi
if [[ ! -x "$DT/prebuilts/ipsw/ipsw" ]]; then
  mkdir -p "$DT/prebuilts/ipsw" /tmp/ipsw-dl
  # Unauthenticated API calls from shared runner IPs hit the 60/hr limit
  # (403); use GITHUB_TOKEN when available (CI) to raise it.
  auth=()
  [[ -n ${GITHUB_TOKEN:-} ]] && auth=(-H "Authorization: Bearer $GITHUB_TOKEN")
  asset=$(curl -fsSL "${auth[@]}" https://api.github.com/repos/blacktop/ipsw/releases/latest \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); c=[a["browser_download_url"] for a in d["assets"] if "linux_arm64" in a["name"] and a["name"].endswith(".tar.gz")]; print(next((u for u in c if "/ipsw_" in u), c[0] if c else ""))')
  curl -fsSL "$asset" | tar -xz -C /tmp/ipsw-dl
  found=$(find /tmp/ipsw-dl -name ipsw -type f | head -n 1)
  [[ -n $found ]] || { echo "ipsw binary not in $asset" >&2; exit 1; }
  cp "$found" "$DT/prebuilts/ipsw/ipsw"
  chmod +x "$DT/prebuilts/ipsw/ipsw"
fi

log "m1n1 (Pauli1Go fork, idevice branch)"
if command -v rustup >/dev/null; then
  rustup target add aarch64-unknown-none-softfloat
else
  curl -fsSL https://sh.rustup.rs | sh -s -- -y --profile minimal
  export PATH="$HOME/.cargo/bin:$PATH"
  rustup target add aarch64-unknown-none-softfloat
fi
if [[ ! -d m1n1-work ]]; then
  git clone --depth 1 --recursive --branch idevice \
    https://github.com/Pauli1Go/m1n1 m1n1-work
fi
make -C m1n1-work -j"$JOBS"
[[ -f m1n1-work/build/m1n1.bin ]] || { ls m1n1-work/build >&2; exit 1; }
mkdir -p "$DT/prebuilts"
cp m1n1-work/build/m1n1.bin "$DT/prebuilts/m1n1.bin"
# Per-device SysCfg payloads cannot be built here; capture on the iPad 6
# and drop in device/apple/snowcastle/prebuilts/m1n1-syscfg.payload
# (see BRINGUP.md) before rebuilding the m1n1 blobs.

if [[ -z ${TARGET_KERNEL_CLANG_PATH:-} ]]; then
  clang_bin=$(ls -d prebuilts/clang/host/linux-x86/*/bin/clang 2>/dev/null | sort | tail -n 1 || true)
  if [[ -n $clang_bin ]]; then
    TARGET_KERNEL_CLANG_PATH=$(dirname "$(dirname "$clang_bin")")
  else
    log "downloading LLVM 22.1.0 for the kernel"
    mkdir -p ~/llvm-dl
    curl -fsSL https://github.com/llvm/llvm-project/releases/download/llvmorg-22.1.0/LLVM-22.1.0-Linux-X64.tar.xz \
      | tar -xJ -C ~/llvm-dl --strip-components=1
    TARGET_KERNEL_CLANG_PATH=$HOME/llvm-dl
  fi
  export TARGET_KERNEL_CLANG_PATH
fi
log "TARGET_KERNEL_CLANG_PATH=$TARGET_KERNEL_CLANG_PATH"
else
  if [[ -z ${TARGET_KERNEL_CLANG_PATH:-} ]]; then
    clang_bin=$(ls -d prebuilts/clang/host/linux-x86/*/bin/clang 2>/dev/null | sort | tail -n 1 || true)
    [[ -n $clang_bin ]] && export TARGET_KERNEL_CLANG_PATH=$(dirname "$(dirname "$clang_bin")")
  fi
  echo "ANDROID_SKIP_PREP=1: skipping prep (breakfast/repopick/kernel/m1n1), assuming $WORK tree is prepared"
fi

# vendor/mainline's generic_init depends on //external/zstd:libzstd, which
# upstream's visibility list does not include: soong analysis fails on it.
# Add the entry idempotently.
if ! grep -q '"//vendor:__subpackages__"' external/zstd/Android.bp 2>/dev/null; then
  python3 - <<'PY'
import pathlib
p = pathlib.Path("external/zstd/Android.bp")
t = p.read_text()
anchor = '"//test/pts:__subpackages__",\n'
assert anchor in t, "zstd visibility anchor not found"
# Packages outside //vendor may only grant //vendor:__subpackages__.
p.write_text(t.replace(anchor, anchor + '        "//vendor:__subpackages__",\n', 1))
print("added //vendor visibility to libzstd")
PY
fi

log "building snowcastle ($SNOWCASTLE_PARTITION_SCHEME)"
set +u
# shellcheck disable=SC1091
source build/envsetup.sh
# Fast resume: lunch's dumpvar glob over the whole tree costs ~15 min on a
# cold HDD cache. Cache the lunch environment after the first successful
# breakfast and restore it on SKIP_PREP resumes instead of re-globbing.
if [[ ${ANDROID_SKIP_PREP:-0} == 1 && -f $WORK/.lunch-env ]]; then
  echo "restoring lunch env from $WORK/.lunch-env (skipping breakfast glob)"
  set -a; source "$WORK/.lunch-env"; set +a
else
  breakfast snowcastle
  df -h "$WORK" | tail -n 1
  avail_gb=$(df --output=avail -BG "$WORK" | tail -n 1 | tr -dc '0-9')
  if [[ ${avail_gb:-0} -lt $PREBUILD_GUARD_GB ]]; then
    echo "DISK GUARD after breakfast: only ${avail_gb}G free (guard ${PREBUILD_GUARD_GB}G)" >&2
    du -sh ./* .repo 2>/dev/null | sort -h | tail -n 20 >&2 || true
    exit 1
  fi
  env | grep -E '^(TARGET_|PRODUCT_|PLATFORM_|LINEAGE_|SOONG_|ANDROID_|HOST_|OUT_DIR|PATH=|BUILD_ID|TAG_|MAINLINE_)' > "$WORK/.lunch-env" || true
fi
# Keep breakfast's variant (userdebug): Android 17's lunch rejects the
# legacy <product>-user combo, and userdebug is what bring-up wants anyway
# (adb root, debug ramdisk). Disk is not a constraint on the local path.
set -u

log "dropping .repo object stores (worktrees stay; git history is not built from)"
# The shallow sync's object packs duplicate the worktrees at roughly the
# same size. The build reads worktree files; git version stamping tolerates
# the missing history (empty version strings), and no repo command runs
# after this point. This is the difference between fitting and filling the
# runner disk during the compile.
# Local builds (plenty of disk) skip this: deleting objects leaves every
# project's gitdir broken (bad object HEAD) and makes resumes expensive.
if [[ ${DELETE_REPO_OBJECTS:-0} == 1 ]]; then
  rm -rf .repo/project-objects
  find .repo/projects -name '*.pack' -delete 2>/dev/null || true
fi
df -h "$WORK" | tail -n 1

# Watchdog: if the build fills the disk anyway, stop it while logs can
# still be written and uploaded, instead of losing the runner.
(
  while sleep 30; do
    avail_gb=$(df --output=avail -BG "$WORK" | tail -n 1 | tr -dc '0-9')
    if [[ ${avail_gb:-99} -lt 3 ]]; then
      echo "DISK GUARD: ${avail_gb}G left, stopping build" >&2
      du -sh out .repo 2>/dev/null >&2 || true
      pkill -9 -f soong_ui || true
      pkill -9 -f soong_build || true
      pkill -9 -f 'bin/siso' || true
      pkill -9 -f ninjad || true
      exit 1
    fi
  done
) &
watchdog=$!
# soong_build's graph for a full Lineage tree can exceed an 11G machine and
# get OOM-killed mid-analysis; cap Go heap so it GCs instead (swap absorbs
# the rest at some speed cost).
export GOMEMLIMIT=${GOMEMLIMIT:-6GiB}
build_log=${ANDROID_BUILD_LOG:-$PROJECT/android-build.log}
# Stream the build log live without piping m's stdout: orphaned
# soong_build/siso children inherit a pipe FD and hang the runner step
# for 15+ minutes after m dies (and cancelled jobs lose their logs).
# Redirect-to-file plus a tailer avoids that failure class entirely.
tailer=""
start_tailer() { stdbuf -oL tail -f -n0 --retry "$build_log" & tailer=$!; }
stop_tailer() { if [[ -n $tailer ]]; then kill "$tailer" 2>/dev/null || true; tailer=""; fi; }
trap stop_tailer EXIT
if [[ ${DELETE_REPO_OBJECTS:-0} == 1 ]]; then
  # CI analysis survival: soong analysis of the full tree exceeds the
  # 16G no-swap runner's memory (oomd SIGTERM, orphaned soong_build then
  # hangs the step pipe). Phase 1 ("m nothing") forces analysis with a
  # temporary swapfile; phase 2 removes it (disk back for out/) and ninja
  # reuses the generated build.ninja instead of re-analyzing.
  # systemd-oomd SIGTERMs the whole cgroup (this script included) under
  # memory pressure; mask it so only the kernel OOM killer (SIGKILL to
  # the largest RSS) can strike, which the phases below tolerate.
  sudo systemctl stop systemd-oomd 2>/dev/null || true
  sudo systemctl mask systemd-oomd 2>/dev/null || true
  sudo ln -sf /dev/null /etc/systemd/system/systemd-oomd.service 2>/dev/null || true
  oomd_enabled=$(systemctl is-enabled systemd-oomd 2>/dev/null || true)
  oomd_active=$(systemctl is-active systemd-oomd 2>/dev/null || true)
  echo "systemd-oomd: enabled=${oomd_enabled:-unknown} active=${oomd_active:-unknown}"
  swap_file=""
  avail_gb=$(df --output=avail -BG "$WORK" | tail -n 1 | tr -dc '0-9')
  swap_gb=0
  if [[ ${avail_gb:-0} -ge 26 ]]; then swap_gb=16;
  elif [[ ${avail_gb:-0} -ge 20 ]]; then swap_gb=12;
  elif [[ ${avail_gb:-0} -ge 15 ]]; then swap_gb=8; fi
  echo "CI avail ${avail_gb}G -> swap ${swap_gb}G"
  if [[ $swap_gb -gt 0 && ! -e /swapfile ]]; then
    # dd, not fallocate: fallocate on the runner overlayfs silently yields
    # an unusable swapfile (swapon then fails and the chain short-circuits).
    sudo dd if=/dev/zero of=/swapfile bs=1M count=$((swap_gb * 1024)) status=none
    sudo chmod 600 /swapfile
    sudo mkswap /swapfile
    if sudo swapon /swapfile; then swap_file=/swapfile; fi
    free -g | head -n 3
    if [[ -n $swap_file ]]; then echo "CI swapfile enabled: ${swap_gb}G";
    else echo "WARNING: swapfile NOT activated" >&2; fi
    df -h "$WORK" | tail -n 1
  fi
  sudo sync 2>/dev/null || true
  echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null 2>&1 || true
  log "phase 1: analysis warm-up (m nothing)"
  start_tailer
  # setsid: siso/m group signalling on failure must not SIGTERM this script.
  setsid -w m nothing -j"$JOBS" >>"$build_log" 2>&1 \
    || echo "WARNING: analysis warm-up failed; continuing to full build" >&2
  stop_tailer
  tail -n 60 "$build_log" || true
  # Reap any analysis orphans before phase 2 so they cannot contend for
  # memory or keep writing to the log during the real compile.
  pkill -9 -f soong_build 2>/dev/null || true
  pkill -9 -f 'bin/siso' 2>/dev/null || true
  sleep 2
  if [[ -n $swap_file ]]; then
    sudo swapoff "$swap_file" || true
    sudo rm -f "$swap_file" || true
    echo "CI swapfile removed before compile phase"; df -h "$WORK" | tail -n 1
  fi
  log "phase 2: full build (m snow)"
fi
start_tailer
build_rc=0
setsid -w m snow -j"$JOBS" >>"$build_log" 2>&1 || build_rc=$?
stop_tailer
kill "$watchdog" 2>/dev/null || true
tail -n 300 "$build_log" || true
if [[ $build_rc -eq 0 ]]; then
  log "done; artifacts in out/target/product/snowcastle:"
  ls -lh out/target/product/snowcastle/ | head -n 40
fi
exit "$build_rc"
