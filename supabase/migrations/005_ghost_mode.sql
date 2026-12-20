-- Ghost mode: no Supabase sign-in needed. The browser inserts with the public
-- anon key and no user token, producing an ownerless (permanent) aggregate row.
-- Signed-in (email) publishers still get owner-scoped, deletable rows.
alter table public.public_audit_metrics alter column user_id drop not null;
alter table public.public_audit_metrics alter column user_id set default auth.uid();

drop policy if exists "ghost publish ownerless aggregate rows" on public.public_audit_metrics;
create policy "ghost publish ownerless aggregate rows" on public.public_audit_metrics
    for insert to anon with check (user_id is null);

-- anon may insert everything except user_id.
grant insert (schema_version, pipeline_version, published_at, records_kept, records_dropped,
    sc_bets, sc_wager, sc_payout, sc_rtp_pct, sc_net, gc_bets, seed_groups,
    below_100_observed, below_100_null_mean, below_100_null_sd, below_100_z,
    below_100_reps_ge_observed, gated_groups, gated_below_100_observed, gated_below_100_z,
    catalog_t31_missing_nonces, catalog_t32_exact_pairing)
    on public.public_audit_metrics to anon;
grant usage, select on sequence public.public_audit_metrics_id_seq to anon;

-- Basic sanity bounds so junk rows are rejected.
alter table public.public_audit_metrics drop constraint if exists pam_sane;
alter table public.public_audit_metrics add constraint pam_sane check (
    coalesce(sc_bets,0) >= 0 and coalesce(seed_groups,0) >= 0 and coalesce(records_kept,0) >= 0
    and (sc_rtp_pct is null or sc_rtp_pct between 0 and 100000));
