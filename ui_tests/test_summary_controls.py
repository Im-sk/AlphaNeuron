import asyncio
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp_client import CDPBrowser, OUT_DIR

async def main():
    b = CDPBrowser(port=9231)
    await b.start()
    report = {}
    try:
        await b.inject_auth()
        await b.set_viewport(1440, 900, mobile=False)
        b.clear_errors()
        await b.goto("/", wait_s=3.5)

        # 1. Test After results filter pills (Upgrades, Downgrades, Risk/Phase) + search
        await b.click_by_text("After results", selector="button, [role='tab']")
        await asyncio.sleep(0.7)
        after_pills = {}
        for pill in ["Upgrades", "Downgrades", "Risk/Phase", "All"]:
            r = await b.click_by_text(pill, selector="button")
            await asyncio.sleep(0.3)
            cnt = await b.eval("return Array.from(document.querySelectorAll('button')).filter(b => (b.innerText || '').includes('Financials')).length;")
            after_pills[pill] = {"clicked": r.get("ok"), "matchedText": r.get("text"), "cardsShown": cnt}
        # Test search input filtering
        inp = await b.eval("""
            const el = Array.from(document.querySelectorAll('input')).find(i => (i.placeholder || '').toLowerCase().includes('ticker') && i.getBoundingClientRect().width > 0);
            if (!el) return null;
            el.scrollIntoView({ block: 'center' });
            const r = el.getBoundingClientRect();
            return { x: r.left + r.width/2, y: r.top + r.height/2 };
        """)
        if inp:
            await b.click_point(inp["x"], inp["y"])
            await b.send("Input.insertText", {"text": "VINCOFE"})
            await asyncio.sleep(0.5)
            after_pills["search_VINCOFE_cards"] = await b.eval("return Array.from(document.querySelectorAll('button')).filter(b => (b.innerText || '').includes('Financials')).length;")
        report["after_results_pills"] = after_pills

        # 2. Scroll to top and test AlertsBell (visible button only)
        await b.eval("window.scrollTo(0, 0);")
        await asyncio.sleep(0.3)
        bell = await b.eval("""
            const btns = Array.from(document.querySelectorAll('button')).filter(b => {
                const r = b.getBoundingClientRect();
                const al = (b.getAttribute('aria-label') || b.title || '').toLowerCase();
                return r.width > 0 && r.height > 0 && (al.includes('alert') || al.includes('bell'));
            });
            if (!btns.length) return { found: false };
            const el = btns[0];
            const r = el.getBoundingClientRect();
            const badge = el.querySelector('span');
            return {
                found: true,
                ariaLabel: el.getAttribute('aria-label'),
                x: r.left + r.width/2,
                y: r.top + r.height/2,
                badgeText: badge ? badge.innerText : null,
                badgeClass: badge ? badge.className : null,
                badgeBg: badge ? getComputedStyle(badge).backgroundColor : null,
            };
        """)
        if bell.get("found"):
            await b.click_point(bell["x"], bell["y"])
            await asyncio.sleep(0.7)
            await b.screenshot("05_summary_alerts_bell_desktop")
            bell["dropdown"] = await b.eval("""
                const pops = Array.from(document.querySelectorAll('div')).filter(d => {
                    const r = d.getBoundingClientRect();
                    const s = getComputedStyle(d);
                    return r.width > 240 && r.width < 520 && r.height > 80 && (s.position === 'fixed' || s.position === 'absolute') && (d.innerText || '').toLowerCase().includes('alert');
                });
                const pop = pops.sort((a,b) => b.getBoundingClientRect().height - a.getBoundingClientRect().height)[0];
                if (!pop) return { open: false };
                const r = pop.getBoundingClientRect();
                const markAll = Array.from(pop.querySelectorAll('button')).find(b => (b.innerText || '').toLowerCase().includes('mark all'));
                return {
                    open: true,
                    rect: { left: Math.round(r.left), top: Math.round(r.top), right: Math.round(r.right), bottom: Math.round(r.bottom), width: Math.round(r.width) },
                    inViewport: r.left >= 0 && r.right <= window.innerWidth && r.top >= 0 && r.bottom <= window.innerHeight,
                    markAllVisible: !!markAll,
                    markAllText: markAll ? markAll.innerText.trim() : null,
                    textSample: (pop.innerText || '').slice(0, 260)
                };
            """)
            # Close AlertsBell
            await b.click_point(bell["x"], bell["y"])
            await asyncio.sleep(0.4)
        report["alerts_bell_desktop"] = bell

        # 3. Test Desktop ProfileMenu (visible button only)
        pm = await b.eval("""
            const btns = Array.from(document.querySelectorAll('button')).filter(b => {
                const r = b.getBoundingClientRect();
                const al = (b.getAttribute('aria-label') || '').toLowerCase();
                return r.width > 0 && r.height > 0 && al.includes('profile');
            });
            if (!btns.length) return { found: false };
            const el = btns[0];
            const r = el.getBoundingClientRect();
            return { found: true, ariaLabel: el.getAttribute('aria-label'), x: r.left + r.width/2, y: r.top + r.height/2 };
        """)
        pm_res = {"button": pm}
        if pm.get("found"):
            await b.click_point(pm["x"], pm["y"])
            await asyncio.sleep(0.5)
            await b.screenshot("06_summary_profile_menu_desktop")

            # Liquid Glass slider updates CSS vars
            pm_res["liquid_glass_slider"] = await b.eval("""
                const slider = Array.from(document.querySelectorAll('input[type="range"]')).find(s => s.getBoundingClientRect().width > 0);
                if (!slider) return { found: false };
                const getVars = () => {
                    const cs = getComputedStyle(document.documentElement);
                    return {
                        blur: cs.getPropertyValue('--glass-blur').trim(),
                        opacity: cs.getPropertyValue('--glass-opacity').trim(),
                        intensity: cs.getPropertyValue('--glass-intensity').trim(),
                        inlineCss: document.documentElement.style.cssText.slice(0, 300)
                    };
                };
                const before = getVars();
                const oldVal = slider.value;
                const newVal = String(oldVal === '80' ? 40 : 80);
                const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                setter.call(slider, newVal);
                slider.dispatchEvent(new Event('input', { bubbles: true }));
                slider.dispatchEvent(new Event('change', { bubbles: true }));
                const after = getVars();
                // Restore
                setter.call(slider, oldVal);
                slider.dispatchEvent(new Event('input', { bubbles: true }));
                slider.dispatchEvent(new Event('change', { bubbles: true }));
                return { found: true, oldVal, newVal, before, after, changed: JSON.stringify(before) !== JSON.stringify(after) };
            """)

            # Test Light | Dark | Auto via real clicks
            themes = {}
            for m in ["Dark", "Auto", "Light"]:
                cr = await b.click_by_text(m, selector="button", exact=True)
                await asyncio.sleep(0.45)
                if m == "Dark":
                    await b.screenshot("08b_summary_desktop_real_dark_button")
                state = await b.eval("""
                    return {
                        hasDarkClass: document.documentElement.classList.contains('dark'),
                        dataTheme: document.documentElement.getAttribute('data-theme'),
                        lsKeys: Object.keys(localStorage).filter(k => k.toLowerCase().includes('theme'))
                    };
                """)
                themes[m] = {"clicked": cr.get("ok"), **state}
            pm_res["theme_buttons"] = themes

            # Test AccountSwitcher opens above ProfileMenu
            acct_btn = await b.eval("""
                const btn = Array.from(document.querySelectorAll('button')).find(b => b.getBoundingClientRect().width > 0 && (b.innerText || '').includes('Account:'));
                if (!btn) return { found: false };
                const r = btn.getBoundingClientRect();
                return { found: true, text: btn.innerText.trim(), x: r.left + r.width/2, y: r.top + r.height/2 };
            """)
            pm_res["account_switcher_btn"] = acct_btn
            if acct_btn.get("found"):
                await b.click_point(acct_btn["x"], acct_btn["y"])
                await asyncio.sleep(0.5)
                await b.screenshot("07_summary_account_switcher_above_profile")
                pm_res["account_switcher_layering"] = await b.eval("""
                    const pmEl = Array.from(document.querySelectorAll('div')).find(d => (d.innerText || '').includes('Control Center') && getComputedStyle(d).position === 'fixed');
                    const pmZ = pmEl ? parseInt(getComputedStyle(pmEl).zIndex || '0', 10) : null;
                    const popups = Array.from(document.querySelectorAll('[role="dialog"], [role="listbox"], div')).filter(d => {
                        const s = getComputedStyle(d);
                        const z = parseInt(s.zIndex || '0', 10);
                        return (s.position === 'fixed' || s.position === 'absolute') && z > (pmZ || 0) && d.getBoundingClientRect().width > 120;
                    }).map(d => ({ z: parseInt(getComputedStyle(d).zIndex || '0', 10), text: (d.innerText || '').slice(0, 80) }));
                    return { pmZ, higherPopups: popups.slice(0, 4) };
                """)
                # Close AccountSwitcher by clicking Account btn again
                await b.click_point(acct_btn["x"], acct_btn["y"])
                await asyncio.sleep(0.3)

            # Test clicking Kite closes ProfileMenu
            kite_r = await b.click_by_text("Kite", selector="button, a", exact=True)
            await asyncio.sleep(0.5)
            pm_still_open = await b.eval("return !!Array.from(document.querySelectorAll('div')).find(d => (d.innerText || '').includes('Control Center') && d.getBoundingClientRect().width > 0);")
            pm_res["kite_closes_profile_menu"] = {"clicked": kite_r.get("ok"), "profileMenuStillOpen": pm_still_open}
        report["profile_menu_desktop"] = pm_res
        report["errors"] = b.get_errors()
    finally:
        await b.close()

    (OUT_DIR / "report_summary_controls.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))

if __name__ == "__main__":
    asyncio.run(main())
