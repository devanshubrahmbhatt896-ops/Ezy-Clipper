# Ezy-Clipper — Aurora Glass Design System Specification

**Specification Version:** 1.0.0
**Design Concept:** Aurora Glass — Cinematic, depth-driven desktop studio
**Source Document:** `Ezy Clipper Premium UI Plan (Aurora Glass).md`

---

## 1. Color Palette Tokens

The Aurora Glass visual identity is anchored on ultra-deep cosmic tones accented by a signature tri-color aurora glow.

| Token Name | CSS Variable | Hex / RGBA Value | Purpose & Application |
|---|---|---|---|
| **Void** | `--ag-void` | `#07080C` | Deepest root canvas, sits behind all glass layers and canvas margins |
| **Obsidian** | `--ag-obsidian` | `#0E1016` | Main floating panels, background for large workspaces and stage floor |
| **Graphite** | `--ag-graphite` | `#161923` | Raised cards, inputs, dropdown menus, and nested containers |
| **Text Primary** | `--ag-text-primary` | `#F4F5F9` | Headings, hero labels, key metrics, active tab states |
| **Text Secondary** | `--ag-text-secondary` | `#9AA0B4` | Subtitles, helper text, inactive badges, metadata labels |
| **Text Muted** | `--ag-text-muted` | `#62687F` | Subtle borders, disabled states, unselected placeholders |
| **Aurora Violet** | `--ag-violet` | `#8B7CFF` | Primary brand accent, keyboard focus rings, active pill highlights |
| **Aurora Cyan** | `--ag-cyan` | `#3DE0FF` | Secondary accent, "AI is working" / processing pulses, audio timeline |
| **Aurora Magenta** | `--ag-magenta` | `#FF5CC8` | Highlight moments, hook-score peaks, playful micro-interactions |
| **Solar Amber** | `--ag-amber` | `#FFC86B` | Warnings, #1 top-ranked candidate crown, low-confidence words |
| **Mint** | `--ag-mint` | `#4DF0B0` | Success states, completed pipeline stages, verified encoder indicators |
| **Coral** | `--ag-coral` | `#FF6B7A` | Destructive actions (Delete), cancellation, pipeline failure errors |
| **Hairline Glass Border** | `--ag-glass-border` | `rgba(255, 255, 255, 0.07)` | 1px precision hairline on all glass elements |
| **Glass Highlight** | `--ag-glass-highlight` | `rgba(255, 255, 255, 0.10)` | Faint top-edge inset highlight on panels |

### Signature Aurora Gradient
```css
--ag-gradient-aurora: linear-gradient(135deg, #8B7CFF 0%, #3DE0FF 50%, #FF5CC8 100%);
--ag-gradient-aurora-subtle: linear-gradient(135deg, rgba(139, 124, 255, 0.15) 0%, rgba(61, 224, 255, 0.12) 50%, rgba(255, 92, 200, 0.15) 100%);
--ag-glow-aurora: 0 8px 32px -8px rgba(139, 124, 255, 0.5), 0 0 16px -4px rgba(61, 224, 255, 0.4);
```

Used selectively on:
- Primary CTA buttons (Generate, Start Render, New Project)
- Active progress lines
- Logo mark
- Crown border on top-ranked candidate clip

---

## 2. Materials & Glass Elevation

Aurora Glass relies on layered elevation, subtle specular highlights, and crisp 1px borders:

### Elevation Tokens:
- **Level 0 (Floor/Void):** `#07080C` + ambient drifting aurora blobs.
- **Level 1 (Floating Canvas):** `background: rgba(14, 16, 22, 0.75); backdrop-filter: blur(32px); border: 1px solid rgba(255, 255, 255, 0.07); box-shadow: 0 24px 64px rgba(0, 0, 0, 0.6); border-radius: 28px;`
- **Level 2 (Panels & Cards):** `background: rgba(22, 25, 35, 0.65); backdrop-filter: blur(24px); border: 1px solid rgba(255, 255, 255, 0.08); box-shadow: 0 12px 32px rgba(0, 0, 0, 0.35); border-radius: 20px;`
- **Level 3 (Interactive Chips, Inputs, Controls):** `background: rgba(22, 25, 35, 0.85); border: 1px solid rgba(255, 255, 255, 0.10); border-radius: 14px;`
- **Level 4 (Floating Overlays, Toasts, Toolbars, Command Palette):** `background: rgba(14, 16, 22, 0.90); backdrop-filter: blur(40px); border: 1px solid rgba(255, 255, 255, 0.12); box-shadow: 0 32px 80px rgba(0, 0, 0, 0.7);`

---

## 3. Typography System

- **Display & Headings:** `Sora`, `Bricolage Grotesque`, or system geometric sans (tight tracking: -0.02em).
- **Interface & Body Text:** `Inter`, `Geist`, or system UI font (13px–15px).
- **Numbers, Timecodes & Telemetry:** `JetBrains Mono` with `font-variant-numeric: tabular-nums`.

---

## 4. Radii & Geometry
- Large Panels & Canvas: `28px`
- Cards & Modals: `20px`
- Form Fields & Sub-panels: `14px`
- Badges, Tabs, Toggles & Chips: `9999px` (full pill)

---

## 5. Animation & Motion System
- **Micro-interactions:** 120ms–180ms ease-out (button presses, hover glows).
- **Standard UI Transitions:** 240ms–320ms cubic-bezier(0.2, 0.8, 0.2, 1) (tab switching, drawer slide).
- **Page Transitions:** 450ms–600ms fade + 12px rise with 60ms stagger.
- **Ambient Aurora Drift:** 40s infinite smooth harmonic oscillation.
- **Spring Curve:** `cubic-bezier(0.34, 1.56, 0.64, 1)` for bouncy pills and floating dock indicator.
- **Accessibility:** `@media (prefers-reduced-motion: reduce)` and `data-motion="reduced"` disables all continuous rotation, drift, and parallax transforms.
- **3D Performance Tiers:** High (full 3D tilt & canvas particle effects), Balanced (CSS 3D perspective + hover tilt), Off (clean 2D surfaces with zero perspective rendering).
