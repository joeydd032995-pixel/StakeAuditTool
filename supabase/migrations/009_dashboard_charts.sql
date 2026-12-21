-- Chart data (small aggregate JSON) saved with each private dashboard record.
alter table public.user_audits
  add column if not exists charts jsonb check (charts is null or octet_length(charts::text) <= 30000);
grant insert (charts) on public.user_audits to authenticated;
