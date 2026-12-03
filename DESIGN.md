---
name: Synapse Nexus
description: A cross-system operations console that reads Dolibarr and Gitea together and changes nothing without a signature.
colors:
  ink-950: "#080a09"
  ink-900: "#0a0d0b"
  ink-850: "#0d110e"
  ink-800: "#101411"
  bone-100: "#e8e2d3"
  bone-400: "#a39b89"
  bone-500: "#877f70"
  brass-400: "#d2a85f"
  brass-500: "#b98f45"
  verdigris-400: "#79b199"
  oxblood-400: "#c4736a"
typography:
  display:
    fontFamily: "Archivo, Segoe UI, system-ui, sans-serif"
    fontSize: "clamp(2.35rem, 5.2vw, 4.15rem)"
    fontWeight: "700"
    lineHeight: "0.98"
    letterSpacing: "-0.035em"
  headline:
    fontFamily: "Archivo, Segoe UI, system-ui, sans-serif"
    fontSize: "clamp(1.5rem, 2.6vw, 2rem)"
    fontWeight: "600"
    lineHeight: "1.1"
    letterSpacing: "-0.02em"
  body:
    fontFamily: "Archivo, Segoe UI, system-ui, sans-serif"
    fontSize: "14px"
    fontWeight: "400"
    lineHeight: "1.72"
  label:
    fontFamily: "JetBrains Mono, ui-monospace, monospace"
    fontSize: "10px"
    fontWeight: "500"
    lineHeight: "1.4"
    letterSpacing: "0.14em"
rounded:
  sm: "2px"
  md: "3px"
  lg: "4px"
spacing:
  1: "4px"
  2: "8px"
  3: "12px"
  4: "16px"
  5: "20px"
  6: "24px"
  8: "32px"
  12: "48px"
components:
  button-primary:
    backgroundColor: "{colors.brass-400}"
    textColor: "#14100a"
    rounded: "{rounded.sm}"
    padding: "0.4rem 0.7rem"
  button-ghost:
    backgroundColor: "rgba(232, 226, 211, 0.03)"
    textColor: "{colors.bone-100}"
    rounded: "{rounded.sm}"
    padding: "0.4rem 0.7rem"
  field:
    backgroundColor: "rgba(8, 10, 9, 0.72)"
    textColor: "{colors.bone-100}"
    rounded: "{rounded.sm}"
    padding: "0.45rem 0.65rem"
  panel:
    backgroundColor: "{colors.ink-800}"
    textColor: "{colors.bone-100}"
    rounded: "{rounded.sm}"
    padding: "16px"
  chip:
    backgroundColor: "transparent"
    textColor: "{colors.bone-400}"
    rounded: "{rounded.sm}"
    padding: "0.08rem 0.34rem"
---

# Design System: Synapse Nexus

## Overview

**Creative North Star: "The Night-Shift Dispatch Docket"**

Nexus is the desk where an operations team runs two systems that do not talk to
each other, at an hour when nobody is watching. The surface is instrumentation:
dark, quiet, dense with ruled lines and tabular figures. The artifact it produces
is a docket: a chain-of-custody paper trail with a signature line, a pre-state, an
expiry, and a stamp that says whether the change actually landed.

The palette is material rather than decorative. A green-black felt ground carries
bone-colored ink; brass marks the mechanism (controls, focus, the one action worth
taking); verdigris marks what has been verified by re-reading the record; oxblood
marks what was refused, stale, or failed. Color is never used for ornament, only
for custody state. The same world serves the public product page and the operator
console, because the promise on the page is the same promise the console enforces.

Density is deliberate. Ledgers use 10–13px type, tabular numerals, 1px rules, and
2px corners. Motion is restrained and physical: content arrives once, rows strike
in sequence, the verification seal presses down. Nothing loops, nothing bounces,
and everything is visible by default so a stalled animation can never hide a fact.

**Key Characteristics:**
- Green-black felt ground with warm bone ink, never cold grey.
- Brass is the only interactive accent; it is scarce and earns attention.
- Custody colors: verdigris = verified, oxblood = refused or failed.
- 2px corners, 1px warm hairlines, no pills, no soft cards.
- Mono for identifiers, quantities, labels, and anything that must align.
- Motion explains a state change; it never performs for its own sake.

## Colors

A four-material palette: ink ground, bone text, brass mechanism, and two custody
accents that carry meaning rather than mood.

### Primary
- **Brass Mechanism** (#d2a85f): the single interactive accent. Solid primary
  buttons, focus rings, active nav ticks, the signature rule under a link, the
  approval seal. Hover lifts to #e3c286; pressed deepens to #b98f45.

### Secondary
- **Verdigris Verified** (#79b199): anything confirmed by re-reading the external
  record — passed postconditions, current evidence, successful executions.
  Deeper steps (#55907a, #3d6b5b) are for labels and dividers inside verified rows.

### Tertiary
- **Oxblood Refused** (#c4736a): refused approvals, failed checks, stale evidence,
  unreachable systems. Also the danger button. Never used for decoration.

### Neutral
- **Felt Ground** (#080a09): page background. **Panel Ink** (#101411) and
  **Docket Ink** (#0d110e) sit on it as tonal layers, not shadows.
- **Bone Ink** (#e8e2d3): primary text. **Bone Muted** (#a39b89) secondary,
  **Bone Faint** (#877f70) labels and metadata.
- **Warm Hairline** (rgba(232,226,211,0.10), strong 0.17): every border and rule.
  Hairlines are warm because they are ink on paper, not chrome.

### Named Rules
**The Custody Color Rule.** Brass means "you can act", verdigris means "the record
confirms it", oxblood means "the record refused it". A color outside those three
meanings is a bug.

**The One Brass Rule.** Brass covers well under 10% of any screen. If two elements
compete for it, one of them is not the action.

## Typography

**Display Font:** Archivo (variable, 400–800, with Segoe UI / system-ui fallback)
**Body Font:** Archivo
**Label/Mono Font:** JetBrains Mono (variable, 400–600)

**Character:** Archivo is a grotesque with tight apertures and a slightly
industrial skeleton — it reads as signage, not as a startup landing page.
JetBrains Mono carries every identifier, quantity, timestamp, and label, so numbers
align in columns and record IDs look like they were typed on the same machine that
printed the docket.

### Hierarchy
- **Display** (700, clamp(2.35rem, 5.2vw, 4.15rem), 0.98, -0.035em): the hero
  claim only. Maximum 15ch per line, balanced.
- **Headline** (600, clamp(1.5rem, 2.6vw, 2rem), 1.1): section openers.
- **Title** (500–600, 15–17px, 1.3): panel titles and record names.
- **Body** (400, 14–15px, 1.72): prose, capped at 68ch (`max-w-measure`).
- **Label** (500, 10px, 0.14em, uppercase, mono): field labels, table headers,
  section markers. 9px is the floor and only for docket metadata.

### Named Rules
**The Mono-For-Facts Rule.** If it is an ID, a quantity, a timestamp, a hash, or a
system name, it is JetBrains Mono. If it is a sentence a human wrote, it is Archivo.

**The Tabular Rule.** Any column of numbers uses `font-variant-numeric: tabular-nums`.
Misaligned digits in a ledger are a defect.

## Layout

The console is a fixed 220px sidebar plus a fluid work area; below 1024px the
sidebar becomes a drawer behind a single menu control, and the work area keeps its
own internal scroll. The public page is a single 1080px column with a 920px
reading measure, 5% side padding on mobile.

Vertical rhythm is 4px-based: 8/12/16/20/24/32/48. Panels use 16–20px internal
padding and 12px gaps between rows. Ledger rows are 1px-ruled, never boxed. Section
breaks are marked by a mono label plus a fading hairline, not by whitespace alone.
Full-bleed backgrounds (`ledger-grid`, `grain`) sit behind content with a radial
mask so they never read as a decorative grid.

## Elevation & Depth

Depth is tonal, not shadowed. Surfaces step from #080a09 (page) to #0d110e (docket)
to #101411 (panel) and are separated by warm 1px hairlines. The only shadows are
two functional ones: a 1px inner top highlight that makes a panel feel like a
machined plate, and a 0/1px/2px ambient drop that keeps a panel off the felt. The
docket's perforated left edge is drawn with a radial-gradient repeat, not a texture
image, and it is the only "physical paper" gesture in the system.

### Shadow Vocabulary
- **Plate** (`inset 0 1px 0 rgba(246,242,231,0.035), 0 1px 2px rgba(0,0,0,0.35)`):
  panels and dockets at rest.
- **Focus Halo** (`0 0 0 3px rgba(210,168,95,0.12)`): focused inputs only.
- **Seal Glow** (`0 0 6px rgba(210,168,95,0.55)`): the active nav tick, the single
  point of brass light in the sidebar.

### Named Rules
**The Hairline Rule.** Separation is a warm 1px line. If you reach for a shadow to
separate two regions, the answer is a rule.

## Shapes

2px radius is the default and the maximum for interactive controls; 3–4px appears
only on the largest containers. Corners are near-square because the artifact is a
form, not a card. Borders are always 1px and always the warm hairline. Nothing is
clipped, nothing is pill-shaped, and no element floats free of a rule.

## Components

### Buttons
- **Shape:** 2px radius, 1px warm border, 12px/500 Archivo label.
- **Primary (solid):** brass #d2a85f ground with #14100a ink, 600 weight; hover to
  #e3c286; used once per view, for the action the screen exists for.
- **Secondary (ghost):** translucent bone at 3% with a 17% border; hover to 7%
  ground and 26% border.
- **Danger:** oxblood at 10% ground and 45% border, text #e3a89f.
- **Hover / Focus:** 160ms color transitions, 140ms `scale(0.975)` on press,
  1px brass outline with 2px offset on `:focus-visible`.
- **Disabled:** 38% opacity, not-allowed cursor, no hover change.

### Chips
- **Style:** transparent ground, 1px warm border, 10px mono, 0.06em tracking, 2px
  radius. A 5px dot carries the state color.
- **State:** the dot plus the label carry status (verdigris / brass / oxblood /
  bone-faint). Chips never fill with color; a filled chip would outrank the action.

### Cards / Containers
- **Corner Style:** 2px.
- **Background:** panel gradient #111613 → #0e120f; quiet panels flat #0d110e.
- **Shadow Strategy:** Plate only (see Elevation).
- **Border:** 1px warm hairline, strong variant on the docket.
- **Internal Padding:** 16–20px, 12px between rows.

### Inputs / Fields
- **Style:** 2px radius, 17% warm border, #080a09 at 72% ground, 13px/1.55.
- **Focus:** brass border at 65% plus the Focus Halo; background deepens to 90%.
- **Error:** oxblood border and a mono message beneath; the field never shakes.

### Navigation
- **Style:** 12px Archivo, bone-muted at rest, bone-bright on hover, 2px radius.
- **Active:** 7% bone ground, brighter text, and a 1px brass tick on the left edge
  with the Seal Glow. The tick is the only navigation ornament.
- **Mobile:** the sidebar becomes a drawer on the drawer easing curve; the trigger
  is a 36px target in the top bar.

### Docket (signature)
The product's output artifact: a bordered sheet with a drawn perforated left edge,
a mono header (investigation ID, timestamp), ruled evidence rows that strike in
sequence, a finding paragraph, the proposed mutation with its signature line, and
a rotated seal that stamps once when the proposal is signed. It is the only place
the system allows a physical gesture, and it is always backed by real data.

## Do's and Don'ts

### Do:
- **Do** use the 4px spacing scale and 1px warm hairlines for all separation.
- **Do** keep brass to the single primary action per view plus focus and the
  active nav tick.
- **Do** set identifiers, quantities, timestamps, and hashes in JetBrains Mono with
  tabular numerals.
- **Do** make content visible by default; animations may only add arrival, never
  gate visibility.
- **Do** pair every state color with a word ("VERIFIED", "REFUSED", "STALE"); color
  alone is never the message.
- **Do** honor `prefers-reduced-motion` by removing arrival transforms entirely.

### Don't:
- **Don't** use gradient hero blobs, glassmorphism, glows, or purple-blue SaaS
  gradients.
- **Don't** use pill radii, floating cards without rules, or drop shadows for
  separation.
- **Don't** animate anything that loops in the operator's peripheral vision; only
  live indicators may pulse, and only while genuinely live.
- **Don't** show a spinner or progress bar that is not backed by a real event.
- **Don't** use oxblood or verdigris decoratively; both are custody states.
- **Don't** exceed 68ch for prose or 15ch per display line.
