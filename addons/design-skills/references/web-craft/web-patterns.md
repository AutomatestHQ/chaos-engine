# Web-craft patterns: motion, diagrams, proof, pricing & OG (W03, W05, W11–W14)

Consolidated web-craft pattern cards. Load the matching D-card or craft card first.

## W03 Web motion with GSAP

### Use when
A page needs scroll-driven or sequenced motion. Timing and easing come from [D08 motion principles](../motion-principles.md); this card covers the library.

### Rules
1. For ScrollTrigger, follow the official `gsap-scrolltrigger` skill: animate the children of a pinned element, not the element itself; remove `markers` before shipping; call `ScrollTrigger.refresh()` after layout changes.
2. Reduced motion is mandatory. Wrap setup in `gsap.matchMedia()` with a `(prefers-reduced-motion: reduce)` branch that skips movement, so reverting is automatic.
3. Durations and eases come from D08 and the [W02 motion tokens](motion-tokens.md), not from per-call constants.
4. Link the official skills by pin; never copy them in.

### Verify
- [ ] With reduced motion emulated, no ScrollTrigger animation moves anything.
- [ ] A production build has no `markers: true`.
- [ ] Every duration and ease traces back to a token or a D08 value.

### Sources
- [greensock/gsap-skills](https://github.com/greensock/gsap-skills) @aed9cfd, MIT: `gsap-scrolltrigger` and `gsap-core` (`gsap.matchMedia()`).

---

## W05 Diagram design

### Use when
A diagram is drawn for any surface. It extends the diagram rule in [image-graphics](../image-graphics.md).

### Rules
1. A table would do? Then don't draw: use the table.
2. Each node is one distinct idea; merge nodes that always co-travel.
3. Every edge carries information (a verb, a quantity, a direction); an edge that says nothing is removed.
4. Accent at most 2 focal elements; everything else is neutral.
5. Orthogonal edges with r8 rounded elbows; parallel edges stay >= 12px apart; several edges into one node fan out along its side.
6. Labels are <= 14 characters, with a 6-10px mask gap where a label crosses a line.
7. Complexity budget: more than 9 nodes, split into one overview plus detail views.
8. Removal pass: delete each element in turn; keep it only if meaning is lost.
9. SVG output has `role="img"` plus `<title>` and `<desc>`.
10. **Zero-CLS dual-theme SVG pairs:** Avoid client-hydrated theme-swapping image components (e.g. `@theme/ThemedImage`, `CLS = 0.060`) on hero/architecture diagrams. Render paired static light/dark `<img>` elements with explicit `width`, `height`, and `aspect-ratio`, toggled purely via CSS (`html[data-theme='dark'] .onlyLight { display: none }`, `html:not([data-theme='dark']) .onlyDark { display: none }`, `CLS = 0.000`), backed by `< 3,072 B` pre-hydration `@media (prefers-color-scheme: dark)` `:root:not([data-theme='light'])` CSS token fallbacks.
11. RTL: the flow direction mirrors (start at the inline-start side).
12. **Static 2:1 exploded axonometric diagrams:** Prefer static layered 2:1 axonometric paired light/dark SVGs (`width`/`height`/`viewBox` explicit, `CLS = 0.000`, `prefers-reduced-motion` static) over heavy runtime WebGL canvases when depicting system stacks.

### Verify
- [ ] The node list has no co-travelling pair; every edge has a label or a stated meaning.
- [ ] At most 2 accent-coloured elements.
- [ ] `design_qc.py svga11y <svg>` passes (`role="img"`, `<title>`, `<desc>`).
- [ ] The RTL version flows from the right.

### Sources
- Adapted with attribution from [diagram-design](https://github.com/cathrynlavery/diagram-design) @0b9b10c by Cathryn Lavery, MIT. Nothing is vendored.

---

## W11 three.js post-processing (inspiration)

### Use when
A three.js scene uses an EffectComposer. Inspiration only; check the current three.js docs before relying on an API name.

### Rules
1. On resize, call `renderer.setSize` and also `composer.setSize`, and update the camera aspect.
2. Bloom output is glow only: add it to the scene pass, don't replace the scene with it.
3. Respect reduced motion: stop camera drift and auto-rotation.

### Verify
- [ ] Resize the window: no stretched or blurry canvas.
- [ ] Bloom off and on: the base scene is unchanged underneath.

### Sources
- [cloudai-x/threejs-skills threejs-postprocessing](https://github.com/cloudai-x/threejs-skills/tree/0e181866f095b5f06d005133876e926515390d95) @ `0e181866f095b5f06d005133876e926515390d95` (MIT, inspiration).

---

## W12 Social proof

### Use when
Proof (quotes, logos, metrics, case studies) goes on a web page, deck, still or video. Gallery examples are for pattern study only: reference is not a template ([W01](anti-generic-lint.md)).

### Rules
1. **Proof at decision points:** signup, plans and checkout, not only the home page; logos beside the plan cards, reviews beside signup.
2. **Credibility ladder:** face + name + role + company + logo + metric beats a quote alone; drop low-detail carousels. Bold the strongest sentence as the testimonial headline.
3. **Wall of impact:** metric-led micro case studies, each linking to the full story; group metrics by benefit.
4. **Wall of love** over about 9 quotes is filterable by audience or role.
5. **Menu proof:** one customer story slot in a mega menu.
6. **Authority vs impact:** size metrics (countries, learners, years) and outcome metrics (hours saved, pass rate) do different jobs; label which.
7. **Certifications and awards** site-wide in the footer.
8. **Video:** testimonial mashup of 3-6 one-line reactions, key phrase on screen per speaker, music bed; remote format = question title card, answer on camera, key point as text; first-reaction clips split stimulus | face.
9. **Long video:** case-study arc challenge → solution → measurable result, screen recordings as b-roll only; a person-portrait variant mentions the product once.
10. **Slides and stills:** logo wall, impact-metric grid, one-quote-one-face; milestone posts = one number, one line, brand frame; proof screenshots unedited in one template, one per image, personal data blurred; carousel case study = one beat per slide (problem, fix, metric, quote).
11. **Consent and truth:** real quotes only, with permission; never invent a metric.

### Verify
- [ ] Each quote has name, role and permission on file; metrics have a source.
- [ ] Proof appears next to the plans and the signup form.
- [ ] Personal data blurred in screenshots.

### Sources
- socialproofexamples.com editorial notes (cite only, no licence; studied 2026-10-24). No screenshots or text copied.

---

## W13 Navigation and pricing layout

### Use when
A site's navigation or its plans page is designed. Our cards and content never state amounts; the page owner supplies them.

### Rules
1. **Pick the nav by IA depth:** static or sticky, dropdown or flyout, mega menu, sidebar, search bar, announcement bar, full-screen, breadcrumbs, progress bar, tabs. An announcement bar carries one time-bound message.
2. **Plans page parts:** tier cards, monthly or annual switch, a short per-tier feature list and a full comparison table, feature checkmarks, an optional usage calculator, and a custom or enterprise option with contact.
3. **Order:** cards first, comparison table below; one highlighted tier.
4. **Proof beside plans** ([W12](#w12-social-proof)).

### Verify
- [ ] The nav type is named and matches the depth of the site map.
- [ ] One highlighted tier; the comparison table sits below the cards.
- [ ] No amounts typed into templates, skills or tests.

### Sources
- navbar.gallery and pricingpages.design taxonomies (cite only, screenshots are their owners'; studied 2026-10-24).

---

## W14 OG image

### Use when
Any page ships, or a link preview looks wrong.

### Rules
1. **Every page has its own OG image, 1200×630.**
2. **One headline of 6 words or fewer,** a brand mark, and high contrast (AA, 4.5:1 or more).
3. **Legible at feed size** (about 600 px wide): headline text at least 2.6% of the short side at full size; aim far bigger.
4. **Dynamic OGs** per course or post from one template; animated OGs only where the platform supports them.
5. Arabic headlines follow [L07](../lessons/index.md#arabic-rtl-type-mirroring).

### Verify
- [ ] `design_qc.py ogimage og.png --spec og.json` (exists, 1200×630, word count, size, contrast, brand mark)
- [ ] Preview checked at 600 px wide.

### Sources
- ogimage.gallery categories (cite only, studied 2026-10-24).
