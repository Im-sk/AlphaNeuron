import asyncio
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp_client import CDPBrowser, OUT_DIR

async def main():
    b = CDPBrowser(port=9235)
    await b.start()
    report = {}
    try:
        await b.inject_auth()
        await b.set_viewport(1440, 900, mobile=False)

        # 5. Deep test: Stock Research (?tab=research&symbol=ACUTAAS)
        b.clear_errors()
        await b.goto("/analyze?tab=research&symbol=ACUTAAS", wait_s=4.0)
        res = {"audit": await b.layout_audit()}
        await b.screenshot("50_research_acutaas_top")

        # Verify Growth Scenarios shows Fwd g, Fwd EPS, Fwd PE + ⓘ tooltip
        gs_info = await b.eval("""
            const txt = document.body.innerText || '';
            const gsHeading = Array.from(document.querySelectorAll('h2, h3, div, span')).find(el => (el.innerText || '').trim().includes('Growth Scenarios'));
            if (gsHeading) gsHeading.scrollIntoView({ block: 'center' });
            return {
                hasGrowthScenarios: txt.includes('Growth Scenarios'),
                hasFwdG: txt.includes('Fwd g'),
                hasFwdEPS: txt.includes('Fwd EPS'),
                hasFwdPE: txt.includes('Fwd PE'),
            };
        """)
        await asyncio.sleep(0.5)
        await b.screenshot("51_research_acutaas_growth_scenarios")
        # Check tooltip button near Growth Scenarios / Fwd
        gs_tip = await b.eval("""
            const gsHeading = Array.from(document.querySelectorAll('h2, h3, div, span')).find(el => (el.innerText || '').trim().includes('Growth Scenarios'));
            const card = gsHeading ? gsHeading.closest('section, div[class*="rounded"], div[class*="card"]') || gsHeading.parentElement.parentElement : document.body;
            const infoBtn = Array.from(card.querySelectorAll('button, [role="button"], span[title], svg')).find(el => {
                const t = (el.innerText || el.getAttribute('aria-label') || el.getAttribute('title') || '').toLowerCase();
                return t.includes('ⓘ') || t.includes('info') || t.includes('forward') || t.includes('how') || t.includes('method');
            });
            if (!infoBtn) return { found: false };
            const r = infoBtn.getBoundingClientRect();
            return { found: true, tag: infoBtn.tagName, text: (infoBtn.innerText || '').trim(), x: Math.round(r.left + r.width/2), y: Math.round(r.top + r.height/2) };
        """)
        gs_info["tooltip_trigger"] = gs_tip
        if gs_tip.get("found"):
            await b.hover_point(gs_tip["x"], gs_tip["y"])
            await b.click_point(gs_tip["x"], gs_tip["y"])
            await asyncio.sleep(0.5)
            await b.screenshot("51b_research_growth_scenarios_tooltip")
        res["growth_scenarios"] = gs_info

        # Open Full deep dive modal
        await b.eval("window.scrollTo(0, 0);")
        await asyncio.sleep(0.3)
        dd_click = await b.click_by_text("Full deep dive", selector="button")
        await asyncio.sleep(2.0)
        res["deep_dive_open"] = dd_click.get("ok")
        await b.screenshot("52_deep_dive_overview_1Y")

        # Overview: switch chart 1Y -> 3Y + hover FRGS & NMS KPIs
        c3y = await b.click_by_text("3Y", selector="[role='dialog'] button, button", exact=True)
        await asyncio.sleep(1.0)
        res["deep_dive_3Y_click"] = c3y.get("ok")

        # Hover FRGS & NMS KPIs inside modal
        hover_res = {}
        for kpi in ["FRGS", "NMS"]:
            pos = await b.eval(f"""
                const dialog = document.querySelector('[role="dialog"]') || document.body;
                const el = Array.from(dialog.querySelectorAll('div, span, button')).find(e => {{
                    const r = e.getBoundingClientRect();
                    const t = (e.innerText || '').trim();
                    return r.width > 15 && r.height > 10 && r.top > 80 && (t === '{kpi}' || t.startsWith('{kpi} '));
                }});
                if (!el) return {{ found: false }};
                const r = el.getBoundingClientRect();
                return {{ found: true, x: Math.round(r.left + r.width/2), y: Math.round(r.top + r.height/2) }};
            """)
            if pos.get("found"):
                await b.hover_point(pos["x"], pos["y"])
                await asyncio.sleep(0.5)
                if kpi == "FRGS":
                    await b.screenshot("53_deep_dive_hover_frgs")
                else:
                    await b.screenshot("53b_deep_dive_hover_nms")
            hover_res[kpi] = pos
        res["deep_dive_hover"] = hover_res

        # Financials tab: Yearly + Quarterly
        fin_r = await b.click_by_text("Financials", selector="[role='dialog'] button, [role='tab']", exact=True)
        await asyncio.sleep(2.0)
        await b.screenshot("54_deep_dive_financials_yearly")
        q_r = await b.click_by_text("Quarterly", selector="[role='dialog'] button, button", exact=True)
        await asyncio.sleep(1.2)
        await b.screenshot("54b_deep_dive_financials_quarterly")
        res["deep_dive_financials"] = {"tab": fin_r.get("ok"), "quarterly": q_r.get("ok")}

        # Shareholding tab
        sh_r = await b.click_by_text("Shareholding", selector="[role='dialog'] button, [role='tab']", exact=True)
        await asyncio.sleep(2.0)
        await b.screenshot("55_deep_dive_shareholding")
        res["deep_dive_shareholding"] = sh_r.get("ok")

        # Signals & Peers tab + click a peer and verify Back to ACUTAAS works
        sp_r = await b.click_by_text("Signals & Peers", selector="[role='dialog'] button, [role='tab']")
        await asyncio.sleep(2.0)
        await b.screenshot("56_deep_dive_signals_peers")
        peer_info = await b.eval("""
            const dialog = document.querySelector('[role="dialog"]') || document.body;
            // Find peer buttons/rows (uppercase ticker symbols different from ACUTAAS)
            const btns = Array.from(dialog.querySelectorAll('button, tr')).filter(el => {
                const r = el.getBoundingClientRect();
                const t = (el.innerText || '').trim();
                return r.width > 40 && r.height > 20 && /^[A-Z0-9&-]{3,15}\\b/.test(t) && !t.startsWith('ACUTAAS') && !['Overview','Financials','Shareholding','Signals','Strong','Neutral','Weak'].some(k => t.startsWith(k));
            });
            if (!btns.length) return { found: false };
            const el = btns[0];
            el.scrollIntoView({ block: 'center' });
            const r = el.getBoundingClientRect();
            return { found: true, text: el.innerText.trim().slice(0, 60), x: Math.round(r.left + r.width/2), y: Math.round(r.top + r.height/2) };
        """)
        if peer_info.get("found"):
            await b.click_point(peer_info["x"], peer_info["y"])
            await asyncio.sleep(1.5)
            await b.screenshot("57_deep_dive_peer_clicked")
            back_r = await b.click_by_text("Back to ACUTAAS", selector="button")
            await asyncio.sleep(1.2)
            peer_info["back_to_acutaas_clicked"] = back_r.get("ok")
            peer_info["header_after_back"] = await b.eval("""
                const d = document.querySelector('[role="dialog"]');
                return d ? (d.innerText || '').slice(0, 80) : null;
            """)
        res["deep_dive_peers"] = peer_info

        # Close modal
        await b.send("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape"})
        await b.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Escape", "code": "Escape"})
        res["errors"] = b.get_errors()
        report["stock_research_acutaas"] = res

        # Mobile 390x844 Analyze checks (Trend, Intelligence, Research, Baskets)
        await b.set_viewport(390, 844, mobile=True)
        mob = {}
        for t in ["trend-template", "intelligence", "research&symbol=ACUTAAS", "baskets", "multibagger", "exit-planner"]:
            b.clear_errors()
            await b.goto(f"/analyze?tab={t}", wait_s=2.8)
            audit = await b.layout_audit()
            mob[t] = {"audit": audit, "errors": b.get_errors()}
            if t in ("trend-template", "intelligence", "research&symbol=ACUTAAS"):
                await b.screenshot(f"60_mobile_analyze_{t.split('&')[0]}")
        report["mobile_analyze"] = mob

    finally:
        await b.close()

    (OUT_DIR / "report_analyze_part2.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))

if __name__ == "__main__":
    asyncio.run(main())
