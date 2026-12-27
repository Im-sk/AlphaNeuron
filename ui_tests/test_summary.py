import asyncio
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp_client import CDPBrowser, OUT_DIR

async def main():
    b = CDPBrowser(port=9230)
    await b.start()
    report = {}
    try:
        await b.inject_auth()
        await b.set_viewport(1440, 900, mobile=False)
        await b.set_theme("light")
        b.clear_errors()
        await b.goto("/", wait_s=3.5)

        report["desktop_light_audit"] = await b.layout_audit()
        report["desktop_light_errors"] = b.get_errors()
        await b.screenshot("01_summary_desktop_light")

        # Inspect Updates card tabs & filter pills
        updates_info = {}
        # Check initial Updates card text
        updates_info["initial_buttons"] = await b.eval("""
            const heading = Array.from(document.querySelectorAll('h2, h3, div, span')).find(el => (el.innerText || '').trim() === 'Updates');
            const card = heading ? heading.closest('section, div[class*="rounded"], div[class*="card"]') || heading.parentElement.parentElement : null;
            if (!card) return { found: false };
            const btns = Array.from(card.querySelectorAll('button')).map(b => (b.innerText || '').trim().replace(/\\s+/g, ' ')).filter(Boolean);
            return { found: true, buttons: btns.slice(0, 30) };
        """)

        # Test Alerts tab and filter pills
        alerts_res = {}
        r = await b.click_by_text("Alerts", selector="button, [role='tab']")
        await asyncio.sleep(0.5)
        alerts_res["click_alerts"] = r
        for pill in ["high", "warn"]:
            pr = await b.click_by_text(pill, selector="button")
            await asyncio.sleep(0.3)
            alerts_res[f"pill_{pill}"] = pr
        # Reset pill if needed by clicking All
        await b.click_by_text("All", selector="button")
        await asyncio.sleep(0.3)
        updates_info["alerts"] = alerts_res

        # Test Since <date> tab and filter pills
        since_res = {}
        r_since = await b.click_by_text("Since ", selector="button, [role='tab']")
        await asyncio.sleep(0.6)
        since_res["click_since"] = r_since
        since_res["pills_visible"] = await b.eval("""
            const heading = Array.from(document.querySelectorAll('h2, h3, div, span')).find(el => (el.innerText || '').trim() === 'Updates');
            const card = heading ? heading.closest('section, div[class*="rounded"], div[class*="card"]') || heading.parentElement.parentElement : null;
            return card ? Array.from(card.querySelectorAll('button')).map(b => (b.innerText || '').trim().replace(/\\s+/g, ' ')).filter(Boolean) : [];
        """)
        for pill in ["Gainers", "Losers", "Upgrades", "Downgrades", "Risk/Phase"]:
            pr = await b.click_by_text(pill, selector="button")
            await asyncio.sleep(0.25)
            since_res[f"pill_{pill}"] = pr
        await b.screenshot("02_summary_updates_since")
        updates_info["since"] = since_res

        # Test After results tab, search input, and Financials -> StockDeepDiveModal
        after_res = {}
        r_after = await b.click_by_text("After results", selector="button, [role='tab']")
        await asyncio.sleep(0.8)
        after_res["click_after_results"] = r_after
        await b.screenshot("03_summary_updates_after_results")

        # Type a ticker into After results search
        search_res = await b.eval("""
            const inputs = Array.from(document.querySelectorAll('input[type="text"], input[type="search"], input:not([type])')).filter(el => {
                const r = el.getBoundingClientRect();
                return r.width > 0 && r.height > 0;
            });
            const inp = inputs.find(i => (i.placeholder || '').toLowerCase().includes('search') || (i.placeholder || '').toLowerCase().includes('symbol') || (i.placeholder || '').toLowerCase().includes('ticker') || (i.placeholder || '').toLowerCase().includes('filter')) || inputs[inputs.length - 1];
            if (!inp) return { found: false, count: inputs.length };
            inp.scrollIntoView({ block: 'center' });
            const r = inp.getBoundingClientRect();
            return { found: true, placeholder: inp.placeholder, x: r.left + r.width/2, y: r.top + r.height/2 };
        """)
        after_res["search_input"] = search_res
        if search_res.get("found"):
            # First get one ticker symbol visible in After results cards
            sample_ticker = await b.eval("""
                const btns = Array.from(document.querySelectorAll('button')).filter(b => (b.innerText || '').includes('Financials'));
                if (!btns.length) return null;
                const card = btns[0].closest('div[class*="rounded"], li, article') || btns[0].parentElement.parentElement;
                return card ? (card.innerText || '').trim().split(/\\s+/)[0] : null;
            """)
            after_res["sample_ticker"] = sample_ticker
            query = sample_ticker or "ACUTAAS"
            await b.click_point(search_res["x"], search_res["y"])
            await b.send("Input.insertText", {"text": query})
            await asyncio.sleep(0.5)
            after_res["after_typing_cards"] = await b.eval("""
                Array.from(document.querySelectorAll('button')).filter(b => (b.innerText || '').includes('Financials')).length
            """)
            # Clear input using React-compatible native setter or backspace
            await b.eval("""
                const inp = document.activeElement;
                if (inp && inp.tagName === 'INPUT') {
                    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                    setter.call(inp, '');
                    inp.dispatchEvent(new Event('input', { bubbles: true }));
                }
            """)
            await asyncio.sleep(0.4)

        # Click Financials ↗ on an After results card
        fin_click = await b.click_by_text("Financials", selector="button")
        await asyncio.sleep(1.5)
        after_res["click_financials"] = fin_click
        modal_state = await b.eval("""
            const dialog = document.querySelector('[role="dialog"]') || Array.from(document.querySelectorAll('div')).find(d => getComputedStyle(d).position === 'fixed' && d.getBoundingClientRect().width > 500 && d.getBoundingClientRect().height > 400);
            if (!dialog) return { open: false };
            const tabs = Array.from(dialog.querySelectorAll('button, [role="tab"]')).map(el => ({
                text: (el.innerText || '').trim().replace(/\\s+/g, ' '),
                ariaSelected: el.getAttribute('aria-selected'),
                cls: (el.className || '').toString().slice(0, 100)
            })).filter(x => ['Overview', 'Financials', 'Shareholding', 'Signals & Peers'].some(k => x.text.includes(k)));
            return {
                open: true,
                textSample: (dialog.innerText || '').slice(0, 300),
                tabs
            };
        """)
        after_res["modal_state"] = modal_state
        await b.screenshot("04_summary_after_results_financials_modal")
        # Close modal (Escape or close button)
        await b.send("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape"})
        await b.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Escape", "code": "Escape"})
        await asyncio.sleep(0.4)
        updates_info["after_results"] = after_res
        report["updates_card"] = updates_info

        # Test AlertsBell
        bell_info = await b.eval("""
            const btns = Array.from(document.querySelectorAll('button')).filter(b => {
                const al = (b.getAttribute('aria-label') || b.title || '').toLowerCase();
                return al.includes('alert') || al.includes('notif') || al.includes('bell');
            });
            if (!btns.length) return { found: false };
            const b = btns[0];
            const r = b.getBoundingClientRect();
            const badge = b.querySelector('span');
            return {
                found: true,
                ariaLabel: b.getAttribute('aria-label'),
                x: r.left + r.width/2,
                y: r.top + r.height/2,
                badgeText: badge ? badge.innerText : null,
                badgeBg: badge ? getComputedStyle(badge).backgroundColor : null,
                badgeClass: badge ? badge.className : null
            };
        """)
        if bell_info.get("found"):
            await b.click_point(bell_info["x"], bell_info["y"])
            await asyncio.sleep(0.6)
            bell_info["dropdown"] = await b.eval("""
                const pop = Array.from(document.querySelectorAll('div')).find(d => {
                    const txt = d.innerText || '';
                    const r = d.getBoundingClientRect();
                    return r.width > 220 && r.width < 550 && r.height > 100 && (txt.includes('Mark all') || txt.includes('Portfolio Alerts') || txt.includes('Alerts'));
                });
                if (!pop) return { open: false };
                const r = pop.getBoundingClientRect();
                const markAll = Array.from(pop.querySelectorAll('button')).find(b => (b.innerText || '').toLowerCase().includes('mark all'));
                return {
                    open: true,
                    rect: { left: Math.round(r.left), top: Math.round(r.top), right: Math.round(r.right), bottom: Math.round(r.bottom), width: Math.round(r.width) },
                    inViewport: r.left >= 0 && r.right <= window.innerWidth && r.top >= 0 && r.bottom <= window.innerHeight,
                    markAllVisible: !!markAll,
                    markAllDisabled: markAll ? markAll.disabled : null,
                    textSample: (pop.innerText || '').slice(0, 250)
                };
            """)
            await b.screenshot("05_summary_alerts_bell")
            # Close bell dropdown by clicking bell again
            await b.click_point(bell_info["x"], bell_info["y"])
            await asyncio.sleep(0.4)
        report["alerts_bell"] = bell_info

        # Test ProfileMenu on Desktop
        profile_info = {}
        pm_btn = await b.eval("""
            const btns = Array.from(document.querySelectorAll('button')).filter(b => {
                const al = (b.getAttribute('aria-label') || b.title || '').toLowerCase();
                return al.includes('profile') || al.includes('account') || al.includes('settings') || al.includes('menu');
            });
            // Look for top-right avatar button
            const topRight = Array.from(document.querySelectorAll('header button, nav button')).filter(b => {
                const r = b.getBoundingClientRect();
                return r.top < 80 && r.right > window.innerWidth - 200;
            });
            const target = btns.find(b => (b.getAttribute('aria-label') || '').toLowerCase().includes('profile')) || topRight[topRight.length - 1];
            if (!target) return { found: false };
            const r = target.getBoundingClientRect();
            return { found: true, ariaLabel: target.getAttribute('aria-label'), text: (target.innerText || '').trim(), x: r.left + r.width/2, y: r.top + r.height/2 };
        """)
        profile_info["button"] = pm_btn
        if pm_btn.get("found"):
            await b.click_point(pm_btn["x"], pm_btn["y"])
            await asyncio.sleep(0.5)
            await b.screenshot("06_summary_profile_menu_desktop")

            # Check Liquid Glass slider
            slider_res = await b.eval("""
                const slider = document.querySelector('input[type="range"]');
                if (!slider) return { found: false };
                const beforeVar = getComputedStyle(document.documentElement).getPropertyValue('--glass-intensity') || getComputedStyle(document.documentElement).getPropertyValue('--liquid-glass') || document.documentElement.style.cssText;
                const oldVal = slider.value;
                const newVal = oldVal === '100' ? '50' : '100';
                const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                setter.call(slider, newVal);
                slider.dispatchEvent(new Event('input', { bubbles: true }));
                slider.dispatchEvent(new Event('change', { bubbles: true }));
                const afterVar = document.documentElement.style.cssText;
                // restore
                setter.call(slider, oldVal);
                slider.dispatchEvent(new Event('input', { bubbles: true }));
                slider.dispatchEvent(new Event('change', { bubbles: true }));
                return { found: true, oldVal, newVal, beforeStyle: beforeVar.slice(0, 200), afterStyle: afterVar.slice(0, 200), changed: beforeVar !== afterVar };
            """)
            profile_info["liquid_glass_slider"] = slider_res

            # Test Light | Dark | Auto buttons
            theme_res = {}
            for mode in ["Dark", "Auto", "Light"]:
                cr = await b.click_by_text(mode, selector="button", exact=True)
                await asyncio.sleep(0.35)
                is_dark = await b.eval("document.documentElement.classList.contains('dark')")
                theme_res[mode] = {"clicked": cr.get("ok"), "isDark": is_dark}
            profile_info["theme_toggle"] = theme_res

            # Test AccountSwitcher opens above ProfileMenu
            acct_click = await b.eval("""
                const menu = Array.from(document.querySelectorAll('div')).find(d => (d.innerText || '').includes('Liquid Glass'));
                if (!menu) return { found: false };
                const btn = Array.from(menu.querySelectorAll('button')).find(b => {
                    const t = (b.innerText || '').toLowerCase();
                    return t.includes('account') || t.includes('all accounts') || t.includes('saurav') || t.includes('switch');
                });
                if (!btn) return { found: false, btns: Array.from(menu.querySelectorAll('button')).map(x => x.innerText.trim()) };
                const r = btn.getBoundingClientRect();
                return { found: true, text: btn.innerText.trim(), x: r.left + r.width/2, y: r.top + r.height/2, menuZ: getComputedStyle(menu).zIndex };
            """)
            profile_info["account_switcher_btn"] = acct_click
            if acct_click.get("found"):
                await b.click_point(acct_click["x"], acct_click["y"])
                await asyncio.sleep(0.5)
                await b.screenshot("07_summary_account_switcher_above_profile")
                profile_info["account_switcher_open"] = await b.eval("""
                    const dialogs = Array.from(document.querySelectorAll('[role="dialog"], [role="listbox"], div')).filter(d => {
                        const z = parseInt(getComputedStyle(d).zIndex || '0', 10);
                        return z >= 50 && d.getBoundingClientRect().width > 180 && d.getBoundingClientRect().height > 80;
                    }).map(d => ({ z: getComputedStyle(d).zIndex, text: (d.innerText || '').slice(0, 80) }));
                    return dialogs.slice(0, 5);
                """)
                # Close account switcher
                await b.send("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape"})
                await b.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Escape", "code": "Escape"})
                await asyncio.sleep(0.3)

            # Re-open profile menu if closed and test clicking Kite closes ProfileMenu
            menu_still_open = await b.eval("!!Array.from(document.querySelectorAll('div')).find(d => (d.innerText || '').includes('Liquid Glass') && d.getBoundingClientRect().width > 0)")
            if not menu_still_open:
                await b.click_point(pm_btn["x"], pm_btn["y"])
                await asyncio.sleep(0.4)
            kite_click = await b.click_by_text("Kite", selector="button, a")
            await asyncio.sleep(0.5)
            menu_after_kite = await b.eval("!!Array.from(document.querySelectorAll('div')).find(d => (d.innerText || '').includes('Liquid Glass') && d.getBoundingClientRect().width > 0)")
            profile_info["kite_closes_profile_menu"] = {"clicked": kite_click.get("ok"), "menuStillOpen": menu_after_kite}
            # Close Kite modal if it opened
            await b.send("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape"})
            await b.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Escape", "code": "Escape"})
            await asyncio.sleep(0.3)
        report["profile_menu_desktop"] = profile_info

        # Desktop Dark Mode screenshot & audit
        await b.set_theme("dark")
        await asyncio.sleep(0.5)
        await b.screenshot("08_summary_desktop_dark")
        report["desktop_dark_audit"] = await b.layout_audit()

        # Mobile 390x844 (Light & Dark + ProfileMenu)
        await b.set_viewport(390, 844, mobile=True)
        await b.set_theme("light")
        b.clear_errors()
        await b.goto("/", wait_s=3.0)
        report["mobile_light_audit"] = await b.layout_audit()
        report["mobile_light_errors"] = b.get_errors()
        await b.screenshot("09_summary_mobile_light")

        # Open ProfileMenu on Mobile
        pm_mob = await b.eval("""
            const topRight = Array.from(document.querySelectorAll('header button, nav button')).filter(b => {
                const r = b.getBoundingClientRect();
                return r.width > 0 && r.top < 80 && r.right > window.innerWidth - 150;
            });
            const target = topRight.find(b => (b.getAttribute('aria-label') || '').toLowerCase().includes('profile')) || topRight[topRight.length - 1];
            if (!target) return { found: false };
            const r = target.getBoundingClientRect();
            return { found: true, ariaLabel: target.getAttribute('aria-label'), x: r.left + r.width/2, y: r.top + r.height/2 };
        """)
        if pm_mob.get("found"):
            await b.click_point(pm_mob["x"], pm_mob["y"])
            await asyncio.sleep(0.5)
            await b.screenshot("10_summary_profile_menu_mobile")
            pm_mob["menu_in_viewport"] = await b.eval("""
                const m = Array.from(document.querySelectorAll('div')).find(d => (d.innerText || '').includes('Liquid Glass') && d.getBoundingClientRect().width > 150 && d.getBoundingClientRect().width < 395);
                if (!m) return { open: false };
                const r = m.getBoundingClientRect();
                return { open: true, left: Math.round(r.left), right: Math.round(r.right), top: Math.round(r.top), bottom: Math.round(r.bottom), clipped: r.left < 0 || r.right > window.innerWidth || r.bottom > window.innerHeight };
            """)
        report["profile_menu_mobile"] = pm_mob

        await b.set_theme("dark")
        await asyncio.sleep(0.4)
        await b.goto("/", wait_s=2.0)
        await b.screenshot("11_summary_mobile_dark")
        report["mobile_dark_audit"] = await b.layout_audit()
        report["final_errors"] = b.get_errors()

    finally:
        await b.close()

    (OUT_DIR / "report_summary.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))

if __name__ == "__main__":
    asyncio.run(main())
