-- The audit no longer uses server seeds (T1/T2/T3/T19/T34 removed).
alter table public.public_audit_metrics
  drop column if exists verification_status,
  drop column if exists verified_sc_bets,
  drop column if exists verification_mismatches,
  drop column if exists fresh_status,
  drop column if exists fresh_below_100_observed,
  drop column if exists fresh_below_100_z,
  drop column if exists catalog_t34_status;
