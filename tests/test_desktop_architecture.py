"""The builder the image's omarchy-a package is made in (aarch64 only)."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'desktop'))
from target import builder


class FakeBuildenv:
    def __init__(self, native=False):
        self.is_native = native
        self.calls = []

    def native(self):
        return self.is_native

    def build(self, *args, **kwargs):
        self.calls.append((args, kwargs))


class DesktopArchitecture(unittest.TestCase):
    def test_native_builder_rejects_wrong_machine(self):
        with patch('target.platform.machine', return_value='x86_64'):
            with self.assertRaisesRegex(ValueError, 'architecture differs'):
                builder(FakeBuildenv(True), 'aarch64')

    def test_other_architectures_are_not_supported_here(self):
        environment = FakeBuildenv()
        with self.assertRaisesRegex(ValueError, 'aarch64 only'):
            builder(environment, 'armv7h')
        self.assertEqual(environment.calls, [])

    def test_default_aarch64_builder_keeps_pinned_recipe(self):
        environment = FakeBuildenv()
        self.assertEqual(builder(environment, 'aarch64'), 'localhost/omarchy-a-desktop-builder:arm64')
        self.assertEqual(environment.calls[0][1], {'arch': 'arm64'})
        self.assertEqual(environment.calls[0][0][1], PROJECT / 'desktop/Containerfile')


if __name__ == '__main__':
    unittest.main()
