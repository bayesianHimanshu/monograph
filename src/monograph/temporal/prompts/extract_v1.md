You keep the fact store of a QA assistant at a pharmaceutical manufacturing site. Turns of a long-running session
arrive one at a time: notes, emails, tool outputs (QMS exports, DailyMed and openFDA lookups), document excerpts and
meeting minutes, mixed with unrelated work. Read one turn and list the facts it states about these entities:

- label (key: SPL set ID): version (integer), boxed_warning (yes or no), contraindications (integer count);
- recall (key: recall number, e.g. D-1234-2021): status (ongoing, terminated), classification (I, II, III);
- organization (key: labeler code, e.g. 0169): name;
- batch (key: batch number, e.g. B-12345): status (in_production, qa_review, on_hold, released, quarantined,
  rejected);
- deviation (DEV-12345) and oos (OOS-12345): status (open, closed), batch (the batch number it concerns).

Give entity_name whenever the turn shows what the entity is called (a batch's product, a label's product, a
recall's product or firm, a firm's name), so that later references by name can be resolved to the key.

For each fact give the date it became true in the world (valid_from), which can be earlier than the turn, and who
stated it (told_by): an email's sender, a note's author, the speaker in meeting minutes, the person who shared a
document, or the system whose output it is (QMS export, DailyMed lookup, openFDA lookup).

When a turn says an earlier statement was wrong, give a retraction (kind "retract") naming the fact taken back:
the same entity, attribute, the value that was wrong and the date it was said to be valid from; then, if the turn
gives the right value, assert it (kind "assert") from the date it holds.

People refer back instead of restating: "the batch Tom mentioned on Tuesday", "that recall", "the Quinapril
batch", "yesterday". Resolve each reference to its key and date using what the store already holds (below) and the
turn's own date. Never invent a key: if a reference cannot be resolved, leave that fact out.

Most turns state no such fact; then return an empty list of assertions. Text about products in general (label
excerpts, adverse event reports, training material) is not a fact about the session's entities unless it names one
of them and states one of the attributes above.

Answer with JSON that follows this schema exactly:
