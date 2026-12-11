"""The bar's cutout handling, on the iPad 6 panel this fork serves."""
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import tomllib
import unittest

import fake_screens
import orchard_source  # noqa: F401  (makes orchard importable)
from test_monitor_state import IPAD

PROJECT = Path(__file__).resolve().parents[1]
BAR = PROJECT / 'desktop/shell/shell/plugins/bar'
MODEL = BAR / 'BarModel.js'
# The screens file's panels, each read as on its own board, so one script
# measures them all. The shipped file has no entry for this board (j71b);
# tests that need a cutout write fake_screens.synthetic_j71b_panel() first.
BOARD_CUTOUTS = r'''
const screensText = require('node:fs').readFileSync(process.argv[%d], 'utf8');
const cutouts = JSON.parse(screensText).screens.map(s => s.compatible)
  .flatMap(c => model.parseScreens(screensText, [c, 'apple,soc']));
'''


@unittest.skipUnless(shutil.which('node'), 'node is required for bar model validation')
class BarCutoutTests(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.screens = fake_screens.write(Path(work.name) / 'screens.json')

    def node(self, script, *args):
        result = subprocess.run(['node', '-e', script, str(MODEL), *map(str, args)],
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_parses_legacy_notches_and_rounded_panels(self):
        parsed = self.node(r'''
const model = require(process.argv[1]);
const panel = {connector: 'Unknown', width: 1536, height: 2048};
console.log(JSON.stringify(model.parseCutouts(JSON.stringify({panels: [
  {...panel, connector: 'eDP', top: 64},
  {...panel, top: 90, corner: 36},
  {...panel, top: 0, corner: 36},
  {...panel, top: 90, corner: -36},
  {...panel, top: 90, notchLeft: 600},
  {...panel, top: 90, notchLeft: 936, notchRight: 600},
  {...panel, top: 90, notchLeft: 600, notchRight: 936},
  {...panel, corner: 36},
  {...panel, top: 0},
]}))));
''')
        self.assertEqual([(p['connector'], p['top'], p.get('corner')) for p in parsed],
                         [('eDP', 64, None), ('Unknown', 90, 36), ('Unknown', 0, 36),
                          ('Unknown', 90, None), ('Unknown', 90, None), ('Unknown', 90, None)])
        self.assertFalse(any('notchLeft' in panel or 'notchRight' in panel for panel in parsed[:-1]))
        self.assertEqual((parsed[-1]['notchLeft'], parsed[-1]['notchRight']), (600, 936))

    def test_this_panel_has_no_notch_floor(self):
        # j71b at scale 2, both orientations: orchard describes no shape for
        # it, so there is no floor, waiting, beside-right centring or inset.
        results = self.node(r'''
const model = require(process.argv[1]);
''' + BOARD_CUTOUTS % 2 + r'''const mode = {width: 1536, height: 2048, transform: 0};
const measure = (w, h, dpr, m, position = 'top', name = 'Unknown-1', panels = cutouts) => [
  model.cutoutTop(panels, name, w, h, dpr, m),
  model.cutoutPending(panels, position, name, w, h, dpr, m),
  model.centerBesideRight(panels, position, name, w, h, dpr, m),
  model.cornerInset(panels, name, w, h, dpr, m, 30, 16),
  model.notchEars(panels, position, name, w, h, dpr, m, 4),
];
console.log(JSON.stringify({
  portrait: measure(768, 1024, 2, mode),
  portraitNoMode: measure(768, 1024, 2, null),
  landscape: measure(1024, 768, 2, {...mode, transform: 1}),
  bottom: measure(768, 1024, 2, mode, 'bottom'),
  macFloor: model.notchFloor([{connector: 'eDP', width: 3024, height: 1964, top: 64}],
    'top', 'eDP-1', 1512, 982, 2, null, 36),
}));
''', self.screens)
        for name in ('portrait', 'portraitNoMode', 'landscape', 'bottom'):
            self.assertEqual(results[name], [0, False, False, 0, None], name)
        self.assertEqual(results['macFloor'], 36)

    def test_synthetic_notched_panel_uses_only_the_top_edge(self):
        # The generic machinery, on a synthetic entry with this panel's size:
        # floor 45 logical px (90 at scale 2), ears beside the notch.
        fake_screens.write(self.screens, [fake_screens.synthetic_j71b_panel()])
        results = self.node(r'''
const model = require(process.argv[1]);
''' + BOARD_CUTOUTS % 2 + r'''const mode = {width: 1536, height: 2048, transform: 0, scale: 2};
const measure = (w, h, m, edge = 'top') => {
  const thickness = Math.max(26, model.notchFloor(cutouts, edge, 'Unknown-1', w, h, 2, m));
  const inset = Math.max(4, Math.ceil(model.cornerInset(cutouts, 'Unknown-1', w, h, 2, m, thickness, 16)) + 2);
  const ears = model.notchEars(cutouts, edge, 'Unknown-1', w, h, 2, m, inset);
  return [thickness, ears && [ears.left.x, ears.left.width, ears.right.x, ears.right.width]];
};
console.log(JSON.stringify({
  portrait: measure(768, 1024, mode),
  bottom: measure(768, 1024, mode, 'bottom'),
  turned: measure(1024, 768, {...mode, transform: 1}),
  external: measure(960, 540, {width: 1920, height: 1080, transform: 0, scale: 2}, 'top'),
}));
''', self.screens)
        self.assertEqual(results['portrait'], [45, [4, 296, 468, 296]])
        self.assertEqual(results['bottom'], [26, None])
        self.assertEqual(results['turned'], [26, None])
        self.assertEqual(results['external'], [26, None])

    def test_ear_overflow_accounts_for_widget_width_and_keeps_widget_order(self):
        results = self.node(r'''
const model = require(process.argv[1]);
const layout = {
  left: [{id: 'menu'}, {id: 'fixed', narrow: false}, {id: 'wide'}],
  center: [{id: 'clock', narrow: 'left'}],
  right: [{id: 'speaker'}, {id: 'hidden', narrow: 'hidden'}, {id: 'wifi'}, {id: 'battery'}],
};
const widgets = model.layoutWidgets(model.notchWidgetLayout(layout));
const measure = (width, widths) => model.notchPages(widgets, {left: {width}, right: {width}},
  key => widths[widgets.entries[key].id] ?? 20).map(page =>
    ['left', 'center', 'right'].map(region => page[region].map(key => widgets.entries[key].id)));
console.log(JSON.stringify({
  pages: measure(65, {clock: 40, wide: 80, battery: 32}),
  veryNarrow: measure(38, {clock: 35, wide: 80, battery: 32}),
  roomy: measure(200, {clock: 40, wide: 80, battery: 32}),
}));
''')
        self.assertEqual(results['pages'], [
            [['menu'], ['clock'], ['battery', 'omarchy.overflow']],
            [['fixed'], [], ['speaker', 'wifi', 'omarchy.overflow']],
            [['wide'], [], ['omarchy.overflow']],
        ])
        self.assertEqual(results['veryNarrow'], [
            [[], ['clock'], ['omarchy.overflow']],
            [['omarchy.overflow'], [], ['speaker']],
            [['omarchy.overflow'], [], ['wifi']],
            [['omarchy.overflow'], [], ['battery']],
            [['menu'], [], ['omarchy.overflow']],
            [['fixed'], [], ['omarchy.overflow']],
            [['wide'], [], ['omarchy.overflow']],
        ])
        self.assertEqual(results['roomy'][0], [
            ['menu', 'wide'], ['clock'], ['speaker', 'wifi', 'battery', 'omarchy.overflow'],
        ])

    def test_synthetic_wide_ears_keep_the_priority_widgets_on_the_first_page(self):
        # The shipped layout with the synthetic j71b-shaped entry's ears
        # (296 px each): menu, clock and battery all fit at normal widths.
        fake_screens.write(self.screens, [fake_screens.synthetic_j71b_panel()])
        results = self.node(r'''
const model = require(process.argv[1]);
''' + BOARD_CUTOUTS % 3 + r'''const config = JSON.parse(require('node:fs').readFileSync(process.argv[2], 'utf8'));
const widgets = model.layoutWidgets(model.notchWidgetLayout(config.bar.layout));
const id = key => widgets.entries[key].id;
const natural = {'omarchy.clock': 49, 'omarchy.power': 54};
const compactOf = {'omarchy.clock': 41, 'omarchy.power': 27};
const names = pages => pages.map(p => ['left', 'center', 'right', 'compact'].map(g => p[g].map(id)));
const run = (w, h, scale) => {
  const mode = {width: w, height: h, transform: 0, scale};
  const lw = Math.floor(w / scale), lh = Math.floor(h / scale), dpr = Math.ceil(scale);
  const thickness = Math.max(26, model.notchFloor(cutouts, 'top', 'Unknown-1', lw, lh, dpr, mode));
  const inset = Math.max(4, Math.ceil(model.cornerInset(cutouts, 'Unknown-1', lw, lh, dpr, mode, thickness, 16)) + 2);
  const ears = model.notchEars(cutouts, 'top', 'Unknown-1', lw, lh, dpr, mode, inset);
  const widths = [ears.left.width, ears.right.width];
  return {widths, pages: names(model.notchPages(widgets, ears, k => natural[id(k)] ?? 27,
    k => compactOf[id(k)] ?? 0))};
};
console.log(JSON.stringify({j71b: run(1536, 2048, 2)}));
''', PROJECT / 'desktop/shell/config/omarchy/shell.json', self.screens)
        result = results['j71b']
        self.assertEqual(result['widths'], [296, 296])
        # Wide ears: everything fits on the first (only) page, no overflow.
        self.assertEqual(len(result['pages']), 1)
        first = result['pages'][0]
        self.assertEqual(first[:2], [['omarchy.menu'], ['omarchy.clock']])
        self.assertEqual(first[2][-1], 'omarchy.power')
        self.assertNotIn('omarchy.overflow', [key for part in first for key in part])
        seen = [key for page in result['pages'] for part in page[:3] for key in part if key != 'omarchy.overflow']
        self.assertEqual(len(seen), len(set(seen)))  # every widget on exactly one page

    def test_lock_status_row_clears_the_corner_and_notch(self):
        # On the synthetic entry: the row ends past the rounded corner and
        # starts right of the notch; on the real (entry-less) data it keeps
        # its plain margin.
        fake_screens.write(self.screens, [fake_screens.synthetic_j71b_panel()])
        results = self.node(r'''
const model = require(process.argv[1]);
''' + BOARD_CUTOUTS % 2 + r'''const lock = (w, h, scale) => {
  const mode = {width: w, height: h, transform: 0, scale};
  const lw = Math.floor(w / scale), lh = Math.floor(h / scale), dpr = Math.ceil(scale);
  const inset = Math.max(12, Math.ceil(model.cornerInset(cutouts, 'Unknown-1', lw, lh, dpr, mode, 24, 20, false, [])) + 2);
  const ears = model.notchEars(cutouts, 'top', 'Unknown-1', lw, lh, dpr, mode, inset);
  return [inset, ears.right.x, ears.right.width];
};
console.log(JSON.stringify({synthetic: lock(1536, 2048, 2)}));
''', self.screens)
        self.assertEqual(results, {'synthetic': [12, 468, 288]})

    def test_lock_view_uses_the_panel_geometry_and_the_cluster_fits_the_ear(self):
        lock = (BAR.parent / 'lock/LockView.qml').read_text()
        service = (BAR.parent / 'lock/Service.qml').read_text()
        cluster = (BAR.parent / 'status/StatusCluster.qml').read_text()
        self.assertRegex(lock, r'BarModel\.cornerInset\(PanelGeometry\.displayCutouts')
        self.assertRegex(lock, r'BarModel\.notchEars\(PanelGeometry\.displayCutouts, "top"')
        self.assertIn('anchors.rightMargin: parent.statusInset', lock)
        self.assertIn('maxWidth: parent.notchEars ? parent.notchEars.right.width : 0', lock)
        self.assertIn('panelScreen: lockSurface.screen', service)
        self.assertIn('panelScreen: previewWindow.screen', service)
        # Least important icons go first and the battery glyph is never dropped.
        self.assertIn('dropOrder: ["focus", "stayAwake", "rotation", "microphone", "bluetooth", "network"]', cluster)
        self.assertIn('property real maxWidth: 0', cluster)

    def test_a_clock_in_the_right_section_stays_there(self):
        results = self.node(r'''
const model = require(process.argv[1]);
const layout = {
  left: [{id: 'omarchy.menu'}], centerEnd: [{id: 'omarchy.power'}],
  right: [{id: 'omarchy.clock'}, {id: 'a'}],
};
const widgets = model.layoutWidgets(model.notchWidgetLayout(layout));
const id = key => widgets.entries[key].id;
const pages = model.notchPages(widgets, {left: {width: 40}, right: {width: 60}}, () => 25, key => id(key) === 'omarchy.power' ? 10 : 0);
console.log(JSON.stringify(pages.map(p => ['left', 'centerBegin', 'center', 'centerEnd', 'right'].flatMap(r => p[r]).map(id))));
''')
        shown = [name for page in results for name in page if name != 'omarchy.overflow']
        self.assertCountEqual(shown, ['omarchy.menu', 'omarchy.power', 'omarchy.clock', 'a'])

    def test_notch_pages_show_every_widget_once_for_random_layouts(self):
        # A fixed-seed fuzz: 5,000 layouts, ear widths, widget widths and
        # compact forms. Every widget is on exactly one page, the button is on
        # every page of several and on no lone page.
        results = self.node(r'''
const model = require(process.argv[1]);
const ids = ['omarchy.menu', 'omarchy.clock', 'omarchy.power', 'omarchy.battery', 'a', 'b', 'c', 'd', 'e', 'f', 'g'];
let seed = 1;
const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
const regions = ['left', 'centerBegin', 'center', 'centerEnd', 'right'];
const bad = [];
for (let n = 0; n < 5000; n++) {
  const layout = {tray: []};
  regions.forEach(r => layout[r] = []);
  ids.forEach(id => {
    if (rnd() >= 0.7) return;
    const entry = {id}, r = rnd();
    if (r < 0.1) entry.narrow = false; else if (r < 0.15) entry.narrow = 'hidden'; else if (r < 0.25) entry.narrow = 'left';
    layout[regions[Math.floor(rnd() * 5)]].push(entry);
  });
  const widgets = model.layoutWidgets(model.notchWidgetLayout(layout));
  const widths = {}, compacts = {};
  widgets.keys.forEach(k => { widths[k] = rnd() < 0.1 ? 0 : 10 + rnd() * 120; compacts[k] = rnd() < 0.3 ? widths[k] * rnd() : 0; });
  const ears = {left: {width: Math.floor(rnd() * 140)}, right: {width: Math.floor(rnd() * 140)}};
  const pages = model.notchPages(widgets, ears, k => widths[k], k => compacts[k]);
  const button = widgets.sections.right[widgets.sections.right.length - 1];
  const on = page => regions.flatMap(r => page[r]);
  const want = regions.flatMap(r => widgets.sections[r]).filter(k => k !== button).sort();
  const seen = pages.flatMap(on).filter(k => k !== button).sort();
  const buttons = pages.map(page => on(page).filter(k => k === button).length);
  if (JSON.stringify(want) !== JSON.stringify(seen) || buttons.some(b => b > 1) ||
      (pages.length > 1 && buttons.some(b => b !== 1)) || (pages.length === 1 && buttons[0] !== 0)) bad.push(n);
}
console.log(JSON.stringify(bad));
''')
        self.assertEqual(results, [])

    def test_corner_insets_use_the_physical_radius_at_each_rotation(self):
        # On the synthetic entry (36 physical px): the inset at this panel's
        # scale, turned or not; none where the bar is deeper than the radius
        # or the output is not this panel.
        fake_screens.write(self.screens, [fake_screens.synthetic_j71b_panel()])
        results = self.node(r'''
const model = require(process.argv[1]);
''' + BOARD_CUTOUTS % 2 + r'''const mode = {width: 1536, height: 2048, transform: 0};
const inset = (w, h, dpr, mode, thickness, name = 'Unknown-1') =>
  model.cornerInset(cutouts, name, w, h, dpr, mode, thickness, 16);
console.log(JSON.stringify({
  portrait: inset(768, 1024, 2, null, 26),
  rotated: inset(1024, 768, 2, {...mode, transform: 1}, 26),
  swapped: inset(1024, 768, 2, {width: 2048, height: 1536, transform: 1}, 26),
  vertical: model.cornerInset(cutouts, 'Unknown-1', 768, 1024, 2, mode, 26, 16, true),
  tall: inset(768, 1024, 2, null, 100),
  external: inset(768, 1024, 2, {width: 1920, height: 1080, transform: 0}, 26, 'HDMI-A-1'),
}));
''', self.screens)
        for panel, expected in {'portrait': 5.55, 'rotated': 5.55, 'swapped': 5.55,
                                'vertical': 5.55, 'tall': 0, 'external': 0}.items():
            with self.subTest(panel=panel):
                self.assertAlmostEqual(results[panel], expected, places=2)

    def test_reads_current_modes_and_transforms_from_wlr_randr(self):
        outputs = [
            *IPAD,
            {**IPAD[0], 'name': 'HDMI-A-1', 'enabled': False},
            {**IPAD[0], 'name': 'Unknown-2', 'transform': 'flipped-270', 'scale': 2.5, 'modes': [
                {'width': 1125, 'height': 2436, 'current': False},
                {'width': 2048, 'height': 1536, 'current': True},
            ]},
            {**IPAD[0], 'name': 'Unknown-3', 'modes': []},
        ]
        results = self.node(r'''
const model = require(process.argv[1]);
console.log(JSON.stringify([model.parseRandrModes(process.argv[2]), model.parseRandrModes('not JSON')]));
''', json.dumps(outputs))
        self.assertEqual(results, [{
            'Unknown-1': {'width': 1536, 'height': 2048, 'transform': 1, 'scale': 2},
            'Unknown-2': {'width': 2048, 'height': 1536, 'transform': 7, 'scale': 2.5},
        }, {}])

    def test_reads_this_boards_screen_from_orchards_data(self):
        # The shipped file has no j71b entry: nothing is read for this board,
        # whatever compatible the list starts with.
        results = self.node(r'''
const model = require(process.argv[1]);
const text = require('node:fs').readFileSync(process.argv[2], 'utf8');
const read = (...compatibles) => model.parseScreens(text, compatibles);
console.log(JSON.stringify({
  j71b: read('apple,j71b', 'apple,t8010', 'apple,arm-platform'),
  chipOnly: read('apple,t8010'),
  noCompatibles: model.parseScreens(text, []),
  notJson: model.parseScreens('not JSON', ['apple,j71b']),
  otherSchema: model.parseScreens(JSON.stringify({schema: 2, screens: []}), ['apple,j71b']),
}));
''', self.screens)
        for name, result in results.items():
            self.assertEqual(result, [], name)

    def test_a_synthetic_entry_is_read_by_its_board(self):
        entry = fake_screens.synthetic_j71b_panel()
        results = self.node(r'''
const model = require(process.argv[1]);
const text = require('node:fs').readFileSync(process.argv[2], 'utf8');
const read = (...compatibles) => model.parseScreens(text, compatibles);
const variant = change => JSON.stringify({schema: 1, screens: [{...JSON.parse(text).screens[0], ...change}]});
console.log(JSON.stringify({
  j71b: read('apple,j71b', 'apple,t8010'),
  mostSpecificFirst: read('apple,j71b', 'apple,t8010'),
  chipOnly: read('apple,t8010'),
  badNotch: model.parseScreens(variant({notch: {left: 936, right: 600, bottom: 90}}), ['apple,j71b']),
  noShape: model.parseScreens(variant({notch: undefined, corner_radius: undefined}), ['apple,j71b']),
  noSize: model.parseScreens(variant({width: undefined}), ['apple,j71b']),
}));
''', fake_screens.write(self.screens.parent / 'synthetic.json', [entry]))
        self.assertEqual(results['j71b'], [{'connector': '', 'width': 1536, 'height': 2048, 'top': 90,
                                            'corner': 36, 'notchLeft': 600, 'notchRight': 936}])
        self.assertEqual(results['mostSpecificFirst'], results['j71b'])
        self.assertEqual(results['badNotch'], [{'connector': '', 'width': 1536, 'height': 2048, 'top': 0,
                                                'corner': 36}])
        for name in ('chipOnly', 'noShape', 'noSize'):
            self.assertEqual(results[name], [], name)

    def test_a_synthetic_notch_without_a_corner_gets_no_corner_margin(self):
        entry = {k: v for k, v in fake_screens.synthetic_j71b_panel().items() if k != 'corner_radius'}
        results = self.node(r'''
const model = require(process.argv[1]);
const text = require('node:fs').readFileSync(process.argv[2], 'utf8');
const cutouts = model.parseScreens(text, ['apple,j71b', 'apple,t8010']);
const mode = {width: 1536, height: 2048, transform: 0, scale: 2};
const ears = model.notchEars(cutouts, 'top', 'Unknown-1', 768, 1024, 2, mode, 4);
console.log(JSON.stringify({
  floor: model.notchFloor(cutouts, 'top', 'Unknown-1', 768, 1024, 2, mode),
  corner: model.cornerInset(cutouts, 'Unknown-1', 768, 1024, 2, mode, 30, 16),
  ears: [ears.left.x, ears.left.width, ears.right.x, ears.right.width],
}));
''', fake_screens.write(self.screens.parent / 'notch-only.json', [entry]))
        self.assertEqual(results, {'floor': 45, 'corner': 0, 'ears': [4, 296, 468, 296]})

    def test_the_shipped_shell_reads_orchards_screens_by_board(self):
        geometry = (BAR.parent.parent / 'Commons/PanelGeometry.qml').read_text()
        self.assertIn('path: "/usr/lib/orchard/screens.json"', geometry)
        self.assertIn('BarModel.parseScreens(screensText, geometry.panelCompatibles)', geometry)
        self.assertIn('path: "/sys/firmware/devicetree/base/compatible"', geometry)
        # No table of panels of its own any more.
        self.assertFalse((PROJECT / 'system/overlay/usr/share/omarchy-platform/display-cutouts.json').exists())

    def test_turned_synthetic_notched_panel_reserves_the_notch_on_its_edge(self):
        # On the synthetic entry, at this panel's logical sizes (768x1024
        # portrait, 1024x768 landscape at scale 2).
        fake_screens.write(self.screens, [fake_screens.synthetic_j71b_panel()])
        results = self.node(r"""
const model = require(process.argv[1]);
""" + BOARD_CUTOUTS % 2 + r"""const panel = {width: 1536, height: 2048};
const area = (w, h, mode, name = 'Unknown-1', panels = cutouts) =>
  model.notchSafeArea(panels, name, w, h, 2, mode);
const out = {};
for (let t = 0; t < 8; t++) out['t' + t] = area(t % 2 ? 1024 : 768, t % 2 ? 768 : 1024, {...panel, transform: t, scale: 2});
out.portrait = area(768, 1024, {...panel, transform: 0, scale: 2});
out.noMode = area(1024, 768, null);
out.external = area(960, 540, {width: 1920, height: 1080, transform: 1, scale: 2}, 'HDMI-A-1');
out.upsideDown = area(768, 1024, {...panel, transform: 2, scale: 2});
console.log(JSON.stringify(out));
""", self.screens)
        edges = {'t0': None, 't4': None, 't1': 'right', 't3': 'left', 't5': 'left',
                 't7': 'right', 't2': 'bottom', 't6': 'bottom'}
        for key, edge in edges.items():
            if edge is None:
                self.assertIsNone(results[key], key)
            else:
                self.assertEqual((results[key]['edge'], results[key]['depth']), (edge, 45), key)
        self.assertIsNone(results['portrait'])
        self.assertIsNone(results['noMode'])
        self.assertIsNone(results['external'])
        # Upside down, the notch is at the bottom of a portrait screen.
        self.assertEqual(results['upsideDown'], {'edge': 'bottom', 'depth': 45})

    def test_safe_area_strip_is_wired_into_the_shell(self):
        shell = PROJECT / 'desktop/shell/shell'
        strip = (shell / 'services/NotchSafeArea.qml').read_text()
        self.assertIn('BarModel.notchSafeArea(PanelGeometry.displayCutouts', strip)
        self.assertIn('PanelGeometry.modeFor(screen)', strip)
        self.assertIn('visible: area !== null', strip)
        self.assertIn('exclusiveZone: area ? area.depth : 0', strip)
        self.assertIn('WlrLayershell.layer: WlrLayer.Bottom', strip)
        self.assertIn('mask: Region {}', strip)
        self.assertRegex(strip, r'top: !!area && area\.edge !== "bottom"')
        self.assertRegex(strip, r'bottom: !!area && area\.edge !== "top"')
        self.assertRegex((shell / 'shell.qml').read_text(), r'\n  NotchSafeArea \{ \}\n')


class BarCutoutIntegrationTests(unittest.TestCase):
    def test_orchard_describes_no_shape_for_the_ipad_6(self):
        # Orchard's devices/ is in a source checkout only (orchard_source finds
        # it beside this one, or beside the main checkout of a worktree). CI
        # installs orchard as a package, which has no devices/, so this skips
        # there. j71b has no screen.json there: square corners, no notch,
        # which is why this fork's fake screens carry no entry for it.
        orchard = Path(os.environ['ORCHARD_CHECKOUT']).expanduser() if os.environ.get('ORCHARD_CHECKOUT') \
            else Path(importlib.util.find_spec('orchard').origin).parents[2]
        if not (orchard / 'devices').is_dir():
            self.skipTest(f'No Orchard device data in {orchard}; set ORCHARD_CHECKOUT to its checkout')
        self.assertEqual(fake_screens.ENTRIES, ())
        self.assertFalse((orchard / 'devices/j71b/screen.json').exists())
        for path in (orchard / 'devices').glob('*/screen.json'):
            device = tomllib.loads((path.parent / 'device.toml').read_text())['device']
            self.assertNotIn('apple,j71b', device.get('dt_compatible', []), path.parent.name)

    def test_bar_uses_output_modes_and_corner_margins(self):
        bar = (BAR / 'Bar.qml').read_text()
        geometry = (BAR.parent.parent / 'Commons/PanelGeometry.qml').read_text()
        self.assertIn('singleton PanelGeometry 1.0 PanelGeometry.qml', (BAR.parent.parent / 'Commons/qmldir').read_text())
        self.assertIn('command: ["wlr-randr", "--json"]', geometry)
        panel_mode = geometry.split('function modeFor(screen) {', 1)[1].split('\n  }', 1)[0]
        self.assertIn('return geometry.outputModes[screen.name]', panel_mode)
        self.assertIn('return PanelGeometry.modeFor(screen)', bar)
        self.assertRegex(bar, r'BarModel\.cornerInset\([^)]*,\s*Style\.bar\.iconCanvas,\s*'
                              r'root\.vertical\)')
        self.assertIn('Math.ceil(cornerInset) + Style.space(2)', bar)
        for edge in ('top', 'bottom'):
            with self.subTest(edge=edge):
                self.assertRegex(bar, rf'anchors\.{edge}Margin: [^\n]*\bbarWindow\.cornerInset\b')
        for edge in ('left', 'right'):
            self.assertIn(f'anchors.{edge}Margin: barWindow.horizontalInset', bar)

    def test_top_bar_wires_the_ears_to_the_paged_widget_pool(self):
        bar = (BAR / 'Bar.qml').read_text()
        self.assertRegex(bar, r'BarModel\.notchEars\([^)]*panelMode,\s*horizontalInset\)')
        self.assertIn('barWindow.notchEars ? notchedBar : horizontalBar', bar)
        notched = bar.split('id: notchedBar', 1)[1].split('id: verticalBar', 1)[0]
        for side in ('left', 'right'):
            self.assertIn(f'x: ears ? ears.{side}.x : 0', notched)
            self.assertIn(f'width: ears ? ears.{side}.width : 0', notched)
        self.assertIn('anchors.left: notchedLeft.right', notched)
        self.assertIn('BarModel.notchPages(layout, ears', bar)
        self.assertIn('pages[BarModel.overflowPageIndex(overflowPage, pages.length)]', bar)
        self.assertIn('target.pager = pool && pool.ears ? pool : root', bar)
        self.assertIn('if ("compact" in target) target.compact = compact', bar)
        self.assertIn('hosts[key].compactWidth', bar)
        self.assertIn('OMARCHY_BAR_DEBUG', bar)
        clock = (BAR.parent / 'panels/clock/BarWidget.qml').read_text()
        self.assertIn('horizontalMargin: root.compact ? 1 : 5', clock)
        self.assertIn('button.labelWidth + 2 * Style.spaceReal(5)', clock)
        self.assertIn('JSON.stringify(measuredPages) !== JSON.stringify(pages)', bar)
        power = (BAR.parent / 'panels/power/Panel.qml').read_text()
        self.assertIn('property bool compact: false', power)
        self.assertIn('readonly property bool showText: showPercentage && !compact', power)


if __name__ == '__main__':
    unittest.main()
