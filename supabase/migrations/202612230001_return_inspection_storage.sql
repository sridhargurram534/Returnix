-- Private object storage for return condition photos.
-- The Flask service uses its service role key and proxies authenticated reads.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values (
  'return-inspections',
  'return-inspections',
  false,
  10485760,
  array['image/jpeg', 'image/png', 'image/webp']::text[]
)
on conflict (id) do update set
  public = excluded.public,
  file_size_limit = excluded.file_size_limit,
  allowed_mime_types = excluded.allowed_mime_types;
