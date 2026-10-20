# Kinetic Dark Pro — Design System Specification

**Design Asset ID:** `assets/d04b58bb32f34519a48c1e2fba1cdcb4`
**Parent Stitch Project:** `11378948626694095095` (*Ezy-Clipper — Next Generation Studio*)
**Architecture:** Desktop NLE Creative Application Framework

---

## 1. Design Philosophy

`Kinetic Dark Pro` is a high-density, low-glare visual system specifically tailored for continuous creative work (video clipping, transcript scrubbing, multi-track timeline editing, audio waveform monitoring, and export mastering).

### Key Architectural Tenets:
1. **Docked Surfaces vs. Floating Cards:** Replaces the generic website paradigm of floating glass cards with a docked workstation layout using 1px hairline dividers (`rgba(255, 255, 255, 0.08)`).
2. **Compact 4px Structural Baseline:** Avoids exaggerated bubble radii. Standard elements use `4px` (`--radius-sm`), small chips use `2px` (`--radius-xs`), and modals use `8px` (`--radius-lg`).
3. **Selective Translucency:** Blurs and glass effects are restrained to top headers and floating context menus (`backdrop-filter: blur(12px)`), ensuring maximum rendering performance and zero text legibility degradation.
4. **Purposeful Kinetic Accents:**
   - **Violet (`#9A8CFF`)**: Primary actions, playhead markers, viral highlight triggers, selected track items.
   - **Technical Blue (`#79A7FF`)**: Hardware encoder metrics, demuxing indicators, active audio scrub bars.
   - **Soft Cyan (`#8BE4E8`)**: Subtitle / caption tracks, speech segment boundaries, timecode metrics.
   - **Success Emerald (`#70D6A5`)**: Export completion, CUDA active state, healthy system probes.
   - **Error Coral (`#FF7F91`)**: Ingestion failures, CPU fallbacks, VRAM warnings.

---

## 2. Color Palette & CSS Custom Properties

| Token Name | Value | Purpose |
| :--- | :--- | :--- |
| `--canvas-graphite` | `#0C0D12` | Root desktop application background |
| `--surface-dock` | `#141620` | Left navigation rail, bottom timeline base |
| `--surface-panel` | `#1A1D29` | Media bin, properties inspector, candidate grid |
| `--surface-elevated` | `#242838` | Interactive cards, hover states, active chips |
| `--surface-highest` | `#2E3347` | Active modal headers, selected track clips |
| `--bg-input` | `#10121A` | Inset form inputs, search bars, timecode fields |
| `--border-hairline` | `rgba(255,255,255,0.08)` | 1px panel boundaries |
| `--border-rim` | `rgba(255,255,255,0.12)` | Input outlines, button strokes |
| `--accent-violet` | `#9A8CFF` | Primary button fill, playhead head, focus |
| `--accent-blue` | `#79A7FF` | Audio waveforms, media status chips |
| `--accent-cyan` | `#8BE4E8` | Caption bounding boxes, timecode badges |
| `--color-success` | `#70D6A5` | Complete state, NVENC ready badge |
| `--color-error` | `#FF7F91` | Failure badges, cancel actions |
| `--text-primary` | `#F6F7FB` | Primary headers, active labels, body copy |
| `--text-secondary` | `#A4A9B8` | Subtitles, track labels, input placeholders |
| `--text-muted` | `#777F91` | Timecode fractions, keyboard shortcut hints |

---

## 3. Typography & Measurement

- **UI Font:** `Inter`, system fallback `-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto`
- **Monospace Font:** `JetBrains Mono`, `ui-monospace, SFMono-Regular, monospace` for millisecond timecodes (`00:00:24.120`), frame rates (`29.97 fps`), bitrates (`12.4 Mbps`), and file sizes.
- **Hierarchy:**
  - Headline LG: `20px / 28px` (Font weight 600, letter spacing -0.02em)
  - Headline MD: `16px / 22px` (Font weight 600, letter spacing -0.015em)
  - Headline SM: `13px / 18px` (Font weight 600, letter spacing -0.01em)
  - Body Normal: `13px / 18px` (Font weight 400)
  - Body Small: `11px / 15px` (Font weight 400)
  - Timecode / Monospace: `11px / 14px` (Font weight 500, tabular figures)

---

## 4. Spacing, Borders & Structural Geometry

- **Padding / Gap Scale:**
  - Micro: `4px`
  - Compact: `8px`
  - Normal: `12px`
  - Relaxed: `16px`
  - Workstation Stage: `24px`
- **Hairlines:** All docked regions use `1px solid var(--border-hairline)`.
- **Corner Radii:**
  - Standard buttons, chips, tags: `4px` (`--radius-sm`)
  - Floating menus, dropdowns: `6px` (`--radius-md`)
  - Modals & dialogs: `8px` (`--radius-lg`)
  - Pill badges: `9999px` (`--radius-full`)

---

## 5. Motion, Feedback & Accessibility

- **Standard Timing:** `140ms` for micro-interactions (`--transition-fast`), `200ms` for drawer expansion (`--transition-normal`).
- **Easing:** `cubic-bezier(0.16, 1, 0.3, 1)` spring-decelerated curve.
- **Motion Safety:** Full support for `prefers-reduced-motion` with immediate 0.01ms rendering and disabled CSS transforms.
- **Focus Indicators:** Unambiguous 2px violet ring (`--focus-ring`) with 2px offset on all keyboard interactive nodes.
- **Contrast Ratios:** All body text maintains at least 4.8:1 contrast against `--surface-dock` and `--surface-panel`.
