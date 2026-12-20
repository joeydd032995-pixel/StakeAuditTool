-- Owner-scoped rows: anyone can read aggregates (owner id hidden); only the
-- anonymous user who inserted a row can insert/delete it. No updates.
alter table public.public_audit_metrics
    add column if not exists user_id uuid not null default auth.uid()
    references auth.users(id) on delete cascade;
create index if not exists public_audit_metrics_user_id_idx on public.public_audit_metrics(user_id);

drop policy if exists "anonymous users can publish aggregate metrics" on public.public_audit_metrics;
drop policy if exists "anyone can read aggregate metrics" on public.public_audit_metrics;
drop policy if exists "owners can insert their own rows" on public.public_audit_metrics;
drop policy if exists "owners can delete their own rows" on public.public_audit_metrics;
create policy "owners can insert their own rows" on public.public_audit_metrics
    for insert to authenticated with check (user_id = auth.uid());
create policy "owners can delete their own rows" on public.public_audit_metrics
    for delete to authenticated using (user_id = auth.uid());
create policy "anyone can read aggregate metrics" on public.public_audit_metrics
    for select to anon, authenticated using (true);

revoke all on public.public_audit_metrics from anon, authenticated;
grant select (id, schema_version, pipeline_version, published_at, records_kept, records_dropped,
    sc_bets, sc_wager, sc_payout, sc_rtp_pct, sc_net, gc_bets, seed_groups,
    below_100_observed, below_100_null_mean, below_100_null_sd, below_100_z,
    below_100_reps_ge_observed, gated_groups, gated_below_100_observed, gated_below_100_z,
    verification_status, verified_sc_bets, verification_mismatches, fresh_status,
    fresh_below_100_observed, fresh_below_100_z, catalog_t31_missing_nonces,
    catalog_t32_exact_pairing, catalog_t34_status)
    on public.public_audit_metrics to anon, authenticated;
grant insert, delete on public.public_audit_metrics to authenticated;
grant usage on schema public to anon, authenticated;
grant usage, select on sequence public.public_audit_metrics_id_seq to authenticated;
