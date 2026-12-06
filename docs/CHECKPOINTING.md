# PostgreSQL checkpointing and resume

The workflow is compiled with a LangGraph checkpointer. The backend actually
used is exposed by `runtime.backend` and `runtime.health()`; the code never
claims PostgreSQL when it fell back to `MemorySaver`.

---

## Configuration

```bash
export BALADIYA_CHECKPOINT_BACKEND=postgres   # auto | postgres | memory
export BALADIYA_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/tunisovereign_db
# or POSTGRES_HOST / POSTGRES_PORT / POSTGRES_DB / POSTGRES_USER / POSTGRES_PASSWORD
```

`auto` tries PostgreSQL and falls back to `MemorySaver` with a warning.
`postgres` **raises** if the connection or `setup()` fails, so a production run
cannot silently lose persistence.

Dependencies:

```text
langgraph-checkpoint-postgres>=3.0
psycopg[binary]>=3.2
```

Tables are created by `PostgresSaver.setup()` on runtime entry.

---

## Run with PostgreSQL

```bash
docker compose up -d db
export BALADIYA_CHECKPOINT_BACKEND=postgres
python -m agent.baladiya.cli demo --backend postgres
```

For a standalone test database:

```bash
docker run --name baladiya-pg-test \
  -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=baladiya_test \
  -p 55432:5432 -d postgres:16-alpine

# PowerShell
$env:BALADIYA_TEST_DATABASE_URL="postgresql://postgres:postgres@localhost:55432/baladiya_test"
pytest tests/test_checkpoint_postgres.py -q
```

```bash
# bash
export BALADIYA_TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:55432/baladiya_test
pytest tests/test_checkpoint_postgres.py -q
```

---

## What the test proves

`tests/test_checkpoint_postgres.py`:

1. runs proposal 21 until the `interrupt()` in `human_approval_gate`;
2. closes the checkpointer/connection (simulated process exit);
3. creates a **new** repository object and a **new** `PostgresSaver`
   connection;
4. reads the same `thread_id` and recovers the pending approval ID;
5. resumes with `Command(resume={"decision": "APPROVED", ...})`;
6. reaches `SETTLED` with the original approval ID.

Observed result during development (PostgreSQL 16, local Docker):

```text
1 passed in 2.35s
```

The JSON side-store `BALADIYA_DATA_FILE` is only needed to persist the fixture
approval record across the simulated restart. In production Student 1's Django
database is the approval source of truth.

---

## Resume without PostgreSQL

MemorySaver also supports the interrupt/resume cycle, which is what the fast
tests use:

```bash
python -m agent.baladiya.cli demo
```

The difference is explicitly reported: `runtime.health()["checkpoint_backend"]`
is `memory` and the health status is `degraded`.
