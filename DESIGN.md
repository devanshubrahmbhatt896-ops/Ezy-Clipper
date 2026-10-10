# Design System — Clipper AI

## 1. Design direction

Create a premium, focused creator tool: dark, clean, cinematic, and fast. The interface should feel like a modern editing workspace, not a generic AI chatbot or a crowded professional NLE.

## 2. Visual tokens

- Background: `#0B0C0F`
- Main surface: `#13151A`
- Raised surface: `#1B1E25`
- Border: `#2A2E38`
- Primary text: `#F5F7FA`
- Secondary text: `#9AA3B2`
- Primary accent: `#8B5CF6`
- Accent hover: `#A78BFA`
- Success: `#34D399`
- Warning: `#FBBF24`
- Error: `#F87171`
- Font: Inter or system sans-serif
- Radius: 10–16 px
- Spacing scale: 4, 8, 12, 16, 24, 32, 48 px

Use accent color sparingly for primary actions, selected states, and progress. Do not use gradients everywhere or excessive glassmorphism.

## 3. App shell

Desktop layout:
- Left navigation rail: logo, New Project, Recent Projects, Settings.
- Main canvas: page title and active workflow.
- Optional right panel: selected clip settings/metadata.
- Responsive collapse into top navigation on smaller screens.

Primary MVP pages:
1. Home / New Project
2. Configure
3. Processing
4. Clip Results
5. Settings / Local model status

## 4. Main screen hierarchy

### Home / New Project
- Heading: "Turn long videos into scroll-stopping clips"
- Drop zone with browse button.
- Optional source URL field with a short note that URL support depends on source permissions and availability.
- Recent jobs list (local only).
- Avoid a fake upload percentage before the file starts uploading.

### Configure
- Duration chips: 10s, 20s, 30s, 45s, 60s; allow multi-select if feasible.
- Output ratio cards: Vertical 9:16 (default), Square 1:1, Landscape 16:9.
- Caption preset: Clean, Bold, Minimal, None.
- Instruction textarea with example: "Find the clearest explanation of the main idea. Keep the first sentence as a hook and avoid long pauses."
- Primary CTA: "Generate clips".
- Show expected local processing and model requirements.

### Processing
- Vertical stepper: Validating → Transcribing → Finding moments → Rendering.
- Show current stage and elapsed time.
- Do not invent a precise ETA.
- Provide cancel button if cancellation is implemented.

### Results
- Responsive grid of clip cards.
- Each card: thumbnail if available, duration, transcript excerpt, aspect ratio, preview, Download MP4.
- Display score rationale as a short explanation ("matches topic keywords", "complete sentence", etc.).
- Empty state should explain how to adjust instructions or duration.

## 5. Interaction principles

- One dominant CTA per step.
- Preserve settings if a job fails.
- Use skeletons only when content is genuinely loading.
- Confirm destructive actions such as deleting a job.
- Provide keyboard focus rings and accessible labels.
- Ensure text contrast and controls work without hover.
- Do not auto-play sound in previews.
- On narrow screens, stack settings below the preview.

## 6. Copy tone

Direct, confident, honest. Prefer "Find moments" over "Make viral magic". Never guarantee virality or perfect AI results.

## 7. Components

- `AppShell`
- `UploadDropzone`
- `SourceUrlField`
- `DurationSelector`
- `AspectRatioSelector`
- `CaptionStyleSelector`
- `InstructionInput`
- `JobProgressStepper`
- `ClipResultCard`
- `VideoPreview`
- `ErrorBanner`
- `LocalModelStatus`
- `ConfirmDialog`

## 8. Accessibility and responsive behavior

- Semantic headings and buttons.
- Full keyboard operation for all controls.
- Visible focus state.
- Form errors tied to their inputs.
- Do not encode status only through color.
- Target usable layout at 360 px wide and desktop widths.
