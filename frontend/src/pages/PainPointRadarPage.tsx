import { useEffect, useState } from 'react'
import type { KeyboardEvent } from 'react'
import { useAppStore } from '../stores/appStore'
import { api } from '../services/api'
import type { PainPoint, Trend } from '../services/api'
import Eyebrow from '../components/Eyebrow'
import Spinner from '../components/Spinner'
import KpiCard from '../components/KpiCard'
import CompetitorSelect from '../components/CompetitorSelect'
import StatusBadge from '../components/StatusBadge'
import EvidencePanel from '../components/EvidencePanel'
import { heroStyle, thStyle } from '../styles/shared'
import { TREND_LABELS } from '../utils/evidence'

const BAR_COLORS = ['#003366', '#1a4d80', '#336699', '#99bbdd', '#c8982a']

function severityBadgeProps(sev: number) {
  if (sev >= 0.65)
    return { label: 'High', color: 'var(--status-red)', bg: 'var(--status-red-bg)' }
  if (sev >= 0.40)
    return { label: 'Medium', color: 'var(--status-orange)', bg: 'var(--status-orange-bg)' }
  return { label: 'Low', color: 'var(--status-green)', bg: 'var(--status-green-bg)' }
}

function trendBadgeProps(dir: Trend) {
  const label = TREND_LABELS[dir]
  if (dir === 'rising')
    return { label, color: 'var(--status-green)', bg: 'var(--status-green-bg)' }
  if (dir === 'declining')
    return { label, color: 'var(--status-red)', bg: 'var(--status-red-bg)' }
  if (dir === 'insufficient_data')
    return { label, color: 'var(--mid)', bg: 'transparent' }
  return { label, color: 'var(--primary-60)', bg: 'var(--primary-10)' }
}

function PainBarChart({ points }: { points: PainPoint[] }) {
  if (points.length === 0) return null
  const maxMentions = Math.max(...points.map((p) => p.mention_count), 1)
  const svgW     = 720
  const rowH     = 24
  const labelW   = 160
  const barAreaW = svgW - labelW - 48
  const svgH     = points.length * rowH + 12

  return (
    <svg
      viewBox={`0 0 ${svgW} ${svgH}`}
      width="100%"
      style={{ display: 'block' }}
    >
      {points.map((p, i) => {
        const barW  = Math.max(4, Math.round((p.mention_count / maxMentions) * barAreaW))
        const y     = i * rowH + 2
        const color = BAR_COLORS[i % BAR_COLORS.length]
        const raw   = p.topic_label.replace(/_/g, ' ')
        const label = raw.length > 24 ? raw.slice(0, 22) + '…' : raw
        return (
          <g key={p.topic_label}>
            <text
              x={labelW - 10}
              y={y + 14}
              textAnchor="end"
              style={{ fill: 'var(--mid)' }}
              fontSize={10}
              fontFamily="'Plus Jakarta Sans', sans-serif"
            >
              {label}
            </text>
            <rect
              x={labelW}
              y={y + 4}
              width={barW}
              height={rowH - 9}
              fill={color}
              rx={3}
            />
            <text
              x={labelW + barW + 7}
              y={y + 14}
              style={{ fill: 'var(--dark)' }}
              fontSize={10}
              fontFamily="'Plus Jakarta Sans', sans-serif"
            >
              {p.mention_count}
            </text>
          </g>
        )
      })}
    </svg>
  )
}

export default function PainPointRadarPage() {
  const { competitor } = useAppStore()
  const [points, setPoints] = useState<PainPoint[]>([])
  const [loading, setLoading] = useState(false)
  const [selectedTopic, setSelectedTopic] = useState<string | null>(null)

  // A topic name only means something for the competitor it came from.
  useEffect(() => { setSelectedTopic(null) }, [competitor])

  function toggleTopic(topic: string) {
    setSelectedTopic((current) => (current === topic ? null : topic))
  }

  function onRowKey(e: KeyboardEvent, topic: string) {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault()
      toggleTopic(topic)
    }
  }

  useEffect(() => {
    // Guard against out-of-order responses when the selection changes quickly.
    let cancelled = false
    setLoading(true)
    api.painPoints
      .get(competitor, 10)
      .then((r) => { if (!cancelled) setPoints(r.points) })
      .catch(() => { if (!cancelled) setPoints([]) })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [competitor])

  const totalMentions = points.reduce((s, p) => s + p.mention_count, 0)
  const avgSeverity =
    points.length > 0
      ? points.reduce((s, p) => s + p.avg_severity, 0) / points.length
      : 0
  const risingCount = points.filter((p) => p.trend_direction === 'rising').length

  return (
    <div>
      {/* ── Hero ─────────────────────────────────────────────────────────── */}
      <div style={heroStyle}>
        <div style={{ maxWidth: 'var(--max-width-dashboard)', margin: '0 auto' }}>
          <Eyebrow light>Pain Point Radar</Eyebrow>
          <h1
            style={{
              fontFamily: 'var(--fd)',
              fontSize: 36,
              fontWeight: 300,
              color: '#ffffff',
              margin: '0 0 6px',
            }}
          >
            Pain Point{' '}
            <em style={{ fontStyle: 'italic', color: 'var(--gold-light)' }}>
              Radar
            </em>
          </h1>
          <p
            style={{
              fontFamily: 'var(--fb)',
              fontSize: 13,
              color: 'rgba(255,255,255,0.45)',
              maxWidth: 560,
            }}
          >
            Rank what reviewers complain about by severity, with trends that are
            more than chance — so you know where to position your product.
          </p>
        </div>
      </div>

      {/* ── Body ─────────────────────────────────────────────────────────── */}
      <div style={{ backgroundColor: 'var(--light)', minHeight: '60vh' }}>
        <div
          style={{
            maxWidth: 'var(--max-width-dashboard)',
            margin: '0 auto',
            padding: '44px 48px',
            display: 'flex',
            flexDirection: 'column',
            gap: 32,
          }}
        >
          {/* Controls */}
          <div>
            <CompetitorSelect />
          </div>

          {loading && <Spinner />}

          {!loading && points.length === 0 && (
            <div
              style={{
                fontFamily: 'var(--fb)',
                fontSize: 13,
                color: 'var(--mid)',
                padding: '24px',
                backgroundColor: 'var(--white)',
                borderRadius: 'var(--radius-md)',
                border: '1px solid var(--primary-10)',
              }}
            >
              No pain point data found for <strong>{competitor}</strong>. Run the
              ingestion pipeline to populate the database.
            </div>
          )}

          {!loading && points.length > 0 && (
            <>
              {/* KPI row */}
              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: 'repeat(4, 1fr)',
                  gap: 16,
                }}
              >
                <KpiCard
                  label="Complaints"
                  value={totalMentions.toLocaleString()}
                  sub="across these pain points"
                />
                <KpiCard
                  label="Avg Severity"
                  value={`${Math.round(avgSeverity * 100)}%`}
                  sub="pain intensity score"
                />
                <KpiCard
                  label="Rising Topics"
                  value={String(risingCount)}
                  sub="beyond chance, last 30 days"
                  valueColor="var(--status-red)"
                />
                <KpiCard
                  label="Pain Clusters"
                  value={String(points.length)}
                  sub="unique topic groups"
                />
              </div>

              {/* Bar chart */}
              <section>
                <Eyebrow>Complaint Volume</Eyebrow>
                <h2
                  style={{
                    fontFamily: 'var(--fd)',
                    fontSize: 22,
                    fontWeight: 300,
                    color: 'var(--dark)',
                    marginBottom: 20,
                  }}
                >
                  Pain points by <em style={{ fontStyle: 'italic', color: 'var(--gold)' }}>number of complaints</em>
                </h2>
                <div
                  style={{
                    backgroundColor: 'var(--white)',
                    borderRadius: 'var(--radius-md)',
                    padding: '24px',
                    boxShadow: 'var(--shadow-card)',
                    border: '1px solid var(--primary-10)',
                  }}
                >
                  <PainBarChart points={points} />
                </div>
              </section>

              {/* Table */}
              <section>
                <Eyebrow>Detail View</Eyebrow>
                <h2
                  style={{
                    fontFamily: 'var(--fd)',
                    fontSize: 22,
                    fontWeight: 300,
                    color: 'var(--dark)',
                    marginBottom: 20,
                  }}
                >
                  Pain point <em style={{ fontStyle: 'italic', color: 'var(--gold)' }}>breakdown</em>
                </h2>
                <p style={{ fontFamily: 'var(--fb)', fontSize: 12, color: 'var(--mid)', margin: '-12px 0 16px' }}>
                  Click a pain point to read the reviews behind it. Only negative reviews count. A trend compares
                  the last 30 days with the 30 before: it needs at least 10 complaints in those 60 days and a change larger than
                  chance explains. Severity is pulled towards the average for topics with few complaints.
                </p>
                <div
                  style={{
                    overflowX: 'auto',
                    borderRadius: 'var(--radius-md)',
                    boxShadow: 'var(--shadow-card)',
                    border: '1px solid var(--primary-10)',
                  }}
                >
                  <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                    <thead>
                      <tr style={{ backgroundColor: 'var(--primary)' }}>
                        <th style={thStyle}>Pain Point</th>
                        <th style={{ ...thStyle, textAlign: 'right' }}>
                          Complaints
                        </th>
                        <th style={thStyle}>Severity</th>
                        <th style={thStyle}>Trend</th>
                      </tr>
                    </thead>
                    <tbody>
                      {points.map((p, i) => {
                        const sev = severityBadgeProps(p.avg_severity)
                        const trend = trendBadgeProps(p.trend_direction)
                        const selected = selectedTopic === p.topic_label
                        return (
                          <tr
                            key={p.topic_label}
                            tabIndex={0}
                            aria-selected={selected}
                            onClick={() => toggleTopic(p.topic_label)}
                            onKeyDown={(e) => onRowKey(e, p.topic_label)}
                            style={{
                              backgroundColor: selected
                                ? 'rgba(200,152,42,0.10)'
                                : i % 2 === 0 ? 'var(--white)' : 'rgba(0,51,102,0.02)',
                              borderBottom: '1px solid var(--primary-10)',
                              boxShadow: selected ? 'inset 3px 0 0 var(--gold)' : undefined,
                              cursor: 'pointer',
                            }}
                          >
                            <td
                              style={{
                                fontFamily: 'var(--fb)',
                                fontSize: 13,
                                color: 'var(--dark)',
                                padding: '10px 14px',
                                fontWeight: 500,
                              }}
                            >
                              {p.topic_label.replace(/_/g, ' ')}
                            </td>
                            <td
                              style={{
                                fontFamily: 'var(--fd)',
                                fontSize: 15,
                                fontWeight: 300,
                                color: 'var(--dark)',
                                padding: '10px 14px',
                                textAlign: 'right',
                              }}
                            >
                              {p.mention_count}
                            </td>
                            <td style={{ padding: '10px 14px' }}>
                              <StatusBadge {...sev} />
                            </td>
                            <td style={{ padding: '10px 14px' }}>
                              <StatusBadge {...trend} />
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              </section>

              {selectedTopic && (
                <EvidencePanel
                  key={`${competitor}|${selectedTopic}`}
                  competitor={competitor}
                  query={{ topic: selectedTopic, sort: 'negative', complaints: true }}
                  title={selectedTopic.replace(/_/g, ' ')}
                  onClose={() => setSelectedTopic(null)}
                />
              )}
            </>
          )}
        </div>
      </div>
    </div>
  )
}
