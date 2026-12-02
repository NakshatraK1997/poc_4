import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type DocumentSummary } from '@/lib/api'
import { Card } from '@/components/ui/card'

export default function Dashboard() {
  const [docs, setDocs] = useState<DocumentSummary[] | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    api.listDocuments().then(setDocs).catch((e: Error) => setError(e.message))
  }, [])

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Dashboard</h1>
      {error && <p className="text-sm text-red-600">{error}</p>}
      {docs?.length === 0 && (
        <Card>
          No documents yet. <Link to="/upload" className="text-indigo-600 underline">Upload an SOP</Link>.
        </Card>
      )}
      <div className="grid gap-3">
        {docs?.map((d) => (
          <Link key={d.id} to={`/documents/${d.id}`}>
            <Card className="flex items-center justify-between hover:border-indigo-300">
              <div>
                <p className="font-medium">{d.filename}</p>
                <p className="text-xs text-slate-500">{new Date(d.created_at).toLocaleString()}</p>
              </div>
              <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs">{d.status}</span>
            </Card>
          </Link>
        ))}
      </div>
    </div>
  )
}
