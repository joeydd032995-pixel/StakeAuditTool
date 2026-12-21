-- Public log entries are permanent: users can delete their private dashboard records,
-- but nobody can delete (or edit) public log rows through the API. If an account is
-- removed, its public rows are kept and simply lose the owner link.
drop policy if exists "owners can delete their own rows" on public.public_audit_metrics;
revoke delete, update, insert on public.public_audit_metrics from anon, authenticated;
alter table public.public_audit_metrics drop constraint if exists public_audit_metrics_user_id_fkey;
alter table public.public_audit_metrics add constraint public_audit_metrics_user_id_fkey
    foreign key (user_id) references auth.users(id) on delete set null;
