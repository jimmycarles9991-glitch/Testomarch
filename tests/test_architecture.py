"""A release's native components must agree with its userspace ABI.

This fork is aarch64 only (iPad 6 Wi-Fi, j71b, on apple-16k).
"""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

from release.architecture import PLATFORMS, check_elf, orchard_arch, platform_arch


PROJECT = Path(__file__).resolve().parents[1]
PRODUCER = {'orchard': {'commit': 'a' * 40, 'modified': False, 'tree_sha256': 'b' * 64},
            'buildenv': {'sha256': 'c' * 64}, 'wrapper': {'sha256': 'd' * 64}}


def executable(architecture='aarch64'):
    if architecture != 'aarch64':
        # A 32-bit ELF, as a foreign component would carry.
        data = bytearray(52)
        data[:7] = b'\x7fELF' + bytes((1, 1, 1))
        struct.pack_into('<HHI', data, 16, 2, 40, 1)
        struct.pack_into('<H', data, 40, 52)
        struct.pack_into('<I', data, 36, 0x05000400)
        return bytes(data)
    data = bytearray(64)
    data[:7] = b'\x7fELF' + bytes((2, 1, 1))
    struct.pack_into('<HHI', data, 16, 3, 183, 1)
    struct.pack_into('<H', data, 52, 64)
    return bytes(data)


def static_executable(architecture='aarch64'):
    assert architecture == 'aarch64'
    data = bytearray(executable(architecture))
    offset, size = len(data), 56
    data.extend(bytes(size))
    struct.pack_into('<Q', data, 32, offset)
    struct.pack_into('<HH', data, 54, size, 1)
    struct.pack_into('<I', data, offset, 1)
    return bytes(data)


def build_entry():
    spec = importlib.util.spec_from_file_location('architecture_build', PROJECT / 'tools/build.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def platform(snapshot, name, arch):
    path = snapshot / 'platforms' / (name + '.toml')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('[kernel]\narch = ' + json.dumps(arch) + '\n')


class ExecutableArchitectureTests(unittest.TestCase):
    def test_aarch64_is_accepted_and_a_32_bit_elf_is_not(self):
        self.assertEqual(check_elf(executable('aarch64'), 'aarch64'), 'aarch64')
        with self.assertRaisesRegex(ValueError, 'ELF'):
            check_elf(executable('armv7h'), 'aarch64')

    def test_armv7h_is_not_a_supported_architecture_here(self):
        for call in (lambda: check_elf(executable('aarch64'), 'armv7h'),
                     lambda: orchard_arch('armv7h')):
            with self.assertRaisesRegex(ValueError, 'aarch64 only'):
                call()

    def test_bad_framing_and_non_executables_are_rejected(self):
        for offset, value in ((5, 2), (6, 0), (16, 1), (18, 62), (20, 2), (52, 51)):
            data = bytearray(executable('aarch64'))
            data[offset] = value
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                check_elf(data, 'aarch64')
        with self.assertRaises(ValueError):
            check_elf(executable('aarch64')[:51], 'aarch64')

    def test_path_check_reads_header_from_actual_component(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'helper'
            path.write_bytes(executable('aarch64') + bytes(4096))
            self.assertEqual(check_elf(path, 'aarch64'), 'aarch64')


class ArchitectureSelectionTests(unittest.TestCase):
    def test_only_apple_16k_is_a_platform_here(self):
        self.assertEqual(PLATFORMS, ('apple-16k',))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            platform(root, 'apple-16k', 'arm64')
            self.assertEqual(platform_arch('apple-16k', root), 'aarch64')
            self.assertEqual(platform_arch('apple-16k'), 'aarch64')
            self.assertEqual(orchard_arch('aarch64'), 'arm64')
            for name in ('apple-4k', 'apple-armv7', 'future-arm-board'):
                platform(root, name, 'arm64' if name == 'apple-4k' else 'arm')
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'apple-16k'):
                    platform_arch(name, root)
            with self.assertRaises(ValueError):
                platform_arch('../apple-16k', root)

    def test_default_and_all_keep_only_apple_16k(self):
        entry = build_entry()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            platform(root, 'apple-16k', 'arm64')
            platform(root, 'apple-4k', 'arm64')
            platform(root, 'apple-armv7', 'arm')
            self.assertEqual(entry.targets(root, []), ('aarch64', ['apple-16k']))
            self.assertEqual(entry.targets(root, ['apple-16k']), ('aarch64', ['apple-16k']))
            self.assertEqual(entry.targets(root, ['all']), ('aarch64', ['apple-16k']))
            for names, arch in ((['apple-4k'], None), (['apple-armv7'], None),
                                (['apple-16k'], 'armv7h'), (['all', 'apple-16k'], None)):
                with self.subTest(names=names, arch=arch), self.assertRaises(ValueError):
                    entry.targets(root, names, arch)

    def test_build_propagates_isa_and_separates_component_cache_keys(self):
        entry = build_entry()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            orchard = root / 'orchard'
            (orchard / 'src/orchard').mkdir(parents=True)
            platform(orchard, 'apple-16k', 'arm64')
            platform(orchard, 'apple-armv7', 'arm')
            calls, keys = [], {}
            tools = root / 'arm'
            tools.mkdir()
            for name in ('busybox', 'dropbear', 'dropbearkey'):
                (tools / name).write_bytes(static_executable('aarch64'))

            def component(project, name, inputs, produce, *, artifact, extra=()):
                target = root / 'components' / name / artifact
                produce(target, root / 'work')
                keys[name] = extra
                return target, 'f' * 64

            # orchard's parts, handed over as orchard build does.
            handed = root / 'inputs.json'
            handed.write_text(json.dumps({'architecture': 'arm64',
                                          'platforms': {'apple-16k': {'boards': {'j71b': 't8010-j71b'}}},
                                          'shared': {'tools': {name: str(tools / name) for name in
                                                               ('busybox', 'dropbear', 'dropbearkey')}}}))

            argv = ['build', '--version', 'test', '--output', str(root / 'release'),
                    '--orchard', str(orchard), '--platform', 'apple-16k',
                    '--builder-image', 'custom:builder', '--inputs', str(handed)]
            with patch.dict(os.environ, dict(os.environ)), patch.object(sys, 'argv', argv), patch.object(entry, 'PROJECT', root), \
                    patch.object(entry, 'component', component), \
                    patch.object(entry, 'builder_key', side_effect=lambda image: 'id:' + (image or '')), \
                    patch.object(entry, 'package_version', return_value='0.3.1'), \
                    patch.object(entry, 'fetch_recipe', side_effect=lambda path: (path.mkdir(parents=True),
                                                                                 (path / 'PKGBUILD').write_text('r'))), \
                    patch.object(entry, 'run', side_effect=lambda *args: calls.append(tuple(map(str, args)))):
                entry.main()
            release = next(call for call in calls if 'release.build' in call)
            self.assertEqual(release[release.index('--inputs') + 1], str(handed.resolve()))
            # The package is keyed by the recipe and the version too.
            self.assertIn('0.3.1', keys['package'])
            for name in ('package', 'base'):
                self.assertIn('aarch64', keys[name])
                self.assertIn('id:custom:builder', keys[name])
            for script in ('release.package', 'system/build-rootfs'):
                call = next(call for call in calls if script in call)
                self.assertEqual(call[call.index('--architecture') + 1], 'aarch64')
                self.assertEqual(call[call.index('--builder-image') + 1], 'custom:builder')
            release = next(call for call in calls if 'release.build' in call)
            self.assertEqual(release[release.index('--architecture') + 1], 'aarch64')
            self.assertEqual(release[release.index('--dropbear') + 1], str(tools / 'dropbear'))
            for removed in ('--device', '--loader', '--pongo', '--component-keys'):
                self.assertNotIn(removed, release)
            self.assertTrue(any('release.audit' in call for call in calls))

    def test_base_cache_invalidates_when_either_package_helper_changes(self):
        entry = build_entry()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in entry.INPUTS['base']:
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(PROJECT / name, target)
            produce = lambda path, work: path.write_text('base fixture')
            _, previous = entry.component(root, 'base', entry.INPUTS['base'], produce, artifact='base')
            for name in ('system/rank-mirrors', 'system/pacman-download'):
                path = root / name
                path.write_bytes(path.read_bytes() + b'\n# changed package helper\n')
                _, current = entry.component(root, 'base', entry.INPUTS['base'], produce, artifact='base')
                self.assertNotEqual(current, previous, name)
                previous = current

    def test_native_caches_bind_the_wrapper_and_selected_build_environment(self):
        entry = build_entry()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ('package',):
                for relative in entry.INPUTS[name]:
                    # A directory input gets a file in it; the wrapper below is one of the desktop's.
                    path = root / relative / 'fixture' if (PROJECT / relative).is_dir() else root / relative
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text('source fixture')
            (root / 'desktop/snapshot_buildenv.py').write_text('wrapper')
            make = lambda path, work: path.write_text('binary fixture')
            first = {}
            producer = json.dumps(PRODUCER, sort_keys=True)
            for name in ('package',):
                _, first[name] = entry.component(root, name, entry.INPUTS[name], make, artifact='binary', extra=[producer])
            (root / 'desktop/snapshot_buildenv.py').write_text('changed wrapper')
            second = {}
            for name in first:
                _, second[name] = entry.component(root, name, entry.INPUTS[name], make, artifact='binary', extra=[producer])
                self.assertNotEqual(first[name], second[name])
            changed = {**PRODUCER, 'buildenv': {'sha256': 'e' * 64}}
            for name in first:
                _, third = entry.component(root, name, entry.INPUTS[name], make, artifact='binary',
                                           extra=[json.dumps(changed, sort_keys=True)])
                self.assertNotEqual(second[name], third)


if __name__ == '__main__':
    unittest.main()
