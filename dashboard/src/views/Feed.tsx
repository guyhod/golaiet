import type { TrackerDetail } from "../api";
import { formatWhen, trackerPath } from "../api";
import { usePolled } from "../polled";
import { Observations } from "./Observations";
import type { ViewProps } from "./index";

/** The generic view: latest judgment on top, then the observations with their sources. */
export function Feed({ slug, params, onClose }: ViewProps) {
  const { data: detail, error } = usePolled<TrackerDetail>(trackerPath(slug, "limit=50", params));

  if (error) return <p className="empty">Cannot load {slug}: {error}</p>;
  if (!detail) return <p className="empty">Loading {slug}…</p>;
  const judged = detail.latest_assessment;

  return (
    <article className="feed">
      <div className="feed-head">
        <h1>{detail.title}</h1>
        <span className={`level lvl-${detail.level_rank}`}>{detail.level ?? "unjudged"}</span>
        <button className="close" onClick={onClose} aria-label="close">×</button>
      </div>
      <p className="brief">{detail.brief}</p>

      <section className={`judgment lvl-${detail.level_rank}`}>
        {judged ? (
          <>
            <div className="muted small">
              judged {formatWhen(judged.at)}
              {judged.state.score != null ? ` · score ${judged.state.score}` : ""}
              {judged.evidence_ids.length ? ` · on ${judged.evidence_ids.length} observations` : ""}
            </div>
            <p>{judged.reason}</p>
          </>
        ) : (
          <p className="muted">No judgment yet; the first assess run writes one.</p>
        )}
      </section>

      <Observations observations={detail.recent_observations} evidenceIds={judged?.evidence_ids} shownId={params.observation} />
    </article>
  );
}
