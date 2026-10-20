import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, existsSync } from 'node:fs';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = dirname(fileURLToPath(import.meta.url));

test('1. screens.css contains core layout engine rules and prevents unstyled plain text', () => {
  const cssPath = resolve(__dirname, '../src/components/screens/screens.css');
  assert.ok(existsSync(cssPath), 'screens.css must exist');
  const css = readFileSync(cssPath, 'utf8');

  // Verify display and flex layout
  assert.match(css, /\.flex\s*\{\s*display:\s*flex;?\s*\}/, 'screens.css must define .flex');
  assert.match(css, /\.flex-col\s*\{\s*flex-direction:\s*column;?\s*\}/, 'screens.css must define .flex-col');
  assert.match(css, /\.flex-1\s*\{/, 'screens.css must define .flex-1');
  assert.match(css, /\.items-center\s*\{/, 'screens.css must define .items-center');
  assert.match(css, /\.justify-between\s*\{/, 'screens.css must define .justify-between');

  // Verify grid layouts
  assert.match(css, /\.grid-cols-2\s*\{/, 'screens.css must define .grid-cols-2');
  assert.match(css, /\.grid-cols-3\s*\{/, 'screens.css must define .grid-cols-3');

  // Verify gaps & spacing
  assert.match(css, /\.gap-2\s*\{/, 'screens.css must define .gap-2');
  assert.match(css, /\.gap-4\s*\{/, 'screens.css must define .gap-4');
  assert.match(css, /\.p-4\s*\{/, 'screens.css must define .p-4');

  // Verify typography & clamp
  assert.match(css, /\.truncate\s*\{/, 'screens.css must define .truncate');
  assert.match(css, /\.line-clamp-2\s*\{/, 'screens.css must define .line-clamp-2');
});

test('2. screens.css defines desktop responsive rules for 1366x768 and 1920x1080', () => {
  const cssPath = resolve(__dirname, '../src/components/screens/screens.css');
  const css = readFileSync(cssPath, 'utf8');

  assert.match(css, /@media\s*\(max-width:\s*1400px\)/, 'screens.css must define 1366x768 width boundary rules');
  assert.match(css, /@media\s*\(max-height:\s*800px\)/, 'screens.css must define 768px vertical viewport protection');
});

test('3. Workspace screen files exist and declare clean export defaults', () => {
  const screens = [
    'ProjectsWorkspace.jsx',
    'ClipCreationWorkspace.jsx',
    'GenerationResultsWorkspace.jsx',
    'CaptionStudioWorkspace.jsx',
    'ExportSettingsWorkspace.jsx',
    'EditorWorkspace.jsx',
  ];

  for (const screen of screens) {
    const p = resolve(__dirname, '../src/components/screens', screen);
    assert.ok(existsSync(p), `${screen} must exist in components/screens`);
    const content = readFileSync(p, 'utf8');
    assert.match(
      content,
      /export\s+default\s+function/,
      `${screen} must export a default component function`
    );
  }
});
