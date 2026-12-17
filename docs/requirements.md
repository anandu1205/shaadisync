# MVP requirements

The [approved architecture](architecture.md#2-exact-mvp) is the source for exact scope and caps. For product acceptance, an authenticated planner can create or reopen a wedding, preview a synthetic CSV and edit a draft, configure tables and constraints, generate and accept a complete plan, preview an RSVP/closure change, and accept a versioned replan. The seating grid and list show occupancy, warmth, accessibility, moved guests and proof status. An impossible edit preserves the accepted plan.

Each active guest has exactly one open table. Capacity, accessibility, separation and locks are mandatory. The weighted preference score counts missed heat (1), additional affinity tables (2), and missed requested zones (1). Replanning minimizes surviving moves before preferences only at a proven move minimum. A cancellation or addition is distinct from a move.

The MVP is one owner per wedding. Synthetic data only. Enforce 400 active guests, 500 records, 40 tables, 12 zones, 400 pairs, 1–20 seats per table and 80-character labels. Enforce 128 KiB and 500 rows for CSV, 192 KiB for serialized normalized drafts and 128 KiB for run/plan records. Use immutable input/plan snapshots and explicit acceptance. Excluded scope is listed in the approved architecture.
