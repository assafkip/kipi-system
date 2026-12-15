---
id: put-the-guard-where-the-class-lives-not-where-the-instance-was
kind: pattern
title: A fix whose blast radius is one call site cannot fix a defect whose blast radius is a category
date: 2026-08-19
---

Fixing a defect at the place you found it teaches nothing to the next place. The fix looks complete, it carries a good scar comment, and the identical defect ships again days later in a neighbouring module, because the guard was written as a property of one function instead of a property of the system.

Observed twice in two consecutive issues, 2026-08-19, same author, same week. A commitments job accepted a temp path for one file and silently fell back to the real repo path for a second file it also wrote, so a test could mutate live data. The fix added a durability check inside that module plus a scar comment naming the trap. One issue later, a board-sync change added two new path parameters defaulting to real repo paths; a pre-existing test called the function without them, and simply running the suite wrote a test fixture into the founder's live capture file. That file is append-only and feeds a command lane, so the suite was manufacturing founder input. The scar comment sat one directory away doing nothing.

The reason it did nothing is structural. The comment lived where the INSTANCE was. The class, which is "no test may touch a live data path", is enforced in the test harness, and this repo already had the right mechanism: an autouse conftest fixture repointing module-level path constants, written earlier for a founder pause file after that exact failure. The second defect was invisible to it only because the new constants were never added to the list.

The tell is a fix whose blast radius is one call site while the defect's blast radius is a category. If the fix and the defect do not have the same shape, the fix is an instance patch wearing a class fix's clothes.

How to apply:

1. After fixing a data-path, credential, or side-effect defect, ask where the CLASS is enforced, not where the bug was. If the answer is "a comment", it is not enforced.
2. Prefer a default-safe harness over a per-call-site guard. An autouse fixture protects the test nobody has written yet; a check inside one function protects one function.
3. A new module-level constant naming a real path is the trigger to act. Add it to the isolation list in the same change that introduces it, because that is the moment the class is visible.
4. Suspect any scar comment that names a trap while sitting beside a single-site fix. It reads as prevention and is documentation.
5. A test suite that WRITES to a live path is worse than one that fails, because it fabricates data the system will later treat as real input. Check what a green suite has written, not only what it asserted.
