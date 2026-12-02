import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '@/lib/api'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'

export default function Upload() {
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const navigate = useNavigate()

  async function submit() {
    if (!file) return
    setBusy(true)
    setError('')
    try {
      const doc = await api.uploadDocument(file)
      navigate(`/documents/${doc.id}`)
    } catch (e) {
      setError((e as Error).message)
      setBusy(false)
    }
  }

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Upload SOP</h1>
      <Card className="space-y-4">
        <input
          type="file"
          accept=".pdf,.docx,.txt,.md,.markdown,.csv,.json,.log,.rst,.html,.htm"
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          className="block w-full text-sm"
        />
        <Button onClick={submit} disabled={!file || busy}>
          {busy ? 'Uploading...' : 'Upload and extract'}
        </Button>
        {error && <p className="text-sm text-red-600">{error}</p>}
      </Card>
    </div>
  )
}
