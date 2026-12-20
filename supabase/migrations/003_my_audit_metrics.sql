-- Lets a signed-in user list ONLY their own rows (id + date) without exposing the owner column.
create or replace function public.my_audit_metrics()
returns table (id bigint, published_at timestamptz)
language sql stable security definer set search_path = public
as $$
  select m.id, m.published_at from public.public_audit_metrics m
  where m.user_id = auth.uid() order by m.published_at desc;
$$;
revoke all on function public.my_audit_metrics() from public, anon;
grant execute on function public.my_audit_metrics() to authenticated;
