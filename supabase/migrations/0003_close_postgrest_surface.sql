-- supabase/migrations/0003_close_postgrest_surface.sql
--
-- 关掉 Supabase 自动生成的 REST 面。
--
-- 架构纪律写着「Supabase 仅作托管 Postgres 使用。不使用 RLS，不使用其自动
-- 生成的 REST API」。现状是「不使用」但没「关掉」：五张表都在 public schema、
-- RLS 未启用，而 public 默认暴露给 PostgREST。
--
-- 风险不在「现在正被访问」。风险在于 anon key 在整个 Supabase 生态里被定义为
-- **可以公开**——官方文档、模板、教程都直接把它贴进浏览器。它之所以安全，前提
-- 恰恰是 RLS 开着。RLS 一关，这枚所有人都当作可随便粘贴的密钥就是一把完整的
-- 数据库钥匙：读全部持仓、成本基准、止损止盈位，DELETE 同样可用。而本仓库
-- 没有任何删除端点，也就没有恢复路径。
--
-- 后端走 DATABASE_URL 直连 Postgres，不经 PostgREST，因此不受影响。
--
-- ⚠ 执行前先跑 0003_preflight（见文件末尾注释），确认连库角色会绕过 RLS。
--   若不会且又没有 policy，后端每次查询将返回 0 行**而不报错** —— 数据看着
--   还在，只是一行都查不出来，是最难查的失败形态。

begin;

-- 1. 收回 PostgREST 两个角色对现有对象的权限。
--    这是真正起作用的一层：没有 GRANT，RLS 开不开都读不到。
revoke all on all tables in schema public from anon, authenticated;
revoke all on all sequences in schema public from anon, authenticated;
revoke all on all functions in schema public from anon, authenticated;
revoke usage on schema public from anon, authenticated;

-- 2. 让以后新建的对象也不自动获得这些权限。
--    注意：default privileges 是按「授予者角色」记录的。这条只对当前执行者
--    创建的对象生效。Supabase 的默认设置挂在 postgres 角色上，所以这条最好
--    以 postgres 身份执行；用别的角色跑不会报错，但也不会覆盖那份默认设置。
alter default privileges in schema public
  revoke all on tables from anon, authenticated;
alter default privileges in schema public
  revoke all on sequences from anon, authenticated;
alter default privileges in schema public
  revoke all on functions from anon, authenticated;

-- 3. 启用 RLS。第二层防御，同时也是 linter 检查的那一项。
--    没有 policy = 对受 RLS 约束的角色一律拒绝。
--    表 owner 与带 BYPASSRLS 的角色不受影响（这正是后端要靠的）——
--    刻意不用 FORCE ROW LEVEL SECURITY，那会连 owner 一起挡住。
alter table accounts        enable row level security;
alter table lots            enable row level security;
alter table trades          enable row level security;
alter table daily_snapshots enable row level security;
alter table prices          enable row level security;

commit;

-- ---------------------------------------------------------------------------
-- 0003_preflight —— 执行上面之前先单独跑这一段，确认后端不会被自己挡住
-- ---------------------------------------------------------------------------
-- select
--   current_user,
--   (select rolbypassrls from pg_roles where rolname = current_user) as bypasses_rls,
--   (select count(*) from pg_class c
--      join pg_namespace n on n.oid = c.relnamespace
--     where n.nspname = 'public' and c.relkind = 'r'
--       and pg_get_userbyid(c.relowner) = current_user) as tables_owned;
--
-- bypasses_rls = t，或 tables_owned = 5 → 安全，可以执行。
-- 两者都不满足 → **先不要执行**，否则后端会静默读到空结果。
--
-- ---------------------------------------------------------------------------
-- 0003_verify —— 执行之后跑这一段
-- ---------------------------------------------------------------------------
-- select relname, relrowsecurity
--   from pg_class c join pg_namespace n on n.oid = c.relnamespace
--  where n.nspname = 'public' and c.relkind = 'r'
--  order by relname;
-- 五张表的 relrowsecurity 应全为 t。
--
-- select grantee, table_name, privilege_type
--   from information_schema.role_table_grants
--  where table_schema = 'public' and grantee in ('anon','authenticated');
-- 应为空。
