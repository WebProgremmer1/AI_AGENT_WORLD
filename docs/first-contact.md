# Two Villages · First Contact

Start the village scenario from the repository root.

```sh
uv run civilization village --village first_contact --policy mock
```

Open [the local village dashboard](http://127.0.0.1:8000) and press **Play**.
Riverside starts with more public food and Hill has a larger forest.
The scenario begins with the mountain pass closed and local work and barter
running in both settlements.

Use `--pass-after 240` to open the pass at a different tick. Change the
starting quantities using `--riverside-food`, `--hill-food`,
`--riverside-wood`, and `--hill-wood`. Add `--ticks 480` to run the same
scenario in the terminal. A loaded save retains its own settings and discoveries.

At the configured tick, the pass becomes traversable. Opening it sends a
notification. Residents still need to travel and encounter someone before
they can contact that person. Nearby landmarks are discovered separately.
The original 3D village view shows both settlements, their own pantry and forest stocks,
and the relationship after first contact. Expand **First-contact chronicle**
to review discoveries, warnings, cross-village trade, and diplomacy.
Click a resident to inspect
the people they have encountered, warnings received, and their memory.

The mock policy explores when curious residents have food and energy, and
reacts to encounters using traits and directional trust. Use `--policy llm`
with the game's normal model configuration for contextual decisions.
When residents encounter each other, they can greet, observe, threaten, leave,
or warn neighbours. Existing barter requires consent and available stock.
Existing clan controls handle demands, territorial confrontations, ceasefires,
and peace once first contact has occurred.
