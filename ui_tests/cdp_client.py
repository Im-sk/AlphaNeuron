import asyncio
import base64
import json
import os
import subprocess
import time
import urllib.request
from pathlib import Path
import websockets

CHROME_BIN = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
OUT_DIR = Path(__file__).resolve().parent / "output"  # screenshots, reports, browser profiles (not in git)
OUT_DIR.mkdir(parents=True, exist_ok=True)
BASE_URL = "http://127.0.0.1:5173"


def get_jwt() -> str:
    """Login token of the running app, taken from the environment so it is never saved in a file."""
    token = os.environ.get("AN_UI_TOKEN", "").strip()
    if not token:
        raise SystemExit("Set AN_UI_TOKEN first - see ui_tests/README.md")
    return token


class CDPBrowser:
    def __init__(self, port: int = 9229):
        self.port = port
        self.proc = None
        self.ws = None
        self.msg_id = 0
        self.pending = {}
        self.console_errors = []
        self.page_errors = []
        self.http_errors = []
        self.req_urls = {}
        self._reader_task = None

    async def start(self):
        user_data = OUT_DIR / f"chrome_profile_{self.port}"
        user_data.mkdir(parents=True, exist_ok=True)
        self.proc = subprocess.Popen(
            [
                CHROME_BIN,
                "--headless=new",
                "--disable-gpu",
                "--no-sandbox",
                "--disable-dev-shm-usage",
                f"--remote-debugging-port={self.port}",
                f"--user-data-dir={user_data}",
                "--window-size=1440,900",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        ws_url = None
        for _ in range(50):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json", timeout=1) as resp:
                    targets = json.loads(resp.read().decode())
                    for t in targets:
                        if t.get("type") == "page" and t.get("webSocketDebuggerUrl"):
                            ws_url = t["webSocketDebuggerUrl"]
                            break
                if ws_url:
                    break
            except Exception:
                await asyncio.sleep(0.2)
        if not ws_url:
            raise RuntimeError("Failed to connect to Chrome CDP")

        self.ws = await websockets.connect(ws_url, max_size=50 * 1024 * 1024)
        self._reader_task = asyncio.create_task(self._reader())
        await self.send("Page.enable")
        await self.send("Runtime.enable")
        await self.send("Network.enable")
        await self.send("DOM.enable")
        await self.set_viewport(1440, 900, mobile=False)

    async def _reader(self):
        try:
            async for raw in self.ws:
                msg = json.loads(raw)
                if "id" in msg:
                    fut = self.pending.pop(msg["id"], None)
                    if fut and not fut.done():
                        if "error" in msg:
                            fut.set_exception(RuntimeError(str(msg["error"])))
                        else:
                            fut.set_result(msg.get("result", {}))
                else:
                    method = msg.get("method")
                    params = msg.get("params", {})
                    if method == "Runtime.consoleAPICalled":
                        ctype = params.get("type")
                        if ctype in ("error", "assert"):
                            args = []
                            for a in params.get("args", []):
                                args.append(a.get("value") or a.get("description") or str(a))
                            self.console_errors.append(" ".join(str(x) for x in args))
                    elif method == "Runtime.exceptionThrown":
                        det = params.get("exceptionDetails", {})
                        ex = det.get("exception", {})
                        text = ex.get("description") or det.get("text") or str(det)
                        self.page_errors.append(text)
                    elif method == "Network.requestWillBeSent":
                        self.req_urls[params.get("requestId")] = params.get("request", {}).get("url", "")
                    elif method == "Network.responseReceived":
                        resp = params.get("response", {})
                        status = resp.get("status", 0)
                        url = resp.get("url", "")
                        if status >= 400:
                            self.http_errors.append({"status": status, "url": url})
        except asyncio.CancelledError:
            pass
        except Exception:
            pass

    async def send(self, method: str, params: dict = None, timeout: float = 20.0):
        self.msg_id += 1
        mid = self.msg_id
        fut = asyncio.get_event_loop().create_future()
        self.pending[mid] = fut
        payload = {"id": mid, "method": method}
        if params:
            payload["params"] = params
        await self.ws.send(json.dumps(payload))
        return await asyncio.wait_for(fut, timeout=timeout)

    def clear_errors(self):
        self.console_errors.clear()
        self.page_errors.clear()
        self.http_errors.clear()

    def get_errors(self):
        return {
            "console_errors": list(self.console_errors),
            "page_errors": list(self.page_errors),
            "http_errors": list(self.http_errors),
        }

    async def set_viewport(self, width: int, height: int, mobile: bool = False, dpr: float = 2.0):
        await self.send(
            "Emulation.setDeviceMetricsOverride",
            {
                "width": width,
                "height": height,
                "deviceScaleFactor": dpr,
                "mobile": mobile,
            },
        )

    async def eval(self, expr: str):
        res = await self.send(
            "Runtime.evaluate",
            {
                "expression": f"(async () => {{ {expr} }})()",
                "awaitPromise": True,
                "returnByValue": True,
            },
        )
        if "exceptionDetails" in res:
            raise RuntimeError(f"JS Exception: {res['exceptionDetails']}")
        return res.get("result", {}).get("value")

    async def goto(self, path: str, wait_s: float = 2.5):
        url = path if path.startswith("http") else f"{BASE_URL}{path}"
        await self.send("Page.navigate", {"url": url})
        await asyncio.sleep(wait_s)

    async def inject_auth(self):
        jwt = get_jwt()
        await self.goto("/", wait_s=1.0)
        await self.eval(
            f"""
            localStorage.setItem('pa_token', {json.dumps(jwt)});
            sessionStorage.setItem('pa_token', {json.dumps(jwt)});
            """
        )

    async def set_theme(self, mode: str):
        # mode: 'light' | 'dark'
        await self.eval(
            f"""
            localStorage.setItem('an_theme', {json.dumps(mode)});
            if ({json.dumps(mode)} === 'dark') {{
                document.documentElement.classList.add('dark');
                document.documentElement.setAttribute('data-theme', 'dark');
            }} else {{
                document.documentElement.classList.remove('dark');
                document.documentElement.setAttribute('data-theme', 'light');
            }}
            """
        )
        await asyncio.sleep(0.3)

    async def screenshot(self, name: str, full_page: bool = False) -> str:
        params = {"format": "png"}
        if full_page:
            metrics = await self.send("Page.getLayoutMetrics")
            cs = metrics.get("contentSize", {})
            params["clip"] = {
                "x": 0,
                "y": 0,
                "width": cs.get("width", 1440),
                "height": min(cs.get("height", 900), 6000),
                "scale": 1,
            }
            params["captureBeyondViewport"] = True
        res = await self.send("Page.captureScreenshot", params)
        data = base64.b64decode(res["data"])
        p = OUT_DIR / f"{name}.png"
        p.write_bytes(data)
        return str(p)

    async def click_point(self, x: float, y: float):
        await self.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
        await self.send("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1})
        await self.send("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1})

    async def hover_point(self, x: float, y: float):
        await self.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})

    async def click_by_text(self, text: str, selector: str = "button, a, [role='tab'], [role='menuitem'], [role='option']", exact: bool = False, index: int = 0) -> dict:
        info = await self.eval(
            f"""
            const els = Array.from(document.querySelectorAll({json.dumps(selector)}));
            const target = {json.dumps(text)}.trim().toLowerCase();
            const matches = els.filter(el => {{
                const rect = el.getBoundingClientRect();
                if (rect.width === 0 || rect.height === 0) return false;
                const style = getComputedStyle(el);
                if (style.visibility === 'hidden' || style.display === 'none' || parseFloat(style.opacity) === 0) return false;
                const t = (el.innerText || el.textContent || el.getAttribute('aria-label') || '').trim().replace(/\\s+/g, ' ').toLowerCase();
                return {json.dumps(exact)} ? t === target : t.includes(target);
            }});
            const el = matches[{index}];
            if (!el) return {{ ok: false, count: matches.length }};
            el.scrollIntoView({{ block: 'center', inline: 'center' }});
            const r = el.getBoundingClientRect();
            return {{ ok: true, count: matches.length, x: r.left + r.width / 2, y: r.top + r.height / 2, text: (el.innerText || el.textContent || '').trim() }};
            """
        )
        if not info or not info.get("ok"):
            return info or {"ok": False}
        await asyncio.sleep(0.15)
        # Re-read rect after scrollIntoView
        info2 = await self.eval(
            f"""
            const els = Array.from(document.querySelectorAll({json.dumps(selector)}));
            const target = {json.dumps(text)}.trim().toLowerCase();
            const matches = els.filter(el => {{
                const rect = el.getBoundingClientRect();
                if (rect.width === 0 || rect.height === 0) return false;
                const style = getComputedStyle(el);
                if (style.visibility === 'hidden' || style.display === 'none' || parseFloat(style.opacity) === 0) return false;
                const t = (el.innerText || el.textContent || el.getAttribute('aria-label') || '').trim().replace(/\\s+/g, ' ').toLowerCase();
                return {json.dumps(exact)} ? t === target : t.includes(target);
            }});
            const el = matches[{index}];
            const r = el.getBoundingClientRect();
            return {{ ok: true, x: r.left + r.width / 2, y: r.top + r.height / 2, text: (el.innerText || el.textContent || '').trim() }};
            """
        )
        await self.click_point(info2["x"], info2["y"])
        return info2

    async def layout_audit(self) -> dict:
        return await self.eval(
            """
            const docW = document.documentElement.scrollWidth;
            const winW = window.innerWidth;
            const stuckDroplets = Array.from(document.querySelectorAll('.glass-droplet[data-lifted="true"]')).length;
            const emptySkeletons = Array.from(document.querySelectorAll('.animate-pulse')).filter(el => {
                const r = el.getBoundingClientRect();
                return r.width > 20 && r.height > 10;
            }).length;
            const reactErrors = document.body.innerText.includes('Something went wrong') || document.body.innerText.includes('ErrorBoundary');
            // Find elements overflowing viewport horizontally
            const overflowing = [];
            for (const el of document.querySelectorAll('*')) {
                const r = el.getBoundingClientRect();
                if (r.width > 0 && r.height > 0 && r.right > winW + 2) {
                    const style = getComputedStyle(el);
                    if (style.position !== 'fixed' && style.visibility !== 'hidden') {
                        // check if inside overflow-x-auto/scroll/hidden ancestor
                        let p = el.parentElement;
                        let clipped = false;
                        while (p && p !== document.body) {
                            const ps = getComputedStyle(p);
                            if (['auto', 'scroll', 'hidden', 'clip'].includes(ps.overflowX)) {
                                clipped = true;
                                break;
                            }
                            p = p.parentElement;
                        }
                        if (!clipped) {
                            overflowing.push({
                                tag: el.tagName,
                                cls: (el.className || '').toString().slice(0, 80),
                                right: Math.round(r.right),
                                winW
                            });
                            if (overflowing.length >= 5) break;
                        }
                    }
                }
            }
            return {
                scrollWidth: docW,
                innerWidth: winW,
                horizontalOverflow: docW > winW + 1,
                stuckDroplets,
                activeSkeletons: emptySkeletons,
                reactErrors,
                overflowing
            };
            """
        )

    async def close(self):
        if self._reader_task:
            self._reader_task.cancel()
        if self.ws:
            await self.ws.close()
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except Exception:
                self.proc.kill()
