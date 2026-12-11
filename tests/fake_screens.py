"""A stand-in for orchard's /usr/lib/orchard/screens.json in the tests.

This fork serves one board, the iPad 6 (Wi-Fi, j71b), and orchard describes
no shape for it: square corners, no notch, so the real file carries no
j71b entry and the relevant lists here are empty. Tests that exercise the
generic parsers use synthetic entries of their own, labelled as such.
"""
import json

# No entry for apple,j71b in orchard's screen data.
ENTRIES = ()
# The board's own compatibles, most specific first, as the device tree lists them.
BOARDS = {'apple,j71b': ['apple,j71b', 'apple,t8010', 'apple,arm-platform']}


def text(entries=ENTRIES):
    return json.dumps({'schema': 1, 'units': 'as orchard writes them',
                       'screens': sorted(entries, key=lambda entry: entry['compatible'])}, indent=1) + '\n'


def write(path, entries=ENTRIES):
    path.write_text(text(entries))
    return path


def synthetic_j71b_panel():
    """A made-up entry with this panel's size, distinct from orchard's data
    (which has none for j71b): a rounded corner and a notch, so the generic
    screen parsers have something to read."""
    return {'compatible': 'apple,j71b', 'scale': 2, 'corner_radius': 18,
            'width': 1536, 'height': 2048,
            'notch': {'left': 600, 'right': 936, 'bottom': 90}}
