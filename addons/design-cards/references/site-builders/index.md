# Site builders: Hosted CMS Embeds, Single-Page Merges & Squarespace 7.1

Consolidated site-builder playbook covering hosted CMS embed fragments (`hosted-cms-embed`), single-page merges/redirects/SEO (`site-merge-redirects`), and Squarespace 7.1 without Code Injection (`squarespace-7-1`).

---

## Hosted CMS embed playbook

Companion to [C01 web design](../craft/web-design.md) and [Squarespace 7.1](#squarespace-71-without-javascript). Applies when a self-contained product or landing snippet is pasted into a hosted builder Code block (or equivalent embed) that already owns the site header, nav, SEO, and sticky chrome.

Field lessons: [L23](../lessons/index.md#hosted-cms-no-dup-chrome) through [L31](../lessons/index.md#paste-then-reverify), plus [L36](../lessons/index.md#cms-paste-fragment-only) and [L37](../lessons/index.md#cms-paste-no-html-comments). Sticky header offset lives on **L23**.

### Body only (no duplicate chrome)
1. Paste product body only (hero → product footer). Drop in-page topbar, nav, and skip that duplicate the host.
2. Keep a separate **preview** document with full chrome for local review.
3. Mark the paste root with an embed class (for example `*-embed`) so sticky and reset rules apply only to the paste kit.
4. Skip links: visually hidden until `:focus`; never consume layout when unfocused.

### Fragment only (no document shell)
Paste a body fragment, never a full HTML document. Do not emit `<!doctype`, `<html`, `<head>`, or `<body>`. Put `dir`/`lang` on the embed wrapper and scope CSS to that wrapper — never bare `html`/`body`/`:root`. No HTML comments (`<!--`) in paste ([L36](../lessons/index.md#cms-paste-fragment-only), [L37](../lessons/index.md#cms-paste-no-html-comments)). After publish, header logo and nav must stay within **≤1px** of homepage `/`.

### Sticky site header offset
The first section of a pasted/embedded block must clear the host sticky header. Set `--header-height` (or the host's documented equivalent) on the embed root and apply `scroll-margin-top` / first-section padding from that variable. Do not hard-code a pixel pad that ignores the live sticky height. Owned by [L23](../lessons/index.md#hosted-cms-no-dup-chrome).

### Assets: resolve or inline
Code-block relative paths resolve against the **site origin**, not the designer folder. A `../assets/…` mark becomes a 404 blank tile.
1. Scan the paste for relative `src`/`href` to local assets → fail the build.
2. Probe the live origin `Content-Security-Policy` `img-src` before choosing an inline strategy.
3. If `data:` is allowed, inline small brand marks; otherwise absolute `https://` URLs that return 200 only.
4. Gate: every identity mark `img.complete && naturalWidth > 0` at 390 and 1440.

### Head: CMS owns meta
Do not emit `<meta property="og:*">`, `twitter:*`, or document `<html lang>` inside Code-block paste. Configure title (`%p | %s` or builder equivalent), description, and social image in the CMS SEO panel. Duplicate paste meta produces double titles and fighting tags. If the plan cannot override an http social image, record UNFIXABLE and stop — do not "fix" it in paste.

### Layout: full width + gutter parity
Fluid Engine / builder sections that hold the product Code block must span the content grid. Fail when the code-container width ratio vs the page content column is below **0.92** at 1440 and 390. On phone, embed inset must stay within **±4px** of the hero gutter; FE grid inset + nested `padding-inline` must not stack into the ~72–80px double-pad band. Details: [L27](../lessons/index.md#full-width-embed).

### Hostile CSS and identity tile
Before SIGN, inject hostile global CSS (heading colour/font hijack, `img{width:100%}`, visible skip spoiler). Headings on dark surfaces must still compute near-white (relative luminance ≥ 0.85). Identity mark sits in a light squircle / soft-superellipse tile with the dark mark inset; lock tile and img boxes with `!important` against hostile sizing. Accent colour only on pill/CTA chrome — never on dark-surface headings/body. See [L26](../lessons/index.md#hostile-cms-resets).

### Paste then re-verify
Always paste from the **build artifact** full file. After Save, run the headless live matrix on the **public** URL at **360/390/430/1440** ([L28](../lessons/index.md#live-verify-cms-embed), [L31](../lessons/index.md#paste-then-reverify)). Nested code-container count must stay 0; header logo/nav delta vs `/` ≤1px (L36). Editor success toasts are untrusted.

### Checks
| Check | Command / idea |
| --- | --- |
| No paste OG/Twitter meta | `design_qc.py cmsmeta <paste.html>` |
| No paste robots noindex/nofollow (L34) | `design_qc.py cmsmeta <paste.html>` |
| Live product URL not noindex | `design_qc.py liveseo <https-url>` |
| Fragment only + no HTML comments (L36/L37) | `design_qc.py cmsmeta <paste.html>` |
| Header logo/nav Δ≤1px vs `/` @360/390/430/1440 (L36) | `design_qc.py livecms <url>` / `cmsheader` on `header_measure` |
| No relative local assets | `design_qc.py cmsassets <paste.html>` |
| Sticky header tokens present | `design_qc.py cmssticky <paste.html\|.css>` |
| Full-width + gutter | `design_qc.py cmswidth --code W --column C [--hero-gutter H --embed-gutter E] [--outer-pad/--inner-pad]` |
| Hostile heading + tile | `design_qc.py hostilecms …` |
| Duration band (sibling Watch) | `design_qc.py cmsduration --dur …` |
| Live matrix receipt | `design_qc.py livecms <report.json>` |

### Scripts
- Python gates (loaded by `design_qc.py`): [`hosted_cms_gates.py`](../../../design-qc/scripts/hosted_cms_gates.py)
- Live header measure (Selenium): [`hosted_cms_live.py`](../../../design-qc/scripts/hosted_cms_live.py)
- Hostile CSS fixture: [`hostile_cms_css.py`](../../../design-qc/scripts/hostile_cms_css.py)

---

## Single-page merge, redirects and SEO

Builder-neutral; examples fit hosted builders such as [Squarespace 7.1](#squarespace-71-without-javascript). Layout craft: [C01 web design](../craft/web-design.md).

### Merge
1. Inventory what is unique on the page being folded (stats, one note) and move only that; everything else is a duplicate.
2. Veto thin sections: if a moved section restates others, reads thin or leaves empty bands, drop it and point the nav at an existing section that answers the question.
3. Anchors: `id` on the section wrapper plus `scroll-margin-top` equal to the sticky header height (desktop and mobile values). After the jump the target top sits at or below the header bottom.
4. The mobile menu closes on an anchor tap: menu hidden, same-document scroll, no reload. Add a fix only if the test fails.
5. Self-links: grep every CTA and link for the old page URL and for anchors in the same section. Remove or retarget them (to the primary CTA); a section never links to itself. Re-check the hero CTA.
6. Disable, don't delete, the old page (unlink, then disable), then add the 301. Write the rollback in the apply notes.

### Redirects and SEO
- A 301 redirect needs an absolute https target (Squarespace URL Mappings example: `/old -> https://www.example.com/ 301`); a relative or bare target can land on http. Verify with `curl -sI`: status and the `location` scheme.
- Page title format "Page | Site" (Squarespace example: `%p | %s`) with a keyword-first home title; descriptions use verified figures only. Re-scrape Open Graph and resubmit the sitemap after changes.

### Verify
- [ ] `design_qc.py liveseo <https-url>` after redirects/merges ([W16](../web-craft/seo-basics.md)).
- [ ] Resubmit sitemap in Search Console / Bing Webmaster.

---

## Squarespace 7.1 without JavaScript

Companion to [C01 web design](../craft/web-design.md). Applies when the plan locks Code Injection, so only Custom CSS and Code blocks are available.

### Custom CSS (LESS 1.3.3)
- Lesson gate: [L33](../lessons/index.md#less-css-grid-calc) (`lessgrid`). The minifier breaks `clamp()`, `calc()` arithmetic and the `a / b` grid shorthand. Use fixed sizes per breakpoint and longhand grid properties; escape calc as `~"calc(...)"` or split a padding sum across two elements.
- A local `lessc` parses differently (it rewrites `1fr` to `1 fr`; live keeps `1fr`). Verify by injecting the source CSS over the live page, not the locally compiled output.
- `@property` is rejected; put it in the Code block's `<style>`.
- Grid tracks in %: 3 across 32% with 2% gaps, 2 across 49%, 1 column 100%, so no compiler can mangle `1fr`. A collapse seen only in a locally compiled test is not a live bug: re-check with the source CSS injected and the live CSS removed (NOINJ) before fixing it.
- Patch-on-top build: ship `custom-vN.css` = previous full CSS plus `vN-patch.css`, keep a patch-only file for append, compile the full file with LESS 1.3.3 and confirm no `__TOKEN__` placeholders remain.

### Selectors and sections
- New Code blocks render as `.sqs-block-website-component`, not `.sqs-block-code`; selectors match both.
- Fluid Engine sections saved at "Section height: Medium" add viewport-scaled padding. For code-only sections zero `padding` and `min-height`, keyed with `:has(.snippet-class)`.
- An empty `data-section-theme` lets the default colours leak in. Force the palette with `section:has(.snippet)`, not the theme attribute or section ID.

### Navigation, menu and footer
- Fix nav order in the editor (Pages > Main Navigation), never with CSS `order`, so keyboard and screen-reader order stay correct. An RTL desktop nav needs `margin-inline-start`; the built-in `margin-left` lands on the wrong side.
- Mobile menu overlay (`.header-menu`, `.header-menu-cta`): CTA inset 24 px, full width, at least 44 px tall; brand-weight links; list top-aligned.
- Mobile footer: at least 32 px padding between it and a dark CTA band, icons and lines centred, bottom padding plus `env(safe-area-inset-bottom)`.

### Media and preview
- Video without JS: an iframe `srcdoc` facade (`youtube-nocookie`, autoplay only after the click, `loading=lazy`, 0 requests before the click). No muted loop next to an animated hero: one motion focus per viewport.
- Facade box: `aspect-ratio: 16/9` plus a `padding-top: 56.25%` fallback wrapper; verify a 1.778 ratio at every width and no horizontal scroll.
- The editor's "iframe embeds are a premium feature" warning can still reach logged-out visitors. Verify with `curl` of the public page (srcdoc markup present, no upgrade notice), not the editor view.
- Headless Chrome does not prove autoplay. Report it unverified and ask for one real-device tap.
- Probe the live origin `Content-Security-Policy` `img-src` before inlining. If `data:` is allowed, small brand marks may be `data:` URIs; otherwise absolute `https://` only. In local previews, when `data:` is blocked, serve assets through an intercepted same-origin URL. See [Hosted CMS embed playbook](#hosted-cms-embed-playbook) Assets and [L24](../lessons/index.md#hosted-cms-assets).
- Motion rules: [D08](../motion-principles.md). RTL text: [D05](../typography-layout.md).

### Source vs rendered, plan limits
- Paste source, never rendered DOM. Copies from the live page carry `.sqs-code-container` and `<style class="transform-vars">`; re-pasting nests one wrapper per pass. Keep paste source apart from rendered copies (e.g. `.rendered.html`). After apply, `.sqs-code-container .sqs-code-container` count must be 0.
- After every GUI paste from the **build artifact**, run the headless livecms matrix on the public URL at 390 and 1440 ([L28](../lessons/index.md#live-verify-cms-embed), [L31](../lessons/index.md#paste-then-reverify)). Editor toasts are untrusted.
- Product/landing embeds under existing site chrome: follow [Hosted CMS embed playbook](#hosted-cms-embed-playbook). Sticky header offset for the first paste section is [L23](../lessons/index.md#hosted-cms-no-dup-chrome).
- Read the plan and the site-language list before planning SEO work. The Personal plan has no Code Injection (needs Core+); JSON-LD still works via a Code block (verified live). The http `og:image`/`twitter:image` emitted for static1 URLs cannot be overridden. A missing site language keeps `<html lang>` fixed; set language per block ([D05](../typography-layout.md)). Drop impossible items early.

### Recovery from live
Rebuild lost source from the served Custom CSS URL (in the page HTML) and each Code block's HTML (`.sqs-block-content` holding your snippet classes), plus a README of what is live. Diff it against the last build to catch drift. Page merges and redirects: [Single-page merge, redirects and SEO](#single-page-merge-redirects-and-seo).
