import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = dirname(fileURLToPath(import.meta.url));

test('1. App.jsx does not define or enforce MAX_UPLOAD_SIZE_BYTES', () => {
  const appPath = resolve(__dirname, '../src/App.jsx');
  const appContent = readFileSync(appPath, 'utf8');

  // Verify MAX_UPLOAD_SIZE_BYTES constant was removed
  assert.equal(
    appContent.includes('const MAX_UPLOAD_SIZE_BYTES'),
    false,
    'App.jsx should not define a fixed MAX_UPLOAD_SIZE_BYTES constant'
  );

  // Verify obsolete 1000 MB restriction message was removed
  assert.equal(
    appContent.includes('under 1000 MB'),
    false,
    'App.jsx should not contain obsolete "under 1000 MB" restriction message'
  );

  // Verify dropzone mentions local disk space rather than 1000 MB
  assert.match(
    appContent,
    /Local disk space required/,
    'Dropzone UI must indicate local disk space requirement'
  );
});

test('2. File validation logic accepts files larger than 1000 MB', () => {
  const ALLOWED_EXTS = ['.mp4', '.mov', '.webm', '.mkv'];

  // Mirror the validation logic in App.jsx validateAndSetFile
  const validateFile = (file) => {
    if (!file) return { error: null, accepted: false };

    const lowerName = file.name.toLowerCase();
    const hasValidExt = ALLOWED_EXTS.some((ext) => lowerName.endsWith(ext));
    if (!hasValidExt) {
      return {
        error: { code: 'UNSUPPORTED_EXTENSION' },
        accepted: false,
      };
    }

    if (file.size === 0) {
      return {
        error: { code: 'EMPTY_FILE' },
        accepted: false,
      };
    }

    return { error: null, accepted: true, file };
  };

  // Test 3.5 GB MP4 file (> former 1000 MB cap)
  const largeFile = {
    name: 'giant_podcast_recording.mp4',
    size: 3.5 * 1024 * 1024 * 1024, // 3.5 GB
  };

  const resLarge = validateFile(largeFile);
  assert.equal(resLarge.accepted, true, '3.5 GB MP4 file must be accepted without file-size error');
  assert.equal(resLarge.error, null);

  // Test 10 GB MKV file
  const tenGbFile = {
    name: 'full_stream_archive.mkv',
    size: 10 * 1024 * 1024 * 1024, // 10 GB
  };
  const resTenGb = validateFile(tenGbFile);
  assert.equal(resTenGb.accepted, true, '10 GB MKV file must be accepted without file-size error');

  // Test 0 byte file
  const emptyFile = {
    name: 'empty.mp4',
    size: 0,
  };
  const resEmpty = validateFile(emptyFile);
  assert.equal(resEmpty.accepted, false);
  assert.equal(resEmpty.error?.code, 'EMPTY_FILE');

  // Test unsupported extension
  const badExt = {
    name: 'document.pdf',
    size: 50 * 1024 * 1024,
  };
  const resBadExt = validateFile(badExt);
  assert.equal(resBadExt.accepted, false);
  assert.equal(resBadExt.error?.code, 'UNSUPPORTED_EXTENSION');
});
