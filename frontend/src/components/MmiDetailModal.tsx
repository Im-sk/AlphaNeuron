import { ExternalLink, X } from "lucide-react";
import type { Mmi } from "@/types/api";
import { MmiArc, ZONES, getZone } from "./MmiGauge";
import { GlassModal } from "@/components/GlassModal";

interface Props {
  mmi?: Mmi;
  open: boolean;
  onClose: () => void;
}

export function MmiDetailModal({ mmi, open, onClose }: Props) {
  const value = mmi?.value ?? null;
  const zone = value !== null ? getZone(value) : null;
  const zoneLabel = mmi?.zone ?? zone?.label ?? "Unknown";
  const zoneHex = zone?.color ?? "#64748b";
  const displayValue =
    value === null
      ? "—"
      : Number.isInteger(value)
      ? value.toFixed(0)
      : value.toFixed(2);
  const fetchedAt = mmi?.fetched_at
    ? new Date(mmi.fetched_at).toLocaleString()
    : null;

  return (
    <GlassModal
      open={open}
      onClose={onClose}
      panelClassName="max-w-lg p-6 rounded-3xl"
      labelledBy="mmi-detail-modal-title"
    >
      <button
        type="button"
        onClick={onClose}
        className="absolute top-4 right-4 text-muted hover:text-fg rounded-xl p-1.5 glass-control"
        aria-label="Close"
      >
        <X size={16} />
      </button>

      <div className="kpi-label">Market Mood Index</div>
      <h2 id="mmi-detail-modal-title" className="text-xl font-semibold mt-1">
        The market is in{" "}
        <span style={{ color: zoneHex }}>{zoneLabel}</span> zone
      </h2>

      <div className="mt-4 flex items-center gap-4">
        <MmiArc value={value} className="w-[200px] h-[130px]" showValue />
        <div className="min-w-0 flex-1">
          <div className="text-4xl font-semibold tabular-nums">
            {displayValue}
          </div>
          <div
            className="text-base font-medium mt-0.5"
            style={{ color: zoneHex }}
          >
            {zoneLabel}
          </div>
          {zone ? (
            <p className="text-sm text-muted mt-2">{zone.description}</p>
          ) : null}
        </div>
      </div>

      <div className="mt-5">
        <div className="kpi-label mb-2">Zones</div>
        <div className="space-y-1.5">
          {ZONES.map((z) => {
            const isCurrent = zone?.label === z.label;
            return (
              <div
                key={z.label}
                className={
                  "flex items-center gap-3 text-sm px-2.5 py-1.5 rounded-md " +
                  (isCurrent ? "bg-hover" : "")
                }
              >
                <span
                  className="w-2.5 h-2.5 rounded-full shrink-0"
                  style={{ background: z.color }}
                />
                <span className="font-medium w-28 shrink-0">{z.label}</span>
                <span className="text-muted w-20 tabular-nums shrink-0">
                  {z.from}–{z.to}
                </span>
                <span className="text-muted text-xs truncate">
                  {z.description}
                </span>
              </div>
            );
          })}
        </div>
      </div>

      <div
        className="mt-5 pt-4 flex items-center justify-between text-xs text-muted"
        style={{ borderTop: "1px solid var(--glass-border-b)" }}
      >
        <div>
          {fetchedAt ? <>Fetched {fetchedAt}</> : <>Source cached</>}
        </div>
        <a
          href="https://www.tickertape.in/market-mood-index"
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-1 hover:text-fg"
        >
          Tickertape MMI <ExternalLink size={12} />
        </a>
      </div>
    </GlassModal>
  );
}
