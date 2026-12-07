"use client";

import { api, timeAgo } from "@/lib/api";
import { Empty, Loading, PageHead, useData } from "@/components/ui";

export default function Notifications() {
  const { data, loading, reload } = useData(() => api("/api/notifications"));
  async function readAll() {
    await api("/api/notifications/read-all", { method: "POST" });
    reload();
  }
  return (
    <>
      <PageHead title="Notifications" subtitle="Alerts about forecasts, uploads, transfers and your account.">
        <button className="btn" onClick={readAll}>Mark all as read</button>
      </PageHead>
      <div className="card">
        {loading && !data ? <Loading /> : !data?.length ? <Empty icon="🔔" title="No notifications" /> : (
          <table className="table">
            <tbody>
              {data.map((n) => (
                <tr key={n.id} style={{ background: n.is_read ? undefined : "var(--primary-50)" }}>
                  <td style={{ width: 18 }}>{!n.is_read && <span style={{ display: "inline-block", width: 8, height: 8, borderRadius: 9, background: "var(--primary)" }} />}</td>
                  <td style={{ fontWeight: n.is_read ? 400 : 600 }}>{n.message}</td>
                  <td className="right muted nowrap">{timeAgo(n.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
