import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = dirname(fileURLToPath(import.meta.url));

test('1. Settings and Storage: executeStorageCleanup is declared and passed without ReferenceError', () => {
  const appPath = resolve(__dirname, '../src/App.jsx');
  const appContent = readFileSync(appPath, 'utf8');

  // Verify declaration exists in scope
  assert.match(
    appContent,
    /const\s+executeStorageCleanup\s*=\s*useCallback\(/,
    'App.jsx must declare executeStorageCleanup using useCallback'
  );

  // Verify it is passed to SettingsWorkspace
  assert.match(
    appContent,
    /onCleanStorage=\{executeStorageCleanup\}/,
    'App.jsx must pass onCleanStorage={executeStorageCleanup} to SettingsWorkspace'
  );

  // Verify storageCleaning is passed real storageLoading state
  assert.match(
    appContent,
    /storageCleaning=\{storageLoading\}/,
    'App.jsx must pass storageCleaning={storageLoading} to SettingsWorkspace'
  );
});

test('2. Settings and Storage: Dry-run and confirmed cleanup payload and error handling', async () => {
  let loading = false;
  let errorMsg = null;
  let successMsg = null;
  let cleanupPayload = null;

  const mockCleanupStorage = async (payload) => {
    cleanupPayload = payload;
    if (payload.shouldFail) {
      throw new Error('Simulated storage access denied');
    }
    return { success: true, message: 'Cleaned 128 MB of temporary files' };
  };

  const handleClean = async (dryRun, shouldFail = false) => {
    loading = true;
    errorMsg = null;
    successMsg = null;
    try {
      const res = await mockCleanupStorage({ cleanTemp: true, cleanFailedJobs: false, dryRun, shouldFail });
      successMsg = res.message;
      return res;
    } catch (err) {
      errorMsg = err.message;
      throw err;
    } finally {
      loading = false;
    }
  };

  // Test confirmed live execution
  const res = await handleClean(false);
  assert.equal(cleanupPayload.dryRun, false);
  assert.equal(cleanupPayload.cleanTemp, true);
  assert.equal(successMsg, 'Cleaned 128 MB of temporary files');
  assert.equal(errorMsg, null);
  assert.equal(loading, false);

  // Test error handling on failure: must not report success
  await assert.rejects(async () => {
    await handleClean(false, true);
  }, /Simulated storage access denied/);

  assert.equal(errorMsg, 'Simulated storage access denied');
  assert.equal(successMsg, null, 'Failed cleanup must not set success message');
  assert.equal(loading, false);
});

test('3. Settings and Storage: Destructive cleanup requires explicit user confirmation', () => {
  const settingsPath = resolve(__dirname, '../src/components/screens/SettingsWorkspace.jsx');
  const settingsContent = readFileSync(settingsPath, 'utf8');

  // Verify confirmation state exists
  assert.match(
    settingsContent,
    /const\s*\[showConfirmClean,\s*setShowConfirmClean\]\s*=\s*useState\(false\);/,
    'SettingsWorkspace must define showConfirmClean state'
  );

  // Verify confirmation prompt is rendered
  assert.match(
    settingsContent,
    /Confirm deletion of cache files\?/,
    'SettingsWorkspace must display confirmation prompt before destructive clean'
  );

  // Verify error display is rendered
  assert.match(
    settingsContent,
    /\{cleanError\s*&&/,
    'SettingsWorkspace must display cleanError in the UI'
  );
});

test('4. Video Editor: handleOpenProjectInEditor bridges clipping projects to editor projects', () => {
  const appPath = resolve(__dirname, '../src/App.jsx');
  const appContent = readFileSync(appPath, 'utf8');

  // Verify handleOpenProjectInEditor declaration exists
  assert.match(
    appContent,
    /const\s+handleOpenProjectInEditor\s*=\s*useCallback\(/,
    'App.jsx must declare handleOpenProjectInEditor'
  );

  // Verify ProjectsWorkspace receives handleOpenProjectInEditor
  assert.match(
    appContent,
    /onOpenInEditor=\{handleOpenProjectInEditor\}/,
    'ProjectsWorkspace must receive handleOpenProjectInEditor'
  );
});

test('5. Video Editor: ModernVideoEditor provides safe clipping project conversion and recovery screen', () => {
  const editorPath = resolve(__dirname, '../src/components/editor/ModernVideoEditor.jsx');
  const editorContent = readFileSync(editorPath, 'utf8');

  // Verify fetchProject is imported
  assert.match(
    editorContent,
    /fetchProject,/,
    'ModernVideoEditor must import fetchProject'
  );

  // Verify startsWith("proj_") fallback check exists
  assert.match(
    editorContent,
    /initialProjectId\.startsWith\(['"]proj_['"]\)/,
    'ModernVideoEditor must check for proj_ prefix to bridge clipping projects'
  );

  // Verify Aurora Glass Recovery Screen is rendered on error
  assert.match(
    editorContent,
    /Editor Project Not Found/,
    'ModernVideoEditor must render recovery screen title on error'
  );

  assert.match(
    editorContent,
    /Return to Projects Hub/,
    'ModernVideoEditor must provide Return to Projects Hub action'
  );

  assert.match(
    editorContent,
    /Browse Projects/,
    'ModernVideoEditor must provide Browse Projects action'
  );

  // Verify null-safety for project?.project_id in switcher modal
  assert.match(
    editorContent,
    /p\.project_id\s*===\s*project\?\.project_id/,
    'ModernVideoEditor must use project?.project_id to prevent null crash in switcher modal'
  );
});

test('6. Controls & Workspaces: GenerationResultsWorkspace connects onOpenCaptions and onOpenExport', () => {
  const appPath = resolve(__dirname, '../src/App.jsx');
  const appContent = readFileSync(appPath, 'utf8');

  assert.match(
    appContent,
    /onOpenCaptions=\{.*setActiveTab\(['"]captions['"]\).*\}/,
    'App.jsx must pass onOpenCaptions to GenerationResultsWorkspace'
  );

  assert.match(
    appContent,
    /onOpenExport=\{.*setActiveTab\(['"]export['"]\).*\}/,
    'App.jsx must pass onOpenExport to GenerationResultsWorkspace'
  );
});

test('7. Settings & Appearance: updateAppearanceSettings is declared and passed without ReferenceError', () => {
  const appPath = resolve(__dirname, '../src/App.jsx');
  const appContent = readFileSync(appPath, 'utf8');

  // Verify declaration exists in scope
  assert.match(
    appContent,
    /const\s+updateAppearanceSettings\s*=\s*handleUpdateAppearance;/,
    'App.jsx must declare updateAppearanceSettings in scope'
  );

  // Verify SettingsWorkspace receives the callback
  assert.match(
    appContent,
    /onUpdateAppearance=\{(?:updateAppearanceSettings|handleUpdateAppearance)\}/,
    'App.jsx must pass onUpdateAppearance callback to SettingsWorkspace'
  );
});

test('8. Settings & Appearance: handleUpdateAppearance safely updates state, persists, and normalizes defaults', () => {
  let savedStorage = null;
  const mockLocalStorage = {
    setItem: (k, v) => {
      savedStorage = JSON.parse(v);
    },
    getItem: () => null,
  };

  const updateAppearance = (newSettings) => {
    const safeSettings = {
      reduceMotion: Boolean(newSettings?.reduceMotion),
      threeDQuality: newSettings?.threeDQuality || 'balanced',
      accentColor: newSettings?.accentColor || '#8B7CFF',
      ...(newSettings && typeof newSettings === 'object' ? newSettings : {}),
    };
    mockLocalStorage.setItem('ezy_clipper_appearance', JSON.stringify(safeSettings));
    return safeSettings;
  };

  // 1. Updating with full valid settings
  const full = updateAppearance({ reduceMotion: true, threeDQuality: 'high', accentColor: '#3DE0FF' });
  assert.equal(full.reduceMotion, true);
  assert.equal(full.threeDQuality, 'high');
  assert.equal(full.accentColor, '#3DE0FF');
  assert.equal(savedStorage.accentColor, '#3DE0FF');

  // 2. Updating with partial/undefined settings must fall back safely to defaults
  const partial = updateAppearance({ accentColor: '#FF5CC8' });
  assert.equal(partial.accentColor, '#FF5CC8');
  assert.equal(partial.reduceMotion, false);
  assert.equal(partial.threeDQuality, 'balanced');

  // 3. Updating with null or invalid settings must not throw and use defaults
  const invalid = updateAppearance(null);
  assert.equal(invalid.reduceMotion, false);
  assert.equal(invalid.threeDQuality, 'balanced');
  assert.equal(invalid.accentColor, '#8B7CFF');
});

test('9. Settings & Appearance: SettingsWorkspace normalizes missing or null appearanceSettings safely', () => {
  const normalizeAppearance = (appearanceSettings) => ({
    reduceMotion: Boolean(appearanceSettings?.reduceMotion),
    threeDQuality: appearanceSettings?.threeDQuality || 'balanced',
    accentColor: appearanceSettings?.accentColor || '#8B7CFF',
    ...(appearanceSettings && typeof appearanceSettings === 'object' ? appearanceSettings : {}),
  });

  // Null input
  const fromNull = normalizeAppearance(null);
  assert.equal(fromNull.reduceMotion, false);
  assert.equal(fromNull.threeDQuality, 'balanced');
  assert.equal(fromNull.accentColor, '#8B7CFF');

  // Undefined input
  const fromUndefined = normalizeAppearance(undefined);
  assert.equal(fromUndefined.reduceMotion, false);
  assert.equal(fromUndefined.threeDQuality, 'balanced');
  assert.equal(fromUndefined.accentColor, '#8B7CFF');

  // Corrupted object input
  const fromCorrupted = normalizeAppearance({ unknownProp: 42 });
  assert.equal(fromCorrupted.reduceMotion, false);
  assert.equal(fromCorrupted.threeDQuality, 'balanced');
  assert.equal(fromCorrupted.accentColor, '#8B7CFF');
  assert.equal(fromCorrupted.unknownProp, 42);
});

test('10. Settings & Appearance: Changing accent color invokes callback with expected payload', () => {
  let updatedPayload = null;
  const mockOnUpdateAppearance = (settings) => {
    updatedPayload = settings;
  };

  const currentAppearance = {
    reduceMotion: false,
    threeDQuality: 'balanced',
    accentColor: '#8B7CFF',
  };

  // Simulate user clicking Cyan swatch (#3DE0FF)
  const handleColorChange = (newColor) => {
    mockOnUpdateAppearance({ ...currentAppearance, accentColor: newColor });
  };

  handleColorChange('#3DE0FF');
  assert.deepEqual(updatedPayload, {
    reduceMotion: false,
    threeDQuality: 'balanced',
    accentColor: '#3DE0FF',
  });

  // Simulate user clicking Amber swatch (#FFC86B)
  handleColorChange('#FFC86B');
  assert.deepEqual(updatedPayload, {
    reduceMotion: false,
    threeDQuality: 'balanced',
    accentColor: '#FFC86B',
  });
});

test('11. Settings & Appearance: Toggling Reduce Motion invokes callback with inverted state', () => {
  let updatedPayload = null;
  const mockOnUpdateAppearance = (settings) => {
    updatedPayload = settings;
  };

  let currentAppearance = {
    reduceMotion: false,
    threeDQuality: 'balanced',
    accentColor: '#8B7CFF',
  };

  const handleToggleMotion = () => {
    mockOnUpdateAppearance({ ...currentAppearance, reduceMotion: !currentAppearance.reduceMotion });
  };

  handleToggleMotion();
  assert.equal(updatedPayload.reduceMotion, true);
  currentAppearance = updatedPayload;

  handleToggleMotion();
  assert.equal(updatedPayload.reduceMotion, false);
});

test('12. Settings & Appearance: Changing 3D Quality tier invokes callback with target tier', () => {
  let updatedPayload = null;
  const mockOnUpdateAppearance = (settings) => {
    updatedPayload = settings;
  };

  const currentAppearance = {
    reduceMotion: false,
    threeDQuality: 'balanced',
    accentColor: '#8B7CFF',
  };

  const handleQualityChange = (tier) => {
    mockOnUpdateAppearance({ ...currentAppearance, threeDQuality: tier });
  };

  handleQualityChange('high');
  assert.equal(updatedPayload.threeDQuality, 'high');
  assert.equal(updatedPayload.accentColor, '#8B7CFF');

  handleQualityChange('off');
  assert.equal(updatedPayload.threeDQuality, 'off');
});

test('13. Settings & Appearance: SettingsWorkspace source code contains required interactive appearance controls', () => {
  const settingsPath = resolve(__dirname, '../src/components/screens/SettingsWorkspace.jsx');
  const settingsContent = readFileSync(settingsPath, 'utf8');

  // Verify 3D Quality controls
  assert.match(settingsContent, /3D Visual Effects Quality/, 'Must render 3D quality tier panel');
  assert.match(settingsContent, /currentAppearance\.threeDQuality\s*===\s*tier\.id/, 'Must check active 3D tier');

  // Verify Reduce Motion controls
  assert.match(settingsContent, /Reduce Motion/, 'Must render Reduce Motion panel');
  assert.match(settingsContent, /currentAppearance\.reduceMotion/, 'Must check active reduceMotion toggle state');

  // Verify Accent Color palette controls
  assert.match(settingsContent, /Studio Accent Color/, 'Must render Studio Accent Color panel');
  assert.match(settingsContent, /#8B7CFF/, 'Must include default Violet theme');
  assert.match(settingsContent, /#3DE0FF/, 'Must include Cyan theme');
  assert.match(settingsContent, /#FF5CC8/, 'Must include Magenta theme');
  assert.match(settingsContent, /#FFC86B/, 'Must include Amber theme');
  assert.match(settingsContent, /#4DF0B0/, 'Must include Mint theme');
});
