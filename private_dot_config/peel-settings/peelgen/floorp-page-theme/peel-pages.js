/* Peel Page Theme: bridge the live Peel palette to Dark Reader.
 *
 * `chrome/peel-pages.css` defines --peel-page-* only inside the
 * @-moz-document regexp() block that excludes ignored domains and disabled
 * theming. Reading those variables here means this script is a no-op on
 * ignored sites, and palette/ignore-list edits only rewrite CSS.
 */
(function () {
  'use strict';

  if (typeof DarkReader === 'undefined') {
    return;
  }

  var applied = false;

  function css(name) {
    try {
      return getComputedStyle(document.documentElement)
        .getPropertyValue(name)
        .trim();
    } catch (e) {
      return '';
    }
  }

  function apply() {
    if (applied) {
      return true;
    }
    if (css('--peel-page-active') !== '1') {
      return false;
    }
    var bg = css('--peel-page-bg');
    var fg = css('--peel-page-fg');
    var accent = css('--peel-page-accent');
    var border = css('--peel-page-border');
    if (!bg || !fg) {
      return false;
    }

    DarkReader.enable(
      {
        darkSchemeBackgroundColor: bg,
        darkSchemeTextColor: fg,
        selectionColor: accent || 'auto',
        scrollbarColor: border || '',
        styleSystemControls: true
      },
      {
        // Keep site media and CSS background images/gradients untouched.
        ignoreImageAnalysis: ['*']
      }
    );
    applied = true;
    try {
      document.documentElement.setAttribute('data-peel-page-engine', 'on');
    } catch (e) {}
    return true;
  }

  if (apply()) {
    return;
  }

  // The imported userContent stylesheet is normally ready before content
  // scripts run; retry once the document is parsed as a safety net.
  document.addEventListener(
    'DOMContentLoaded',
    function () {
      apply();
    },
    { once: true }
  );
})();
