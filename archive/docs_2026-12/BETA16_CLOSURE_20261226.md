# Beta16 closure v0.26.56 — spatial hockey rebuild
Caleb beta15: bees, doesn't play like hockey, use EHM framework.
Framework clean-room (no copied code/assets/text): spatial authoritative
sim spatial_hockey_engine.py — roles/lanes, phase formations (breakout/
neutral/forecheck/OZ cycle/DZ coverage), support triangles, one pressure
+ lane + structure (anti-bees), puck possession/flight/interception,
cycle to point, net-front, line changes on fly, penalties PP/PK,
goalie pull, coaching live (line/forecheck/timeout/pull) because sim
paces with presentation. Renderer pure: authoritative skate snapshots
interpolated, no PBP reconstruction. Watched result may differ from bulk
(Caleb approved).
Distributions (lane D harness, stub teams): shots ~26/team, SV% .912,
GPG/team 2.17 (n=12, low-ish), NN spacing ~11.7-20.7ft, clustering ~0.20.
Tests test_beta16_spatial 5/5.
Space todo 11: DONE #12 Wrapped, #15 trade/schedule, #13 structural
spatial step (Caleb footage verdict still gate); OPEN #4 dress, #5 memory,
#7 Caleb PC, #8 Chris, #9 parity, #10 scout leak, #11 AI off-card,
#14 soaks/human rerun. Evidence qa_beta16_laneE_todo.md.
Honest fails: neutral-zone time low (~8%), zone variance high, no
offside/icing, attack direction fixed, EHM measured FAIL/OPEN,
Caleb PC/footage judgment gate, Space canWrite false (parent/Chris update).
