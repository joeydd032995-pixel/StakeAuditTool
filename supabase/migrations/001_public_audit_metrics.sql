-- Public, anonymous, aggregate-only audit metrics.
-- Apply in Supabase SQL Editor or through Supabase migrations.
create table if not exists public.public_audit_metrics (
    id bigint generated always as identity primary key,
    schema_version integer not null default 1,
    pipeline_version text not null,
    published_at timestamptz not null default now(),
    records_kept bigint,
    records_dropped bigint,
    sc_bets bigint,
    sc_wager double precision,
    sc_payout double precision,
    sc_rtp_pct double precision,
    sc_net double precision,
    gc_bets bigint,
    seed_groups bigint,
    below_100_observed bigint,
    below_100_null_mean double precision,
    below_100_null_sd double precision,
    below_100_z double precision,
    below_100_reps_ge_observed bigint,
    gated_groups bigint,
    gated_below_100_observed bigint,
    gated_below_100_z double precision,
    verification_status text not null,
    verified_sc_bets bigint,
    verification_mismatches bigint,
    fresh_status text not null,
    fresh_below_100_observed bigint,
    fresh_below_100_z double precision,
    catalog_t31_missing_nonces bigint,
    catalog_t32_exact_pairing boolean,
    catalog_t34_status text not null,
    constraint pipeline_version_len check (char_length(pipeline_version) <= 32)
);

alter table public.public_audit_metrics enable row level security;

-- Anonymous Auth users can append aggregate rows. No update/delete policy.
drop policy if exists "anonymous users can publish aggregate metrics"
    on public.public_audit_metrics;
create policy "anonymous users can publish aggregate metrics"
    on public.public_audit_metrics
    for insert
    to authenticated
    with check (true);

-- Public read access exposes only aggregate metrics, never source archives.
drop policy if exists "anyone can read aggregate metrics"
    on public.public_audit_metrics;
create policy "anyone can read aggregate metrics"
    on public.public_audit_metrics
    for select
    to anon, authenticated
    using (true);

grant usage on schema public to anon, authenticated;
grant select on public.public_audit_metrics to anon, authenticated;
grant insert on public.public_audit_metrics to authenticated;
grant usage, select on sequence public.public_audit_metrics_id_seq to authenticated;

-- Do not grant update/delete. Enable Anonymous Sign-Ins in Auth settings.
