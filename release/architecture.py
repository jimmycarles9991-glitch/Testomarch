"""Userspace target and executable checks shared by the release producers.

This fork targets one device: the iPad 6 (Wi-Fi), board j71b — an A10
(apple,t8010) on orchard's apple-16k platform, aarch64 userspace. There is
no second architecture and no other platform.
"""
from pathlib import Path
import struct
import tomllib


TARGETS = {
    'aarch64': {'orchard': 'arm64', 'machine': 'aarch64', 'class': 2, 'elf_machine': 183},
}

# The one platform this fork builds for: apple-16k (A9, A10, A11, A12 and A13
# boards have it in orchard; the iPad 6 Wi-Fi, j71b, is the only board the
# rest of this tree is kept for).
PLATFORMS = ('apple-16k',)


def validate(architecture):
    if architecture not in TARGETS:
        raise ValueError(f'Unsupported userspace architecture: {architecture} '
                         '(this fork is aarch64 only: iPad 6 Wi-Fi, j71b)')
    return architecture


def orchard_arch(architecture):
    return TARGETS[validate(architecture)]['orchard']


def machine(architecture):
    return TARGETS[validate(architecture)]['machine']


def podman_arch(architecture):
    return orchard_arch(architecture)


def platform_arch(platform, snapshot=None):
    """The userspace ISA for PLATFORM, checked against its Orchard descriptor."""
    if platform not in PLATFORMS:
        raise ValueError(f'{platform}: this fork builds only for apple-16k '
                         '(iPad 6 Wi-Fi, j71b)')
    if snapshot is not None:
        if not isinstance(platform, str) or '/' in platform or platform in ('', '.', '..'):
            raise ValueError('Invalid platform name')
        path = Path(snapshot) / 'platforms' / (platform + '.toml')
        arch = tomllib.loads(path.read_text())['kernel']['arch']
        if arch != TARGETS['aarch64']['orchard']:
            raise ValueError(f'{platform}: unsupported kernel architecture {arch}')
    return 'aarch64'


def check_elf(data, architecture, label='binary', *, executable=True):
    """Require an executable/shared aarch64 ELF."""
    target = TARGETS[validate(architecture)]
    if isinstance(data, (str, Path)):
        with Path(data).open('rb') as stream:
            data = stream.read(64)
    minimum = 64
    if (len(data) < minimum or data[:4] != b'\x7fELF' or
            data[4] != target['class'] or data[5:7] != b'\x01\x01'):
        raise ValueError(f'{label}: expected little-endian {architecture} ELF')
    kind, elf_machine, version = struct.unpack_from('<HHI', data, 16)
    if kind not in ((2, 3) if executable else (1, 2, 3)) or elf_machine != target['elf_machine'] or version != 1:
        raise ValueError(f'{label}: executable architecture differs from {architecture}')
    header_size = struct.unpack_from('<H', data, 52)[0]
    if header_size != minimum:
        raise ValueError(f'{label}: invalid ELF header size')
    return architecture
