#!/usr/bin/env python3
"""Stage the built release as one hosted GitHub release: every file checked against its receipt, immutable URLs.

One --release-dir: the aarch64 root's output (release/build.py). This fork
targets one device (iPad 6 Wi-Fi, j71b, apple-16k), so a hosted release has
the one root, pinned as [release] in the hosted index. Every file is this
repository's own: the root image, its map and the logo.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import tomllib

from release.manifests import sha

DISTRO = 'omarchy-a'
BASE = 'https://github.com/OrchardLinux/' + DISTRO + '/releases/download/'


def toml(document, prefix=()):
    lines = ['[' + '.'.join(json.dumps(key) for key in prefix) + ']'] if prefix else []
    lines += [json.dumps(key) + ' = ' + json.dumps(value) for key, value in document.items() if not isinstance(value, dict)]
    for key, value in document.items():
        if isinstance(value, dict):
            lines.extend(['', toml(value, prefix + (key,))])
    return '\n'.join(lines) + '\n'


def local_asset(directory, receipt):
    name = receipt.get('file', '')
    if not name or Path(name).name != name or name in ('.', '..') or '\\' in name:
        raise ValueError('Publication requires local sibling artifact files')
    path = directory / name
    if path.is_symlink() or not path.is_file():
        raise ValueError('Missing/linked artifact: ' + name)
    if path.stat().st_size != receipt['bytes'] or sha(path) != receipt['sha256']:
        raise ValueError('Artifact differs from receipt: ' + name)
    return path


def receipts(manifest):
    """Every file receipt of a release manifest: the root, its map and the logo."""
    for name in ('root', 'logo'):
        if name in manifest:
            yield manifest[name]
    if 'map' in manifest.get('root', {}):
        yield manifest['root']['map']


def publish(directories, tag, output):
    """Stage the aarch64 release DIRECTORY as one hosted release in OUTPUT."""
    directories = list(directories)
    if len(directories) != 1:
        raise ValueError('This fork publishes one aarch64 release directory '
                         '(iPad 6 Wi-Fi, j71b); name exactly one')
    if tag in ('latest', 'main', 'master') or not re.fullmatch(r'v?[A-Za-z0-9][A-Za-z0-9._-]*', tag):
        raise ValueError('Invalid release tag')
    output = Path(output)
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    directory = Path(directories[0])
    index_path = directory / 'index.toml'
    if index_path.is_symlink():
        raise ValueError('Linked index refused')
    index = tomllib.loads(index_path.read_text())
    if index.get('schema') != 2 or index.get('kind') != 'orchard.index' or index.get('distro') != DISTRO:
        raise ValueError('Expected an Omarchy A release index')
    source = local_asset(directory, index['release'])
    manifest = tomllib.loads(source.read_text())
    if manifest.get('kind') != 'orchard.install' or manifest.get('distro') != DISTRO:
        raise ValueError('Manifest does not match its index')
    architecture = json.loads((directory / 'build-receipt.json').read_text()).get('architecture')
    if architecture != 'aarch64':
        raise ValueError(f'{directory}: this fork publishes only the aarch64 root, '
                         f'not {architecture!r}')
    if manifest.get('architecture') != 'aarch64':
        raise ValueError('Manifest does not name the aarch64 root')
    base = BASE + tag
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.publish-', dir=output.parent) as temporary:
        stage = Path(temporary) / 'release'
        stage.mkdir()
        hosted_index = {'schema': 2, 'kind': 'orchard.index', 'distro': DISTRO}
        hosted = {'index.toml': None}
        for receipt in list(receipts(manifest)):
            artifact = local_asset(directory, receipt)
            name = artifact.name
            if name in hosted and hosted[name] != receipt['sha256']:
                raise ValueError('Conflicting release artifact names')
            hosted[name] = receipt['sha256']
            target = stage / name
            if not target.exists():
                try:
                    os.link(artifact, target)
                except OSError:
                    shutil.copyfile(artifact, target)
            del receipt['file']
            receipt['url'] = base + '/' + name
        text = toml(manifest)
        name = source.name
        if name in hosted and hosted[name] != hashlib.sha256(text.encode()).hexdigest():
            raise ValueError('Conflicting release artifact names')
        target = stage / name
        with target.open('x') as stream:
            stream.write(text)
        hosted_index['release'] = {'url': base + '/' + name, 'bytes': target.stat().st_size,
                                   'sha256': sha(target)}
        (stage / 'index.toml').write_text(toml(hosted_index))
        stage.rename(output)
    return output / 'index.toml'


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--release-dir', required=True, type=Path, action='append',
                        help='the built aarch64 release directory (exactly one)')
    parser.add_argument('--tag', required=True, help='immutable GitHub release tag, not latest')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    print(publish(args.release_dir, args.tag, args.output))


if __name__ == '__main__':
    main()
