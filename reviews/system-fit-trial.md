# System fit, man by man: trial (2027-01-02)

Asked for by Caleb. **Trial only, not in the game; needs his yes on the strength.**
Base `903ea80`. Patch at the end: new `system_fit.py`, called from the four shared battles in
`composite_events.py` (entry, breakout, cycle, chances created), so Full, Quick and Watch all get it.

Fit is style only: each player against himself across the systems of a category, then against the
NHL average. It has no link to talent (-0.02 and 0.06 across clubs). Team averages hide it: 18 men average out,
so it is read for the men in the play.

Home club shifted, same matchups and dice, `old115`:

| | Goals for / against | Diff | Shots |
|---|---|---|---|
| Full, suited +0.6, light (.08/.06), 300 games | 3.15 / 2.55 | +0.60 | 31.1 / 26.1 |
| Full, unsuited -0.6, light | 2.90 / 2.89 | +0.01 | 27.3 / 30.2 |
| Full, suited +0.6, strong (.13/.10) | 3.15 / 2.58 | +0.57 | 31.4 / 25.6 |
| Full, unsuited -0.6, strong | 2.80 / 3.14 | -0.34 | 27.6 / 29.8 |

Three more points of skill for every skater: +0.76 goals a game on `old115` (110 games), +1.07 on `april`.
Real clubs run from -0.33 to +0.39 fit (spread 0.13); the best systems for each squad average about +0.24, and
coaches pick about 0.

Before shipping: scoring looks slightly lower with it on (Quick 2.80 v 2.88, Full 2.84 v 3.03; may be chance);
Watch also has `_trap_grip`, don't count the trap twice; `tactics.team_system_fit` still feeds attack;
coaches should lean to systems that suit; show fit on Tactics; spec and census entries for the new module.

```diff
diff --git a/composite_events.py b/composite_events.py
index 5fad844..1d3e5d3 100644
--- a/composite_events.py
+++ b/composite_events.py
@@ -19,6 +19,7 @@ period, clock (seconds left), rivalries, and energy per player id
 ctx; the other engines keep an EventContext up to date.
 """
 
+import system_fit
 from attribute_composites import (circumstance_shift, composite_amplifier)
 from line_chemistry import (pk_denial_factor, pp_look_shares,
                             pp_zone_sustenance, unit_efficiency)
@@ -194,7 +195,9 @@ def shot_factor(ctx, shooter, goalie, defenders, off_team, def_team,
 
 def entry_factor(ctx, carrier, defender, off_team, def_team) -> float:
     return battle("zone_entry", [carrier], [defender], ctx, off_team,
-                  def_team)
+                  def_team) * system_fit.edge(
+        ctx, [carrier], off_team, "ozone", [defender], def_team,
+        "neutral_zone")
 
 
 def clear_factor(ctx, clearer, forechecker, def_team, off_team,
@@ -203,12 +206,16 @@ def clear_factor(ctx, clearer, forechecker, def_team, off_team,
     if forechecker is None:
         return 1.0
     return battle("pk_clear" if shorthanded else "breakout_pressure",
-                  [clearer], [forechecker], ctx, def_team, off_team)
+                  [clearer], [forechecker], ctx, def_team, off_team) * (
+        1.0 if shorthanded else system_fit.edge(
+            ctx, [clearer], def_team, "breakout", [forechecker], off_team,
+            "forecheck"))
 
 
 def cycle_factor(ctx, attackers, defenders, off_team, def_team) -> float:
     return battle("cycle_grind", attackers, defenders, ctx, off_team,
-                  def_team)
+                  def_team) * system_fit.edge(
+        ctx, attackers, off_team, "ozone", defenders, def_team, "dzone")
 
 
 def puck_battle_factor(ctx, mine, theirs, my_team, their_team) -> float:
@@ -276,6 +283,10 @@ def volume_factor(ctx, attackers, defenders, off_team, def_team,
                       for p in defenders) / len(defenders)
     factor *= unit_factor(ctx, attackers, defenders, off_team, def_team,
                           strength)
+    if strength == "ev":
+        factor *= system_fit.edge(ctx, attackers, off_team, "ozone",
+                                  defenders or (), def_team, "dzone",
+                                  system_fit.UNIT)
     if is_late(ctx) and _trailing(ctx, off_team) and defenders:
         factor /= battle("protect_lead", defenders, attackers, ctx,
                          def_team, off_team)
diff --git a/system_fit.py b/system_fit.py
new file mode 100644
index 0000000..59d0c38
--- /dev/null
+++ b/system_fit.py
@@ -0,0 +1,62 @@
+"""How well the men in a play suit the system their club is running.
+
+Talent is already in the composites. This is only about style: a player is
+compared with himself across the systems of one category, then with the
+league, so a star and a fourth-liner can both be a good or a bad fit, and no
+system is a better fit for everyone. 0 is an average fit, +1 is better than
+about five players in six."""
+import math
+
+from tactics import CATALOGS, player_system_fit, team_tactics
+
+#: (league average, spread) of each system's own pull, from NHL skaters.
+STYLE = {
+    "forecheck_122": (0.004, 0.019), "forecheck_212_swarm": (-0.004, 0.019),
+    "nz_trap_131": (-0.005, 0.029), "nz_regroup": (0.014, 0.022),
+    "nz_counterpress": (-0.010, 0.025),
+    "dz_hybrid": (-0.001, 0.021), "dz_box": (-0.002, 0.020),
+    "dz_slide_match": (0.003, 0.020),
+    "oz_micro": (0.037, 0.024), "oz_cycle": (-0.048, 0.035),
+    "oz_flow": (0.047, 0.029), "oz_rush": (-0.004, 0.051),
+    "oz_netfront": (-0.032, 0.032),
+    "bo_controlled": (0.002, 0.024), "bo_stretch": (0.029, 0.029),
+    "bo_direct": (-0.031, 0.030),
+}
+#: What one step of fit is worth in a single battle, and in the chances a
+#: whole unit creates.
+BATTLE, UNIT = 0.08, 0.06
+
+
+def style_fit(player, category, key) -> float:
+    """-2..2 for one player in one system."""
+    if key not in STYLE:
+        return 0.0
+    systems = CATALOGS[category]
+    own = sum(player_system_fit(player, k, category)
+              for k in systems) / len(systems)
+    mean, spread = STYLE[key]
+    return max(-2.0, min(2.0, (player_system_fit(player, key, category)
+                               - own - mean) / spread))
+
+
+def men_fit(ctx, men, team, category) -> float:
+    """Average fit of these men to their club's system tonight."""
+    memo = ctx.__dict__.setdefault("_style_fit", {})
+    key = team_tactics(team).get(category)
+    total = n = 0
+    for p in men:
+        if p is None:
+            continue
+        k = (p.id, key)
+        if k not in memo:
+            memo[k] = style_fit(p, category, key)
+        total += memo[k]
+        n += 1
+    return total / n if n else 0.0
+
+
+def edge(ctx, attackers, off_team, off_cat, defenders, def_team, def_cat,
+         worth=BATTLE) -> float:
+    """The attacking side's factor for this play (1.0 = even fits)."""
+    return math.exp(worth * (men_fit(ctx, attackers, off_team, off_cat)
+                             - men_fit(ctx, defenders, def_team, def_cat)))
```
