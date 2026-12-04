## Breakage Journal (Lab 5)

### Breakage 1: Removed CORS completely
- What I did: Commented out `app.add_middleware(CORSMiddleware, ...)` in `main.py`.
- Console: Access to fetch at 'http://localhost:8000/courses' has been blocked by CORS policy.
- Network: `/courses` request red (CORS error), POST preflight gets 405 Method Not Allowed.
- Cause: FastAPI did not return Access-Control-Allow-Origin headers.
- How I found it: Algorithm step 2 & 4.

### Breakage 2: Trailing slash in allow_origins
- What I did: Set `allow_origins=["http://localhost:3000/"]`.
- Console: Response to preflight request doesn't pass access control check.
- Network: OPTIONS request returned status 400.
- Cause: Origin matching requires exact scheme + host + port without trailing slash.
- How I found it: Algorithm step 3.

### Breakage 3: Removed allow_methods
- What I did: Removed `allow_methods=["*"]`.
- Console: Response to preflight request doesn't pass access control check: It does not have HTTP ok status.
- Network: OPTIONS preflight returned 400 (Disallowed CORS method).
- Cause: Only GET is allowed by default; POST was rejected during preflight.
- How I found it: Algorithm step 4.

### Breakage 4: Origin mismatch (127.0.0.1 vs localhost)
- What I did: Accessed frontend via `http://127.0.0.1:3000/filter`.
- Console: Blocked by CORS policy: No 'Access-Control-Allow-Origin' header is present.
- Network: Request red (CORS error).
- Cause: Browser treats `127.0.0.1` and `localhost` as distinct origins.
- How I found it: Algorithm step 3.

### Breakage 5: Python KeyError in backend
- What I did: Replaced `p["offset"]` with `p["ofset"]` in `main.py`.
- Console: No 'Access-Control-Allow-Origin' header is present on the requested resource.
- Network: Status 500 Internal Server Error in backend logs.
- Cause: Unhandled Python exceptions result in HTTP 500 without CORS headers attached.
- How I found it: Algorithm step 5 (Checking backend terminal logs).



course-catalog-api

Backend of the course catalog: FastAPI, SQLAlchemy 2.1, PostgreSQL 18, and Alembic migrations (Labs 4–7).

1. How to run

Python 3.11+ and PostgreSQL 16+ (tested on PostgreSQL 18, port 5434) are required.

Once, as the postgres superuser (or via pgAdmin 4), create the role and database:

CREATE ROLE catalog_app LOGIN PASSWORD 'change-me';
CREATE DATABASE course_catalog OWNER catalog_app;

Set up the virtual environment, apply migrations, seed initial data, and start the development server:

python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt

Copy-Item .env.example .env
# Ensure .env contains:
# DATABASE_URL=postgresql+psycopg://catalog_app:change-me@127.0.0.1:5434/course_catalog
# SQL_ECHO=true

alembic upgrade head
psql "postgresql://catalog_app:change-me@127.0.0.1:5434/course_catalog" -v ON_ERROR_STOP=1 -f seed.sql
fastapi dev main.py

Interactive API documentation (Swagger UI) is available at http://127.0.0.1:8000/docs.

2. API changes (Lab 7)

Data storage has been migrated from in-memory Python lists (data.py) to PostgreSQL 18 using SQLAlchemy 2.1 ORM and Alembic migrations:

- Persistent storage & session management: Every HTTP request receives an isolated Session via Depends(get_db) with automatic cleanup after request completion.
- Course filtering & schema updates:
  - Added the required level field (beginner / intermediate) to the Course ORM model and CourseOut Pydantic schema.
  - GET /courses now supports query filtering by ?level=<value> alongside ?is_elective=, ?sort=, ?limit=, and ?offset=.
- New endpoints for students, enrollments, and statistics:
  - GET /students, POST /students, DELETE /students/{student_id}
  - GET /enrollments, POST /enrollments, DELETE /enrollments/{enrollment_id}
  - GET /stats — aggregated course and student enrollment metrics computed via SQL.
- Database constraint error mapping: PostgreSQL IntegrityError exceptions are intercepted via err.orig.diag.constraint_name and translated into semantic HTTP responses (404, 409, 422) instead of unhandled 500 errors.

3. Alembic commands reference

Command | Purpose
--- | ---
alembic init alembic | Initialize the alembic/ directory and alembic.ini configuration file.
alembic revision --autogenerate -m "..." --rev-id XXXX | Compare Base.metadata against the live DB schema and generate a migration script.
alembic revision -m "..." --rev-id XXXX | Create an empty migration template for manual operations without autogeneration.
alembic upgrade head | Apply all pending migrations up to the latest revision.
alembic upgrade 0001:0002 --sql | Output raw SQL statements for a revision range without modifying the DB (offline mode).
alembic downgrade -1 | Roll back the most recently applied migration by one step.
alembic current | Display the current database revision stored in the alembic_version table.
alembic heads | Show all branch heads in alembic/versions/ (used to detect diverging branches).
alembic merge heads -m "..." --rev-id XXXX | Merge multiple divergent migration branches into a single linear merge revision.
alembic check | Verify that SQLAlchemy models and the live database schema are completely in sync.
alembic stamp head | Mark an existing database as being at head without executing upgrade() DDL statements.

4. Experiment log (Experiments 1–8)

1. Naming convention mismatch (NAMING_CONVENTION): Temporarily changing "uq" from "%(table_name)s_%(column_0_N_name)s_key" to "%(table_name)s_%(column_0_name)s_unique" caused check_models.py to report mismatched constraint names (enrollments_course_id_unique, students_email_unique vs PostgreSQL's *_key). Restoring the original template resolved the diff.
2. Bypassing Pydantic validation (Field(min_length=2)): Removing min_length=2 on StudentIn.name allowed a 1-character name ("N") past FastAPI validation, which PostgreSQL immediately rejected via CheckConstraint("length(name) >= 2") (students_name_check), returning 500 Internal Server Error (try_errors.py passed 4 of 5). Restoring Field(min_length=2) restored 422 validation.
3. Typo in CONSTRAINT_ERRORS key: Renaming "students_email_key" to "students_email_uniq" in main.py caused duplicate email registration to fall through the constraint lookup dictionary and return 500 instead of 409 Conflict. Fixing the key restored 5 of 5 as expected.
4. Manual schema drift detection (alembic check): Altering courses.title directly in PostgreSQL (DROP NOT NULL and TYPE varchar(100)) caused alembic check to fail with FAILED: New upgrade operations detected (modify_nullable and modify_type). Reverting the column to TEXT NOT NULL restored schema parity.
5. Direct NOT NULL column addition on non-empty table: Running an autogenerated ALTER TABLE courses ADD COLUMN level TEXT NOT NULL failed with psycopg.errors.NotNullViolation: column "level" of relation "courses" contains null values. Splitting the migration into 3 steps (ADD COLUMN ... NULL -> UPDATE -> ALTER COLUMN ... SET NOT NULL) succeeded cleanly.
6. Missing import models in alembic/env.py: Commenting out import models left Base.metadata empty, causing alembic revision --autogenerate to generate op.drop_table(...) for enrollments, students, and courses. Uncommenting the import prevented destructive autogeneration.
7. Model change detection (Student.phone): Adding phone: Mapped[str | None] to Student triggered Detected added column 'students.phone' during alembic check. Removing the temporary field restored schema parity.
8. Branching and merging heads (alembic merge heads): Creating two parallel revisions (0003 and 0004 --head 0002 --splice) produced two concurrent heads in alembic heads. Running alembic merge heads --rev-id 0005 unified them (down_revision = ('0003', '0004')), after which the temporary files (0003–0005) were removed.

5. Design decisions

- Explicit NAMING_CONVENTION in MetaData: PostgreSQL automatically generates predictable constraint names (<table>_<col>_key, <table>_<col>_fkey, <table>_pkey). Configuring matching templates in SQLAlchemy prevents false-positive diffs during Alembic autogeneration and allows the API to map violated constraint names reliably.
- Three-step migration for mandatory columns: Adding a NOT NULL column without a permanent server_default to a populated table violates relational integrity. Separating schema addition (nullable=True), data backfill (UPDATE ... CASE WHEN is_elective ...), and constraint enforcement (nullable=False) ensures safe, deterministic migrations.
- Two-layer integrity protection (DB + API): Business invariants (credits > 0, likes >= 0, length(name) >= 2, UNIQUE(email), ON DELETE RESTRICT) are enforced directly inside PostgreSQL so data cannot be corrupted by any client, while raise_http_error translates diag.constraint_name into semantic HTTP status codes.
- Baseline synchronization via alembic stamp head: Because the initial tables were deployed via schema.sql in Lab 6, migration 0001 was verified on an empty scratch database and then stamped onto course_catalog as a clean baseline for subsequent migrations.

6. Migration 0002 self-check

To confirm that revision 0002 (0002_add_course_level.py) is fully reversible and leaves zero schema drift:

- Offline SQL inspection (alembic upgrade 0001:0002 --sql):

ALTER TABLE courses ADD COLUMN level TEXT;
UPDATE courses SET level = CASE WHEN is_elective THEN 'beginner' ELSE 'intermediate' END;
ALTER TABLE courses ALTER COLUMN level SET NOT NULL;
UPDATE alembic_version SET version_num='0002' WHERE alembic_version.version_num = '0001';

- Round-trip execution:
  - alembic downgrade -1 executes ALTER TABLE courses DROP COLUMN level and reverts alembic_version to 0001.
  - alembic upgrade head re-adds courses.level, backfills 'beginner' for elective courses (api-design, ai-integration) and 'intermediate' for core courses, enforces NOT NULL, and advances alembic_version to 0002 (head).
- Verification checks:
  - alembic current -> 0002 (head)
  - alembic check -> No new upgrade operations detected.
  - GET /courses?level=beginner -> returns api-design and ai-integration with "level": "beginner".

  ## Lab 8: GraphQL API (Strawberry), DataLoader, and REST Comparison

### Architecture & API Changes
* **Single `POST /graphql` endpoint** (along with the built-in GraphiQL IDE in development mode) implemented with **Strawberry GraphQL** on top of the shared service layer (`services.py`).
* **Types & Queries (`Query`):**
  * `courses(limit)` — lists available courses;
  * `course(id)` — retrieves a single course by ID (returns `null` if not found);
  * `student(id)` — retrieves a student profile along with nested enrollments (`enrollments`) and course details (`course`).
* **Mutations (`Mutation`):**
  * `enroll(studentId, courseId)` — enrolls a student in a course and returns structured domain errors in `userErrors` (`ALREADY_ENROLLED`, `COURSE_NOT_FOUND`, `STUDENT_NOT_FOUND`);
  * `likeCourse(id)` — atomically increments the course like counter (`UPDATE courses SET likes = likes + 1`) without race conditions.
* **N+1 Query Optimization (`DataLoader`):**
  * Implemented a generic `batch_loader` using `strawberry.dataloader.DataLoader` to collect keys per execution tick and fetch related records in a single `WHERE column IN (...)` query.
  * Added the `X-SQL-Queries` response header to track exact SQL query counts per request.
* **Connection Pool Tuning (`db.py`):**
  * Updated `create_engine` with `pool_size=20`, `max_overflow=40`, and `pool_pre_ping=True` to handle concurrent request bursts reliably.

### GraphQL Security Guardrails
The schema includes Strawberry extensions to prevent abusive or overly expensive queries:
* `QueryDepthLimiter(max_depth=5)` — blocks deeply nested recursive queries;
* `MaxAliasesLimiter(max_alias_count=10)` — prevents alias flooding;
* `MaxTokensLimiter(max_token_count=500)` — caps maximum query token size;
* `DisableIntrospection()` — automatically disables schema introspection when `ENV=prod` is set.

### Frontend Integration (`my-app`)
* Added the GraphQL client (`src/lib/graphql.ts`) and the `/my-courses` page (`src/app/my-courses/page.tsx`, e.g., `http://localhost:3000/my-courses?studentId=2`), which fetches a student's profile and all enrolled courses in a single GraphQL request instead of multiple REST calls.

### Verification & Test Commands
Ensure the server is running on port `8000` (`.\.venv\Scripts\uvicorn.exe main:app --port 8000`) and the database is seeded (`psql "postgresql://catalog_app:change-me@127.0.0.1:5434/course_catalog" -v ON_ERROR_STOP=1 -f seed.sql`):

```powershell
# Verify queries, mutations, and error handling (expected: 8 of 8 as expected)
.\.venv\Scripts\python.exe try_graphql.py

# Verify N+1 elimination via DataLoader (expected: 3 SQL queries)
.\.venv\Scripts\python.exe try_n_plus_1.py

# Verify depth, alias, and token limits (expected: allowed for normal query, blocked for 3 attacks)
.\.venv\Scripts\python.exe try_protection.py

# Stress-test 50 concurrent likeCourse mutations (expected: diff: +50)
.\.venv\Scripts\python.exe flood_likes.py

# Benchmark REST vs GraphQL for student #2
.\.venv\Scripts\python.exe measure.py
```

### Experiment Log & Benchmark (REST vs GraphQL)
Scenario: fetching a student's profile (`studentId = 2`) and all enrolled courses (`title`, `credits`, `likes`).

| Metric | REST (`GET /enrollments` + 3× `GET /courses/{id}`) | GraphQL (`POST /graphql`) | Improvement |
| :--- | :---: | :---: | :--- |
| **HTTP requests** | 4 | **1** | 4× fewer network round-trips |
| **SQL queries (`X-SQL-Queries`)** | 4 | **3** | Batched nested lookups via `DataLoader` |
| **Payload (bytes)** | 1596 B | **310 B** | 5.15× smaller payload (no overfetching) |
| **Time (ms)** | 132.13 ms | **33.53 ms** | 3.94× faster execution |

### Key Design Decisions
1. **Shared Service Layer (`services.py`):** Both REST and GraphQL delegate business logic to the same service functions, keeping validation, transactions, and atomic updates consistent.
2. **Eliminating Overfetching & Underfetching:** In REST, assembling the student dashboard requires fetching all enrollments and making separate per-course requests with unused fields; GraphQL returns only the requested fields in one round-trip.
3. **Separating System & Domain Errors:** Expected business rule failures in mutations return HTTP 200 with structured `userErrors`, whereas malformed queries and security guardrail violations are rejected at schema validation time.


## Lab 8: GraphQL API (Strawberry), DataLoader, and REST Comparison

### Quick Start from Scratch
1. Start PostgreSQL on port `5434` and apply migrations & seed data:
   ```powershell
   alembic upgrade head
   psql "postgresql://catalog_app:change-me@127.0.0.1:5434/course_catalog" -v ON_ERROR_STOP=1 -f seed.sql
   ```
2. Run the FastAPI + Strawberry GraphQL server:
   ```powershell
   .\.venv\Scripts\uvicorn.exe main:app --port 8000
   ```
3. Open GraphiQL at `http://127.0.0.1:8000/graphql` (automatically disabled when `ENV=prod`).

### API Changes
* **Shared Service Layer (`services.py` & `problem.py`):** Extracted business logic from REST routes into `services.py` and standardized REST errors as RFC 9457 `application/problem+json`.
* **GraphQL Endpoint (`POST /graphql`):** Added Strawberry schema with per-request DB session and `DataLoader` instances in context.
* **Queries & Mutations:** Added `courses(limit)`, `course(id)`, `student(id)`, `enroll(input)`, and `likeCourse(id)` returning structured `userErrors`.
* **SQL Counter & Guardrails:** Added `X-SQL-Queries` response header, `QueryDepthLimiter(5)`, `MaxAliasesLimiter(10)`, `MaxTokensLimiter(500)`, `limit` range validation (`1..100`), error masking in `prod`, and `DisableIntrospection` when `ENV=prod`.

### Example GraphQL Queries & Mutations

**1. Nested "My Courses" Query:**
```graphql
query MyCourses($id: ID!) {
  student(id: $id) {
    id
    name
    email
    enrollments {
      enrolledAt
      course {
        id
        title
        credits
        likes
      }
    }
  }
}
```

**2. Enroll Mutation with `userErrors`:**
```graphql
mutation EnrollStudent {
  enroll(input: { studentId: "2", courseId: "api-design" }) {
    enrollment {
      studentId
      courseId
    }
    userErrors {
      code
      field
      message
    }
  }
}
```

**3. Atomic Like Mutation:**
```graphql
mutation LikeCourse {
  likeCourse(id: "api-design") {
    course {
      id
      title
      likes
    }
    userErrors {
      code
      message
    }
  }
}
```

### REST vs GraphQL Comparison (`measure.py`)
Scenario: loading student `#2` profile and all 3 enrolled courses (`title`, `credits`, `likes`).

| Metric | REST (`GET /enrollments` + 3× `GET /courses/{id}`) | GraphQL (`POST /graphql`) | Improvement |
| :--- | :---: | :---: | :--- |
| **HTTP requests** | 4 | **1** | 4× fewer round-trips |
| **SQL queries (`X-SQL-Queries`)** | 4 | **3** | Batched via `DataLoader` |
| **Payload size (bytes)** | 1596 B | **310 B** | 5.15× smaller payload |
| **Total time (ms)** | 132.13 ms | **33.53 ms** | 3.94× faster |

**Conclusion:** GraphQL eliminated both underfetching (4 sequential HTTP calls reduced to 1) and overfetching (filtering all enrollments client-side and downloading unused course fields), cutting payload size by 80% and response latency nearly 4×.

### Experiment Log (8 Experiments)

1. **REST Problem Details Validation (`try_errors.py`)**
   * **Observation:** Invalid payloads and duplicate enrollments returned inconsistent FastAPI default errors.
   * **Cause:** Exception handlers were not normalized to RFC 9457.
   * **Fix:** Added `problem.py` returning `application/problem+json` with `type`, `title`, `status`, and `detail` (`5 of 5` passed).
2. **GraphQL Schema & Type Mapping (`try_graphql.py`)**
   * **Observation:** Querying `course(id: "nope")` or unknown fields needed clean GraphQL semantics.
   * **Cause:** Missing nullable return types on lookup resolvers.
   * **Fix:** Typed `course(id)` as `CourseType | None` and verified `8 of 8` cases in `try_graphql.py`.
3. **Domain Errors vs Transport Errors in Mutations**
   * **Observation:** Raising exceptions for `ALREADY_ENROLLED` aborted the whole GraphQL response.
   * **Cause:** Business rule violations were treated as unhandled execution errors.
   * **Fix:** Added `userErrors` payload field (`ALREADY_ENROLLED`, `COURSE_NOT_FOUND`, `STUDENT_NOT_FOUND`) alongside nullable result objects.
4. **N+1 Query Explosion on Nested Lists (`try_n_plus_1.py`)**
   * **Observation:** Fetching 3 students with enrollments and courses triggered `1 + N + M` SQL statements (`X-SQL-Queries` > 10).
   * **Cause:** Field resolvers queried SQLAlchemy individually per parent row.
   * **Fix:** Implemented per-request `DataLoader` batching (`WHERE id IN (...)`), reducing queries to **3**.
5. **Query Depth & Alias Flooding (`try_protection.py`)**
   * **Observation:** Deep circular queries (`student -> enrollments -> student -> ...`) and repeated aliases could overload the server.
   * **Cause:** No static query complexity limits on the Strawberry schema.
   * **Fix:** Enabled `QueryDepthLimiter(max_depth=5)`, `MaxAliasesLimiter(max_alias_count=10)`, and `MaxTokensLimiter(max_token_count=500)`.
6. **Introspection Exposure in Production**
   * **Observation:** Full schema structure remained queryable via `__schema` regardless of environment.
   * **Cause:** GraphiQL and introspection were enabled unconditionally.
   * **Fix:** Configured `DisableIntrospection()` and error masking when `ENV=prod`.
7. **Concurrent `likeCourse` Race Condition & Pool Exhaustion (`flood_likes.py`)**
   * **Observation:** Sending 50 concurrent `likeCourse` mutations hit `QueuePool limit of size 5 overflow 10 reached` and risked lost updates.
   * **Cause:** Read-modify-write in Python is non-atomic and default SQLAlchemy pool (`15`) was too small for burst concurrency.
   * **Fix:** Used atomic SQL `UPDATE courses SET likes = likes + 1` in `services.py` and tuned `db.py` (`pool_size=20, max_overflow=40`), achieving exact `+50` diff.
8. **End-to-End Frontend & Benchmark Latency (`measure.py`)**
   * **Observation:** The REST "My courses" page required 4 HTTP requests (1596 bytes, 132.13 ms).
   * **Cause:** Client-side filtering of `/enrollments` followed by N per-course fetches.
   * **Fix:** Built `/my-courses` on GraphQL, cutting load to 1 HTTP request, 310 bytes, and 33.53 ms.

### Decisions
1. **Why use `userErrors` in mutation payloads instead of top-level GraphQL `errors`?**
   Top-level `errors` represent unexpected system, syntax, or validation failures and nullify the entire data branch. Expected business outcomes (like `ALREADY_ENROLLED` or `COURSE_NOT_FOUND`) are part of the typed schema contract (`userErrors`), allowing the Next.js client to render field-specific messages cleanly without losing partial mutation data.
2. **Why instantiate `DataLoader` per request in the GraphQL context instead of globally?**
   `DataLoader` caches loaded objects in memory for the lifetime of its instance. A global loader would serve stale data across different users and requests and leak memory, whereas a per-request loader deduplicates and batches queries within a single GraphQL execution tree and is garbage-collected immediately afterward.
3. **When is REST still preferable over GraphQL in this project?**
   REST remains simpler and more efficient for standard HTTP caching (CDN/browser caching on `GET /courses` by URL), simple CRUD endpoints with fixed shapes, and binary/webhook integrations where a single query language and schema parser add unnecessary overhead.


   ## Authentication & Access Control (Lab 9)

### Access Matrix (REST)
| Request | Anonymous | Student (id=1) | Admin |
| :--- | :---: | :---: | :---: |
| `GET /courses` | 200 | 200 | 200 |
| `GET /me` | 401 | 200 | 200 |
| `GET /enrollments` | 401 | 403 | 200 |
| `POST /enrollments` (self) | 401 | 201 | - |
| `POST /enrollments` (other) | 401 | 403 | 201 |
| `POST /students` | 401 | 403 | 201 |

### Security Threats & Mitigations
| Threat | Mitigation in Project |
| :--- | :--- |
| **Credential brute-force / weak hashing** | Passwords hashed with **Argon2id** (`pwdlib`). |
| **User enumeration via response time** | Constant-time login check using `DUMMY_HASH` when e-mail is not found (~59 ms vs ~59 ms). |
| **Token forgery / algorithm confusion** | HS256 JWT verified with explicit `algorithms=["HS256"]`, `issuer`, and short `exp` (15 min). |
| **BOLA / IDOR on enrollments & emails** | Owner check `can_access_student()` in REST (`POST /enrollments`) and GraphQL (`Student.email` via `IsSelfOrAdmin`, `enroll` mutation). |
| **XSS token theft in frontend** | JWT stored in `httpOnly`, `Secure`, `SameSite=Lax` cookie via Next.js Server Actions; inaccessible to `document.cookie`. |
# course-catalog-api

Backend of the course catalog: FastAPI, SQLAlchemy, PostgreSQL, Alembic migrations,
GraphQL on Strawberry, and JWT login with roles (Labs 4–9, “Advanced Web Technologies”).

## How to run

You need Python 3.11 or newer and PostgreSQL 16 or newer.

Once, as the `postgres` superuser, create the role and the database (adjust the port if PostgreSQL runs on `5432` instead of `5434`):

```sql
CREATE ROLE catalog_app LOGIN PASSWORD 'change-me';
CREATE DATABASE course_catalog OWNER catalog_app;
```

Then, from the project folder:

```bash
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate

pip install -r requirements.txt

# Copy .env.example to .env and generate a 32-byte hex SECRET_KEY:
python -c "import secrets; print(secrets.token_hex(32))"

alembic upgrade head
psql -h 127.0.0.1 -p 5434 -U catalog_app -d course_catalog -v ON_ERROR_STOP=1 -f seed.sql
python seed_users.py

fastapi dev main.py
```

REST docs: http://localhost:8000/docs. GraphiQL: http://localhost:8000/graphql.

Demo users (course passwords; a real project never publishes them):

| E-mail | Role | Password |
|--------|------|----------|
| admin@example.com | admin | admin-demo-password |
| aigerim@example.com | student (student 1) | aigerim-demo-pass |
| daniyar@example.com | student (student 2) | daniyar-demo-pass |
| asel@example.com | student (student 3) | asel-demo-password |

`seed.sql` also clears `users`: after it, always run `python seed_users.py`.

## Access matrix

The codes come from `python try_access.py` (14 of 14 as expected). The “—” cell: the
administrator has no student profile, so there is nobody to enroll “for yourself”.

| Request | Anonymous | Student | Administrator |
|---------|-----------|---------|---------------|
| `GET /courses` | 200 | 200 | 200 |
| `GET /me` | 401 | 200 | 200 |
| `GET /enrollments` | 401 | 403 | 200 |
| `POST /enrollments`, for yourself | 401 | 201 | — |
| `POST /enrollments`, for another | 401 | 403 | 201 |

## Open spots

Found by `scan_routes.py` and `scan_graphql.py`; not closed in this lab.

| Route or field | Verdict | How to close it |
|----------------|---------|-----------------|
| `GET /` | by design: service root info is public | no need to close it |
| `GET /courses` | by design: the course catalog is open to everyone | no need to close it |
| `GET /courses/{course_id}` | by design: course details are public | no need to close it |
| `POST /courses/{course_id}/like` | a hole: an anonymous caller can inflate the like counter | require `CurrentUser` and allow one like per user |
| `POST /students` | a hole: any anonymous caller can create student profiles | restrict with `AdminUser` |
| `GET /stats/courses` | by design: aggregated public catalog statistics | no need to close it |
| GraphQL `courses` | by design: public course catalog query | no need to close it |
| GraphQL `course` | by design: public single-course query | no need to close it |
| GraphQL `student` | a hole: any anonymous caller can look up student profiles by ID | require `IsAuthenticated` and protect private fields with `IsSelfOrAdmin` |
| GraphQL `enrollments` | a hole: exposes enrollment records of all students to anyone | restrict root query with `IsAdmin` |
| GraphQL `Course.enrollments` | a hole: leaks which students are enrolled in a course | restrict field with `IsAdmin` |
| GraphQL `Student.enrollments` | a hole: any caller can inspect another student's enrollments | restrict field with `IsSelfOrAdmin` |
| GraphQL `enroll` | a hole: bypasses REST `POST /enrollments` checks without authentication | require `IsAuthenticated` and verify `can_access_student()` |
| GraphQL `likeCourse` | a hole: anonymous caller can increment course likes via GraphQL | require `IsAuthenticated` |

## Threat table

| Where | What can break | How it is covered | How I checked |
|-------|----------------|-------------------|---------------|
| The login form | User enumeration via error text or response timing; brute-force password guessing | Unified `401 Incorrect email or password` message and constant-time hash check with `DUMMY_HASH` in `auth.py` | `try_auth.py` (6/6) and Experiment 2 (`try_timing.py`: 57.4 ms vs 57.7 ms) |
| Passwords and the key | Plaintext password leak from DB; weak or missing JWT signing key; `.env` committed to Git | Argon2id (`pwdlib` `PasswordHash.recommended()`) in `security.py`; `Field(min_length=32)` without default in `config.py`; `.env` in `.gitignore` | `check_users.py` (4/4), Experiment 1 (`ValidationError` on missing/short key), `git ls-files` |
| Token and role | Forged, expired, or unsigned JWTs (`alg: none`, wrong `iss` or key); stale admin rights after demotion | Explicit `algorithms=["HS256"]`, `issuer`, `require=["exp", "sub", "iss"]` in `security.py`; fresh role lookup via `db.get(User, user_id)` on every request | Experiment 3 (`try_tokens.py` 9/9) and Experiment 4 (DB role `UPDATE` took effect immediately on existing token) |
| Permissions on objects | BOLA/IDOR (enrolling other students, reading all enrollments or student e-mails via GraphQL) | `AdminUser` on `GET /enrollments`, `can_access_student()` on `POST /enrollments`, `IsAuthenticated`/`IsAdmin`/`IsSelfOrAdmin` on nullable `Student.email` | `try_access.py` (14/14), `try_graphql_access.py` (9/9), Experiments 5 & 6 |
| Cookie and Next.js | XSS stealing JWT from `localStorage`; CSRF; bypassing `proxy.ts` with a fake cookie | `httpOnly`, `secure`, `sameSite="lax"`, `maxAge=900` cookie in `lib/session.ts`; two-tier check (`proxy.ts` + server-side `verifySession()` calling `GET /me`) | Browser DevTools check (`document.cookie === ""`) and Experiment 7 (`session=forged.token.value` redirected with 307) |
| Logout and lifetime | Stolen JWT remains usable after clicking “Log out” until `exp` expires | Short 15-minute `exp` (`access_token_minutes = 15`); `deleteSession()` removes the browser cookie | Experiment 8 (`curl /me` with copied token still returned 200 after logout) |

Deliberately not closed:

- **Limiting login attempts:** Currently there is no rate limit, so an attacker can guess passwords at ~60–100 ms per request. In production, failed attempt counters should be stored in a shared store like Redis (not in-process memory, which fails across multiple server workers), keyed by client IP + e-mail—limiting by e-mail alone would let an attacker lock out legitimate users (DoS).
- **The token after “Log out”:** Because stateless JWTs stay valid for up to 15 minutes after cookie deletion, I would add a `token_version` integer column to `users` and embed `"ver"` in the token payload; `POST /auth/logout-all` increments `token_version`, revoking active tokens immediately at the cost of checking `user.token_version == version` during the existing `db.get(User, user_id)` lookup.

## Experiment log

| No. | Experiment | What I saw | Cause | How I fixed it |
|-----|------------|------------|-------|----------------|
| 1 | no key, a short key; two hashes of one password | `ValidationError` (`Field required` / `at least 32 characters`); two Argon2id hashes of the same password differed (`h1 == h2` was `False`) and took ~90 ms | `Settings` enforces `min_length=32` without a default; Argon2id generates a fresh random salt and uses memory-hard parameters (`m=65536, t=3, p=4`) | Restored the 64-char `SECRET_KEY` in `.env` |
| 2 | login time with and without `DUMMY_HASH` | With `DUMMY_HASH`: `unknown e-mail 57.4 ms`, `known e-mail 57.7 ms`; without `DUMMY_HASH`: unknown e-mail answered ~20x faster (~3 ms) | Returning `None` immediately when e-mail is not found skips Argon2id computation, leaking registered addresses via timing | Restored `DUMMY_HASH` verification in `authenticate()` via `git restore auth.py` |
| 3 | nine forged tokens; signature check turned off | With signature check off (`verify_signature: False`), 6 of 8 forged tokens returned `200`, including `admin@example.com` via `alg: none` and edited payload | Disabling signature verification also bypassed `exp`, `iss`, and payload integrity checks | Restored full `jwt.decode()` verification in `security.py` via `git restore security.py` |
| 4 | the role changes in the database, the token is the same | Changing `admin@example.com` role to `student` in PostgreSQL turned `GET /enrollments` from `200` into `403` immediately using the same token (and vice versa for Aigerim) | `get_optional_user()` loads the `User` row from PostgreSQL on every request instead of trusting claims in the JWT | Restored original roles in `users` (`admin` and `student`) |
| 5 | the owner check in `POST /enrollments` removed | `try_access.py` reported `13 of 14` (`POST /enrollments, for another` returned `201` for student Aigerim, enrolling Daniyar) | Without `can_access_student()`, any authenticated student could pass any `studentId` in the request body (BOLA) | Deleted test enrollment and restored `main.py` via `git restore main.py` |
| 6 | the path closed, not the field; the closed field not nullable | Part a: `student(2).email` and `enrollments → student.email` leaked all e-mails (`7 of 9`). Part b: non-nullable `email: str` nulled the entire `student` object and `enrollments` list | GraphQL allows reaching `Student` from multiple root fields; in GraphQL, an error on a non-null field bubbles up and nulls the nearest nullable parent | Kept `permission_classes=[IsSelfOrAdmin]` on `StudentType.email` with nullable type `str | None` |
| 7 | a forged cookie; protection only in `proxy.ts` | With `Cookie: session=forged.token.value`, `proxy.ts` passed the request to `AccountPage`, where `verifySession()` called `GET /me` (`401`) and redirected (`307`); removing `verifySession()` returned `200` with secret content | `proxy.ts` only checks cookie presence (`request.cookies.has("session")`) without validating the JWT signature | Restored `verifySession()` in `src/app/account/page.tsx` |
| 8 | the token after “Log out” | After clicking “Log out”, the `session` cookie disappeared from DevTools, but `curl /me` with the copied `Bearer` token still returned `200` | JWT verification is stateless; clearing the browser cookie does not invalidate the signed token before its `exp` timestamp | Documented the 15-minute window and `token_version` revocation strategy |

## Decisions

- **Reading the user's role from the database on every request:** We pay the cost of one primary-key lookup (`SELECT` by `users.id`, adding 1 SQL query per authenticated request as seen in `try_n_plus_1.py`), and in return we get instant privilege revocation when an administrator is demoted or a user is deleted, without waiting 15 minutes for the JWT to expire.
- **Nullable GraphQL field with field-level permissions (`Student.email: str | None`):** Attaching `IsSelfOrAdmin` directly to `StudentType.email` protects the field regardless of whether the client reaches it via `students`, `student(id)`, or `enrollments → student`. Making it nullable (`str | None`) ensures that an access denial only sets `email` to `null` and records a field error instead of wiping out the allowed `name` field or the entire `enrollments` list.
- **Why `proxy.ts` alone is not enough and `verifySession()` lives in the DAL:** `proxy.ts` only performs an optimistic check that a `session` cookie exists so unauthenticated visitors are redirected before rendering, which is trivially bypassed with a forged cookie. Placing `verifySession()` in `src/lib/dal.ts` right next to server data fetching guarantees that the token's cryptographic signature, expiration, and active user record are verified against `/me` before any protected page renders.