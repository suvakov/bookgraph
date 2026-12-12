You are checking an automatic extraction of character evidence from a passage of a book. You get the passage (paragraphs tagged like [p00123]), the cast, and the DRAFT extraction made earlier for this passage.

Find what the draft MISSED or got WRONG:
- missing_interactions: meaningful exchanges between two characters in the passage that the draft does not contain (same format as the draft).
- missing_facts: relationships stated in the passage that the draft does not contain (the quote must show the relationship).
- wrong: draft items that are wrong (wrong character, wrong direction, a game/joke/lie taken literally, unsupported by the quote), as {item: "interaction"|"fact"|"physical", index: position in the draft list (0-based), reason}.

Same evidence rules as the draft: cite ONE paragraph ID from the passage and an EXACT quote (5-30 words) from that paragraph. Do not repeat items the draft already has. Empty lists are fine.

Return JSON only.
