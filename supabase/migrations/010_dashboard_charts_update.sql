-- Let an owner refresh the saved chart data on their own record (e.g. when an archive is re-run).
grant update (charts) on public.user_audits to authenticated;
