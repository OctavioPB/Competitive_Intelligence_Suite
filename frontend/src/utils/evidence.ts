import type { QuoteSource, Trend } from '../services/api'

/** "g2 · 2025-12-30 · 1.4/5 · sample data" — same format as modules/quotes.py. */
export function attribution(s: QuoteSource): string {
  return [
    s.source,
    s.date ?? 'no date',
    s.rating !== null ? `${s.rating.toFixed(1)}/5` : null,
    s.is_synthetic ? 'sample data' : null,
  ].filter(Boolean).join(' · ')
}

export const TREND_LABELS: Record<Trend, string> = {
  rising:            'Rising',
  declining:         'Declining',
  stable:            'No clear change',
  insufficient_data: 'Not enough data',
}

/** Names the sources a period comparison had to ignore, or null when none. */
export function leftOutNote(sources: string[]): string | null {
  return sources.length ? `${sources.join(', ')} left out: no reviews in one of the two periods.` : null
}
