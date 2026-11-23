type Props = { label: string; value: string; helper: string }
export function StatCard({ label, value, helper }: Props) {
  return <section className="stat-card"><span className="muted">{label}</span><strong>{value}</strong><small>{helper}</small></section>
}
