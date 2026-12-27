import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowUpRight,
  ChevronDown,
  ChevronUp,
  Eye,
  EyeOff,
  FileText,
  Radar,
  Send,
} from "lucide-react";
import clsx from "clsx";
import { telegramAlertsApi } from "@/api/telegramAlertsApi";
import { useAppPath } from "@/lib/useAppNavigate";
import { SegmentedControl } from "@/components/SegmentedControl";
import { StockDeepDiveModal } from "@/components/StockDeepDiveModal";
import type { TelegramFilingPreviewItem } from "@/types/telegramAlerts";

type PreviewTab = "digest" | "filings";

/** MarkdownV2 preview: strip escapes and bold markers for plain display. */
function plain(md: string): string {
  return md.replace(/\\(.)/g, "$1").replace(/\*/g, "");
}

interface ParsedDigestSetup {
  rank: number;
  symbol: string;
  dayPct: string | null;
  setupNote: string;
  entry: string | null;
  stop: string | null;
  risk: string | null;
  rawDetail: string | null;
}

interface ParsedDigest {
  headline: string | null;
  metaLines: string[];
  setups: ParsedDigestSetup[];
  sections: Array<{ heading: string; lines: string[] }>;
}

/**
 * Parse the Telegram scanner digest text into structured headline, numbered
 * setup cards (symbol, day %, setup note, buy/entry, stop, risk %), and any
 * extra digest sections — matching the exact Telegram message structure.
 */
function parseScannerDigest(rawMd: string): ParsedDigest {
  const text = plain(rawMd);
  const lines = text.split("\n").map((l) => l.trimEnd());

  let headline: string | null = null;
  const metaLines: string[] = [];
  const setups: ParsedDigestSetup[] = [];
  const sections: Array<{ heading: string; lines: string[] }> = [];
  let currentSection: { heading: string; lines: string[] } | null = null;

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]!.trim();
    if (!line) continue;

    if (!headline) {
      headline = line;
      continue;
    }

    // Numbered setup line: "1. GLAND +0.2% · 4.9% below 52W high"
    const numMatch = line.match(
      /^(\d+)\.\s+([A-Z0-9&_-]+)\s+([+-−]?\d+(?:\.\d+)?%)?(?:\s*[·•—-]\s*(.*))?$/
    );
    if (numMatch) {
      const rank = Number(numMatch[1]);
      const symbol = numMatch[2]!;
      const dayPct = numMatch[3] ?? null;
      const setupNote = (numMatch[4] ?? "").trim();

      // Peek next indented detail line: "buy above ₹3,534 · stop ₹3,349 (20-EMA) · risk 5%"
      let entry: string | null = null;
      let stop: string | null = null;
      let risk: string | null = null;
      let rawDetail: string | null = null;
      const nextRaw = lines[i + 1];
      if (nextRaw && /^\s+/.test(nextRaw) && nextRaw.trim()) {
        rawDetail = nextRaw.trim();
        i += 1;
        const parts = rawDetail.split(/\s*·\s*/);
        for (const p of parts) {
          if (/^(buy|entry)/i.test(p)) entry = p;
          else if (/^stop/i.test(p)) stop = p;
          else if (/^risk/i.test(p)) risk = p;
        }
      }
      setups.push({ rank, symbol, dayPct, setupNote, entry, stop, risk, rawDetail });
      continue;
    }

    // Any extra section header after setups have started
    if (setups.length > 0) {
      if (line.endsWith(":") || /^[🟢🟡🔴⚡📊📌📈📉]/.test(line)) {
        currentSection = { heading: line.replace(/:$/, ""), lines: [] };
        sections.push(currentSection);
      } else if (currentSection) {
        currentSection.lines.push(line);
      } else {
        currentSection = { heading: "Notes", lines: [line] };
        sections.push(currentSection);
      }
      continue;
    }

    metaLines.push(line);
  }

  return { headline, metaLines, setups, sections };
}

function riskChipTone(risk: string): string {
  const m = risk.match(/(\d+(?:\.\d+)?)/);
  const n = m ? Number(m[1]) : NaN;
  if (!Number.isFinite(n)) return "chip chip-neutral";
  if (n <= 5) return "chip chip-pos";
  if (n <= 8) return "chip chip-warn";
  return "chip chip-neg";
}

function pctTone(pct: string | null): string {
  if (!pct) return "text-muted";
  if (pct.startsWith("+")) return "bg-pos/15 text-pos-strong dark:text-pos";
  if (pct.startsWith("-") || pct.startsWith("−")) return "bg-neg/15 text-neg-strong dark:text-neg";
  return "bg-fg/[0.07] dark:bg-white/[0.09] text-muted";
}

function fmtShortWhen(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-IN", { day: "2-digit", month: "short" });
}

const COUNT_META: Record<string, { label: string; route: string }> = {
  breakout: { label: "Breakout", route: "/analyze?tab=breakout" },
  in_trend: { label: "Uptrend", route: "/analyze?tab=trend-template&sub=in-trend" },
  downtrend: { label: "Downtrend", route: "/analyze?tab=trend-template&sub=downtrend" },
  trend_template: { label: "Trend Template", route: "/analyze?tab=trend-template&sub=template" },
  recovery: { label: "Recovery", route: "/analyze?tab=recovery" },
  turnaround: { label: "Turnaround", route: "/analyze?tab=turnaround" },
  ipo: { label: "IPO", route: "/analyze?tab=ipo" },
};

function FilingCard({
  item,
  onSelectSymbol,
}: {
  item: TelegramFilingPreviewItem;
  onSelectSymbol: (sym: string) => void;
}) {
  const pending = !item.sent_at;
  return (
    <div
      className={clsx(
        "glass-well p-3 border-l-[3px] flex flex-col gap-1.5 transition-colors hover:border-line-strong",
        item.big
          ? "border-l-brand"
          : pending
            ? "border-l-warn"
            : "border-l-pos/70"
      )}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5 min-w-0">
          <button
            type="button"
            onClick={() => onSelectSymbol(item.symbol)}
            className="text-xs font-semibold text-fg hover:text-brand transition-colors"
          >
            {item.symbol}
          </button>
          {item.in_holdings ? (
            <span className="chip chip-brand text-[10px]">Held</span>
          ) : null}
          {item.category ? (
            <span className="chip chip-neutral text-[10px] capitalize">
              {item.category.replace(/_/g, " ")}
            </span>
          ) : null}
          {item.big ? (
            <span className="chip chip-warn text-[10px]">Material</span>
          ) : null}
          <span
            className={clsx(
              "text-[10px] font-medium px-2 py-0.5 rounded-full",
              pending
                ? "bg-amber-500/15 text-amber-700 dark:text-amber-300"
                : "bg-pos/15 text-pos-strong dark:text-pos"
            )}
          >
            {pending ? "Pending send" : `Sent ${fmtShortWhen(item.sent_at)}`}
          </span>
        </div>

        <div className="flex items-center gap-2 text-[11px] text-muted shrink-0">
          {item.filed_at ? (
            <span className="tabular-nums">{fmtShortWhen(item.filed_at)}</span>
          ) : null}
          {item.url ? (
            <a
              href={item.url}
              target="_blank"
              rel="noreferrer"
              className="text-brand font-medium hover:underline inline-flex items-center gap-0.5"
            >
              <span>Filing</span>
              <ArrowUpRight size={11} aria-hidden />
            </a>
          ) : null}
        </div>
      </div>

      <p className="text-xs font-medium text-fg/95 leading-snug">{item.headline}</p>

      {item.points && item.points.length > 0 ? (
        <ul className="list-disc pl-4 space-y-0.5 text-[11px] text-muted leading-snug">
          {item.points.slice(0, 3).map((pt, idx) => (
            <li key={idx}>{pt}</li>
          ))}
        </ul>
      ) : item.short ? (
        <p className="text-[11px] text-muted leading-snug">{item.short}</p>
      ) : null}

      {item.verdict ? (
        <div className="pt-1 border-t border-line/60 text-[11px] text-fg/85">
          <strong className="text-brand font-semibold">Takeaway:</strong> {item.verdict}
        </div>
      ) : null}
    </div>
  );
}

export function TelegramAlertsCard() {
  const queryClient = useQueryClient();
  const { navigate } = useAppPath();
  const [setupOpen, setSetupOpen] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewTab, setPreviewTab] = useState<PreviewTab>("digest");
  const [showRawText, setShowRawText] = useState(false);
  const [deepDiveSymbol, setDeepDiveSymbol] = useState<string | null>(null);

  const status = useQuery({
    queryKey: ["telegram-alerts", "status"],
    queryFn: telegramAlertsApi.status,
    staleTime: 60_000,
  });
  const digestPreview = useMutation({
    mutationFn: telegramAlertsApi.previewScannerDigest,
  });
  const filingsPreview = useQuery({
    queryKey: ["telegram-alerts", "filings-preview"],
    queryFn: () => telegramAlertsApi.previewFilings(15),
    enabled: previewOpen && previewTab === "filings",
    staleTime: 60_000,
  });

  const sendNotification = useMutation({
    mutationFn: telegramAlertsApi.sendScannerDigest,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["telegram-alerts", "status"] });
    },
  });

  const sendFilings = useMutation({
    mutationFn: telegramAlertsApi.sendFilings,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["telegram-alerts", "filings-preview"] });
    },
  });

  const parsedDigest = useMemo(
    () => (digestPreview.data?.preview ? parseScannerDigest(digestPreview.data.preview) : null),
    [digestPreview.data?.preview]
  );

  function togglePreview() {
    const next = !previewOpen;
    setPreviewOpen(next);
    if (next && previewTab === "digest" && !digestPreview.data && !digestPreview.isPending) {
      digestPreview.mutate();
    }
  }

  function handlePreviewTabChange(nextTab: PreviewTab) {
    setPreviewTab(nextTab);
    if (nextTab === "digest" && !digestPreview.data && !digestPreview.isPending) {
      digestPreview.mutate();
    }
  }

  const s = status.data;
  const configured = !!s?.configured;

  const countChips = useMemo(() => {
    const counts = digestPreview.data?.counts;
    if (!counts) return [];
    return Object.entries(counts)
      .filter(([, n]) => typeof n === "number" && n > 0)
      .map(([k, n]) => {
        const meta = COUNT_META[k];
        return {
          key: k,
          label: meta?.label ?? k.replace(/_/g, " "),
          route: meta?.route ?? "/analyze?tab=breakout",
          n,
        };
      });
  }, [digestPreview.data?.counts]);

  return (
    <section className="card px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2 min-w-0">
          <span
            className={clsx(
              "h-2 w-2 rounded-full shrink-0",
              configured ? "bg-pos" : "bg-muted/60"
            )}
            aria-hidden
          />
          <h3 className="text-xs font-semibold text-fg">Telegram alerts</h3>
          {s ? (
            <span className={clsx("chip", configured ? "chip-pos" : "chip-neutral")}>
              {configured ? "Configured" : "Not configured"}
            </span>
          ) : status.isLoading ? (
            <span className="text-[11px] text-muted">Loading…</span>
          ) : status.isError ? (
            <span className="text-[11px] text-neg">Status unavailable</span>
          ) : null}
          {s && configured ? (
            <span className="hidden sm:inline text-[11px] text-muted truncate">
              Bot {s.token_masked} → {s.chat_id_masked}
              {s.last_run
                ? ` · last run ${new Date(s.last_run.at).toLocaleString()} (${s.last_run.sent} sent)`
                : " · no runs yet"}
            </span>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center gap-1.5 shrink-0">
          <button
            type="button"
            className="inline-flex items-center gap-1.5 rounded-full border border-line px-3 py-1 text-xs font-medium hover:bg-hover disabled:opacity-50 transition-colors"
            disabled={digestPreview.isPending}
            onClick={togglePreview}
            aria-expanded={previewOpen}
          >
            {previewOpen ? <EyeOff size={12} aria-hidden /> : <Eye size={12} aria-hidden />}
            {digestPreview.isPending ? "Building…" : previewOpen ? "Hide preview" : "Preview"}
          </button>
          <button
            type="button"
            className="inline-flex items-center gap-1 rounded-full bg-brand px-3 py-1 text-xs font-semibold text-on-brand hover:bg-brand-hover disabled:opacity-50 transition-colors"
            disabled={!configured || sendNotification.isPending}
            title={configured ? "Send the latest scanner digest now" : "Configure Telegram env vars first"}
            onClick={() => sendNotification.mutate()}
          >
            <Send size={12} /> {sendNotification.isPending ? "Sending…" : "Scanner digest"}
          </button>
          <button
            type="button"
            className="inline-flex items-center gap-1 rounded-full bg-brand px-3 py-1 text-xs font-semibold text-on-brand hover:bg-brand-hover disabled:opacity-50 transition-colors"
            disabled={!configured || sendFilings.isPending}
            title={configured ? "Send new company filings now" : "Configure Telegram env vars first"}
            onClick={() => sendFilings.mutate()}
          >
            <Send size={12} /> {sendFilings.isPending ? "Sending…" : "Company filings"}
          </button>
          {s && !configured ? (
            <button
              type="button"
              onClick={() => setSetupOpen((v) => !v)}
              aria-expanded={setupOpen}
              className="inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs text-muted hover:text-fg hover:bg-hover transition-colors"
            >
              Setup
              {setupOpen ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
            </button>
          ) : null}
        </div>
      </div>

      {setupOpen && s && !configured ? (
        <div className="mt-2.5 pt-2.5 border-t border-line text-xs text-muted">
          <p className="mb-1">
            Set these on the backend (server-side only; tokens never reach the browser) and restart:
          </p>
          <ul className="list-disc pl-5 font-mono text-[11px] space-y-0.5">
            <li>TELEGRAM_BOT_TOKEN {s.token_set ? "(set)" : "(missing)"}</li>
            <li>TELEGRAM_CHAT_ID {s.chat_id_set ? "(set)" : "(missing)"}</li>
            <li>TELEGRAM_ALERTS_ENABLED=true {s.enabled_flag ? "" : "(currently off)"}</li>
            <li>TELEGRAM_APP_URL (optional, link in messages)</li>
          </ul>
        </div>
      ) : null}

      {sendNotification.data ? (
        <p className={clsx("mt-2 text-xs", sendNotification.data.sent ? "text-pos" : "text-neg")}>
          {sendNotification.data.sent
            ? `Latest full scanner digest sent${sendNotification.data.llm_summary.used ? " with an AI summary line" : ""}.`
            : `Scanner digest failed: ${sendNotification.data.errors.join(", ") || "unknown"}`}
        </p>
      ) : null}
      {sendNotification.isError ? (
        <p className="mt-2 text-xs text-neg">{(sendNotification.error as Error).message}</p>
      ) : null}
      {sendFilings.data ? (
        <p
          className={clsx(
            "mt-2 text-xs",
            sendFilings.data.sent ? "text-pos" : sendFilings.data.error || sendFilings.data.skipped ? "text-neg" : "text-muted"
          )}
        >
          {sendFilings.data.sent
            ? `Company filings sent (${sendFilings.data.filings} filing(s)).`
            : sendFilings.data.error || sendFilings.data.skipped
              ? `Company filings failed: ${sendFilings.data.error ?? sendFilings.data.skipped}`
              : "No new company filings to send."}
        </p>
      ) : null}
      {sendFilings.isError ? (
        <p className="mt-2 text-xs text-neg">{(sendFilings.error as Error).message}</p>
      ) : null}

      {/* Structured Tabbed Preview Drawer: Scanner digest | Company filings */}
      {previewOpen ? (
        <div className="mt-3 pt-3 border-t border-line space-y-3 glass-tab-enter">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <SegmentedControl<PreviewTab>
              value={previewTab}
              onChange={handlePreviewTabChange}
              size="sm"
              aria-label="Telegram preview type"
              options={[
                { value: "digest", label: "Scanner digest", icon: <Radar /> },
                {
                  value: "filings",
                  label:
                    filingsPreview.data != null
                      ? `Company filings · ${filingsPreview.data.items.length}`
                      : "Company filings",
                  icon: <FileText />,
                },
              ]}
            />

            {previewTab === "digest" && digestPreview.data?.preview ? (
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => digestPreview.mutate()}
                  disabled={digestPreview.isPending}
                  className="btn-ghost btn-sm rounded-full text-[11px]"
                >
                  {digestPreview.isPending ? "Refreshing…" : "Refresh"}
                </button>
                <button
                  type="button"
                  onClick={() => setShowRawText((v) => !v)}
                  className="btn-ghost btn-sm rounded-full text-[11px]"
                >
                  {showRawText ? "Card view" : "Raw text"}
                </button>
              </div>
            ) : previewTab === "filings" ? (
              <button
                type="button"
                onClick={() => void filingsPreview.refetch()}
                disabled={filingsPreview.isFetching}
                className="btn-ghost btn-sm rounded-full text-[11px]"
              >
                {filingsPreview.isFetching ? "Refreshing…" : "Refresh"}
              </button>
            ) : null}
          </div>

          {/* Tab 1: Structured Scanner Digest Preview */}
          {previewTab === "digest" ? (
            digestPreview.isPending && !digestPreview.data ? (
              <div className="space-y-2">
                <div className="glass-well h-12 animate-pulse" />
                <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                  <div className="glass-well h-20 animate-pulse" />
                  <div className="glass-well h-20 animate-pulse" />
                </div>
              </div>
            ) : digestPreview.isError ? (
              <p className="text-xs text-neg">{(digestPreview.error as Error).message}</p>
            ) : !digestPreview.data?.preview || !parsedDigest ? (
              <div className="glass-well p-4 text-center text-xs text-muted">
                No scanner digest is available yet.
              </div>
            ) : showRawText ? (
              <pre className="whitespace-pre-wrap rounded-xl border border-line bg-subtle p-3 text-[11px] leading-relaxed font-mono text-fg/90">
                {plain(digestPreview.data.preview)}
              </pre>
            ) : (
              <div className="space-y-3">
                {/* Headline & Clickable Scanner Match Counts Banner */}
                <div className="glass-well p-3 flex flex-col gap-2.5">
                  <div className="text-xs font-semibold text-fg">
                    {parsedDigest.headline}
                  </div>
                  {parsedDigest.metaLines.length > 0 ? (
                    <div className="space-y-0.5 text-[11px] text-muted leading-snug">
                      {parsedDigest.metaLines.map((line, i) => (
                        <p key={i}>{line}</p>
                      ))}
                    </div>
                  ) : null}
                  {countChips.length > 0 ? (
                    <div className="pt-2 border-t border-line/60 flex flex-wrap items-center gap-1.5">
                      <span className="text-[10px] font-semibold uppercase tracking-wider text-muted mr-1">
                        Scanner matches (click to open):
                      </span>
                      {countChips.map((c) => (
                        <button
                          key={c.key}
                          type="button"
                          onClick={() => navigate(c.route)}
                          title={`Open ${c.label} scanner (${c.n} matches)`}
                          className="inline-flex items-center gap-1 rounded-full border border-line bg-card px-2.5 py-0.5 text-[11px] font-medium text-fg hover:border-brand hover:text-brand transition-colors tabular-nums capitalize"
                        >
                          <span>{c.label}</span>
                          <span className="text-muted">· {c.n}</span>
                          <ArrowUpRight size={11} className="opacity-70" aria-hidden />
                        </button>
                      ))}
                    </div>
                  ) : null}
                </div>

                {/* Numbered Setup Cards (exact structure of Telegram digest) */}
                {parsedDigest.setups.length > 0 ? (
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                    {parsedDigest.setups.map((st) => (
                      <div
                        key={`${st.rank}-${st.symbol}`}
                        className="glass-well p-3 flex flex-col gap-2 transition-colors hover:border-line-strong"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-2 min-w-0">
                            <span className="w-5 h-5 rounded-full bg-brand/15 text-brand text-[10px] font-bold inline-flex items-center justify-center shrink-0 tabular-nums">
                              {st.rank}
                            </span>
                            <button
                              type="button"
                              onClick={() => setDeepDiveSymbol(st.symbol)}
                              className="text-xs font-semibold text-fg hover:text-brand transition-colors truncate"
                              title={`Open ${st.symbol} deep dive`}
                            >
                              {st.symbol}
                            </button>
                            {st.dayPct ? (
                              <span
                                className={clsx(
                                  "text-[10px] font-semibold px-1.5 py-0.5 rounded-full tabular-nums shrink-0",
                                  pctTone(st.dayPct)
                                )}
                              >
                                {st.dayPct}
                              </span>
                            ) : null}
                          </div>
                          <button
                            type="button"
                            onClick={() => setDeepDiveSymbol(st.symbol)}
                            className="text-[11px] font-medium text-brand hover:underline inline-flex items-center gap-0.5 shrink-0"
                          >
                            <span>Inspect</span>
                            <ArrowUpRight size={11} aria-hidden />
                          </button>
                        </div>

                        {st.setupNote ? (
                          <p className="text-[11px] text-muted leading-snug">{st.setupNote}</p>
                        ) : null}

                        {st.entry || st.stop || st.risk ? (
                          <div className="flex flex-wrap items-center gap-1.5 pt-1 border-t border-line/60 text-[11px] tabular-nums">
                            {st.entry ? (
                              <span className="chip chip-brand">{st.entry}</span>
                            ) : null}
                            {st.stop ? (
                              <span className="chip chip-neutral">{st.stop}</span>
                            ) : null}
                            {st.risk ? (
                              <span className={riskChipTone(st.risk)}>{st.risk}</span>
                            ) : null}
                          </div>
                        ) : st.rawDetail ? (
                          <p className="text-[11px] text-fg/80 pt-1 border-t border-line/60 tabular-nums">
                            {st.rawDetail}
                          </p>
                        ) : null}
                      </div>
                    ))}
                  </div>
                ) : null}

                {/* Additional Digest Sections (if any) */}
                {parsedDigest.sections.length > 0 ? (
                  <div className="space-y-2">
                    {parsedDigest.sections.map((sec, idx) => (
                      <div key={idx} className="glass-well p-3 space-y-1">
                        <div className="text-[11px] font-semibold text-fg">{sec.heading}</div>
                        <ul className="space-y-0.5 text-[11px] text-muted leading-snug">
                          {sec.lines.map((l, j) => (
                            <li key={j}>{l}</li>
                          ))}
                        </ul>
                      </div>
                    ))}
                  </div>
                ) : null}
              </div>
            )
          ) : (
            /* Tab 2: Structured Company Filings Preview */
            filingsPreview.isLoading ? (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                <div className="glass-well h-24 animate-pulse" />
                <div className="glass-well h-24 animate-pulse" />
              </div>
            ) : filingsPreview.isError ? (
              <p className="text-xs text-neg">
                {(filingsPreview.error as Error).message}
              </p>
            ) : !filingsPreview.data || filingsPreview.data.items.length === 0 ? (
              <div className="glass-well p-5 text-center text-xs text-muted">
                No recent material company filings stored yet.
              </div>
            ) : (
              <div className="space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted">
                  <span>
                    {filingsPreview.data.pending_count > 0
                      ? `${filingsPreview.data.pending_count} unsent filing(s) queued for Telegram · showing latest ${filingsPreview.data.items.length}`
                      : `All caught up (0 unsent) · showing latest ${filingsPreview.data.items.length} tracked filings`}
                  </span>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                  {filingsPreview.data.items.map((item) => (
                    <FilingCard
                      key={item.id}
                      item={item}
                      onSelectSymbol={setDeepDiveSymbol}
                    />
                  ))}
                </div>
              </div>
            )
          )}
        </div>
      ) : null}

      <StockDeepDiveModal
        symbol={deepDiveSymbol ?? ""}
        open={deepDiveSymbol != null}
        onClose={() => setDeepDiveSymbol(null)}
      />
    </section>
  );
}
