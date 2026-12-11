"""The keyboard keeps its last row clear of a rounded panel's corners."""
import functools
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import fake_screens

PROJECT = Path(__file__).resolve().parents[1]
KEYBOARD = PROJECT / 'desktop/keyboard'
CONTROLLER = PROJECT / 'desktop/configuration/keyboard.c'
CC = os.environ.get('CC', 'cc')


def output(name, width, height, scale=1.0, enabled=True, transform='normal'):
    return {'name': name, 'enabled': enabled, 'transform': transform, 'scale': scale,
            'modes': [{'width': 1, 'height': 1, 'refresh': 60.0, 'current': False},
                      {'width': width, 'height': height, 'refresh': 60.0, 'current': True}]}


@functools.lru_cache(maxsize=1)
def tools():
    directory = Path(tempfile.mkdtemp(prefix='omarchy-keyboard-corner-'))
    unittest.addModuleCleanup(shutil.rmtree, directory, True)
    subprocess.run([CC, '-O2', '-std=c99', '-Wall', '-Wextra', '-Werror', str(KEYBOARD / 'test-corner.c'),
                    '-I', str(KEYBOARD), '-o', str(directory / 'test-corner'), '-lm'], check=True)
    subprocess.run([CC, '-O2', '-std=c99', '-Wall', '-Wextra', '-Werror', str(CONTROLLER),
                    '-o', str(directory / 'omarchy-keyboard')], check=True)
    return directory


def setUpModule():
    if not sys.platform.startswith('linux'):
        raise unittest.SkipTest('keyboard.c needs Linux headers')


class CornerInsets(unittest.TestCase):
    def test_the_inset_arithmetic(self):
        # 1242x2688 (radius 117) at scales 3 and 2.5, 828x1792 (radius 83) at 2.5 and
        # no corner: the values are asserted in the program.
        result = subprocess.run([str(tools() / 'test-corner')], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('OK', result.stdout)

    def test_the_wvkbd_patch_carries_the_header_that_is_tested(self):
        patch = (KEYBOARD / 'wvkbd-0.20.patch').read_text(encoding='utf-8')
        header = (KEYBOARD / 'orchard-corner.h').read_text(encoding='utf-8')
        added = [line[1:] for line in patch.split('b/orchard-corner.h', 1)[1].splitlines() if line.startswith('+')]
        self.assertEqual('\n'.join(added[1:]) + '\n', header)  # the first '+' is the file header
        self.assertIn('--corner-radius', patch)
        self.assertIn('--corner-panel-short', patch)
        self.assertIn('--notch-depth', patch)
        self.assertIn('wl_output_add_listener', patch)  # the transform is followed live: no restart on rotation
        self.assertIn('orchard_notch_edge(output_transform)', patch)
        self.assertIn('notch_on_output', patch)           # only on the output the surface entered
        self.assertIn('wl_output_release(notch_output)', patch)  # a removed output is released...
        self.assertIn('notch_output_name = name;', patch)        # ...and a re-added one bound again
        self.assertIn('|| notch_relayout_pending) {', patch)     # the next configure acts on a pending rebuild
        self.assertIn('height += orchard_bottom_inset;', patch)


class PanelMatch(unittest.TestCase):
    # The board this fork serves, as its device tree lists it.
    J71B = fake_screens.BOARDS['apple,j71b']

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.screens = fake_screens.write(Path(work.name) / 'screens.json')

    def synthetic(self):
        """A screens file with the synthetic j71b-shaped entry (see fake_screens)."""
        fake_screens.write(self.screens, [fake_screens.synthetic_j71b_panel()])
        return self.screens

    def corner(self, outputs, compatible=J71B, screens=None):
        result = subprocess.run([str(tools() / 'omarchy-keyboard'), '--test-corner', str(screens or self.screens),
                                 *compatible], input=json.dumps(outputs), capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout.strip()

    def test_orchards_data_gives_the_ipad_6_no_corner(self):
        # Orchard describes no shape for j71b: square corners, no notch, in
        # either orientation.
        self.assertEqual(self.corner([output('Unknown-1', 1536, 2048, 2.0)]), 'none')
        self.assertEqual(self.corner([output('Unknown-1', 2048, 1536, 2.0)]), 'none')

    def test_a_synthetic_entry_for_this_panel_reports_its_corner_and_notch(self):
        screens = self.synthetic()
        self.assertEqual(self.corner([output('Unknown-1', 1536, 2048, 2.0)], screens=screens),
                         '36 2048 1536 90')
        # The same at every transform: where the notch went is decided in
        # wvkbd from the output's transform (test-corner.c).
        for transform in ('normal', '90', '180', '270', 'flipped', 'flipped-90', 'flipped-180', 'flipped-270'):
            with self.subTest(transform=transform):
                self.assertEqual(self.corner([output('Unknown-1', 1536, 2048, 2.0, transform=transform)],
                                             screens=screens), '36 2048 1536 90')
        self.assertEqual(self.corner([output('Unknown-1', 2048, 1536, 2.0)], screens=screens),
                         '36 2048 1536 90')

    def test_a_mode_a_few_pixels_off_still_matches_the_synthetic_entry(self):
        screens = self.synthetic()
        self.assertEqual(self.corner([output('Unknown-1', 1538, 2046)], screens=screens), '36 2046 1538 90')
        self.assertEqual(self.corner([output('Unknown-1', 1544, 2048)], screens=screens), 'none')

    def test_the_panel_is_known_by_its_mode_whatever_its_connector(self):
        self.assertEqual(self.corner([output('DSI-1', 1536, 2048)], screens=self.synthetic()),
                         '36 2048 1536 90')

    def test_no_corner_without_the_boards_panel(self):
        screens = self.synthetic()
        self.assertEqual(self.corner([output('Unknown-1', 1920, 1080)], screens=screens), 'none')
        self.assertEqual(self.corner([output('Unknown-1', 1536, 2048, enabled=False)], screens=screens), 'none')
        self.assertEqual(self.corner([], screens=screens), 'none')

    def test_the_first_enabled_output_decides(self):
        monitor = output('HDMI-A-1', 3840, 2160)
        panel = output('Unknown-1', 1536, 2048)
        screens = self.synthetic()
        self.assertEqual(self.corner([output('eDP-1', 1, 1, enabled=False), panel, monitor], screens=screens),
                         '36 2048 1536 90')
        self.assertEqual(self.corner([monitor, panel], screens=screens), 'none')

    def test_the_board_picks_its_entry_most_specific_first(self):
        panel = [output('Unknown-1', 1536, 2048, 2.0)]
        screens = self.synthetic()
        self.assertEqual(self.corner(panel, ['apple,j71b', 'apple,t8010'], screens), '36 2048 1536 90')
        self.assertEqual(self.corner(panel, ['apple,t8010'], screens), 'none')
        self.assertEqual(self.corner(panel, [], screens), 'none')

    def test_other_schemas_and_broken_files_give_no_corner(self):
        for text in ('', 'not JSON', json.dumps({'schema': 2, 'screens': [fake_screens.synthetic_j71b_panel()]}),
                     json.dumps({'schema': 1, 'screens': {}})):
            with self.subTest(text=text):
                self.screens.write_text(text)
                result = subprocess.run([str(tools() / 'omarchy-keyboard'), '--test-corner', str(self.screens),
                                         *self.J71B], input=json.dumps([output('Unknown-1', 1536, 2048)]),
                                        capture_output=True, text=True, timeout=10)
                self.assertIn(result.returncode, (0, 1))
                self.assertNotIn('36 2048', result.stdout)

    def test_orchards_outlines_do_not_overflow_the_reader(self):
        # The real file carries each board's outline: some tens of KiB per platform.
        entries = [{**fake_screens.synthetic_j71b_panel(), 'outline': 'M0 0 ' + 'L1 1 ' * 4000}]
        fake_screens.write(self.screens, entries)
        self.assertEqual(self.corner([output('Unknown-1', 1536, 2048, 2.0)]), '36 2048 1536 90')

    def test_malformed_input_is_no_corner_not_a_crash(self):
        for text in ('', '[', '{"x":', '[{"name":"Unknown-1","modes":[{]}]'):
            with self.subTest(text=text):
                result = subprocess.run([str(tools() / 'omarchy-keyboard'), '--test-corner', str(self.screens),
                                         *self.J71B], input=text, capture_output=True, text=True, timeout=10)
                self.assertIn(result.returncode, (0, 1))
                self.assertNotIn('36 2048', result.stdout)

    def test_the_screen_data_is_orchards(self):
        # One source: orchard's file, and no panel repeated in the controller.
        source = CONTROLLER.read_text(encoding='utf-8')
        self.assertIn('/usr/lib/orchard/screens.json', source)
        self.assertNotIn('display-cutouts.json', source)
        self.assertNotIn('apple,j71b', source)
        self.assertNotIn('1536x2048', source)


if __name__ == '__main__':
    unittest.main()
