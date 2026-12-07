"use client";

import { useEffect, useState } from "react";
import { api, timeAgo } from "@/lib/api";
import { Spinner, useToast } from "./ui";

/** "Run forecast" button that starts the background job and polls it (forecast + recommendations). */
export default function ForecastRunner({ onDone }) {
  const toast = useToast();
  const [job, setJob] = useState(null);

  useEffect(() => {
    api("/api/forecasts/jobs/latest").then(setJob).catch(() => {});
  }, []);

  const running = job && ["queued", "running"].includes(job.status);
  useEffect(() => {
    if (!running) return;
    const t = setInterval(async () => {
      const j = await api(`/api/forecasts/jobs/${job.id}`).catch(() => null);
      if (j && !["queued", "running"].includes(j.status)) {
        setJob(j);
        if (j.status === "completed") toast("Forecast and recommendations updated");
        else toast(j.message || "Forecast failed", "error");
        onDone?.();
      }
    }, 1500);
    return () => clearInterval(t);
  }, [running, job?.id, toast, onDone]);

  async function run() {
    try {
      setJob(await api("/api/forecasts/run", { method: "POST" }));
    } catch (e) {
      toast(e.message, "error");
    }
  }

  return (
    <div className="row">
      {job && !running && (
        <span className="small muted">
          Last run {timeAgo(job.finished_at || job.created_at)}{job.status === "failed" ? " (failed)" : ""}
        </span>
      )}
      <button className="btn primary" onClick={run} disabled={running}>
        {running ? <><Spinner /> Forecasting...</> : "↻ Run forecast"}
      </button>
    </div>
  );
}
