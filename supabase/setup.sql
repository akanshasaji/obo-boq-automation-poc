-- Run once in Supabase SQL Editor. Keep the Storage bucket obo-projects PRIVATE.
create table if not exists public.obo_projects (
  id text primary key check (id ~ '^[a-z0-9_-]+$'),
  name text not null,
  created_at timestamptz not null default now(),
  status text not null default 'processing',
  revision integer not null default 0,
  reviewed integer not null default 0,
  approved integer not null default 0,
  error text,
  review_rows jsonb
);
alter table public.obo_projects enable row level security;
-- No anonymous policies: only the server-side secret credential may access data.

create or replace function public.obo_save_review(
  p_id text, p_expected_revision integer, p_rows jsonb,
  p_reviewed integer, p_approved integer
) returns integer language plpgsql security invoker
set search_path = public as $$
declare next_revision integer;
begin
  update public.obo_projects
  set revision = revision + 1, review_rows = p_rows,
      reviewed = p_reviewed, approved = p_approved
  where id = p_id and revision = p_expected_revision and status = 'complete'
  returning revision into next_revision;
  if next_revision is null then
    raise exception 'Project was changed or is not ready. Reopen it before editing.';
  end if;
  return next_revision;
end;
$$;
revoke all on function public.obo_save_review(text, integer, jsonb, integer, integer) from public, anon, authenticated;
grant execute on function public.obo_save_review(text, integer, jsonb, integer, integer) to service_role;
