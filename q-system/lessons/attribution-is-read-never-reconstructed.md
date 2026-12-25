---
id: attribution-is-read-never-reconstructed
kind: pattern
title: Attribution is read from the artifact, never reconstructed from expectation
date: 2026-08-19
---

Who did a thing, and which check found it, are facts stored in artifacts: a diff, a commit's content, a review's output, a receipt line. Reconstructing them from what you expect to have happened produces a confident, specific, wrong answer, and it lands in exactly the places that outlive the session, namely commit messages and postmortems.

Two instances in one session, 2026-08-19, both by the same author, both caught only by re-reading the primary record.

FIRST, attribution by timing. A commit appeared that nobody in the session had authored. A subagent's runtime happened to end four seconds before the commit's timestamp, and that coincidence was written into an RCA as the identification. The content said otherwise: the commit contained eleven tests under one author's idiosyncratic names, and two actors do not converge on eleven identical names. A four-second coincidence is not an identification; a test-name fingerprint is.

SECOND, attribution by expectation. Two reviews were dispatched, adversarial and standard. Only the standard one returned. Its findings were fixed, and the commit message described them as "THREE BLOCKERS from adversarial review". The review that returned had ONE blocker and five majors, and it was the other one. Wrong source and inflated severity, in a message typed deliberately rather than generated, in the same session that had criticised an automated hook for committing work under a message asserting authorship it did not have.

The shape is the same both times: a plausible story about provenance, assembled from what the author remembered dispatching, never checked against what actually came back. It is cheap to catch and expensive to leave, because a false provenance record is worse than a missing one. A missing one prompts a question; a false one closes it.

How to apply:

1. Before naming a source in a commit message, RCA or review verdict, open the artifact. Which review returned? What severity did it actually assign? Whose content is in the diff?
2. Attribute a commit by CONTENT, not by timing. Identifier and test names are a fingerprint; timestamps are circumstantial.
3. Treat "the reviewer found X" as a claim requiring the reviewer's own output as evidence. If the output cannot be produced, the correct statement is that the review did not return, and that is a useful fact rather than a gap to paper over.
4. Add one line to closeout: does every claim in this commit message name an artifact I can open? If a claim names a check, a reviewer, or another actor, that is the claim to verify.
5. Correct a wrong attribution with a visible correction commit, not a quiet amend. The wrong version is already in history and someone may have read it.
