import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { currentVersion, prepareFiles } from './manifest.mjs';

const read = file => readFileSync(file, 'utf8');
const version = '99.98.97';
const notes = '## Example version\n\n### Features\n\n* keep $& and $1 literal';

test('stage all version stamps and retain the previous changelog', () => {
  const files = prepareFiles(version, notes);
  assert.equal(currentVersion(file => files.get(file)), version);
  assert.ok(files.get('CHANGELOG.md').includes('## v' + version + ' ('));
  assert.ok(files.get('CHANGELOG.md').includes('keep $& and $1 literal'));
  assert.ok(files.get('CHANGELOG.md').endsWith(read('CHANGELOG.md').split('<!-- version list -->')[1]));
});

test('reject bad versions, missing notes, duplicate stamps and missing markers', () => {
  for (const bad of ['01.0.0', '1.0.0-rc.1', 'v1.2.3', currentVersion()]) {
    assert.throws(() => prepareFiles(bad, notes));
  }
  assert.throws(() => prepareFiles(version, ''));
  assert.throws(() => prepareFiles(version, '## Title only'));
  assert.throws(() => prepareFiles(version, notes, f => f === 'plugin.yaml' ? read(f) + '\nversion: 1.0.0' : read(f)));
  assert.throws(() => prepareFiles(version, notes, f => f === 'CHANGELOG.md' ? '' : read(f)));
});
