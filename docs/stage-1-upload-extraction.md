# Stage 1 - Upload and Text Extraction

## Goal
Let a user upload an SOP document, extract its text reliably, and store both the original file and the text.

## What was built

### Database (`supabase/schema.sql`)
- `documents` table (file metadata, `extracted_text`, `status`).
- `analyses` table created up front with JSONB columns for all later stages (`process`, `bottlenecks`, `opportunities`, `simulation`, `future_state`, `summary`), indexed on `document_id`. This is why Stages 2-4 needed no schema change.
- Private storage bucket `sops` for original files.
- Row Level Security enabled on both tables so the anon key has no access.

### Backend
| File | Role |
|---|---|
| `app/config.py` | Settings loaded from `backend/.env` (Supabase URL/key/bucket, CORS origins, max upload size) |
| `app/db.py` | Supabase client (service-role key) |
| `app/main.py` | FastAPI app, CORS middleware, router registration, `/api/health` |
| `app/services/extraction.py` | Text extraction for PDF (PyMuPDF), DOCX (python-docx, including table rows joined with ` | `), TXT (tries utf-8-sig, utf-16, cp1252) |
| `app/routers/documents.py` | Upload and read endpoints |
| `app/models/schemas.py` | `DocumentSummary`, `DocumentDetail` |
| `tests/test_extraction.py` | Extraction tests |

### Upload flow
1. Read the file; reject if larger than `MAX_UPLOAD_MB` (413).
2. Extract text; unsupported type, unreadable file, or empty text (e.g. scanned PDF) returns 422.
3. Upload the original to storage at `{doc_id}/{sanitised_filename}`.
4. Insert the `documents` row with `status = "extracted"`.

### Frontend
- Vite + React + TypeScript + Tailwind, `react-router-dom` routing (`App.tsx`).
- `pages/Upload.tsx` (upload form), `pages/Dashboard.tsx` (document list), `pages/DocumentView.tsx` (document detail).
- `lib/api.ts` API client; `components/ui` holds hand-written shadcn-style primitives (the shadcn CLI was not run).

## API
- `POST /api/documents` - multipart `file` (PDF/DOCX/TXT), returns 201 with the document.
- `GET /api/documents` - list, newest first (summary columns only, no text).
- `GET /api/documents/{id}` - full document including extracted text (404 if unknown).
- `GET /api/health`

## Decisions
- File names are sanitised (`[^A-Za-z0-9._-]` replaced, max 120 chars) for storage paths; the original name is kept in the database.
- Extraction fails loudly rather than storing an empty document.
- The service-role key is backend-only and is never exposed to the frontend.

## Not done / limitations
- No OCR, so scanned PDFs are rejected.
- No delete or update endpoints for documents.
