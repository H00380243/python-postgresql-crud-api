---
name: python-postgresql-crud-api
description: Generate Python PostgreSQL CRUD API code from existing models with a strict api/service/db layered architecture. Use when asked to create, add, scaffold, or refactor CRUD endpoints, routers, services, repositories/DAO/db access, Pydantic schemas, or tests for FastAPI/Flask/Django-style Python projects backed by PostgreSQL; especially for requests like “基于 Python PostgreSQL model 生成增删改查接口”, “生成 CRUD 接口”, or “api service db 三层”.
---

# Python PostgreSQL CRUD API

## Overview

Generate CRUD endpoints from Python/PostgreSQL model definitions while preserving the target project's existing framework, ORM, naming, dependency injection, transaction, and error-handling patterns. Default to a three-layer implementation: `api` handles HTTP concerns, `service` handles business rules and orchestration, and `db` handles persistence only.

## Workflow

1. **Inspect the project first**
   - Locate existing models, routers/controllers, services, db/repository modules, schemas/serializers, dependency providers, tests, and migrations.
   - Identify framework and ORM: FastAPI/Flask/Django/Starlite/etc.; SQLAlchemy/SQLModel/Tortoise/Django ORM/psycopg raw SQL.
   - Match existing sync vs async style, transaction boundaries, pagination conventions, response envelope, auth dependencies, logging, and error classes.

2. **Extract model metadata**
   - Prefer reading the model source directly.
   - For SQLAlchemy declarative models, optionally run `scripts/inspect_sqlalchemy_model.py <model-file.py>` to produce a JSON field summary without importing the project.
   - Determine table name, primary key, nullable fields, defaults, unique fields, timestamps, relationships, and fields that must not be client-writable.

3. **Design the generated surface**
   - CRUD endpoints: create, list, get, update/patch, delete.
   - Schemas/DTOs: create input, update input, output/read model, list response if the project uses one.
   - Service API: business-level methods that validate existence, enforce invariants, map domain errors, and coordinate transactions.
   - DB API: persistence methods only; no HTTP exceptions, request objects, or response formatting.

4. **Implement in three layers**
   - `api`: route decorators, request/response models, query params, dependency injection, status codes.
   - `service`: validation, orchestration, not-found/conflict handling, calls into db layer.
   - `db`: SQL/ORM queries, persistence, row locking if needed, pagination query mechanics.
   - Keep imports acyclic: `api -> service -> db -> model`; never import `api` from lower layers.

5. **Add registration and tests**
   - Register routers/controllers where the project expects them.
   - Add or update tests at the same level as existing CRUD tests: API tests for HTTP behavior, service/db unit tests only if the project already has that convention.
   - Run the narrow relevant test target first, then broader checks if practical.

## Layering Rules

### API layer

Do:
- Parse HTTP path/query/body parameters.
- Declare auth/session dependencies.
- Convert service results to the project's response schema.
- Set HTTP status codes (`201` create, `200` read/update/list, `204` delete unless project differs).

Do not:
- Build SQLAlchemy queries directly.
- Commit/rollback transactions directly unless existing project dependencies make the API dependency own transaction lifecycle.
- Encode business rules beyond request-shape validation.

### Service layer

Do:
- Own use-case methods: `create_*`, `list_*`, `get_*`, `update_*`, `delete_*`.
- Validate existence and uniqueness/conflict behavior.
- Decide whether delete is hard-delete or soft-delete based on model/project conventions.
- Translate db-layer results into domain/application errors used by the API layer.

Do not:
- Import route/router objects.
- Return framework-specific response objects unless the existing codebase already does this.

### DB layer

Do:
- Encapsulate ORM/raw SQL operations.
- Accept sessions/connections explicitly or through the repository constructor, matching project style.
- Keep functions composable and testable.
- Return model instances/rows or `None`; let service decide user-facing semantics.

Do not:
- Raise HTTP exceptions.
- Read request context, auth context, or JSON bodies.

## Default Generation Choices

Use these defaults only when the project lacks a clear convention:

- Framework: FastAPI.
- ORM: SQLAlchemy 2.x.
- PostgreSQL driver: existing project choice; otherwise async SQLAlchemy with `asyncpg` for new async apps, sync SQLAlchemy for sync apps.
- Schemas: Pydantic v2 (`model_config = ConfigDict(from_attributes=True)`) unless the project uses Pydantic v1.
- Update endpoint: `PATCH /resources/{id}` with partial update schema.
- Delete endpoint: return `204 No Content` for hard delete.
- Pagination: `limit` and `offset` query params with safe bounds.
- Errors: `404` for not found, `409` for uniqueness conflicts, `400/422` for validation depending on framework convention.

## File Placement Checklist

Before writing code, infer the target paths from existing patterns. Common FastAPI layout:

```text
app/
  api/          # routers/controllers: HTTP only
  services/     # business use cases
  db/           # repositories/DAO/query functions
  models/       # SQLAlchemy/SQLModel models
  schemas/      # Pydantic DTOs
  tests/
```

If the project uses singular names (`service`, `repository`, `crud`, `dao`) or feature folders, follow that instead.

## Quality Checklist

Before finishing:

- [ ] The generated endpoint is registered and reachable.
- [ ] API, service, and db layers are separated with no lower-layer HTTP dependencies.
- [ ] Create/update schemas exclude server-managed fields: primary keys, timestamps, computed columns, soft-delete flags, tenant/user ownership fields unless explicitly writable.
- [ ] Partial update does not overwrite unspecified fields with `None` unless the user intended that.
- [ ] List endpoint has pagination and deterministic ordering.
- [ ] Not-found and conflict behavior matches existing project style.
- [ ] Transactions are committed/rolled back in the same place the project already uses.
- [ ] Tests or at least import/type checks were run; report any skipped checks.

## References

Read `references/layered-crud-patterns.md` when the project has no obvious CRUD pattern or when generating a new FastAPI + SQLAlchemy layered implementation from scratch.
