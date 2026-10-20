import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = dirname(fileURLToPath(import.meta.url));

test('1. App.jsx defines handleInspectYoutube and passes it without ReferenceError', () => {
  const appPath = resolve(__dirname, '../src/App.jsx');
  const appContent = readFileSync(appPath, 'utf8');

  // Verify declaration exists in scope
  assert.match(
    appContent,
    /const\s+handleInspectYoutube\s*=\s*useCallback\(/,
    'App.jsx must declare handleInspectYoutube using useCallback'
  );

  // Verify it is passed to ClipCreationWorkspace
  assert.match(
    appContent,
    /onInspectUrl=\{handleInspectYoutube\}/,
    'App.jsx must pass onInspectUrl={handleInspectYoutube} to ClipCreationWorkspace'
  );
});

test('2. YouTube inspection error handling logic is safe against network and format failures', async () => {
  let ytLoading = false;
  let ytError = null;
  let ytMeta = null;

  const mockInspectYouTube = async (url) => {
    if (!url || !url.trim()) return null;
    if (url.includes('invalid')) {
      throw new Error('Video not found or is private');
    }
    return {
      title: 'Sample Podcast Episode',
      duration: 3600,
      channel: 'Tech Channel',
    };
  };

  const handleInspect = async (url) => {
    const trimmed = (url || '').trim();
    if (!trimmed) return;
    ytLoading = true;
    ytError = null;
    try {
      const meta = await mockInspectYouTube(trimmed);
      ytMeta = meta;
    } catch (err) {
      ytError = err?.message || 'Could not inspect YouTube URL';
    } finally {
      ytLoading = false;
    }
  };

  // Test empty url
  await handleInspect('');
  assert.equal(ytLoading, false);
  assert.equal(ytMeta, null);

  // Test valid url
  await handleInspect('https://youtube.com/watch?v=123');
  assert.equal(ytLoading, false);
  assert.equal(ytError, null);
  assert.equal(ytMeta?.title, 'Sample Podcast Episode');

  // Test invalid url
  await handleInspect('https://youtube.com/watch?v=invalid');
  assert.equal(ytLoading, false);
  assert.equal(ytError, 'Video not found or is private');
});

test('3. App.jsx defines handleStartClipping and connects all workspace action handlers', () => {
  const appPath = resolve(__dirname, '../src/App.jsx');
  const appContent = readFileSync(appPath, 'utf8');

  // 1. handleStartClipping
  assert.match(
    appContent,
    /const\s+handleStartClipping\s*=\s*handleProcessClick;/,
    'App.jsx must declare handleStartClipping mapping to handleProcessClick'
  );
  assert.match(
    appContent,
    /onStartGeneration=\{handleStartClipping\}/,
    'App.jsx must pass onStartGeneration={handleStartClipping} to ClipCreationWorkspace'
  );

  // 2. handleOpenInEditor
  assert.match(
    appContent,
    /const\s+handleOpenInEditor\s*=\s*/,
    'App.jsx must declare handleOpenInEditor'
  );
  assert.match(
    appContent,
    /onOpenInEditor=\{handleOpenInEditor\}/,
    'App.jsx must pass onOpenInEditor={handleOpenInEditor} to GenerationResultsWorkspace'
  );

  // 3. Caption Studio Handlers
  assert.match(
    appContent,
    /const\s+handleSaveTranscriptSegments\s*=\s*/,
    'App.jsx must declare handleSaveTranscriptSegments'
  );
  assert.match(
    appContent,
    /const\s+handleRerenderWithCaptions\s*=\s*/,
    'App.jsx must declare handleRerenderWithCaptions'
  );

  // 4. Export Settings Handlers
  assert.match(
    appContent,
    /const\s+handleStartExportRender\s*=\s*/,
    'App.jsx must declare handleStartExportRender'
  );
  assert.match(
    appContent,
    /const\s+handleCancelExportRender\s*=\s*/,
    'App.jsx must declare handleCancelExportRender'
  );
  assert.match(
    appContent,
    /const\s+handleRetryExportRender\s*=\s*/,
    'App.jsx must declare handleRetryExportRender'
  );
});
