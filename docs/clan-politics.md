# Clan politics

Run the village with the normal launcher or start a scripted simulation:

```sh
uv run civilization village --policy mock
```

Open the village dashboard and choose **Form clans**. This assigns residents to
Riverside and Hill. Villages with at least five people also get a neutral Meadow
clan. The initial dispute concerns access to the existing forest.

- **Rumors.** Schedule a storm from the experiment panel. On activation, the
  storm damages the food store at the market and removes up to four pantry food.
  Nearby citizens become witnesses. Advance the simulation for the leader's
  announcement and any witness account. Watch the activity feed and inspect a
  citizen or a claim to see what reached them.
- **Investigations.** Pick a claim and investigate as a clan leader who has
  heard it. A finding depends on testimony the leader has received. A storm
  with nobody nearby can yield an inconclusive finding.
- **War.** Demand access on one side, reject the demand on the other, then
  declare from the demanding side. A declaration also requires tension of at
  least 55. Contesting the forest requires available members near its door.
  Control and injuries are temporary. Guards can consume surplus food and
  exhaustion can force a settlement.
- **Diplomacy.** Offer peace or a ceasefire from one side and accept it from the
  other. Meadow can mediate an outstanding peace offer while unaffiliated, or
  accept a defensive supply pact and honor or refuse it when the other party
  is attacked.

The dashboard uses observer mode. With the normal LLM policy, relevant leaders
and witnesses can use the existing budgeted decision loop for statements and
diplomacy. The engine revalidates the action against the current world. Scripted
play supplies the storm statement fallback, and the dashboard offers direct
diplomatic controls in either mode.

Clan state is stored with the village. Older saves load with the feature
disabled, and villages that have not formed clans omit this state when saved.

## Additional controls

Expand **Governance, duties and treaty terms** to choose a forest, quarry or
farm, or to require a member vote or council majority before declaring war.
Clan members can guard the disputed site, escort supplies, refuse duty, leave,
or make contributions. With no ceasefire, interclan trade requires a nearby
escort. A neutral clan can offer supplies. After the war, residents with spare
food can support an injured clanmate.

The response to a demand can include a counteroffer, rejection, or acceptance
of peace terms. Peace can share access, reopen trade, or require compensation.
Compensation stays pending until the payer has food beyond their next meal.
The clans can also agree to a three-day nonaggression pact.

Claims may retain their wording or become exaggerated in retelling. Witnesses
can challenge an account, authors can retract accusations, and an investigator
can publish a finding based on testimony already received. A substantiated
challenge can affect trust and support a leadership change. The perspective
panel presents the selected citizen's accounts and keeps the overall dashboard
available for observer play.

To repeat the Chromium smoke test, install Playwright in your test environment,
run `python -m playwright install chromium`, then run
`python tests/browser/clan_flow.py` from the repository root. The test starts
a temporary local server with scripted witness and travel positions, drives
the dashboard controls, and saves and reloads the result in a temporary directory.
