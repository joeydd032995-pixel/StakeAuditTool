-- Accounts are required. Each signed-in user gets a private dashboard of their own audits.
-- Stored per audit: the aggregate summary numbers and the plain-text report (never the archive files).
create table if not exists public.user_audits (
    id bigint generated always as identity primary key,
    user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
    created_at timestamptz not null default now(),
    archive_fingerprint text not null,
    payload jsonb not null check (octet_length(payload::text) <= 20000),
    report_txt text not null check (octet_length(report_txt) <= 400000),
    public_id bigint,                       -- row in the public log, if one was added
    unique (user_id, archive_fingerprint)
);
alter table public.user_audits enable row level security;
revoke all on public.user_audits from anon, authenticated;
grant select, delete on public.user_audits to authenticated;
grant insert (archive_fingerprint, payload, report_txt, public_id) on public.user_audits to authenticated;
grant update (public_id) on public.user_audits to authenticated;
create policy "own audits: select" on public.user_audits for select to authenticated using (user_id = auth.uid());
create policy "own audits: insert" on public.user_audits for insert to authenticated
    with check (user_id = auth.uid() and (select count(*) from public.user_audits u where u.user_id = auth.uid()) < 200);
create policy "own audits: update" on public.user_audits for update to authenticated
    using (user_id = auth.uid()) with check (user_id = auth.uid());
create policy "own audits: delete" on public.user_audits for delete to authenticated using (user_id = auth.uid());

-- The public log now only accepts rows from signed-in users (so owners can delete them).
alter function public.publish_audit(text, text, uuid, jsonb) rename to publish_audit_core;
revoke all on function public.publish_audit_core(text, text, uuid, jsonb) from public, anon, authenticated;
create or replace function public.publish_audit(p_secret text, p_ip_hash text, p_user_id uuid, p_payload jsonb)
returns jsonb language plpgsql security definer set search_path = public, private as $$
begin
  if p_user_id is null then return jsonb_build_object('ok', false, 'error', 'sign_in_required'); end if;
  return public.publish_audit_core(p_secret, p_ip_hash, p_user_id, p_payload);
end $$;
drop function if exists public.my_audit_metrics();
revoke all on function public.publish_audit(text, text, uuid, jsonb) from public;
grant execute on function public.publish_audit(text, text, uuid, jsonb) to anon, authenticated;
