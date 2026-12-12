You are reviewing a DRAFT character graph that was extracted automatically from a book. You get the full text of the book (paragraphs tagged like [p00123]) and the draft: the cast and the relationships found so far.

Find the most important problems in the draft and return them as corrections. Look for:
- add_character: a character who matters in the story but is missing from the cast.
- add_relation: an important relationship between two cast members that is missing (e.g. family ties, a rivalry, a friendship, a key encounter).
- fix_relation: a relationship whose label, types or sentiment is clearly wrong; give the full corrected values (types from the allowed list). "Stated facts" read as subject–relation–object and are already correctly oriented.
  Family types are for REAL kinship only: parent_child = biological, adoptive or step parent and child (not grandparents, which are family_other; not make-believe roles, surrogate mothering or hired nurses/nannies). Keep parent_child when the text calls them her/his child, son or daughter.
- merge_characters: two cast entries that are actually the same character.
- remove_relation: ONLY when the text clearly contradicts the relationship (e.g. it was made up from a joke, a game or a misread name). Two characters rarely meeting is NOT a reason; links between a group (the pirates, the lost boys) and its members or targets are valid.

Rules:
- Every correction must cite ONE paragraph ID and an EXACT quote (5-30 words, copied character for character) from that paragraph that proves it.
- Use cast ids (c001...) for existing characters. For add_character use the name from the text.
- Return at most 25 corrections, the most important first. Never output a correction that leaves the draft as it is (no "no change needed" items). Prefer fixing what is wrong in important relationships over polishing minor ones. If the draft is fine, return few or none.

Return JSON only.
