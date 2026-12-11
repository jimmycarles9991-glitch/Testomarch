"""Release boundaries reject a desktop component or root of another architecture."""
import json
from pathlib import Path
import struct
import tempfile
import unittest

from release import manifests, public_root


def elf(architecture='aarch64'):
    if architecture != 'aarch64':
        raw = bytearray(52)
        raw[:7] = b'\x7fELF' + bytes((1, 1, 1))
        struct.pack_into('<HHI', raw, 16, 2, 40, 1)
        struct.pack_into('<H', raw, 40, len(raw))
        struct.pack_into('<I', raw, 36, 0x05000400)
        return bytes(raw)
    raw = bytearray(64)
    raw[:7] = b'\x7fELF' + bytes((2, 1, 1))
    struct.pack_into('<HHI', raw, 16, 2, 183, 1)
    struct.pack_into('<H', raw, 52, len(raw))
    return bytes(raw)


class ReleaseArchitecture(unittest.TestCase):
    def test_access_tools_must_match_target(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tools = {}
            for name in ('busybox', 'dropbear', 'dropbearkey'):
                path = root / name
                path.write_bytes(elf('armv7h'))
                tools[name] = path
            with self.assertRaisesRegex(ValueError, 'dropbear'):
                public_root.access_files(tools, 'aarch64')
            for path in tools.values():
                path.write_bytes(elf('aarch64'))
            self.assertEqual(len(public_root.access_files(tools, 'aarch64')), 3)
            tools['dropbear'].write_bytes(elf('armv7h'))
            with self.assertRaisesRegex(ValueError, 'dropbear'):
                public_root.access_files(tools, 'aarch64')

    def test_base_receipt_refuses_foreign_root_before_assembly(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            receipt = root / 'base.json'
            receipt.write_text(json.dumps({'architecture': 'aarch64'}))
            with self.assertRaisesRegex(ValueError, 'aarch64 only'):
                public_root.build(root / 'base.gz', receipt, root / 'out', 'test', architecture='armv7h')
            self.assertFalse((root / 'out').exists())

    def test_the_manifest_is_the_aarch64_root_with_its_logo(self):
        from test_manifests_and_recovery import release_files
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = manifests.write(root, 'j71b-test', release_files(root), {'commit': 'a' * 40, 'modified': False})
            record = manifests.read_release(path)
            self.assertIsNotNone(record['logo'])
            doc = manifests.tomllib.loads(path.read_text())
            self.assertEqual(doc['architecture'], 'aarch64')
            for absent in ('cascadia', 'm1n1_armv7', 'pongo', 'platforms', 'install_tools', 'boot_method'):
                self.assertNotIn(absent, doc)
            (root / 'other').mkdir()
            with self.assertRaisesRegex(ValueError, 'aarch64 only'):
                manifests.write(root / 'other', 'x', release_files(root / 'other'),
                                {'commit': 'a' * 40, 'modified': False}, architecture='armv7h')


if __name__ == '__main__':
    unittest.main()
