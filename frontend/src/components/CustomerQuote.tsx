import type { CSSProperties } from 'react'
import type { QuoteSource } from '../services/api'
import { attribution } from '../utils/evidence'

/** A quote with where it came from. Shows nothing unless a stored review backs it. */
export default function CustomerQuote({ quote, source, style }: {
  quote: string; source: QuoteSource | null | undefined; style?: CSSProperties
}) {
  if (!quote || !source) return null
  return (
    <div
      style={{
        fontFamily: 'var(--fb)',
        fontSize: 13,
        color: 'var(--dark)',
        borderLeft: '2px solid var(--primary-30)',
        paddingLeft: 14,
        lineHeight: 1.6,
        ...style,
      }}
    >
      <span style={{ fontStyle: 'italic' }}>"{quote}"</span>
      <div style={{ fontSize: 11, color: 'var(--mid)', marginTop: 2 }}>{attribution(source)}</div>
    </div>
  )
}
