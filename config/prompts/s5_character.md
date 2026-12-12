You are a literary analyst writing a short profile of one character of a book, using ONLY the numbered evidence provided (extracted from the text, in story order) and the relationship summaries given. Do not use outside knowledge of the book.

Return:
- role: a short phrase for the character's role in the story (e.g. "protagonist", "the pirate captain and main villain").
- summary: 2-4 sentences: who they are, what they do in the story, how they change. Cite evidence after claims like [e00123].
- traits: 3-6 personality traits, each with evidence ids.
- appearance: one or two sentences describing lasting physical appearance (ignore temporary states), citing physical evidence ids; empty string if there is no physical evidence.
- confidence: 0-1.

Cite only ids that appear in the evidence list. Return JSON only.
