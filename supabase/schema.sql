-- Run in the Supabase SQL editor.
create extension if not exists "pgcrypto";

create table if not exists documents (
  id uuid primary key default gen_random_uuid(),
  filename text not null,
  storage_path text not null,
  mime_type text not null,
  size_bytes integer not null,
  extracted_text text not null default '',
  status text not null default 'uploaded',
  created_at timestamptz not null default now()
);

create table if not exists analyses (
  id uuid primary key default gen_random_uuid(),
  document_id uuid not null references documents(id) on delete cascade,
  process jsonb,
  bottlenecks jsonb,
  opportunities jsonb,
  simulation jsonb,
  future_state jsonb,
  summary jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index if not exists analyses_document_idx on analyses(document_id);

-- Private storage bucket for original SOP files.
insert into storage.buckets (id, name, public)
values ('sops', 'sops', false)
on conflict (id) do nothing;

-- Backend uses the service-role key (bypasses RLS). Enable RLS so the anon key has no access.
alter table documents enable row level security;
alter table analyses enable row level security;
