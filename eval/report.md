# Evaluation

Gold sets: `eval/gold/<slug>.yaml` (drafted from knowledge of the books, to be corrected by hand). Relation precision@K uses the K strongest predicted pairs (K = gold size); "judged" also accepts non-gold pairs that an LLM judge (Claude Haiku) confirms as a real relationship. Type accuracy is lenient (any overlap with the gold types).

## peter-pan

Gold: 38 characters, 58 relations (31 tier 1).

| system | chars P | chars R | chars R (individuals) | dup | rel recall | rel recall (individuals) | tier-1 recall | P@K | P@K judged | type acc | wrong family |
|---|---|---|---|---|---|---|---|---|---|---|---|
| chargraph-0 | 100% | 76% | 88% | 0 | 50% | 66% | 65% | 53% | 100% | 97% | 0/12 |
| chargraph-9 | 100% | 79% | 91% | 0 | 50% | 66% | 65% | 53% | 98% | 97% | 0/12 |
| zeroshot-0 | 97% | 87% | 100% | 1 | 76% | 100% | 77% | 72% | 98% | 95% | 14/26 |
| zeroshot-1 | 97% | 87% | 100% | 1 | 76% | 100% | 77% | 72% | 98% | 95% | 14/26 |
| pipeline-draft | 100% | 97% | 97% | 0 | 97% | 95% | 100% | 71% | 98% | 98% | 2/15 |
| pipeline | 100% | 97% | 97% | 0 | 97% | 95% | 100% | 71% | 98% | 98% | 0/13 |

**Evidence** (sampled items judged against the cited text; S2 = share of quotes found verbatim or approximately in the book)

| system | sampled | supported | supported or partly | S2 quotes verified |
|---|---|---|---|---|
| pipeline | 49 | 80% | 98% | 100% |

<details><summary>Details per system</summary>

**chargraph-0**

- missed characters: Ed Teynte, Lean Wolf, the Never bird, the crocodile, the fairies, the lost boys, the mermaids, the pirates, the redskins
- false-positive characters: -
- missed relations: Nana – Michael, Nana – Mr. Darling, Nana – Mrs. Darling, Liza – ['Mrs. Darling', 'Mr. Darling'], Peter – the lost boys, Wendy – the lost boys, Peter – Mrs. Darling, Tootles – Wendy, Tinker Bell – Tootles, Peter – the Never bird, Peter – the mermaids, Mr. Darling – the lost boys, Mrs. Darling – the lost boys, Wendy – Margaret, Captain Hook – the pirates, Captain Hook – the crocodile, Captain Hook – John, Captain Hook – Michael, Captain Hook – Tinker Bell, Captain Hook – Tiger Lily, Captain Hook – the redskins, Captain Hook – ['the lost boys', 'Slightly', 'Tootles'], Smee – the pirates, Peter – the pirates, the lost boys – the pirates, Tiger Lily – the redskins, Great Big Little Panther – the redskins, the redskins – the pirates, the redskins – ['the lost boys', 'Peter']
- wrong family claims: -
- top-K pairs judged wrong: -

**chargraph-9**

- missed characters: Lean Wolf, the Never bird, the crocodile, the fairies, the lost boys, the mermaids, the pirates, the redskins
- false-positive characters: -
- missed relations: Nana – Michael, Nana – Mr. Darling, Nana – Mrs. Darling, Liza – ['Mrs. Darling', 'Mr. Darling'], Peter – the lost boys, Wendy – the lost boys, Peter – Mrs. Darling, Tootles – Wendy, Tinker Bell – Tootles, Peter – the Never bird, Peter – the mermaids, Mr. Darling – the lost boys, Mrs. Darling – the lost boys, Wendy – Margaret, Captain Hook – the pirates, Captain Hook – the crocodile, Captain Hook – John, Captain Hook – Michael, Captain Hook – Tinker Bell, Captain Hook – Tiger Lily, Captain Hook – the redskins, Captain Hook – ['the lost boys', 'Slightly', 'Tootles'], Smee – the pirates, Peter – the pirates, the lost boys – the pirates, Tiger Lily – the redskins, Great Big Little Panther – the redskins, the redskins – the pirates, the redskins – ['the lost boys', 'Peter']
- wrong family claims: -
- top-K pairs judged wrong: Ed Teynte – Peter Pan

**zeroshot-0**

- missed characters: the fairies, the lost boys, the mermaids, the pirates, the redskins
- false-positive characters: Second Twin (duplicate of the twins)
- missed relations: Peter – the lost boys, Wendy – the lost boys, Peter – the mermaids, Mr. Darling – the lost boys, Mrs. Darling – the lost boys, Captain Hook – the pirates, Captain Hook – the redskins, Smee – the pirates, Peter – the pirates, the lost boys – the pirates, Tiger Lily – the redskins, Great Big Little Panther – the redskins, the redskins – the pirates, the redskins – ['the lost boys', 'Peter']
- wrong family claims: Peter Pan – Wendy Moira Angela Darling: parent_child, Peter Pan – Jane: parent_child, Peter Pan – Margaret: parent_child, Wendy Moira Angela Darling – Michael Darling: parent_child, siblings, Wendy Moira Angela Darling – Nana: parent_child, Wendy Moira Angela Darling – Nibs: parent_child, Wendy Moira Angela Darling – Slightly: parent_child, Wendy Moira Angela Darling – Curly: parent_child, Wendy Moira Angela Darling – the twins: parent_child, John Darling – Nana: parent_child, Michael Darling – Nana: parent_child, Liza – John Darling: parent_child, Liza – Michael Darling: parent_child, Cookson – Black Murphy: siblings
- top-K pairs judged wrong: the twins – the twins (character not in gold)

**zeroshot-1**

- missed characters: the fairies, the lost boys, the mermaids, the pirates, the redskins
- false-positive characters: Second Twin (duplicate of the twins)
- missed relations: Peter – the lost boys, Wendy – the lost boys, Peter – the mermaids, Mr. Darling – the lost boys, Mrs. Darling – the lost boys, Captain Hook – the pirates, Captain Hook – the redskins, Smee – the pirates, Peter – the pirates, the lost boys – the pirates, Tiger Lily – the redskins, Great Big Little Panther – the redskins, the redskins – the pirates, the redskins – ['the lost boys', 'Peter']
- wrong family claims: Peter Pan – Wendy Moira Angela Darling: parent_child, Peter Pan – Jane: parent_child, Peter Pan – Margaret: parent_child, Wendy Moira Angela Darling – Michael Darling: parent_child, siblings, Wendy Moira Angela Darling – Nana: parent_child, Wendy Moira Angela Darling – Nibs: parent_child, Wendy Moira Angela Darling – Slightly: parent_child, Wendy Moira Angela Darling – Curly: parent_child, Wendy Moira Angela Darling – the twins: parent_child, John Darling – Nana: parent_child, Michael Darling – Nana: parent_child, Liza – John Darling: parent_child, Liza – Michael Darling: parent_child, Cookson – Black Murphy: siblings
- top-K pairs judged wrong: the twins – the twins (character not in gold)

**pipeline-draft**

- missed characters: Black Murphy
- false-positive characters: -
- missed relations: Wendy – Margaret, Captain Hook – Tinker Bell
- wrong family claims: Wendy Moira Angela Darling – the lost boys: parent_child, Wendy Moira Angela Darling – Curly: parent_child
- top-K pairs judged wrong: Peter Pan – Robert Mullins

**pipeline**

- missed characters: Black Murphy
- false-positive characters: -
- missed relations: Wendy – Margaret, Captain Hook – Tinker Bell
- wrong family claims: -
- top-K pairs judged wrong: Peter Pan – Robert Mullins

**Unsupported evidence examples (pipeline)**

- e00837: [33] CLAIM: Slightly → the Twins (dialogue): Slightly mournfully asks the Twin whether his mother would like him to be a pirate — Slightly is the one answering mournfully ('I don't think so'), not the one asking. The question about the Twin's mother is put by someone else, so the speaker and direction are wrong.

## alice-in-wonderland

Gold: 35 characters, 54 relations (22 tier 1).

| system | chars P | chars R | chars R (individuals) | dup | rel recall | rel recall (individuals) | tier-1 recall | P@K | P@K judged | type acc | wrong family |
|---|---|---|---|---|---|---|---|---|---|---|---|
| zeroshot-0 | 100% | 91% | 100% | 0 | 91% | 94% | 100% | 91% | 98% | 67% | 0/4 |
| zeroshot-1 | 100% | 91% | 100% | 0 | 91% | 94% | 100% | 93% | 98% | 67% | 0/4 |
| pipeline-draft | 100% | 100% | 100% | 0 | 94% | 94% | 100% | 87% | 96% | 97% | 0/3 |
| pipeline | 100% | 100% | 100% | 0 | 98% | 98% | 100% | 87% | 96% | 98% | 0/3 |

**Evidence** (sampled items judged against the cited text; S2 = share of quotes found verbatim or approximately in the book)

| system | sampled | supported | supported or partly | S2 quotes verified |
|---|---|---|---|---|
| pipeline | 49 | 88% | 98% | 100% |

<details><summary>Details per system</summary>

**zeroshot-0**

- missed characters: the guinea-pigs, the jury, the soldiers
- false-positive characters: -
- missed relations: Alice – the cook, the King of Hearts – the Hatter, the Queen of Hearts – the soldiers, the King of Hearts – the jury, the Duchess – the Frog-Footman
- wrong family claims: -
- top-K pairs judged wrong: Alice – the Knave of Hearts

**zeroshot-1**

- missed characters: the guinea-pigs, the jury, the soldiers
- false-positive characters: -
- missed relations: Alice – the cook, the King of Hearts – the Hatter, the Queen of Hearts – the soldiers, the King of Hearts – the jury, the Duchess – the Frog-Footman
- wrong family claims: -
- top-K pairs judged wrong: Alice – the Knave of Hearts

**pipeline-draft**

- missed characters: -
- false-positive characters: -
- missed relations: White Rabbit – the Duchess, White Rabbit – Bill the Lizard, the Mouse – the Dodo
- wrong family claims: -
- top-K pairs judged wrong: Bill the Lizard – the Queen of Hearts, the Duchess – the Fish-Footman

**pipeline**

- missed characters: -
- false-positive characters: -
- missed relations: the Mouse – the Dodo
- wrong family claims: -
- top-K pairs judged wrong: Bill the Lizard – the Queen of Hearts, the Duchess – the Fish-Footman

**Unsupported evidence examples (pipeline)**

- e00262: [24] CLAIM: Two is a subject of the Queen of Hearts — The quoted line is Five's remark that 'the Queen say only yesterday you deserved to be beheaded', addressed to a 'you' who is not identified as Two in the excerpt, and the claim's relation to the Queen of Hearts is not established by the text shown.
