import { Download } from 'lucide-react'
import type { AssessmentSummary } from '@/lib/api'
import { api } from '@/lib/api'
import { Card } from '@/components/ui/card'

const LINK = 'inline-flex items-center rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50'

export default function AssessmentPanel({ analysisId, summary }: { analysisId: string; summary: AssessmentSummary | null }) {
  if (!summary) {
    return <Card className="text-sm text-slate-600">The assessment summary appears once you run the simulation or generate the future state.</Card>
  }
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-base font-semibold">{summary.title}</h3>
          <p className="text-xs text-slate-500">Generated {new Date(summary.generated_at).toLocaleString()}. All figures are estimates.</p>
        </div>
        <div className="flex gap-2">
          <a className={LINK} href={api.exportUrl(analysisId, 'docx')}>
            <Download className="mr-1.5 h-4 w-4" />Word
          </a>
          <a className={LINK} href={api.exportUrl(analysisId, 'md')}>
            <Download className="mr-1.5 h-4 w-4" />Markdown
          </a>
          <a className={LINK} href={api.exportUrl(analysisId, 'json')}>
            <Download className="mr-1.5 h-4 w-4" />JSON
          </a>
        </div>
      </div>
      {summary.sections.map((s) => (
        <Card key={s.key}>
          <h4 className="mb-2 text-sm font-semibold">{s.title}</h4>
          <ul className="list-disc space-y-1 pl-5 text-sm text-slate-700">
            {s.lines.map((l, i) => (
              <li key={i}>{l}</li>
            ))}
          </ul>
        </Card>
      ))}
    </div>
  )
}
