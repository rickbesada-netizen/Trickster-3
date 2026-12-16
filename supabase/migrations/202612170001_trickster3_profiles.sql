-- Trickster 3 native profile synchronisation.
-- Separate from Trickster 2's browser_profiles table: this stores the complete
-- portable Trickster 3 profile document, including every platform_fingerprints entry.
create table if not exists public.trickster3_profiles (
    org_id uuid not null,
    profile_id text not null,
    profile_json jsonb not null,
    revision bigint not null default 1,
    content_hash text not null,
    created_by uuid not null default auth.uid(),
    updated_by uuid not null default auth.uid(),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    primary key (org_id, profile_id),
    constraint trickster3_profiles_profile_id_length check (char_length(profile_id) between 1 and 80),
    constraint trickster3_profiles_profile_json_object check (jsonb_typeof(profile_json) = 'object'),
    constraint trickster3_profiles_schema_version check ((profile_json->>'schema_version') = '2'),
    constraint trickster3_profiles_engine check ((profile_json->>'engine') = 'gecko')
);

create index if not exists trickster3_profiles_org_updated
    on public.trickster3_profiles (org_id, updated_at desc);

alter table public.trickster3_profiles enable row level security;

drop policy if exists trickster3_profiles_member_select on public.trickster3_profiles;
create policy trickster3_profiles_member_select
    on public.trickster3_profiles for select to authenticated
    using (exists (
        select 1 from public.memberships m
        where m.org_id = trickster3_profiles.org_id and m.user_id = auth.uid()
    ));

drop policy if exists trickster3_profiles_member_insert on public.trickster3_profiles;
create policy trickster3_profiles_member_insert
    on public.trickster3_profiles for insert to authenticated
    with check (
        created_by = auth.uid() and updated_by = auth.uid()
        and exists (select 1 from public.memberships m
                    where m.org_id = trickster3_profiles.org_id and m.user_id = auth.uid())
    );

drop policy if exists trickster3_profiles_member_update on public.trickster3_profiles;
create policy trickster3_profiles_member_update
    on public.trickster3_profiles for update to authenticated
    using (exists (
        select 1 from public.memberships m
        where m.org_id = trickster3_profiles.org_id and m.user_id = auth.uid()
    ))
    with check (updated_by = auth.uid() and exists (
        select 1 from public.memberships m
        where m.org_id = trickster3_profiles.org_id and m.user_id = auth.uid()
    ));

drop policy if exists trickster3_profiles_member_delete on public.trickster3_profiles;
create policy trickster3_profiles_member_delete
    on public.trickster3_profiles for delete to authenticated
    using (exists (
        select 1 from public.memberships m
        where m.org_id = trickster3_profiles.org_id and m.user_id = auth.uid()
    ));

grant select, insert, update, delete on public.trickster3_profiles to authenticated;
