# Android on the iPad 6 (Wi-Fi, j71b) — bring-up

Goal: boot Android (LineageOS) on the iPad 6 instead of the Omarchy desktop,
reusing the work that already boots Android on the iPad 7 (same A10 SoC):

- **LineageOS snowcastle** device tree (`LineageOS/android_device_apple_snowcastle`,
  branch `lineage-24.0`): mainline‑common based, `drmfb-composer` over the
  bootloader framebuffer, m1n1‑blob boot (kernel + dtb.img + syscfg payload +
  ramdisk concatenated), two partition schemes (`normal` = real Android
  partitions beside iPadOS; `apfs` = images in an APFS volume, userdata in RAM).
- **Pauli1Go's HoolockLinux kernel fork** (branch `hoolock`, based on
  postmarketOS Apple kernels): adds iPad 7 / iPhone 7 Plus touchscreen
  (`apple_z2`), BCM4355 Wi‑Fi/BT and charging support. Its
  `t8010-j71b.dts` upstream is a stub (include + compatible only).
- **Pauli1Go's m1n1 fork** (branch `idevice`): the bootloader half of the blob.

> **Legal/practical:** snowcastle's README warns — do **not** distribute
> builds containing Apple firmware files or per‑device SysCfg payloads.
> Firmware is extracted from *your* iPad's IPSW on your machine, SysCfg is
> captured from *your* unit. Neither goes in this repository.

## What this fork adds for j71b

| Piece | File here | Notes |
|---|---|---|
| DTS | `android/kernel/t8010-j71b.dts` | Replaces the stub in the Pauli kernel. Structure from Pauli's `t8010-ipad7.dtsi`, values from OrchardLinux/linux `t8010-ipad6.dtsi`: battery 8827000µAh + `ti,bq27540-hdq`, touchscreen 1536×2048 @4MHz (no display‑sync), Wi‑Fi `pci14e4,43dc` + `brcm,ccode-map-trivial` (no board‑type/antenna‑sku), BT `apple,j71b-bcm4355c1-bt`, ALS `apple,ct819`. Verified: preprocesses + compiles to a DTB against the Hoolock tree. |
| z2 touch driver | `android/kernel/patches/0001-j71b-z2-and-bt-compatibles.patch` | Adds `apple,j71b-touchscreen` (new `APPLE_Z2_VARIANT_J71B`, gated like J172 for initial‑config/init‑reads/CS‑delay — **needs device verification**) and `apple,j71b-bcm4355c1-bt` (same device data as J172). |
| Build | `android/ci/build-lineage.sh`, `.github/workflows/android.yml` | Shallow Lineage sync → `breakfast snowcastle` → kernel (patches above + snowcastle's Android kernel patches + Kconfig fix) → utilities/ipsw/m1n1 → `m snow`. Manual‑dispatch only; a cold run is hours. |

Known gaps (in roughly boot order):

1. **Panel**: only `framebuffer0` (iBoot/m1n1 scanout) via `drmfb-composer`
   at first. Orchard's native eDP panel driver (`disp0`) is not in the
   Hoolock tree; expect the bootloader's mode until that is ported.
2. **Touch**: firmware file name in the DTS (`apple/dfrmtfw-j71b-k1f19-6.bin`)
   is a placeholder patterned on the iPad 7's — confirm from your IPSW
   extraction (below) and fix. Z2 variant behaviour needs a device boot.
3. **generate_firmware J71B case**: snowcastle's on‑device script only knows
   D11/D111/D21/J172. Add a `J71B` case with values extracted from your IPSW:
   `KERNELCACHE_SHA256`, `FW_SMARTIO_OFFSET/SIZE/SHA256` (`t8010-smartio.bin`),
   `FW_MAKEZ2FW_PARAM/PATH/SHA256`, `FW_MAKEZ2FW_SOURCE` (the
   `J71B_Multitouch.im4p` name/sha in the IPSW), `FW_MAKEZ2FW_USE_SYSCFG`.
4. **Wi‑Fi/BT firmware naming**: j71b's BCM4355 firmware set differs from
   J172's `rudderb` board‑type set. Confirm what `brcmfmac` requests
   (`brcmfmac4355c1-pcie.apple,j71b.*` in orchard's firmware list) against
   the generated files, adjust the DTS/`generate_firmware` hcdpack case.
5. **Charging**: omitted. The iPad 6's Tristar charger driver
   (`apple,j71b-tristar-charger`) exists only in OrchardLinux/linux; the
   iPad 7's SN2400 is a different chip. Port or rely on fuel‑gauge only.
6. **Audio/mics/USB‑role/smart‑cover**: not in the DTS yet (orchard has
   all of them; port node‑by‑node as drivers land in the Hoolock tree).
7. **SysCfg payload**: `m1n1-syscfg.payload` is per‑unit. Blob built
   without it is generic; the payload capture (Pauli's iPad 7 guide,
   adapted to j71b) is a device step — never commit the payload.

## Build it

### CI (recommended on this machine: 8 cores / 11 GiB / 72 GiB free is under
the ~100 GB a Lineage sync+build wants)

```sh
gh workflow run android.yml -R jimmycarles9991-glitch/Testomarch \
  -f partition_scheme=normal -f lineage_branch=lineage-24.0
gh run watch -R jimmycarles9991-glitch/Testomarch   # hours; ccache persists between runs
```

Artifacts land on the run page (`snowcastle-<scheme>-<run_id>`): the
`snowcastle-<scheme>-LineageOS-*.zip` package plus individual images/blobs.
Expect the first run to need fixes (kernel patch drift, prebuilt paths);
the log is the bug report.

### Local (big disk + ≥16 GiB RAM advised)

```sh
SNOWCASTLE_PARTITION_SCHEME=apfs bash android/ci/build-lineage.sh
# sync lands in ./lineage (gitignored), build: m snow
```

## Device steps (physical iPad 6, j71b only)

These need the unit in hand, DFU/palera1n access, and the DFU‑bell rule
from orchard's AGENTS.md (one attempt per go-ahead; say when you take the
device and give it back). Steps follow snowcastle's README; iPad‑6 specific
captures:

1. Jailbreak with palera1n (rootless), install OpenSSH from Sileo, set a
   root password, SSH in as root.
2. Capture SysCfg for m1n1 (adapt Pauli1Go's iPad 7 guide for j71b) →
   `device/apple/snowcastle/prebuilts/m1n1-syscfg.payload` locally.
   Rebuild;
   the resulting `m1n1-boot.bin` is usable **only on this unit**.
3. Get the IPSW for the installed iPadOS build (`ipsw download --device
   iPad7,5 --build <build>`), extract firmware with `hKernelFWExtractor`,
   and fill the `generate_firmware` J71B case (above) from the real files:
   multitouch `.im4p`, smartio offsets, kernelcache sha256. The BT HCD is
   packed by `hcdpack` from the extracted firmware.
4. Partitions: `normal` needs Resize‑APFS‑style shrinking first (same as
   orchard install) + `system` ≥3 GiB, `vendor` ≥256 MiB, `metadata`,
   `userdata` ≥2 GiB, then fastbootd flashing per snowcastle README.
   `apfs` needs images copied into `/private/preboot/android/` over SSH
   (userdata stays in RAM — expect papercuts, great for first boots).
5. Boot the blob per snowcastle README (m1n1‑boot/recovery), read
   `/proc/device-tree`, dmesg and logcat before guessing; bound every
   on‑device command with `timeout -k 5 N`.

## References

- LineageOS snowcastle: <https://github.com/LineageOS/android_device_apple_snowcastle>
- Pauli1Go HoolockLinux (kernel `hoolock` branch, m1n1 `idevice` branch):
  <https://github.com/Pauli1Go/HoolockLinux>, <https://github.com/Pauli1Go/m1n1>
- Orchard j71b DTS (values source): OrchardLinux/linux
  `arch/arm64/boot/dts/apple/t8010-ipad6.dtsi`
- Project Cascadia (A10 boot chain background):
  <https://github.com/rzxvx/Project-Cascadia>
