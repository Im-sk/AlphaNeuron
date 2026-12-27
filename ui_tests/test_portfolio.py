import asyncio
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp_client import CDPBrowser, OUT_DIR

async def main():
    b = CDPBrowser(port=9233)
    await b.start()
    report = {}
    try:
        await b.inject_auth()
        await b.set_viewport(1440, 900, mobile=False)
        b.clear_errors()
        await b.goto("/portfolio", wait_s=3.5)

        # Find all 6 WatchlistSectionNav tabs
        async def get_nav_tabs():
            return await b.eval("""
                const names = ['Holdings', 'Watchlist', 'Shareholding', 'Report', 'Technicals', 'Fundamentals'];
                const btns = Array.from(document.querySelectorAll('button, a')).filter(el => {
                    const r = el.getBoundingClientRect();
                    const t = (el.innerText || '').trim().replace(/\\s+/g, ' ');
                    return r.width > 0 && r.height > 0 && r.top > 300 && r.top < 550 && names.some(k => t === k || t.startsWith(k + ' '));
                });
                return btns.map(el => {
                    const r = el.getBoundingClientRect();
                    return { text: el.innerText.trim().replace(/\\s+/g, ' '), x: Math.round(r.left + r.width/2), y: Math.round(r.top + r.height/2), left: Math.round(r.left), bottom: Math.round(r.bottom), width: Math.round(r.width) };
                });
            """)

        nav_tabs = await get_nav_tabs()
        report["section_nav_tabs"] = nav_tabs

        # Test dropdown tabs: Report, Technicals, Fundamentals
        dropdowns = {}
        for tab_name in ["Report", "Technicals", "Fundamentals"]:
            nav_tabs = await get_nav_tabs()
            tab = next((t for t in nav_tabs if t["text"].startswith(tab_name)), None)
            if not tab:
                dropdowns[tab_name] = {"found": False}
                continue
            await b.click_point(tab["x"], tab["y"])
            await asyncio.sleep(0.5)
            menu_info = await b.eval(f"""
                const tabBottom = {tab["bottom"]};
                const tabLeft = {tab["left"]};
                const menus = Array.from(document.querySelectorAll('[role="menu"], div')).filter(d => {{
                    const s = getComputedStyle(d);
                    const r = d.getBoundingClientRect();
                    const z = parseInt(s.zIndex || '0', 10);
                    return (s.position === 'fixed' || s.position === 'absolute') && z >= 40 && r.width > 120 && r.width < 420 && r.height > 40 && r.top >= tabBottom - 10 && r.top <= tabBottom + 50 && Math.abs(r.left - tabLeft) < 220;
                }});
                const menu = menus.sort((a,b) => parseInt(getComputedStyle(b).zIndex||'0',10) - parseInt(getComputedStyle(a).zIndex||'0',10))[0];
                if (!menu) return {{ open: false }};
                const r = menu.getBoundingClientRect();
                const items = Array.from(menu.querySelectorAll('button, a, [role="menuitem"]')).map(x => x.innerText.trim().replace(/\\s+/g, ' ')).filter(Boolean);
                return {{
                    open: true,
                    rect: {{ left: Math.round(r.left), top: Math.round(r.top), right: Math.round(r.right), bottom: Math.round(r.bottom), width: Math.round(r.width) }},
                    gapBelowTab: Math.round(r.top - tabBottom),
                    leftOffsetFromTab: Math.round(r.left - tabLeft),
                    inViewport: r.left >= 0 && r.right <= window.innerWidth && r.bottom <= window.innerHeight,
                    items
                }};
            """)
            if tab_name == "Report":
                await b.screenshot("21_portfolio_report_dropdown")
                rp = await b.click_by_text("Realized P&L", selector="button, a, [role='menuitem']")
                await asyncio.sleep(1.5)
                menu_info["realized_pnl_click"] = rp.get("ok")
                await b.screenshot("22_portfolio_realized_pnl")
                # Re-open Report and click Diversification
                await b.eval("window.scrollTo(0, 0);")
                await asyncio.sleep(0.3)
                nav_tabs = await get_nav_tabs()
                tab = next((t for t in nav_tabs if t["text"].startswith("Report")), None)
                if tab:
                    await b.click_point(tab["x"], tab["y"])
                    await asyncio.sleep(0.5)
                    dv = await b.click_by_text("Diversification", selector="button, a, [role='menuitem']")
                    await asyncio.sleep(1.5)
                    menu_info["diversification_click"] = dv.get("ok")
                    await b.screenshot("23_portfolio_diversification")
            elif tab_name == "Technicals":
                await b.screenshot("24_portfolio_technicals_dropdown")
                await b.click_point(tab["x"], tab["y"])
                await asyncio.sleep(0.3)
            elif tab_name == "Fundamentals":
                await b.screenshot("25_portfolio_fundamentals_dropdown")
                await b.click_point(tab["x"], tab["y"])
                await asyncio.sleep(0.3)
            dropdowns[tab_name] = menu_info
        report["dropdowns"] = dropdowns

        # Test Watchlist tab
        await b.eval("window.scrollTo(0, 0);")
        await asyncio.sleep(0.3)
        nav_tabs = await get_nav_tabs()
        wl_tab = next((t for t in nav_tabs if t["text"].startswith("Watchlist")), None)
        if wl_tab:
            await b.click_point(wl_tab["x"], wl_tab["y"])
            await asyncio.sleep(2.2)
            await b.screenshot("26_portfolio_watchlist")
            wl_info = {}
            wl_info["audit"] = await b.layout_audit()
            # Inspect SegmentedControl watchlist lists
            lists = await b.eval("""
                const tablists = Array.from(document.querySelectorAll('[role="tablist"]')).filter(tl => tl.getBoundingClientRect().top > 450);
                const tl = tablists[0];
                if (!tl) return [];
                return Array.from(tl.querySelectorAll('button, [role="tab"]')).map(el => {
                    const r = el.getBoundingClientRect();
                    return {
                        text: el.innerText.trim().replace(/\\s+/g, ' '),
                        scrollW: el.scrollWidth,
                        clientW: el.clientWidth,
                        clipped: el.scrollWidth > el.clientWidth + 2,
                        x: Math.round(r.left + r.width/2),
                        y: Math.round(r.top + r.height/2)
                    };
                });
            """)
            wl_info["list_tabs"] = lists
            if len(lists) >= 2:
                await b.click_point(lists[1]["x"], lists[1]["y"])
                await asyncio.sleep(1.5)
                await b.screenshot("27_portfolio_watchlist_second_list")
                await b.click_point(lists[0]["x"], lists[0]["y"])
                await asyncio.sleep(1.2)

            # Switch to Full mode
            full_btn = await b.click_by_text("Full", selector="button", exact=True)
            await asyncio.sleep(1.0)
            wl_info["full_mode_click"] = full_btn.get("ok")

            # Check NMS ⓘ popover
            nms_btn = await b.eval("""
                const ths = Array.from(document.querySelectorAll('th')).filter(el => (el.innerText || '').trim().startsWith('NMS'));
                if (!ths.length) return { found: false };
                const btn = ths[0].querySelector('button') || ths[0];
                btn.scrollIntoView({ block: 'center', inline: 'center' });
                const r = btn.getBoundingClientRect();
                return { found: true, text: btn.innerText.trim(), x: Math.round(r.left + r.width/2), y: Math.round(r.top + r.height/2) };
            """)
            wl_info["nms_btn"] = nms_btn
            if nms_btn.get("found"):
                await b.click_point(nms_btn["x"], nms_btn["y"])
                await asyncio.sleep(0.5)
                await b.screenshot("28_portfolio_watchlist_nms_popover")
                await b.click_point(10, 10)
                await asyncio.sleep(0.3)

            # Find TrendScorePopover and FundScorePopover triggers in row 0
            score_btns = await b.eval("""
                const rows = Array.from(document.querySelectorAll('tbody tr'));
                if (!rows.length) return { rows: 0, btns: [] };
                const btns = Array.from(rows[0].querySelectorAll('button')).filter(b => {
                    const r = b.getBoundingClientRect();
                    return r.width > 12 && r.height > 12 && /\\d/.test(b.innerText || '');
                }).map(b => {
                    const r = b.getBoundingClientRect();
                    return { text: b.innerText.trim().replace(/\\s+/g, ' '), title: b.title || b.getAttribute('aria-label') || '', x: Math.round(r.left + r.width/2), y: Math.round(r.top + r.height/2) };
                });
                return { rows: rows.length, btns: btns.slice(0, 8) };
            """)
            wl_info["score_btns"] = score_btns
            if score_btns.get("btns"):
                # Click first score button (e.g. TrendScore) and screenshot
                b0 = score_btns["btns"][0]
                await b.click_point(b0["x"], b0["y"])
                await asyncio.sleep(0.6)
                await b.screenshot("29_portfolio_watchlist_score_popover")
                await b.send("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape"})
                await b.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Escape", "code": "Escape"})
                await asyncio.sleep(0.3)
            report["watchlist"] = wl_info

        # Test Shareholding tab + click ACUTAAS chip
        await b.eval("window.scrollTo(0, 0);")
        await asyncio.sleep(0.3)
        nav_tabs = await get_nav_tabs()
        sh_tab = next((t for t in nav_tabs if t["text"].startswith("Shareholding")), None)
        if sh_tab:
            await b.click_point(sh_tab["x"], sh_tab["y"])
            await asyncio.sleep(1.5)
            ac_click = await b.click_by_text("ACUTAAS", selector="button")
            await asyncio.sleep(2.5)
            sh_state = await b.eval("""
                const tables = document.querySelectorAll('table').length;
                const rows = document.querySelectorAll('tbody tr').length;
                const txt = (document.body.innerText || '').toLowerCase();
                return {
                    tables,
                    rows,
                    hasPromoter: txt.includes('promoter'),
                    hasFII: txt.includes('fii') || txt.includes('foreign'),
                    hasFilings: txt.includes('filing') || txt.includes('bse') || txt.includes('nse') || txt.includes('announcement')
                };
            """)
            await b.screenshot("30_portfolio_shareholding_acutaas")
            report["shareholding"] = {"clicked_acutaas": ac_click.get("ok"), **sh_state}

        report["desktop_errors"] = b.get_errors()

        # Mobile 390x844 Portfolio Watchlist & Shareholding
        await b.set_viewport(390, 844, mobile=True)
        b.clear_errors()
        await b.goto("/portfolio", wait_s=3.0)
        await b.click_by_text("Watchlist", selector="button, a")
        await asyncio.sleep(2.0)
        report["mobile_watchlist_audit"] = await b.layout_audit()
        await b.screenshot("32_portfolio_mobile_watchlist")
        report["mobile_errors"] = b.get_errors()
    finally:
        await b.close()

    (OUT_DIR / "report_portfolio.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))

if __name__ == "__main__":
    asyncio.run(main())
