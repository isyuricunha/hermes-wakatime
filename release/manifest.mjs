// Semantic Release prepare hook. Version updates run only in the release checkout.
import { readFileSync, writeFileSync } from 'node:fs';
import { execFileSync } from 'node:child_process';

const semver = /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$/;
const marker = '<!-- version list -->';
const read = path => readFileSync(path, 'utf8');
const stamps = [
  ['plugin.yaml', /^(version:[ \t]*)(["']?)([^"'\r\n ]+)\2[ \t]*$/gm],
  ['pyproject.toml', /^(version[ \t]*=[ \t]*)(["'])([^"'\r\n ]+)\2[ \t]*$/gm],
  ['__init__.py', /^(__version__[ \t]*=[ \t]*)(["'])([^"'\r\n ]+)\2[ \t]*$/gm],
];

export function currentVersion(load = read) {
  const versions = stamps.map(([file, pattern]) => {
    const matches = [...load(file).matchAll(pattern)];
    if (matches.length !== 1 || !semver.test(matches[0][3])) {
      throw new Error('Expected one stable version in ' + file);
    }
    return matches[0][3];
  });
  if (new Set(versions).size !== 1) throw new Error('Inconsistent release versions');
  return versions[0];
}

export function prepareFiles(version, notes, load = read) {
  const previous = currentVersion(load);
  if (!semver.test(version) || previous === version || !notes?.trim()) {
    throw new Error('Expected a new stable version and nonempty notes');
  }
  const log = load('CHANGELOG.md');
  if (log.split(marker).length !== 2 || log.split('\n').some(line =>
    ['## v' + version, '## ' + version].includes(line.trim().split(' (')[0]))) {
    throw new Error('Missing changelog marker or duplicate version');
  }
  const changes = new Map();
  for (const [file, pattern] of stamps) {
    changes.set(file, load(file).replace(pattern, (_, prefix, quote) => prefix + quote + version + quote));
  }
  // The notes generator already includes a linked version heading.
  const body = notes.trim().replace(/^#{1,3} +[^\n]+(?:\n+|$)/, '').trim();
  if (!body) throw new Error('Missing release body');
  const date = new Date().toISOString().slice(0, 10);
  changes.set('CHANGELOG.md', log.replace(marker, () =>
    marker + '\n\n## v' + version + ' (' + date + ')\n\n' + body));
  if (currentVersion(file => changes.get(file)) !== version) throw new Error('Stamp validation failed');
  return changes;
}

export function verifyPublished() {
  const git = (...args) => execFileSync('git', args, { encoding: 'utf8' }).trimEnd();
  git('fetch', 'origin', 'main', '--tags');
  const version = currentVersion(file => git('show', 'origin/main:' + file));
  const tag = 'v' + version;
  git('merge-base', '--is-ancestor', 'refs/tags/' + tag, 'origin/main');
  if (currentVersion(file => git('show', 'refs/tags/' + tag + ':' + file)) !== version) {
    throw new Error('Release tag and version stamps disagree');
  }
  // Releases made before the migration have no Semantic Release Git notes.
  if (git('ls-tree', '--name-only', 'refs/tags/' + tag, 'release/release.mjs')) {
    git('ls-remote', '--exit-code', 'origin', 'refs/notes/semantic-release-' + tag);
  }
  const published = JSON.parse(execFileSync('gh', ['release', 'view', tag,
    '--json', 'tagName,isDraft,isPrerelease'], { encoding: 'utf8' }));
  if (published.tagName !== tag || published.isDraft || published.isPrerelease) {
    throw new Error('A matching stable release was not published');
  }
  console.log('Verified release', tag);
}

export default {
  prepare(_config, { nextRelease }) {
    const files = prepareFiles(nextRelease.version, nextRelease.notes);
    for (const [file, text] of files) writeFileSync(file, text);
  },
};
