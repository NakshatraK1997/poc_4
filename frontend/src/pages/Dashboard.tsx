import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Trash2 } from 'lucide-react'
import { api, type DocumentSummary } from '@/lib/api'
import { Card } from '@/components/ui/card'
import { useConfirm } from '@/components/ui/confirm'

export default function Dashboard() {
  const confirm = useConfirm()
  const [docs, setDocs] = useState<DocumentSummary[] | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    api.listDocuments().then(setDocs).catch((e: Error) => setError(e.message))
  }, [])

  async function remove(e: React.MouseEvent, d: DocumentSummary) {
    e.preventDefault() // the card is a link; don't navigate
    e.stopPropagation()
    const ok = await confirm({
      title: 'Delete document?',
      message: (
        <>
          <strong>{d.filename}</strong> and all its analyses will be permanently deleted. This cannot be undone.
        </>
      ),
      confirmLabel: 'Delete',
      destructive: true,
    })
    if (!ok) return
    try {
      await api.deleteDocument(d.id)
      setDocs((cur) => cur?.filter((x) => x.id !== d.id) ?? null)
      setError('')
    } catch (err) {
      setError((err as Error).message)
    }
  }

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
              <div className="flex items-center gap-3">
                <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs">{d.status}</span>
                <button
                  type="button"
                  aria-label={`Delete ${d.filename}`}
                  title="Delete document"
                  onClick={(e) => remove(e, d)}
                  className="rounded p-1 text-slate-400 hover:bg-red-50 hover:text-red-600"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            </Card>
          </Link>
        ))}
      </div>
    </div>
  )
}
