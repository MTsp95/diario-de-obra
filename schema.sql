-- Diário de Obra Inteligente: estrutura do banco (Supabase / PostgreSQL)
-- Como usar: Supabase > SQL Editor > cole tudo > Run. Rode UMA vez.
-- Todo registro nasce ligado a uma empresa (company_id), mesmo com uma empresa só:
-- assim o produto já está pronto para virar SaaS multiempresa.

create extension if not exists "pgcrypto";

create table companies (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  created_at timestamptz not null default now()
);

create table profiles (
  user_id uuid primary key references auth.users(id) on delete cascade,
  company_id uuid not null references companies(id),
  full_name text not null,
  roles text[] not null default '{planner,rdo_owner,approver}',
  discipline text not null default ''
);

create table projects (
  id uuid primary key default gen_random_uuid(),
  company_id uuid not null references companies(id),
  name text not null,
  code text not null default '',
  client text not null default '',
  company_name text not null default '',
  description text not null default '',
  location text not null default '',
  address text not null default '',
  contract_start date,
  contract_end date,
  contractors jsonb not null default '[]',
  work_days int[] not null default '{0,1,2,3,4}',
  status text not null default 'active',
  created_by uuid,
  created_at timestamptz not null default now()
);

create table activities (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references projects(id) on delete cascade,
  company_id uuid not null references companies(id),
  code text not null,
  name text not null,
  parent_code text not null default '',
  discipline text not null default '',
  responsible text not null default '',
  start_date date not null,
  end_date date not null,
  duration int not null,
  predecessors text[] not null default '{}',
  total_qty numeric,
  unit text not null default '',
  sort_order int not null default 0,
  unique (project_id, code)
);

create table baselines (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references projects(id) on delete cascade,
  company_id uuid not null references companies(id),
  label text not null,
  snapshot jsonb not null,
  created_by uuid,
  created_at timestamptz not null default now()
);

create table rdos (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references projects(id) on delete cascade,
  company_id uuid not null references companies(id),
  number int not null,
  rdo_date date not null,
  status text not null default 'draft' check (status in ('draft','submitted','returned','approved')),
  content jsonb not null default '{}',
  return_reason text,
  pdf_path text,
  created_by uuid,
  approved_by uuid,
  approved_at timestamptz,
  created_at timestamptz not null default now(),
  unique (project_id, rdo_date),
  unique (project_id, number)
);

-- Avanço realizado: registro PRÓPRIO, só nasce de RDO aprovado. Não altera o cronograma vigente.
create table progress_entries (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references projects(id) on delete cascade,
  company_id uuid not null references companies(id),
  rdo_id uuid not null references rdos(id),
  rdo_date date not null,
  activity_id text not null,          -- código da atividade (activities.code)
  qty numeric,
  unit text not null default '',
  pct numeric,
  completed boolean not null default false,
  recorded_by uuid,
  created_at timestamptz not null default now()
);

-- Impactos confirmados pelo usuário (dias úteis; negativo = antecipação).
create table impacts (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references projects(id) on delete cascade,
  company_id uuid not null references companies(id),
  rdo_id uuid not null references rdos(id),
  rdo_number int,
  activity_id text not null,
  days int not null,
  note text not null default '',
  created_at timestamptz not null default now()
);

create table messages (
  id uuid primary key default gen_random_uuid(),
  rdo_id uuid not null references rdos(id) on delete cascade,
  company_id uuid not null references companies(id),
  position int not null,
  role text not null,
  content text not null,
  created_at timestamptz not null default now()
);

-- ---------------------------------------------------------------- regras no próprio banco
-- Baseline nunca é alterada nem apagada.
create function block_baseline_changes() returns trigger language plpgsql as $$
begin
  raise exception 'Linhas de base são imutáveis.';
end $$;
create trigger baselines_immutable before update or delete on baselines
  for each row execute function block_baseline_changes();

-- RDO aprovado nunca é alterado nem apagado.
create function block_approved_rdo_changes() returns trigger language plpgsql as $$
begin
  if old.status = 'approved' then
    raise exception 'RDO aprovado é imutável.';
  end if;
  if tg_op = 'DELETE' then return old; end if;
  return new;
end $$;
create trigger rdos_approved_immutable before update or delete on rdos
  for each row execute function block_approved_rdo_changes();

-- ---------------------------------------------------------------- isolamento entre empresas (RLS)
create function current_company() returns uuid language sql stable security definer set search_path = public as $$
  select company_id from profiles where user_id = auth.uid()
$$;

alter table companies enable row level security;
alter table profiles enable row level security;
alter table projects enable row level security;
alter table activities enable row level security;
alter table baselines enable row level security;
alter table rdos enable row level security;
alter table progress_entries enable row level security;
alter table impacts enable row level security;
alter table messages enable row level security;

create policy own_company on companies for select using (id = current_company());
create policy own_company_profiles on profiles for select using (company_id = current_company());

create policy own_company on projects for all using (company_id = current_company()) with check (company_id = current_company());
create policy own_company on activities for all using (company_id = current_company()) with check (company_id = current_company());
create policy own_company on baselines for all using (company_id = current_company()) with check (company_id = current_company());
create policy own_company on rdos for all using (company_id = current_company()) with check (company_id = current_company());
create policy own_company on progress_entries for all using (company_id = current_company()) with check (company_id = current_company());
create policy own_company on impacts for all using (company_id = current_company()) with check (company_id = current_company());
create policy own_company on messages for all using (company_id = current_company()) with check (company_id = current_company());

-- ---------------------------------------------------------------- arquivos (fotos e PDFs)
-- Cria o "balde" privado. Os arquivos ficam em <company_id>/<projeto>/...
insert into storage.buckets (id, name, public) values ('rdo-files', 'rdo-files', false)
on conflict (id) do nothing;

create policy files_own_company on storage.objects for all to authenticated
  using (bucket_id = 'rdo-files' and (storage.foldername(name))[1] = current_company()::text)
  with check (bucket_id = 'rdo-files' and (storage.foldername(name))[1] = current_company()::text);

-- ---------------------------------------------------------------- primeiros dados (EXEMPLO)
-- 1) Authentication > Users > Add user: crie você e seu amigo (e-mail + senha).
-- 2) Troque os e-mails abaixo pelos reais e rode este bloco:
--
-- with c as (insert into companies (name) values ('Minha Empresa (teste)') returning id)
-- insert into profiles (user_id, company_id, full_name, discipline)
-- select u.id, c.id, split_part(u.email, '@', 1), ''
-- from auth.users u, c where u.email in ('voce@exemplo.com', 'amigo@exemplo.com');
