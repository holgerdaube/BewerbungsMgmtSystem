import { t } from './i18n'
import { zahl } from './i18n/format'
import type { CompanyUmsatz } from './api'

/** Umsatz einer Firma als Text, nach Oberflächensprache: DE `≈ 1.234,5 Mio. € (2025) · Konzern`,
 *  EN `≈ €1,234.5m (2025) · Group`. Fehlt der Wert, kommt `null` zurück. */
export function umsatzText(c: CompanyUmsatz | null | undefined): string | null {
  if (!c || c.umsatz_mio_eur === null || c.umsatz_mio_eur === undefined) return null
  const wert = zahl(c.umsatz_mio_eur, { maximumFractionDigits: 1 })
  let text = (c.umsatz_art === 'hochgerechnet' ? '≈ ' : '') + t('companies:umsatz.wert', { wert })
  if (c.umsatz_zeitraum) text += ` (${c.umsatz_zeitraum})`
  if (c.umsatz_hinweis) text += ` · ${c.umsatz_hinweis === 'Konzern' ? t('companies:umsatz.konzern') : c.umsatz_hinweis}`
  return text
}

/** Tooltip: Originalangabe und Quelle. */
export function umsatzTooltip(c: CompanyUmsatz | null | undefined): string | undefined {
  if (!c) return undefined
  const teile = [
    c.umsatz_original ? t('companies:umsatz.original', { original: c.umsatz_original }) : '',
    c.umsatz_art === 'ttm' ? t('companies:umsatz.art_ttm') : '',
    c.umsatz_art === 'hochgerechnet' ? t('companies:umsatz.art_hochgerechnet') : '',
    c.umsatz_quelle ? t('companies:umsatz.quelle', { quelle: c.umsatz_quelle }) : '',
  ].filter(Boolean)
  return teile.length ? teile.join('\n') : undefined
}
