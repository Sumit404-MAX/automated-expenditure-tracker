## Cycle & Issue Link (Anti-Premature-Close Rule)
- **Parent Cycle Epic:** Part of #<!-- Parent Epic Issue Number, e.g. Part of #72 (NEVER use Closes) -->
- **My Sub-Issue:** Refs #<!-- Your Sub-Issue Number, e.g. Refs #66 (moves to In Dev Playtest after merge) -->
- **Milestone:** `M_` <!-- M1 | M2 | M3 | M4 | M5 -->
- **Owned Folder:** <!-- src/db & src/backend (Anuj) | src/ui (Saurabh) | src/analytics (Uday) | main.py & src/contracts.py (Sumit) -->

## Live Playtest & Mid-Dev Plug & Play Proof
- [ ] Ran `python -m src.<folder>.<module>` self-test (value-validating assertions passed)
- [ ] Ran `python main.py --check-integration` (`PASS`)
- [ ] Tested live in `python main.py` (and Branch APK if mobile slice) — zero silent `Rs.0`, `/ Rs.1`, or clipping bugs
- [ ] Logged a crisp **5–8 line As-Built Summary** in the Shared Codebase Registry (Section 3 & Section 5)

## Architectural Guardrails (Mandatory Before Lead Review)
- [ ] Target branch is **`dev`** (NEVER `main`)
- [ ] PR uses `Part of #Parent` & `Refs #SubIssue` (zero accidental `Closes #` auto-close)
- [ ] Only modified files inside my owned folder (no edits to `main.py`, `src/contracts.py`, or committed `*.db` / `*.csv`)
- [ ] Zero forbidden heavy imports (`pandas`, `numpy`, `scipy`, `scikit-learn`, `matplotlib`, `plotly`)
- [ ] **Backend (Anuj):** `PRAGMA foreign_keys = ON`, `WHERE internal_id = ?`, UPI 2.0 params (`mc`, `sign`, `orgid`, `tr`, `mode`) preserved, async-safe Flet `launch_url` / `UrlLauncher` (or `jnius` wrapped in `try...except ImportError`)
- [ ] **Frontend (Saurabh):** Matches locked M1 Dark Fintech Moodboard hexes, Flet 1.0+ APIs (`ft.Padding`, `ft.Border`, `ft.Icons`), auto-refresh works after pending resolve/tag
- [ ] **Analytics (Uday):** Pure Python stdlib only, Z-Score guards (`len < 4`, `stdev == 0`), over-budget Health Score turns `RED` (`<45`)
