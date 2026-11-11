# WhatsApp production DBA least-privilege verification

**Authorized DBA execution only.** This is a read-only catalog inspection
checklist. It does not create roles, change grants, connect to a production
database, or assert that any deployment has the expected revision. Replace
the role-name placeholders with approved login roles. Run against the exact
authorized target and record the database/server identity with the output.

## Source-level findings

- Source Alembic history is a single linear chain through `20261107_31`.
  This is the repository head only; it is not evidence that a deployment is
  migrated.
- Revisions `20261028_19` and later consent workflow migrations require
  pre-provisioned `consent_owner` and `consent_runtime` roles. Revision 19
  checks they exist, are non-login/non-superuser/non-createdb/non-createrole,
  and that the migration user is a member of `consent_owner`.
- Consent objects are created/altered under `consent_owner`; migration 23
  temporarily grants `CREATE` on `public` to that owner and migration 24
  revokes it. Consent functions use `SECURITY DEFINER` where required and
  pin `search_path` to `pg_catalog`; migration-defined grants are selective.
  Verify actual ownership, ACLs, schema usage, and function execute rights
  below.
- The disposable full-chain migration required temporary database-level
  `CREATE` for `consent_owner` to install `pgcrypto`; the grant was revoked
  immediately after migration. Verify target-version requirements before an
  approved migration. If required, grant only for that window and verify it is
  revoked afterward. This is not a permanent runtime permission.
- The consent runtime role and migration executor are separate principals.
  Verify their actual attributes, memberships, object ownership, and selective
  function/table privileges before any approved migration or deployment.
- Consent migrations are forward-only. No rollback by dropping objects or
  restoring over newer writes is implied.

## Read-only catalog commands

Use `psql` with an approved `.pg_service.conf` and passfile. Do not put
passwords in command arguments, output, or this document. The following
queries only read catalogs and privilege predicates.

### Confirm target, head, roles, and memberships

```sql
SELECT current_database() AS database_name,
       current_user AS connected_as,
       inet_server_addr() AS server_address,
       inet_server_port() AS server_port,
       version() AS server_version;

SELECT version_num FROM public.alembic_version;

SELECT current_database() AS database_name,
       has_database_privilege(
           'consent_owner', current_database(), 'CREATE'
       ) AS consent_owner_can_create_database_objects;

SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolcanlogin,
       rolinherit, rolbypassrls
FROM pg_roles
WHERE rolname IN (
    'consent_owner', 'consent_runtime',
  'REPLACE_WITH_API_LOGIN', 'REPLACE_WITH_WEBHOOK_LOGIN',
  'REPLACE_WITH_MIGRATION_LOGIN'
)
ORDER BY rolname;

SELECT member.rolname AS member_role,
       granted.rolname AS granted_role,
       membership.admin_option
FROM pg_auth_members AS membership
JOIN pg_roles AS member ON member.oid = membership.member
JOIN pg_roles AS granted ON granted.oid = membership.roleid
WHERE member.rolname IN (
  'REPLACE_WITH_API_LOGIN', 'REPLACE_WITH_WEBHOOK_LOGIN',
  'REPLACE_WITH_MIGRATION_LOGIN'
)
   OR granted.rolname IN ('consent_owner', 'consent_runtime')
ORDER BY 1, 2;
```

### Database and schema access

```sql
SELECT role_name,
       has_database_privilege(role_name, current_database(), 'CONNECT')
           AS can_connect,
       has_schema_privilege(role_name, 'public', 'USAGE')
           AS public_usage,
       has_schema_privilege(role_name, 'public', 'CREATE')
           AS public_create,
       has_schema_privilege(role_name, 'consent_crypto', 'USAGE')
           AS consent_crypto_usage,
       has_schema_privilege(role_name, 'consent_crypto', 'CREATE')
           AS consent_crypto_create
FROM unnest(ARRAY[
    'consent_owner', 'consent_runtime',
  'REPLACE_WITH_API_LOGIN', 'REPLACE_WITH_WEBHOOK_LOGIN',
  'REPLACE_WITH_MIGRATION_LOGIN'
]) AS role_name
ORDER BY role_name;

SELECT n.nspname AS schema_name, pg_get_userbyid(n.nspowner) AS owner,
       n.nspacl,
       acl.grantee, acl.grantor, acl.privilege_type, acl.is_grantable
FROM pg_namespace AS n
LEFT JOIN LATERAL aclexplode(
    COALESCE(n.nspacl, acldefault('n', n.nspowner))
) AS acl ON true
WHERE n.nspname IN ('public', 'consent_crypto')
ORDER BY n.nspname, acl.grantee, acl.privilege_type;
```

### Migration/runtime role security and extension ownership

```sql
SELECT role_name,
       (SELECT rolsuper FROM pg_roles WHERE rolname = role_name) AS superuser,
       (SELECT rolcreatedb FROM pg_roles WHERE rolname = role_name) AS createdb,
       (SELECT rolcreaterole FROM pg_roles WHERE rolname = role_name)
           AS createrole,
       (SELECT rolcanlogin FROM pg_roles WHERE rolname = role_name) AS can_login,
         (SELECT rolbypassrls FROM pg_roles WHERE rolname = role_name)
           AS bypass_rls
FROM unnest(ARRAY['consent_owner', 'consent_runtime']) AS role_name;

SELECT extension.extname, pg_get_userbyid(extension.extowner) AS owner,
       namespace.nspname AS schema_name
FROM pg_extension AS extension
JOIN pg_namespace AS namespace
  ON namespace.oid = extension.extnamespace
WHERE extension.extname = 'pgcrypto';
```

Expected: `consent_owner` is a non-login, non-superuser,
non-createdb/non-createrole role; `pgcrypto` and `consent_crypto` are owned
by `consent_owner`. Record actual output, not assumptions.

Check `PUBLIC` explicitly: ACL `grantee = 0` denotes `PUBLIC`. Any `CREATE`
privilege on `public` for runtime roles, unexpected `PUBLIC` privileges, or
unreviewed role membership is a blocker.

### Protected object ownership and table/column ACLs

```sql
SELECT n.nspname AS schema_name, c.relname AS object_name,
       c.relkind, pg_get_userbyid(c.relowner) AS owner, c.relacl,
       acl.grantee, acl.grantor, acl.privilege_type, acl.is_grantable
FROM pg_class AS c
JOIN pg_namespace AS n ON n.oid = c.relnamespace
LEFT JOIN LATERAL aclexplode(
    COALESCE(c.relacl, acldefault(
        CASE WHEN c.relkind = 'S' THEN 's'::"char" ELSE 'r'::"char" END,
        c.relowner
    ))
) AS acl ON true
WHERE n.nspname IN ('public', 'consent_crypto')
  AND (c.relname LIKE 'whatsapp_%' OR c.relname LIKE '%whatsapp%')
ORDER BY 1, 2, acl.grantee, acl.privilege_type;

SELECT table_schema, table_name, column_name, grantee, privilege_type,
       is_grantable
FROM information_schema.column_privileges
WHERE table_schema = 'public'
  AND table_name LIKE 'whatsapp_%'
ORDER BY table_name, grantee, column_name, privilege_type;
```

Compare owners against the migration definitions. Consent evidence and
protected function owners should be `consent_owner` where the migration sets
that owner. Do not change ownership to the runtime login.

### Function ownership, SECURITY DEFINER, and execute privileges

```sql
SELECT n.nspname AS schema_name, p.proname,
       pg_get_function_identity_arguments(p.oid) AS identity_arguments,
       pg_get_userbyid(p.proowner) AS owner,
       p.prosecdef AS security_definer,
       p.proconfig AS function_settings,
       p.proacl,
       acl.grantee, acl.grantor, acl.privilege_type, acl.is_grantable,
       has_function_privilege(
           'consent_runtime', p.oid, 'EXECUTE'
       ) AS consent_runtime_can_execute
FROM pg_proc AS p
JOIN pg_namespace AS n ON n.oid = p.pronamespace
LEFT JOIN LATERAL aclexplode(
    COALESCE(p.proacl, acldefault('f', p.proowner))
) AS acl ON true
WHERE n.nspname IN ('public', 'consent_crypto')
  AND p.proname LIKE '%whatsapp%'
ORDER BY 1, 2, 3, acl.grantee;

SELECT n.nspname, p.proname,
       pg_get_function_identity_arguments(p.oid) AS identity_arguments
FROM pg_proc AS p
JOIN pg_namespace AS n ON n.oid = p.pronamespace
WHERE n.nspname IN ('public', 'consent_crypto')
  AND p.proname LIKE '%whatsapp%'
  AND EXISTS (
      SELECT 1
      FROM aclexplode(
          COALESCE(p.proacl, acldefault('f', p.proowner))
      ) AS acl
      WHERE acl.grantee = 0
        AND acl.privilege_type = 'EXECUTE'
  )
ORDER BY 1, 2, 3;
```

Verify each `SECURITY DEFINER` function owner, pinned `search_path`,
authorization checks, and exact execute grants. Any unexpected `PUBLIC
EXECUTE` is a blocker.

### Triggers, dependencies, and constraints

```sql
SELECT t.tgrelid::regclass AS table_name, t.tgname,
       pg_get_triggerdef(t.oid) AS definition,
       p.proname AS function_name,
       pg_get_userbyid(p.proowner) AS function_owner
FROM pg_trigger AS t
JOIN pg_proc AS p ON p.oid = t.tgfoid
WHERE NOT t.tgisinternal
  AND t.tgrelid::regclass::text LIKE 'whatsapp_%'
ORDER BY 1, 2;

SELECT cst.conrelid::regclass AS table_name, cst.conname,
       pg_get_constraintdef(cst.oid) AS definition
FROM pg_constraint AS cst
WHERE cst.connamespace = 'public'::regnamespace
  AND cst.conrelid::regclass::text LIKE 'whatsapp_%'
ORDER BY 1, 2;

SELECT ref.oid::regclass AS referenced_object,
       dep.oid::regclass AS dependent_relation,
       d.deptype
FROM pg_depend AS d
JOIN pg_class AS ref ON ref.oid = d.refobjid
JOIN pg_class AS dep ON dep.oid = d.objid
WHERE ref.relnamespace = 'public'::regnamespace
  AND ref.relname LIKE 'whatsapp_%'
ORDER BY 1, 2;
```

The `pg_depend` query is a catalog aid, not a complete dependency report for
all object kinds. Also review foreign keys, views, function bodies, extension
ownership, indexes, and application SQL.

## DBA sign-off record

| Check                                        | Result / evidence reference | Status                               |
| -------------------------------------------- | --------------------------- | ------------------------------------ |
| Correct target, revision, and backup         | `[PENDING DBA]`             | REQUIRES PRODUCTION DBA VERIFICATION |
| Consent role attributes and memberships      | `[PENDING DBA]`             | REQUIRES PRODUCTION DBA VERIFICATION |
| Consent ownership / security-definer review  | `[PENDING DBA]`             | REQUIRES PRODUCTION DBA VERIFICATION |
| PUBLIC and runtime ACL review                | `[PENDING DBA]`             | REQUIRES PRODUCTION DBA VERIFICATION |
| Migration executor membership and privileges | `[PENDING DBA]`             | REQUIRES PRODUCTION DBA VERIFICATION |
| Restore rehearsal and post-migration checks  | `[PENDING DBA]`             | REQUIRES PRODUCTION DBA VERIFICATION |

No commands in this checklist grant privileges or modify schema. Any proposed
role or grant change requires separate DBA review, change approval, and
least-privilege testing in an isolated environment first.
