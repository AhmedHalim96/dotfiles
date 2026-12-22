# Peel Page Theme extension

This directory holds the source for the sideloaded `peel-page-theme@peel.local`
XPI that Peel Settings builds into the active Floorp profile.

- `manifest.json` — Manifest V2 content script for `http(s)` pages, all frames.
- `peel-pages.js` — wrapper that reads the `--peel-page-*` variables generated
  in `chrome/peel-pages.css` and enables Dark Reader with the Peel palette.
  Ignored domains and disabled page theming have no variables, so the wrapper
  does nothing there.
- `darkreader.js` — official npm `darkreader` API bundle v4.9.135 (MIT), used
  to dynamically map page styles, inline styles, SVG presentation attributes,
  shadow DOM and iframes. It is vendored locally so the extension never needs
  network access or browser storage.
- `DARKREADER-LICENSE` — upstream MIT licence.

`darkreader.js` carries one small local patch compared with the upstream bundle:
`shouldIgnoreImage()` now produces its `true` result for `ignoreImageAnalysis:
["*"]` even when `selectorText` is empty. Inline `style` background images and
gradients pass through that path, so this preserves them when the wrapper asks
Dark Reader not to analyse images (the same semantics as ignored stylesheet
rules). The upstream version header and licence are unchanged.
