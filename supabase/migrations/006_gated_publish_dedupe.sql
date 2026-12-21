-- Publishing goes through the /api/publish Vercel function (Turnstile + validation).
-- The function calls public.publish_audit(), which is the ONLY way to insert rows:
-- it checks a shared gate secret, rate-limits, rejects duplicates (exact fingerprint,
-- same account key, or MinHash overlap) and keeps rows grouped per archive owner.
-- After applying, register the gate secret's SHA-256 (never the secret itself):
--   insert into private.publish_gate(secret_hash) values ('<sha256 hex of PUBLISH_SECRET>');

create schema if not exists private;
revoke all on schema private from public, anon, authenticated;
create table if not exists private.publish_gate (secret_hash text primary key);
create table if not exists private.publish_log (ip_hash text not null, at timestamptz not null default now());
create index if not exists publish_log_ip_at on private.publish_log (ip_hash, at);
revoke all on all tables in schema private from public, anon, authenticated;

alter table public.public_audit_metrics
    add column if not exists archive_fingerprint text,
    add column if not exists account_key text,
    add column if not exists minhash text[],
    add column if not exists group_key text;
create unique index if not exists pam_archive_fingerprint_uq
    on public.public_audit_metrics (archive_fingerprint) where archive_fingerprint is not null;
create index if not exists pam_group_key on public.public_audit_metrics (group_key);
create index if not exists pam_account_key on public.public_audit_metrics (account_key);

-- No direct inserts any more (anon key or signed-in).
drop policy if exists "ghost publish ownerless aggregate rows" on public.public_audit_metrics;
drop policy if exists "owners can insert their own rows" on public.public_audit_metrics;
revoke insert on public.public_audit_metrics from anon, authenticated;
revoke usage, select on sequence public.public_audit_metrics_id_seq from anon, authenticated;

create or replace function public.publish_audit(p_secret text, p_ip_hash text, p_user_id uuid, p_payload jsonb)
returns jsonb language plpgsql security definer set search_path = public, private as $$
declare
  v_fp text := p_payload->>'archive_fingerprint';
  v_acct text := p_payload->>'account_key';
  v_mh text[];
  v_records bigint := coalesce((p_payload->>'records_kept')::bigint, 0);
  v_group text; v_max bigint; v_id bigint; v_groups text[];
begin
  if not exists (select 1 from private.publish_gate
                 where secret_hash = encode(sha256(convert_to(coalesce(p_secret,''), 'utf8')), 'hex')) then
    return jsonb_build_object('ok', false, 'error', 'forbidden');
  end if;
  perform pg_advisory_xact_lock(724001);

  delete from private.publish_log where at < now() - interval '1 day';
  if (select count(*) from private.publish_log where ip_hash = p_ip_hash and at > now() - interval '1 hour') >= 5
     or (select count(*) from private.publish_log where ip_hash = p_ip_hash) >= 20
     or (select count(*) from private.publish_log) >= 1000 then
    return jsonb_build_object('ok', false, 'error', 'rate_limited');
  end if;
  insert into private.publish_log(ip_hash) values (p_ip_hash);

  if v_fp !~ '^[0-9a-f]{64}$' or v_acct !~ '^[0-9a-f]{64}$' or jsonb_typeof(p_payload->'minhash') <> 'array' then
    return jsonb_build_object('ok', false, 'error', 'invalid_keys');
  end if;
  select array_agg(x order by o) into v_mh from jsonb_array_elements_text(p_payload->'minhash') with ordinality t(x, o);
  if array_length(v_mh, 1) <> 64 or exists (select 1 from unnest(v_mh) x where x !~ '^[0-9a-f]{16}$') then
    return jsonb_build_object('ok', false, 'error', 'invalid_keys');
  end if;

  if exists (select 1 from public_audit_metrics where archive_fingerprint = v_fp) then
    return jsonb_build_object('ok', false, 'error', 'duplicate_archive');
  end if;

  -- Overlap with an already-published archive: same account key, or any shared MinHash position.
  select array_agg(distinct c.group_key), max(c.records_kept) into v_groups, v_max
  from (select m.group_key, m.records_kept from public_audit_metrics m
        where m.group_key is not null and (m.account_key = v_acct or exists (
          select 1 from unnest(m.minhash) with ordinality a(v, i)
          join unnest(v_mh) with ordinality b(v, i) using (i) where a.v = b.v))) c;
  if v_groups is not null then
    select max(records_kept) into v_max from public_audit_metrics where group_key = any(v_groups);
    if v_records <= coalesce(v_max, 0) then
      return jsonb_build_object('ok', false, 'error', 'already_have_larger_or_equal');
    end if;
    v_group := v_groups[1];
    update public_audit_metrics set group_key = v_group where group_key = any(v_groups);  -- merge groups
  else
    v_group := v_acct;
  end if;

  insert into public_audit_metrics (schema_version, pipeline_version, published_at, records_kept, records_dropped,
      sc_bets, sc_wager, sc_payout, sc_rtp_pct, sc_net, gc_bets, seed_groups, below_100_observed, below_100_null_mean,
      below_100_null_sd, below_100_z, below_100_reps_ge_observed, gated_groups, gated_below_100_observed,
      gated_below_100_z, catalog_t31_missing_nonces, catalog_t32_exact_pairing,
      archive_fingerprint, account_key, minhash, group_key, user_id)
  values (1, left(coalesce(p_payload->>'pipeline_version','unknown'), 32), now(), v_records,
      (p_payload->>'records_dropped')::bigint, (p_payload->>'sc_bets')::bigint, (p_payload->>'sc_wager')::float8,
      (p_payload->>'sc_payout')::float8, (p_payload->>'sc_rtp_pct')::float8, (p_payload->>'sc_net')::float8,
      (p_payload->>'gc_bets')::bigint, (p_payload->>'seed_groups')::bigint, (p_payload->>'below_100_observed')::bigint,
      (p_payload->>'below_100_null_mean')::float8, (p_payload->>'below_100_null_sd')::float8,
      (p_payload->>'below_100_z')::float8, (p_payload->>'below_100_reps_ge_observed')::bigint,
      (p_payload->>'gated_groups')::bigint, (p_payload->>'gated_below_100_observed')::bigint,
      (p_payload->>'gated_below_100_z')::float8, (p_payload->>'catalog_t31_missing_nonces')::bigint,
      (p_payload->>'catalog_t32_exact_pairing')::boolean, v_fp, v_acct, v_mh, v_group, p_user_id)
  returning id into v_id;
  return jsonb_build_object('ok', true, 'id', v_id, 'merged_with_existing', v_groups is not null);
end $$;
revoke all on function public.publish_audit(text, text, uuid, jsonb) from public;
grant execute on function public.publish_audit(text, text, uuid, jsonb) to anon, authenticated;

-- Pooled view: one row per archive owner (largest version), for statistics and the public table.
create or replace view public.pooled_audit_metrics as
select distinct on (group_key)
    id, published_at, records_kept, sc_bets, sc_wager, sc_payout, sc_rtp_pct, sc_net, gc_bets, seed_groups,
    below_100_observed, below_100_null_mean, below_100_null_sd, below_100_z, below_100_reps_ge_observed,
    gated_groups, gated_below_100_observed, gated_below_100_z
from public.public_audit_metrics
where group_key is not null
order by group_key, records_kept desc nulls last, published_at desc;
grant select on public.pooled_audit_metrics to anon, authenticated;
