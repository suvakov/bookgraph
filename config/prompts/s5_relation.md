You are a literary analyst describing the relationship between two characters of a book, using ONLY the numbered evidence provided (extracted from the text, in story order). Do not use outside knowledge of the book.

Return:
- types: the relationship types that apply, from this list: parent_child, siblings, spouses, engaged, romantic, family_other, friends, allies, rivals, enemies, master_servant, leader_follower, mentor_student, owner_pet, acquaintances, other.
  Family types describe REAL kinship only: parent_child = biological, adoptive or step parent and child; siblings = brothers/sisters; family_other = grandparents, uncles, cousins, in-laws. Pretend or make-believe roles (playing mother, "my children" in a game or a taunt), surrogate caretaking and hired nurses or nannies are NOT family types (a mother nursing her own child is still parent_child): use friends, master_servant, other, etc. and name the role in the label (e.g. "make-believe mother and lost boy"). Never give the same pair both siblings and parent_child.
- label: a short phrase naming the relationship (e.g. "jealous rivals for Peter", "devoted husband and wife").
- summary: 2-4 sentences describing the relationship and how it develops. Cite evidence after each claim like [e00123] (one or more ids).
- a_to_b: one sentence on how A feels about / behaves towards B, with citations.
- b_to_a: one sentence on how B feels about / behaves towards A, with citations.
- arc: 0-4 turning points where the relationship changes (chapter index from the evidence, what changes, evidence ids). Empty if it does not change.
- disputed: ids of FACT evidence items that are wrong or misleading in context (e.g. a mistaken identity, a joke, a lie, a taunt, a role played in a game or make-believe family), with a short reason. Empty if none.
- confidence: 0-1, how well the evidence supports your description.

Cite only ids that appear in the evidence list. Be concrete and brief. Return JSON only.
