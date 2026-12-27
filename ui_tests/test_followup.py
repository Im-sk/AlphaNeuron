import asyncio
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp_client import CDPBrowser, OUT_DIR

async def main():
    b = CDPBrowser(port=9236)
    await b.start()
    report = {}
    try:
        await b.inject_auth()
        await b.set_viewport(1440, 900, mobile=False)

        # A. Trend Template ALL 5 sub-tabs + RelativeStrengthHeatmap + LifecycleScatter + zone filter pills
        b.clear_errors()
        await b.goto("/analyze?tab=trend-template", wait_s=3.5)
        trend = {}
        for idx, st in enumerate(["Uptrend", "Downtrend", "Stage-2", "Near 52W high", "EMA + Vol"]):
            r = await b.click_by_text(st, selector="button, [role='tab']")
            await asyncio.sleep(1.8)
            info = await b.eval("""
                const txt = document.body.innerText || '';
                const headings = Array.from(document.querySelectorAll('h2, h3, h4, div')).filter(el => {
                    const t = (el.innerText || '').trim();
                    return t.length > 3 && t.length < 70 && (
                        t.toLowerCase().includes('relative strength') ||
                        t.toLowerCase().includes('heatmap') ||
                        t.toLowerCase().includes('lifecycle') ||
                        t.toLowerCase().includes('scatter') ||
                        t.toLowerCase().includes('rs vs') ||
                        t.toLowerCase().includes('trend map') ||
                        t.toLowerCase().includes('momentum vs')
                    );
                }).map(el => el.innerText.trim());
                const rows = document.querySelectorAll('tbody tr').length;
                const svgs = document.querySelectorAll('svg').length;
                return { rows, svgs, visualHeadings: [...new Set(headings)].slice(0, 10) };
            """)
            trend[st] = {"clicked": r.get("ok"), **info}
            if st in ("Uptrend", "Downtrend", "Stage-2"):
                # Scroll to bottom where Heatmap & LifecycleScatter render
                await b.eval("window.scrollTo(0, document.body.scrollHeight);")
                await asyncio.sleep(0.5)
                await b.screenshot(f"70_trend_{st.lower().replace('-', '_')}_bottom")
                await b.eval("window.scrollTo(0, 0);")
                await asyncio.sleep(0.3)
            if st in ("Uptrend", "Downtrend"):
                # Find zone filter pills specifically (below the sub-tab bar, y > 300, excluding main nav)
                pills = await b.eval("""
                    const btns = Array.from(document.querySelectorAll('button')).filter(el => {
                        const r = el.getBoundingClientRect();
                        const t = (el.innerText || '').trim();
                        return r.width > 0 && r.top > 300 && r.top < 620 && /^(All|Buy zone|Extended|Early|Prime|Mature|Breakdown|Bounce|Falling|Oversold|Neutral|Watch)/i.test(t);
                    });
                    return btns.map(el => {
                        const r = el.getBoundingClientRect();
                        return { text: el.innerText.trim().replace(/\\s+/g, ' '), x: Math.round(r.left + r.width/2), y: Math.round(r.top + r.height/2) };
                    });
                """)
                trend[st]["zone_pills"] = [p["text"] for p in pills]
                if len(pills) >= 2:
                    await b.click_point(pills[1]["x"], pills[1]["y"])
                    await asyncio.sleep(0.4)
                    trend[st]["after_zone_click_rows"] = await b.eval("return document.querySelectorAll('tbody tr').length;")
                    await b.click_point(pills[0]["x"], pills[0]["y"])
                    await asyncio.sleep(0.3)
        trend["errors"] = b.get_errors()
        report["trend_template"] = trend

        # B. KPI Baskets 3-tab inspector (Momentum | Trend | Fundamental)
        b.clear_errors()
        await b.goto("/analyze?tab=baskets", wait_s=3.0)
        baskets = {}
        baskets["inspector_buttons"] = await b.eval("""
            return Array.from(document.querySelectorAll('button')).filter(el => {
                const r = el.getBoundingClientRect();
                const t = (el.innerText || '').trim();
                return r.width > 0 && r.top > 250 && (t.includes('Momentum') || t.includes('Trend') || t.includes('Fundamental'));
            }).map(el => ({ text: el.innerText.trim().replace(/\\s+/g, ' '), top: Math.round(el.getBoundingClientRect().top) })).slice(0, 12);
        """)
        for label in ["Momentum", "Trend", "Fundamental"]:
            r = await b.click_by_text(label, selector="button, [role='tab']", exact=False)
            await asyncio.sleep(0.6)
            baskets[f"click_{label}"] = {"ok": r.get("ok"), "text": r.get("text")}
        baskets["errors"] = b.get_errors()
        report["baskets_inspector"] = baskets

        # C. Deep Dive Modal -> Signals & Peers -> Click peer (COFORGE) -> Verify Back to ACUTAAS
        b.clear_errors()
        await b.goto("/analyze?tab=research&symbol=ACUTAAS", wait_s=3.5)
        await b.click_by_text("Full deep dive", selector="button")
        await asyncio.sleep(1.5)
        await b.click_by_text("Signals & Peers", selector="[role='dialog'] button, [role='tab']")
        await asyncio.sleep(1.8)
        peer_click = await b.click_by_text("COFORGE", selector="[role='dialog'] button, [role='dialog'] div")
        await asyncio.sleep(1.8)
        await b.screenshot("71_deep_dive_peer_coforge")
        after_peer = await b.eval("""
            const d = document.querySelector('[role="dialog"]');
            return d ? (d.innerText || '').slice(0, 120) : null;
        """)
        back_click = await b.click_by_text("Back to ACUTAAS", selector="button")
        await asyncio.sleep(1.5)
        after_back = await b.eval("""
            const d = document.querySelector('[role="dialog"]');
            return d ? (d.innerText || '').slice(0, 120) : null;
        """)
        report["deep_dive_peer_nav"] = {
            "peer_click": peer_click.get("ok"),
            "after_peer_header": after_peer,
            "back_click": back_click.get("ok"),
            "after_back_header": after_back,
            "errors": b.get_errors()
        }

        # D. Watchlist Full mode popovers (TrendScorePopover, FundScorePopover, NMS ⓘ)
        b.clear_errors()
        await b.goto("/portfolio", wait_s=3.0)
        await b.click_by_text("Watchlist", selector="button, a")
        await asyncio.sleep(2.0)
        await b.click_by_text("Full", selector="button", exact=True)
        await asyncio.sleep(1.0)
        # Inspect Fund. Score and Momentum/Trend cells in row 0
        wl_pop = await b.eval("""
            const row = document.querySelector('tbody tr');
            if (!row) return { found: false };
            const cells = Array.from(row.querySelectorAll('td'));
            const interactive = [];
            for (const td of cells) {
                const trigger = td.querySelector('button, [role="button"], span[tabindex], div[tabindex]') || td.querySelector('span[class*="cursor-pointer"], div[class*="cursor-pointer"]');
                if (trigger) {
                    interactive.push({
                        text: trigger.innerText.trim().replace(/\\s+/g, ' ').slice(0, 40),
                        tag: trigger.tagName,
                        aria: trigger.getAttribute('aria-label') || trigger.title || ''
                    });
                }
            }
            return { found: true, interactive: interactive.slice(0, 12) };
        """)
        # Scroll table wrapper to NMS column and click NMS ⓘ
        nms_res = await b.eval("""
            const th = Array.from(document.querySelectorAll('th')).find(el => (el.innerText || '').trim().startsWith('NMS'));
            if (!th) return { found: false };
            th.scrollIntoView({ block: 'center', inline: 'center' });
            const btn = th.querySelector('button, svg') || th;
            const r = btn.getBoundingClientRect();
            return { found: true, x: Math.round(r.left + r.width/2), y: Math.round(r.top + r.height/2) };
        """)
        if nms_res.get("found"):
            await asyncio.sleep(0.3)
            await b.click_point(nms_res["x"], nms_res["y"])
            await asyncio.sleep(0.5)
            await b.screenshot("72_watchlist_nms_popover")
        report["watchlist_popovers"] = {"row0_interactive": wl_pop, "nms": nms_res, "errors": b.get_errors()}

    finally:
        await b.close()

    (OUT_DIR / "report_followup.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))

if __name__ == "__main__":
    asyncio.run(main())
