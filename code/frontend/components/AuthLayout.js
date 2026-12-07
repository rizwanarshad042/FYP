import Link from "next/link";

export default function AuthLayout({ children }) {
  return (
    <div className="auth">
      <div className="auth-side">
        <Link className="brand" style={{ padding: 0 }} href="/" aria-label="StockSense home">
          <div className="brand-mark">S</div>
          <div className="brand-name">StockSense</div>
        </Link>
        <div>
          <h2>Right stock, right branch, right price.</h2>
          <ul style={{ paddingLeft: 18, marginTop: 20, opacity: 0.95 }}>
            <li>Point of sale and live stock across all your branches</li>
            <li>Upload past sales from CSV or Excel in minutes</li>
            <li>Weekly demand forecasts for every size at every branch</li>
            <li>Transfer, markdown and reorder advice with the rupee impact explained</li>
          </ul>
        </div>
      </div>
      <div className="auth-form">
        <div className="auth-card">{children}</div>
      </div>
    </div>
  );
}
