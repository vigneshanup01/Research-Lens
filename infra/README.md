# infra/

Everything about how ResearchLens runs, rather than what it does.

```
infra/
  docker/
    Dockerfile.python     shared image for apps/api and apps/worker
    Dockerfile.web        Vite dev server for apps/web
    Dockerfile.postgres   fallback: pgvector built on postgres:16-alpine
```

`Dockerfile.postgres` is only for networks that cannot pull
`pgvector/pgvector:pg16`; select it with the
`docker-compose.pgvector-build.yml` overlay at the repo root. It builds
pgvector with `with_llvm=no`, which skips JIT bitcode (that step needs a clang
version matching the one Postgres was compiled with) — the extension itself is
identical.

The compose file at the repo root is the local environment; it is the single
entry point (`docker compose up`) and the thing CI's `stack` job asserts on.

Deployment manifests land here when there is something to deploy.
