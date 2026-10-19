import test from 'node:test';
import assert from 'node:assert/strict';
import {
  fetchCampaignPresets,
  importSRTSubtitles,
  exportSRTSubtitles,
  generateCaptionsFromTranscript,
} from '../src/lib/api.js';

const originalFetch = global.fetch;

test.afterEach(() => {
  global.fetch = originalFetch;
});

test('1. fetchCampaignPresets - retrieves campaign styling profiles from backend', async () => {
  const mockPresets = {
    social_bold: {
      name: 'High-Energy Social',
      color: '#00F0FF',
      outline_width: 4,
      font_family: 'Arial Black, Impact, sans-serif',
    },
    gaming_highlight: {
      name: 'Gaming Highlight',
      color: '#FFE600',
      background_opacity: 0.75,
    },
  };

  global.fetch = async (url) => {
    assert.match(url, /\/api\/editor\/campaign-presets$/);
    return {
      ok: true,
      status: 200,
      json: async () => mockPresets,
    };
  };

  const presets = await fetchCampaignPresets();
  assert.equal(presets.social_bold.name, 'High-Energy Social');
  assert.equal(presets.social_bold.color, '#00F0FF');
  assert.equal(presets.gaming_highlight.color, '#FFE600');
});

test('2. importSRTSubtitles - validates and sends SRT payload', async () => {
  const srtContent = '1\n00:00:01,000 --> 00:00:03,000\nHello world!\n';
  let capturedBody = null;

  global.fetch = async (url, options) => {
    assert.match(url, /\/api\/editor\/projects\/edproj_123\/captions\/import-srt$/);
    assert.equal(options.method, 'POST');
    capturedBody = JSON.parse(options.body);
    return {
      ok: true,
      status: 200,
      json: async () => ({
        project: { project_id: 'edproj_123' },
        imported_count: 1,
        elements: [
          {
            element_id: 'txt_abc',
            text: 'Hello world!',
            timeline_start: 1.0,
            duration: 2.0,
          },
        ],
      }),
    };
  };

  const result = await importSRTSubtitles({
    projectId: 'edproj_123',
    srtContent,
    trackId: 'track_txt_1',
    offsetSeconds: 1.5,
    stylePreset: 'gaming_highlight',
  });

  assert.equal(capturedBody.srt_content, srtContent);
  assert.equal(capturedBody.track_id, 'track_txt_1');
  assert.equal(capturedBody.offset_seconds, 1.5);
  assert.equal(capturedBody.style_preset, 'gaming_highlight');
  assert.equal(result.imported_count, 1);
  assert.equal(result.elements[0].text, 'Hello world!');
});

test('3. exportSRTSubtitles - retrieves plain text SRT content', async () => {
  const mockSrt = '1\n00:00:01,000 --> 00:00:04,000\nExported subtitle\n';

  global.fetch = async (url) => {
    assert.match(url, /\/api\/editor\/projects\/edproj_123\/captions\/export-srt$/);
    return {
      ok: true,
      status: 200,
      text: async () => mockSrt,
    };
  };

  const srtText = await exportSRTSubtitles('edproj_123');
  assert.equal(srtText, mockSrt);
});

test('4. generateCaptionsFromTranscript - sends parent job ID and preset', async () => {
  let capturedBody = null;

  global.fetch = async (url, options) => {
    assert.match(url, /\/api\/editor\/projects\/edproj_123\/captions\/generate-from-transcript$/);
    assert.equal(options.method, 'POST');
    capturedBody = JSON.parse(options.body);
    return {
      ok: true,
      status: 200,
      json: async () => ({
        project: { project_id: 'edproj_123' },
        generated_count: 3,
        elements: [
          { element_id: 'txt_1', text: 'First segment', timeline_start: 0.5, duration: 2.0 },
        ],
      }),
    };
  };

  const res = await generateCaptionsFromTranscript({
    projectId: 'edproj_123',
    jobId: 'job_456',
    trackId: 'track_txt_1',
    stylePreset: 'podcast_clips',
  });

  assert.equal(capturedBody.job_id, 'job_456');
  assert.equal(capturedBody.style_preset, 'podcast_clips');
  assert.equal(res.generated_count, 3);
});

test('5. Preview visibility helper logic - correctly filters active elements at playhead', () => {
  const elements = [
    { element_id: 't1', timeline_start: 0.0, duration: 2.0, text: 'Opening' },
    { element_id: 't2', timeline_start: 2.0, duration: 3.0, text: 'Middle' },
    { element_id: 't3', timeline_start: 5.0, duration: 2.0, text: 'Closing' },
  ];

  const getActive = (playhead) =>
    elements.filter((e) => playhead >= e.timeline_start && playhead < e.timeline_start + e.duration);

  // At playhead 1.0 -> only t1
  assert.deepEqual(getActive(1.0).map((e) => e.element_id), ['t1']);

  // At exact boundary 2.0 -> only t2 (t1 interval is [0.0, 2.0))
  assert.deepEqual(getActive(2.0).map((e) => e.element_id), ['t2']);

  // At playhead 4.9 -> only t2
  assert.deepEqual(getActive(4.9).map((e) => e.element_id), ['t2']);

  // At playhead 7.5 (past all) -> empty
  assert.deepEqual(getActive(7.5).map((e) => e.element_id), []);
});

test('6. Caption splitting logic - distributes words proportionally across playhead', () => {
  const caption = {
    element_id: 'txt_split_test',
    timeline_start: 10.0,
    duration: 4.0,
    text: 'One two three four',
  };

  const splitTime = 12.0; // 50%
  const delta = splitTime - caption.timeline_start;
  const words = caption.text.split(' ');
  const ratio = delta / caption.duration;
  const splitIdx = Math.max(1, Math.min(words.length - 1, Math.round(words.length * ratio)));

  const textA = words.slice(0, splitIdx).join(' ');
  const textB = words.slice(splitIdx).join(' ');

  assert.equal(textA, 'One two');
  assert.equal(textB, 'three four');
});

test('7. Caption merge logic - preserves start and calculates combined duration', () => {
  const capA = { timeline_start: 3.0, duration: 2.0, text: 'Hello' };
  const capB = { timeline_start: 5.0, duration: 3.0, text: 'World' };

  const newStart = Math.min(capA.timeline_start, capB.timeline_start);
  const newEnd = Math.max(capA.timeline_start + capA.duration, capB.timeline_start + capB.duration);
  const newDur = newEnd - newStart;
  const mergedText = `${capA.text} ${capB.text}`;

  assert.equal(newStart, 3.0);
  assert.equal(newDur, 5.0);
  assert.equal(mergedText, 'Hello World');
});
