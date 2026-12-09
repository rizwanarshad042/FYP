"use client";

import { api, fmtDate, rs } from "@/lib/api";
import { Empty, ErrorBox, Loading, PageHead, Stat, useData } from "@/components/ui";

export default function AdminEarnings() {
  const { data, error, loading } = useData(() => api("/api/admin/earnings"));

  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox error={error} />;

  return (
    <>
      <PageHead
        title="Earnings"
        subtitle="Successful payments received from businesses upgrading to the paid plan. Payments are simulated in this version."
      />
      <div className="grid g3" style={{ marginBottom: 16 }}>
        <Stat label="Total earnings" value={rs(data.total_earnings)} />
        <Stat tone="info" label="Successful payments" value={data.successful_payments} />
        <Stat tone="ok" label="Paying businesses" value={data.paying_businesses} />
      </div>
      <div className="card">
        <div className="card-head"><h2>Paid account payments</h2></div>
        <div className="card-body">
          {!data.payments.length ? <Empty title="No successful payments yet" /> : (
            <table className="table">
              <thead>
                <tr><th>Business</th><th>Payment date</th><th className="right">Amount</th></tr>
              </thead>
              <tbody>
                {data.payments.map((payment) => (
                  <tr key={payment.id}>
                    <td style={{ fontWeight: 600 }}>{payment.business_name}</td>
                    <td>{fmtDate(payment.created_at, true)}</td>
                    <td className="right">{rs(payment.amount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </>
  );
}
