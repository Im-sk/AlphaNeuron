import asyncio
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp_client import CDPBrowser, OUT_DIR

async def main():
    b = CDPBrowser(port=9234)
    await b.start()
    report = {"tabs": {}}
    try:
        await b.inject_auth()
        await b.set_viewport(1440, 900, mobile=False)

        # 1. Verify all 4 primary categories & 13 Row-2 sub-tabs load cleanly
        all_tabs = [
            "baskets", "sector-rotation", "multibagger", "research",
            "breakout", "trend-template", "recovery", "turnaround",
            "ipo", "ipo-uturn",
            "intelligence", "exit-planner", "earnings-thesis"
        ]
        # First visit /analyze and click through all 4 primary categories to verify nav switching
        b.clear_errors()
        await b.goto("/analyze", wait_s=3.0)
        cat_clicks = {}
        for cat in ["Market & Research", "Scanners", "IPO", "Portfolio & Strategy"]:
            r = await b.click_by_text(cat, selector="button, [role='tab']")
            await asyncio.sleep(0.8)
            cat_clicks[cat] = {"clicked": r.get("ok"), "url": await b.eval("return location.href;")}
        report["primary_categories"] = cat_clicks
        report["primary_cat_errors"] = b.get_errors()

        # Quick audit of every single one of the 13 tabs
        for t in all_tabs:
            b.clear_errors()
            await b.goto(f"/analyze?tab={t}", wait_s=2.5)
            audit = await b.layout_audit()
            errs = b.get_errors()
            report["tabs"][t] = {"audit": audit, "errors": errs}
            if t in ("multibagger", "exit-planner", "earnings-thesis", "ipo", "ipo-uturn", "sector-rotation", "breakout", "recovery", "turnaround"):
                await b.screenshot(f"40_analyze_{t}")

        # 2. Deep test: Trend (?tab=trend-template)
        b.clear_errors()
        await b.goto("/analyze?tab=trend-template", wait_s=3.5)
        trend_res = {}
        subtabs = ["Uptrend", "Downtrend", "Stage-2", "Near 52W high", "EMA + Vol"]
        for st in subtabs:
            r = await b.click_by_text(st, selector="button, [role='tab']")
            await asyncio.sleep(1.8)
            info = await b.eval("""
                const txt = document.body.innerText || '';
                const hasHeatmap = txt.includes('Relative Strength') || txt.includes('RS Heatmap') || txt.includes('Heatmap') || !!document.querySelector('[data-testid*="heatmap"]');
                const hasScatter = txt.includes('Lifecycle') || txt.includes('Scatter') || txt.includes('Momentum vs') || txt.includes('Stage');
                const svgs = document.querySelectorAll('svg').length;
                const rows = document.querySelectorAll('tbody tr').length;
                return { hasHeatmap, hasScatter, svgs, rows };
            """)
            trend_res[st] = {"clicked": r.get("ok"), **info}
            if st in ("Uptrend", "Downtrend", "Stage-2"):
                # Scroll down to capture Heatmap & LifecycleScatter
                await b.eval("window.scrollTo(0, document.body.scrollHeight * 0.55);")
                await asyncio.sleep(0.5)
                await b.screenshot(f"41_trend_{st.lower().replace(' ', '_').replace('-', '_')}")
                await b.eval("window.scrollTo(0, 0);")
                await asyncio.sleep(0.3)
                # Test zone filter pills on Uptrend & Downtrend
                if st in ("Uptrend", "Downtrend"):
                    pills = await b.eval("""
                        const btns = Array.from(document.querySelectorAll('button')).filter(el => {
                            const t = (el.innerText || '').trim();
                            const r = el.getBoundingClientRect();
                            return r.width > 0 && r.top > 180 && r.top < 520 && /(early|prime|mature|extended|all|zone|fresh|late|deep|exhaust|recover)/i.test(t);
                        });
                        return btns.map(el => ({ text: el.innerText.trim().replace(/\\s+/g, ' '), x: Math.round(el.getBoundingClientRect().left + el.getBoundingClientRect().width/2), y: Math.round(el.getBoundingClientRect().top + el.getBoundingClientRect().height/2) })).slice(0, 8);
                    """)
                    trend_res[st]["zone_pills"] = [p["text"] for p in pills]
                    if len(pills) >= 2:
                        await b.click_point(pills[1]["x"], pills[1]["y"])
                        await asyncio.sleep(0.4)
                        trend_res[st]["after_pill_rows"] = await b.eval("return document.querySelectorAll('tbody tr').length;")
                        await b.click_point(pills[0]["x"], pills[0]["y"])
                        await asyncio.sleep(0.3)
        trend_res["errors"] = b.get_errors()
        report["trend_template"] = trend_res

        # 3. Deep test: Intelligence Engine (?tab=intelligence)
        b.clear_errors()
        await b.goto("/analyze?tab=intelligence", wait_s=3.5)
        intel_res = {}
        intel_res["initial_audit"] = await b.layout_audit()
        await b.screenshot("42_intelligence_rankings")
        # Check Position Ranges (TargetZoneRing cards, allocation ribbon, action filter pills, Inspect ↗)
        pr_info = await b.eval("""
            const txt = document.body.innerText || '';
            const hasPositionRanges = txt.includes('Position Ranges') || txt.includes('Target');
            const inspectBtns = Array.from(document.querySelectorAll('button')).filter(b => (b.innerText || '').includes('Inspect')).length;
            const ringSvgs = Array.from(document.querySelectorAll('svg circle')).length;
            return { hasPositionRanges, inspectBtns, ringSvgs };
        """)
        intel_res["position_ranges"] = pr_info
        # Scroll to Position Ranges and screenshot
        await b.eval("""
            const h = Array.from(document.querySelectorAll('h2, h3, div, span')).find(el => (el.innerText || '').trim().includes('Position Ranges'));
            if (h) h.scrollIntoView({ block: 'start' });
        """)
        await asyncio.sleep(0.5)
        await b.screenshot("43_intelligence_position_ranges")

        # Click Intelligence sub-tabs: Next ₹1, Transitions, Sectors, Replace
        await b.eval("window.scrollTo(0, 0);")
        await asyncio.sleep(0.3)
        sub_res = {}
        for sub in ["Next ₹1", "Transitions", "Sectors", "Replace", "Rankings"]:
            r = await b.click_by_text(sub, selector="button, [role='tab']")
            await asyncio.sleep(1.2)
            sub_res[sub] = {"clicked": r.get("ok"), "audit": await b.layout_audit()}
            if sub in ("Next ₹1", "Transitions", "Sectors", "Replace"):
                await b.screenshot(f"44_intelligence_{sub.lower().replace(' ', '_').replace('₹', 'rs')}")
        intel_res["subtabs"] = sub_res
        intel_res["errors"] = b.get_errors()
        report["intelligence"] = intel_res

        # 4. Deep test: KPI Baskets (?tab=baskets)
        b.clear_errors()
        await b.goto("/analyze?tab=baskets", wait_s=3.5)
        baskets_res = {"audit": await b.layout_audit()}
        await b.screenshot("45_baskets_initial")
        for ins_tab in ["Momentum", "Trend", "Fundamental"]:
            r = await b.click_by_text(ins_tab, selector="button, [role='tab']", exact=True)
            await asyncio.sleep(0.7)
            baskets_res[f"inspector_{ins_tab}"] = r.get("ok")
        hist_r = await b.click_by_text("Open full history", selector="button")
        await asyncio.sleep(1.2)
        baskets_res["open_full_history"] = hist_r.get("ok")
        await b.screenshot("46_baskets_full_history_modal")
        await b.send("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape"})
        await b.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Escape", "code": "Escape"})
        baskets_res["errors"] = b.get_errors()
        report["baskets"] = baskets_res

    finally:
        await b.close()

    (OUT_DIR / "report_analyze_part1.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))

if __name__ == "__main__":
    asyncio.run(main())
