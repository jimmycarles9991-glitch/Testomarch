# Notes for coding agents

## This fork: one device (j71b), on purpose

This tree is a fork stripped to a single device: the **iPad 6 (Wi-Fi),
board j71b** (A10, `apple-16k`, aarch64). Every other board and the whole
32-bit platform were removed deliberately — there is no ARMv7 build, no
other-board audio/display/GPU configuration, and no multi-board panel
table. Do not re-add other devices or opt-outs for them; the reason is
written here: the fork's owner wants one target tree, currently as the base
for trying Android on the iPad 6 instead of Omarchy. `platform_arch`
rejects every platform but `apple-16k`, and `orchard.local.toml` should pin
`platform = "apple-16k"` and `device = "j71b"` (see README.md).

## Read orchard's AGENTS.md first

Every agent working in any OrchardLinux repository reads OrchardLinux/orchard's
AGENTS.md before it starts, every session, whatever the task:
https://github.com/OrchardLinux/orchard/blob/main/AGENTS.md
(raw: https://raw.githubusercontent.com/OrchardLinux/orchard/main/AGENTS.md).
Fetch it even without a local orchard checkout. Its rules apply here too,
above all: every build goes through `orchard build`, never a producer or a
build script run by hand. Where this file says more, both apply.


## Tests

Run the tests with `python3 -m unittest discover -s tests` (Python 3.11 or
newer with `jsonschema`; on the Mac `/opt/glustore/bin/python3.14`). They test
against orchard: CI installs orchard main, and elsewhere they take orchard's
`src/` from `ORCHARD_SRC` or from an orchard checkout beside this one (or
beside the main checkout of a worktree). The suite is green on main, on Linux
and macOS: a failing test is yours to fix. Don't compare against main. A test
that needs what a Mac lacks (a Linux-only tool) skips with its reason.

## Everything benefits every device

**Key changes on what the hardware reports.** Within this fork's one board
(j71b), a desktop, audio, power or input change applies wherever the hardware
it needs is present. Key it on what the device has (a driver, a sensor, a
property it reports), not on a board name.

**Every opt-in or opt-out needs a very good reason, written next to it:** the
hardware is absent, or there is evidence that it breaks that board.
**"Untested" is never a reason.**

## Changelog

- CHANGELOG.md is curated: one entry per meaningful unit of work that someone
  using the tablet would notice (desktop, system or install behaviour), not
  per commit, refactor or CI change. Kernel, driver and device changes belong
  in orchard's changelog.
- When you finish such a unit, propose the entry under Unreleased: what
  changed, described by its effect. Add it only after the user explicitly
  approves it, and never edit the changelog without that approval.

## Installed tablets

- Everything this repository puts on a tablet is the `omarchy-a` package
  (`release/package.py`; the recipe is OrchardLinux/packages' `packages/omarchy-a/arch`).
  Tablets get it with a release, through `[orchard]`, and `pacman -Syu` /
  `omarchy-update`. A changed file the package ships reaches them by itself.
- The tablet user's files (`~/.config`, seeded from `/etc/skel`) are theirs:
  a changed default reaches only new users. When existing ones need it, add a
  migration (`desktop/shell/bin/omarchy-dev-add-migration`, user-level, no
  sudo; replace a whole file with `omarchy-refresh-config`, which keeps a
  backup). Root's part of a change goes into
  `system/overlay/usr/lib/omarchy-a/package-install`.
- A new runtime dependency goes into the recipe's `depends` in
  OrchardLinux/packages, not `system/packages.txt`.
