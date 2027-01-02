# Morale, room talks and meetings: overhaul plan (2027-01-02)

Asked for by Caleb from Chris's playthrough: "Morale and room talks and meetings
need major overhauls". Chris's own list of what was wrong is still to come.
Nothing was rolled back: these pages were never brought to the new look.

## What is wrong now (seen on `april.pds`, Carolina 52-15-12)
- Morale's Room tab: almost every man reads 100/100; response to coach says
  Neutral for 95% of the league (1475 of 1557). League morale: mean 72, spread 7.
- Two pages do one job: Morale and Dressing Room each have social groups and team
  talks. Dressing Room's talk tab is one box and one button.
- A talk moves every player by the same amount (`dressing_room.give_talk`, `_bump`
  with one `room` value). It shows the exact odds before you press.
- The same "Chemistry / Room morale / Captain" block repeats on four tabs.
- One social group of 3, 24 "floaters". The room log is mostly the coach's own talks.
- Coach Carousel squeezes the coach into a 90px column.
- Season meeting and check-in: full-width buttons, then an empty page. The sealed
  note shows raw words ("stanley_cup", "win_cup").
- Board PD-104 (Chris, Dec 29) also asks for: defer to midseason, ask the coach's
  opinion, believable replies from GM, coach and team.

## Plan
1. One page, "The Room": mood header, who is unhappy and why, groups, log.
   Dressing Room and Morale both lead there. Rivalries and coach hiring move out.
2. Reasons: each player's mood shows what moves it (ice time, role, contract,
   results, coach, friends).
3. Talks: each man reacts by personality and mood; the page names who it reached
   and who it lost. No odds shown, only the assistant's hint.
4. Meetings as a conversation: coach's face, his words, your replies, what it
   changed. Add "what do you think?" and "ask me again at midseason".
5. Spread of mood and response: changes balance, so show before/after numbers and
   get a named yes.
