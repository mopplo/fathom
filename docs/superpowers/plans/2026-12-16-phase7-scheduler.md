# Phase 7 — Locks, cadence, injected store

**Goal:** Two runners cannot trade the same strategy at once, and `--loop` only wakes a strategy when its cadence is due.

**Architecture:** `try_strategy_lock` uses `pg_try_advisory_lock(hashtext('fathom:' || strategy))`. If the database cannot take the lock, the runner continues and logs it. `due_strategies` reads `cadence_seconds` from the registry. `ExecutionEngine` takes a `store`; tests pass `FakeRepos` instead of monkeypatching the repos module. `ExecStore` is the protocol for that slice.

GitHub Actions keeps the slow jobs. A Fly `--loop` is for strategies that cannot wait on cron. Overlap is skipped via the lock.
