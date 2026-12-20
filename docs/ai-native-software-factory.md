# AI-native software factory for the FMS

**Status:** planned. Start once GitHub Actions is working again; it is currently blocked by the account billing lock.
**Written:** 20 December 2026.
**Owner:** OXO Africa engineering.

This plan turns the way the FMS is already built (AI agents writing code, local CI, branch → PR → merge) into a repeatable system:

- written rules that every agent reads;
- automated gates that no change can skip;
- a steady flow of work from issues to agents, with people approving at defined points.

---

## 1. Why

The FMS handles fiscal data for ZRA and regulatory data for ERB. Mistakes in fiscalisation, role scoping or stock reconciliation have legal and financial consequences, not just bugs to fix later. AI agents already write most changes, as with PR #79 (station performance). That makes the guardrails around them the main control, not the speed of the agents.

**Goals:**
- Every change, human or agent, passes the same checks before it reaches `main`.
- Agents follow FMS rules (fiscal, roles, money, migrations) without being told each time.
- Routine work (tests, docs, CI fixes, review) is automated. People spend their time on product decisions and on approving risky changes.

---

## 2. Where we are today

| Area | Today | Gap |
|---|---|---|
| CI | `.github/workflows/ci.yml` exists, but GitHub Actions is blocked by billing. Checks run by hand with `scripts/ci-local.sh` (jobs: `shared node edge cloud analytics web mobile deploy images`, plus an optional `scan`). | Nothing runs automatically on PRs, so merges depend on someone remembering to run the checks. |
| Agent guidance | None in the repo. Conventions live in people's heads and in chat history. | No `CLAUDE.md`, no templates. |
| Review | A person reads each PR; sometimes an ad-hoc AI review. | No consistent review checklist, no automatic review. |
| End-to-end testing | Pump simulator (`tools/pts-simulator`), edge gateway, mock VSDC, fleet profile, all in Docker Compose. | No automatic end-to-end run on PRs. |
| Environments | Local Docker stack; Railway staging (`fms-staging`) runs `main`. | No preview environment per PR. |
| Merge policy | Human says "Merge it". | No written rules on which changes need which reviewer. |
| Metrics | None. | We cannot tell whether things are getting faster or safer. |

---

## 3. The model

```
 Issue (acceptance criteria)
     │
     ▼
 Agent builds on a branch ──► reads CLAUDE.md, templates, domain rules
     │                        hooks run format + type-check on every edit
     ▼
 Pull request
     │
     ├─► CI gates (lint, types, unit tests, migrations, simulator e2e, security scans)
     ├─► AI review (bugs, role scoping, fiscal rules)  ──► agent fixes findings
     ├─► Preview environment with demo data
     ▼
 Approval policy (auto for low-risk; named human for fiscal/auth/migrations/payments)
     │
     ▼
 Merge to main ──► staging auto-deploy ──► production by human approval
```

There are four layers: **rules** (what agents must know), **gates** (what every change must pass), **workers** (agents with defined jobs) and **control** (who approves what).

---

## 4. Layer 1: the rules agents read

### 4.1 `CLAUDE.md` files

| File | Contents |
|---|---|
| `CLAUDE.md` (root) | Architecture overview (cloud core, fiscal worker, analytics, edge gateway, web, mobile, simulator), how to run the stack, which `ci-local.sh` job covers which folder, branch and PR conventions, "never commit `.claude/`", "do not deploy unless asked". |
| `services/cloud/CLAUDE.md` | Django Ninja route patterns, role scoping helpers, the audit log, migration rules, test layout under `services/cloud/tests`. |
| `services/edge-gateway/CLAUDE.md` | jsonPTS conventions (field names follow the Technotrade spec), the fiscal pipeline states, offline buffering, edge commands. |
| `apps/web/CLAUDE.md` | Page, DataTable and QueryView patterns; the Zambia theme tokens (`styles.css`, `lib/theme.ts`); vitest conventions; accessibility (AA contrast). |
| `apps/mobile/CLAUDE.md` | Expo Router structure, theme, offline cache, jest conventions, EAS rules (paid builds only when asked). |

### 4.2 FMS rules that are never optional

Write these into the root `CLAUDE.md` as hard rules:

1. **Fiscalisation:** every pump sale produces exactly one fiscal receipt. Nothing may drop or duplicate a sale between controller, edge, cloud and VSDC.
2. **Role scoping:** every new endpoint is scoped and tested for owner, manager, operator, `erb_national`, `erb_provincial` and `zra_auditor`. Default to deny.
3. **Money and volume:** ZMW to 2 decimals and litres to 3. No floating-point totals in fiscal paths.
4. **Migrations:** only add new files. Never edit a migration that has shipped, and bump `REQUIRED_MIGRATION` in core-api.
5. **Time:** store UTC; business days follow the station's time zone (Africa/Lusaka).
6. **Secrets and personal data:** never log or commit secrets; dev seed passwords only on localhost.

### 4.3 Templates (`docs/templates/`)

Reference examples that agents copy:
- an API route with role-scoping tests;
- a migration plus its `REQUIRED_MIGRATION` bump;
- a web page with a vitest test;
- a mobile screen with a jest test;
- a simulator scenario.

### 4.4 Claude Code hooks (`.claude/settings.json`, committed)

- After editing a file: run the formatter and type-check for that area.
- Before editing: block changes to shipped migrations and to `.github/workflows/*` unless the task allows it.
- Optional: a reminder to update `docs/api/CONTRACTS.md` when routes change.

---

## 5. Layer 2: the gates (needs CI restored)

### 5.1 Required checks on every PR

| Check | Source | Blocks merge |
|---|---|---|
| Lint and types for each changed area | `ci.yml` jobs (same as `ci-local.sh`) | Yes |
| Unit and integration tests | `cloud`, `analytics`, `edge`, `node`, `web`, `mobile` jobs | Yes |
| Migrations apply to a fresh database and `REQUIRED_MIGRATION` matches | `cloud` job | Yes |
| **Simulator end-to-end** (new): sale → edge → mock VSDC signs → receipt → cloud → shift and reconciliation totals add up; plus a tank delivery | New `e2e` job using Docker Compose with the `edge` profile | Yes |
| Container images build | `images` job | Yes |
| Security: dependency audit, secret scan, Trivy on images | `scan` job plus a secret scanner | Yes for CRITICAL, warning for HIGH |
| AI code review | See §6 | Advisory; blocking findings must be resolved |

### 5.2 Branch protection on `main`

- Require the checks above and an up-to-date branch.
- Require at least one approval for changes covered by the approval policy (§7).
- No direct pushes.

### 5.3 Preview environments

Each PR gets a short-lived Railway environment (a copy of `fms-staging`) with demo data and the simulator. The link is posted on the PR and the environment is deleted when the PR closes. Keep an eye on Railway cost and limit how many run at once.

---

## 6. Layer 3: the workers (AI agents)

| Agent | Trigger | Job | Tooling |
|---|---|---|---|
| **Feature builder** | Issue labelled `agent:build` | Issue → branch → PR with tests and screenshots | Claude Code GitHub Action, or a Claude Code session |
| **Reviewer** | Every PR | Review for bugs, role scoping, fiscal and money rules, missing tests; post findings | `/code-review`, with the checklist taken from §4.2 |
| **CI fixer** | A failed check on an agent PR | Read the logs, push a fix, re-run | Auto-fix on the PR |
| **Test writer** | Weekly, or label `agent:tests` | Close coverage gaps; add simulator scenarios (theft, outages, short deliveries, unsigned receipts) | Scheduled agent |
| **Docs and release** | On merge to `main` | Update `CONTRACTS.md`, the changelog and release notes; refresh the demo video when the UI changes | Agent on merge |
| **Ops watcher** | Daily | Read staging logs, metrics and alerts; open issues for errors and regressions | Scheduled cloud agent |

**Rules for agents:**
- One issue per branch and per PR.
- Never merge their own PR, except where §7 allows auto-merge.
- Never deploy to production.
- Never spend on paid services (EAS builds, Railway scaling) without a person's approval.

---

## 7. Layer 4: control (approval policy)

Write this as `.claude/approvals.yml` (Claude Approvals) or as CODEOWNERS plus branch protection:

| Change touches | Can merge when |
|---|---|
| Docs, tests only, demo video, comments | Checks pass (auto-merge allowed) |
| Web or mobile UI only, no API change | Checks pass + AI review clean + 1 human approval |
| Backend routes, analytics | Checks pass + AI review clean + 1 human approval |
| **Fiscal pipeline, VSDC, receipts, edge sync** | Checks pass + e2e pass + **named fiscal owner** approval |
| **Auth, roles, role scoping, MFA, secrets** | Checks pass + **named security owner** approval |
| **Migrations** | Checks pass + migration tested on a staging copy + 1 human approval |
| **CI workflows, approval policy, deploy config** | 2 human approvals |

**Releases:**
- Staging deploys automatically from `main`.
- Production deploys only with human approval.
- Changes visible to ERB or ZRA are signed off by the product owner.

---

## 8. Measuring it

Track monthly, for example as a small page in the FMS admin area or a spreadsheet:

- **Lead time:** from issue opened to merged.
- **Passing CI on the first try:** the share of PRs that do, for agent PRs and human PRs separately.
- **Rework rate:** agent PRs that needed human changes.
- **Escaped defects:** bugs found in staging or production per month, tagged fiscal, role or other.
- **Review findings:** how many, and which kinds; recurring kinds become new rules in `CLAUDE.md`.
- **Cost:** CI minutes, agent usage, preview environments.

---

## 9. Roadmap

### Phase 0: prerequisite
- [ ] Resolve the GitHub billing lock so that Actions runs again.
- [ ] Re-run `.github/workflows/ci.yml` on `main` and fix anything that has drifted since the lock.

### Phase 1: foundations (weeks 1–2)
Phase 1 can start before CI is restored, because it lives entirely in the repo.
- [ ] Root and per-service `CLAUDE.md` files, including the domain rules in §4.2.
- [ ] Templates in `docs/templates/`.
- [ ] Hooks in `.claude/settings.json`, committed apart from local-only files.
- [ ] Simulator end-to-end test, runnable as `ci-local.sh e2e`.

### Phase 2: gates and review (weeks 3–4, needs CI)
- [ ] Add the `e2e` and secret-scan jobs to `ci.yml`.
- [ ] Branch protection on `main` with the required checks.
- [ ] Automatic AI review on every PR.
- [ ] Approval policy (§7) as `.claude/approvals.yml` or CODEOWNERS.
- [ ] Auto-fix for CI failures on agent PRs.

### Phase 3: from issue to PR (month 2)
- [ ] An issue template with acceptance criteria.
- [ ] Labels `agent:build` and `agent:tests` wired to the Claude Code GitHub Action.
- [ ] Preview environments per PR on Railway.
- [ ] The weekly test-writer agent and the daily ops-watcher agent.

### Phase 4: measure and improve (month 3)
- [ ] The metrics in §8.
- [ ] A monthly review: turn recurring review findings and escaped defects into new rules, templates or checks.
- [ ] Decide on auto-merge for low-risk categories once first-try pass rates are high.

---

## 10. Risks and how we limit them

| Risk | Mitigation |
|---|---|
| Agents produce plausible but wrong fiscal or role logic | Hard rules in `CLAUDE.md`, the e2e gate, named human approval for fiscal and auth code. |
| Agents weaken tests to get green | Hooks and review flag deleted or skipped tests; the approval policy covers test removals. |
| CI cost or Railway preview cost grows | Path filters (only run jobs for changed areas), a limit on concurrent previews, a monthly cost review. |
| Too many PRs for people to review | Batch low-risk changes; auto-merge docs and tests; schedule agent work. |
| Secrets leak through logs or agent context | A secret scanner in CI, no secrets in prompts, dev seed passwords only on localhost. |
| Over-reliance on one vendor | Rules and templates are plain Markdown; gates are standard GitHub Actions; agents can be swapped. |

---

## 11. Open decisions

1. Who are the named owners for fiscal code, security and migrations?
2. Claude Approvals or CODEOWNERS plus branch protection for the approval policy?
3. A monthly budget for CI minutes, agent usage and preview environments.
4. Should agents build directly from issues, or only from issues a person has labelled?
5. Should production deploys stay on Railway, or move when ERB/ZRA hosting requirements are known?
