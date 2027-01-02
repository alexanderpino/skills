# Purpose: application

For people who use it repeatedly, often under time pressure. Style must survive the thousandth use: mood lives in type, colour roles, spacing, motion and wording, seldom in decoration.

## Ask or find out
- Main task, how often, and the situation: one hand, sunlight, gloves, a dark ward, constant interruptions, fatigue.
- **What does a mistake cost?** Misread a time, tap the wrong row, show private data on a lock screen, lose work offline.
- Who does not use it as planned: a shared phone, someone who taps the wrong thing and wants to go back, the start and end of a shift.
- Platforms and existing design system, density, accessibility level, colour modes.
Look for what users themselves say (reviews, professional bodies, field studies): domain rules, codes and abbreviations found there are worth more than any colour. Ask what may be seen by someone looking over a shoulder, and on a lock screen.
- **Who could be harmed by what is shown?** List per screen which personal data it holds, who sees it, and what it gives away indirectly (health, religion, poverty, where someone is). Leave out what the task doesn't need. This often shapes the design more than colour does.

## How professionals proceed
Attributes -> pillars -> 2-3 style tiles -> choice -> tokens in layers (value -> role -> component) -> key screens -> states. Begin with the hardest screen, not with the prettiest.

## Parts
**Concept:** per direction a palette, roles, type, four lines of real text and **one proof**: a small working piece that shows the idea of *this* app.

**Develop:**
- `proof`: at least four working screens at phone width: the main task as a flow of 2-4 screens (`step`), with the hardest data and longest words in it; one where it goes wrong or is empty; and the component that carries the style in all its states. One of them in the other colour mode. With both iOS and Android, make the same screen for each (`platform`): that shows what really differs. Let the main task respond to taps with a few lines of inline script: one page that walks through the flow says more than four stills. Write one small script that puts shared CSS and parts into every page, instead of copying them. Real text, real numbers, real names.
- `roles` for light and dark. Code uses roles, never raw colours. Add your own roles when one element carries the style.
- `text_styles`, `scale`: a small fixed set, with the iOS system style each scales with.
- `components`: button, field, row, card, message at least, with the states default, pressed, focus, disabled, loading, error and empty. Say which one carries the personality; the others stay quiet. The board draws button and field in their states; show the special one in a proof.
- `platform_notes`: what differs between iOS and Android: navigation and back, sheets and pickers, feedback (haptics, snackbar), icons, safe areas, large text, lock screen and notifications. Look these up in the current platform guidelines; each row needs its source, or `inferred`.
- `voice`: with `kind` headline, sentence, button and error; then empty state, confirmation, notification.
- Principles: Density, Hierarchy, Motion (what it explains; the version without motion), Icons, Data (numbers, times, status recognisable without colour).
- `platforms` with ios or android also gives `Theme.swift` and `Theme.kt`: a start for the developer, who must compile and review them.

Follow platform conventions for navigation and gestures. When the requested style conflicts with use (neon on black for eight hours of reading), put it where it is harmless: start screen, empty states, illustration, sound, one accent.

## Writing style
For designers and developers: precise, names and values that can be copied, one line per rule, the reason where someone might be tempted to deviate.

## Check
- Touch targets 44-48 px, focus visible, usable at 200% text size (try it in the proof).
- Take away logo and accent: is the mood still there?
- Longest real word, empty list, no connection, very large number: seen in a proof?
- Would a tired user on a bad day get this right?
