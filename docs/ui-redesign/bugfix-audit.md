# Ezy-Clipper UI Regression Diagnosis and Repair Audit

**Date:** 2026-10-19
**Application:** Ezy-Clipper Studio v2.4 (`http://127.0.0.1:5173`)
**Target:** Repair runtime crash and missing CSS layouts across the redesigned workspaces

---

## 1. Problem A: Workspace Runtime Crash (`ReferenceError: handleInspectYoutube is not defined`)

### Observed Symptom
When navigating to the "Create Clips" workspace (or when `App.jsx` mounts `ClipCreationWorkspace`), the entire application crashes and the React Error Boundary displays:
`ReferenceError: handleInspectYoutube is not defined`.

### Root Cause Analysis & Evidence
- In `frontend/src/App.jsx` (line 1562), the component `<ClipCreationWorkspace ... />` receives `onInspectUrl={handleInspectYoutube}`.
- YouTube inspection is natively implemented in `App.jsx` lines 460–491 via a debounced `useEffect` on `urlInput` that invokes `inspectYouTubeUrl({ url })` from `src/lib/api.js`.
- However, the standalone callback `handleInspectYoutube` was omitted from declaration in `App.jsx`.
- When React renders the JSX element `<ClipCreationWorkspace ... onInspectUrl={handleInspectYoutube} ... />`, JavaScript encounters the unassigned identifier and immediately throws a `ReferenceError`.

### Repair Strategy
1. Declare a memoized `handleInspectYoutube` function in `App.jsx` using `useCallback`:
   ```javascript
   const handleInspectYoutube = useCallback(async () => {
     const trimmed = (urlInput || '').trim();
     if (!trimmed) return;
     setYtLoading(true);
     setYtError(null);
     try {
       const meta = await inspectYouTubeUrl({ url: trimmed });
       setYtMeta(meta);
     } catch (err) {
       setYtError(err.message || 'Could not inspect YouTube URL');
     } finally {
       setYtLoading(false);
     }
   }, [urlInput]);
   ```
2. Pass this handler to `ClipCreationWorkspace` to support explicit "Probe URL" button clicks in addition to the automatic debounced probe.
3. Add an automated regression test in `frontend/tests/` to guarantee that rendering `ClipCreationWorkspace` with `onInspectUrl` does not throw.

---

## 2. Problem B: Missing Main Content Layout & Styling

### Observed Symptoms
- **Screen 3 (AI Results):** Pipeline stages appear as plain unstyled text without stepper cards; candidate review player and candidate grid do not split into columns; virality score chips lack padding and borders.
- **Screen 5 (Caption Studio):** 3-column layout fails completely; video monitor, transcript segment editor, and typography controls are crowded together as stacked text; segments lack card geometry.
- **Screen 6 (Export & Settings):** Specifications builder and Render Queue/History extend across 100% width; aspect ratio presets, quality sliders, and hardware cards lack grid layout and spacing.
- **Screen 2 (Create Clips):** Two-column setup layout collapses; parameter controls stretch and crowd.

### Root Cause Analysis & Evidence
1. **No Utility CSS Framework in Frontend:**
   - In `frontend/package.json`, the dependencies are strictly vanilla React 19 and Vite. Tailwind CSS is **NOT** installed, configured, or processed.
   - The original Stitch MCP mockups were generated with `<script src="https://cdn.tailwindcss.com"></script>`.
   - When components (`GenerationResultsWorkspace.jsx`, `CaptionStudioWorkspace.jsx`, `ExportSettingsWorkspace.jsx`, `ClipCreationWorkspace.jsx`) were written, they used Tailwind utility classes (e.g., `flex-1`, `flex-col`, `grid-cols-2`, `grid-cols-3`, `gap-5`, `w-[380px]`, `w-full`, `rounded`, `p-5`, `line-clamp-2`, `overflow-hidden`, `truncate`).
2. **Missing CSS Selectors in Bundled Stylesheets:**
   - Ripgrep verification across `frontend/src/**/*.css` showed 0 occurrences of `.flex-col`, `.grid-cols-2`, `.gap-5`, etc.
   - Because these classes do not exist in the CSS bundle, the browser applies default browser user-agent stylesheets (`display: block`, no padding, no flexbox, standard margins).
3. **Contrast with Screen 1:**
   - Screen 1 (`ProjectsWorkspace.jsx`) looked properly styled because dedicated Vanilla CSS rules were explicitly written for it in `screens.css` (`.projects-container`, `.projects-grid`, `.project-card`, `.active-job-banner`, etc.).

### Repair Strategy
1. Extend `frontend/src/components/screens/screens.css` with comprehensive, dedicated Vanilla CSS rules implementing the full `Kinetic Dark Pro` visual hierarchy for Screens 2, 3, 5, and 6.
2. Refactor the workspace components (`ClipCreationWorkspace.jsx`, `GenerationResultsWorkspace.jsx`, `CaptionStudioWorkspace.jsx`, `ExportSettingsWorkspace.jsx`) to use semantic, dedicated CSS classes rather than unbundled Tailwind utility classes.
3. Define layout classes for:
   - **Clip Creation Setup:** `.setup-workspace`, `.setup-stage-left`, `.setup-params-rail`, `.setup-section`, `.ratio-chips-grid`, `.duration-chips-grid`, `.objective-grid`.
   - **Generation Results:** `.generation-workspace`, `.pipeline-stepper`, `.pipeline-step-card`, `.results-split-view`, `.review-player-dock`, `.candidates-deck`, `.candidate-card`, `.candidate-score-pill`.
   - **Caption Studio:** `.caption-studio-layout`, `.caption-monitor-col`, `.caption-editor-col`, `.caption-inspector-col`, `.transcript-segment-card`, `.translation-banner`, `.segment-cols-grid`.
   - **Export Center & Settings:** `.export-workspace`, `.export-specs-col`, `.export-queue-col`, `.aspect-grid`, `.encoder-card`, `.render-queue-card`, `.render-history-item`, `.storage-metric-box`.
4. Validate rendering, layout boundaries, and responsive adaptations at 1366 × 768 and 1920 × 1080.
