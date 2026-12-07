import json
from pathlib import Path

from playwright.sync_api import sync_playwright

url = (Path.cwd() / '.preview.html').as_uri()
report = {}

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={'width': 1440, 'height': 1000})
    page.goto(url)
    page.wait_for_timeout(500)

    js = """() => {
      const cs = (sel) => getComputedStyle(document.querySelector(sel));
      return {
        theme: document.documentElement.dataset.theme,
        bodyBg: cs('body').backgroundColor,
        headerBg: cs('.site-header').backgroundColor,
        headerBlur: cs('.site-header').backdropFilter,
        cardBg: cs('.card').backgroundColor,
        cardRadius: cs('.card').borderRadius,
        cardBorder: cs('.card').borderColor,
        cardShadow: cs('.card').boxShadow,
        inputRadius: cs('input[type=search]').borderRadius,
        pillRadius: cs('.tag').borderRadius,
        h1Font: cs('h1').fontFamily,
        h1Weight: cs('h1').fontWeight,
        h1Spacing: cs('h1').letterSpacing,
        bodyFont: cs('body').fontFamily,
        numericVariant: cs('.numeric').fontVariantNumeric,
        riskLow: cs('.risk-low').getPropertyValue('--risk-color').trim(),
        riskMedium: cs('.risk-medium').getPropertyValue('--risk-color').trim(),
        riskHigh: cs('.risk-high').getPropertyValue('--risk-color').trim(),
        inputFontSize: cs('input[type=search]').fontSize,
        overflowX: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        cardWidths: [...document.querySelectorAll('.card-grid .card')].map(c => Math.round(c.getBoundingClientRect().width)),
      };
    }"""
    report['wide_light'] = page.evaluate(js)
    page.screenshot(path='.preview-light-wide.png', full_page=False)

    page.click('#theme-toggle')
    page.wait_for_timeout(500)
    report['wide_dark'] = page.evaluate(js)
    report['stored'] = page.evaluate("() => localStorage.getItem('pcforge-theme')")
    report['toggle_label'] = page.inner_text('#theme-toggle')
    page.screenshot(path='.preview-dark-wide.png', full_page=False)

    page.reload()
    page.wait_for_timeout(300)
    report['after_reload'] = page.evaluate("() => document.documentElement.dataset.theme")

    mobile = browser.new_page(viewport={'width': 390, 'height': 844}, device_scale_factor=2)
    mobile.goto(url)
    mobile.wait_for_timeout(400)
    report['narrow_light'] = mobile.evaluate(js)
    mobile.screenshot(path='.preview-light-narrow.png', full_page=True)
    mobile.click('#theme-toggle')
    mobile.wait_for_timeout(500)
    report['narrow_dark'] = mobile.evaluate(js)
    mobile.screenshot(path='.preview-dark-narrow.png', full_page=True)

    reduced = browser.new_page(viewport={'width': 1024, 'height': 800}, reduced_motion='reduce')
    reduced.goto(url)
    report['reduced_motion'] = reduced.evaluate(
        "() => ({card: getComputedStyle(document.querySelector('.card')).animationName, button: getComputedStyle(document.querySelector('.button')).transitionDuration})"
    )

    browser.close()

print(json.dumps(report, ensure_ascii=False, indent=2))
