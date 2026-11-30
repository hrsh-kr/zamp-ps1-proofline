import type { Health, Loadable } from "../lib/api";
import { Pill, type PillTone } from "./Pill";

export function StatusPill({ health }: { health: Loadable<Health> }) {
  const [label, tone]: [string, PillTone] =
    health.state === "loading"
      ? ["Connecting to the engine…", "neutral"]
      : health.state === "error"
        ? ["Engine unreachable. Is `make up` running?", "rejected"]
        : health.data.status === "ok"
          ? ["All systems normal", "approved"]
          : ["Database down. Decisions paused", "held"];

  return (
    <span role="status">
      <Pill tone={tone}>
        <span className="size-1.5 rounded-full bg-current" aria-hidden />
        {label}
      </Pill>
    </span>
  );
}
