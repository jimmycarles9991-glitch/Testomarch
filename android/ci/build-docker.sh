#!/usr/bin/env bash
# Local LineageOS snowcastle build in Docker, with all state on a big
# external drive. Usage:
#
#   android/ci/build-docker.sh /path/to/external/drive [normal|apfs]
#
# The drive must be mounted, writable, and have >= 200G free (a shallow
# sync + build out needs ~170G). ext4 strongly recommended: exFAT/NTFS
# break Android builds (symlinks, permissions, case sensitivity). The
# sync, ccache and out/ all live under <drive>/lineage-work and survive
# between runs; delete that directory only if you mean it.
set -euo pipefail

DRIVE=${1:?usage: build-docker.sh EXTERNAL_DRIVE_PATH [normal|apfs]}
SCHEME=${2:-${SNOWCASTLE_PARTITION_SCHEME:-normal}}
HERE=$(cd "$(dirname "$0")" && pwd)
PROJECT=$(cd "$HERE/../.." && pwd)

[[ -d $DRIVE && -w $DRIVE ]] || { echo "$DRIVE must exist and be writable (mount the drive first)" >&2; exit 1; }
mountpoint -q "$DRIVE" || { echo "$DRIVE is not a mountpoint (drive unmounted?); refusing to bind-mount an empty local dir instead of the drive" >&2; exit 1; }
fstype=$(stat -f -c %T "$DRIVE")
free_gb=$(df --output=avail -BG "$DRIVE" | tail -n 1 | tr -dc '0-9')
echo "drive: $DRIVE (fs=$fstype, ${free_gb}G free)"
if [[ $fstype != ext4 && $fstype != xfs && $fstype != btrfs && $fstype != bcachefs ]]; then
  echo "WARNING: filesystem '$fstype' is not a native Linux fs; Android builds need symlinks/permissions/case sensitivity. Use ext4." >&2
fi
if [[ ${free_gb:-0} -lt 200 ]]; then
  echo "WARNING: only ${free_gb}G free; a full sync+build needs ~170G. Continuing anyway." >&2
fi

mkdir -p "$DRIVE/lineage-work" "$DRIVE/lineage-work/ccache"
docker build -t testomarch-lineage-build \
  --build-arg UID="$(id -u)" --build-arg GID="$(id -g)" \
  -f "$HERE/Dockerfile" "$HERE"

docker run --rm \
  -e LINEAGE_WORK=/work/lineage \
  -e CCACHE_DIR=/work/ccache \
  -e SKIP_APT=1 \
  -e SNOWCASTLE_PARTITION_SCHEME="$SCHEME" \
  -e ANDROID_BUILD_LOG=/work/build.log \
  -v "$DRIVE/lineage-work:/work" \
  -v "$PROJECT:/srv/testomarch:ro" \
  testomarch-lineage-build \
  bash /srv/testomarch/android/ci/build-lineage.sh

echo "artifacts: $DRIVE/lineage-work/out/target/product/snowcastle/"
ls -lh "$DRIVE/lineage-work/out/target/product/snowcastle/" | head -n 30
