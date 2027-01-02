---
id: share-one-approval-across-channels-with-identical-review-rul
kind: pattern
title: Share one approval across channels with identical review rules
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When several output channels are reviewed against exactly the same set of checks, have one approval of a draft cover all of them instead of requiring a separate approval per channel.

How to apply:
1. Group channels by the rule set they are validated against, not by channel identity. Channels whose checks are identical form one approval group.
2. Key approvals to the rule set (or a fingerprint or version of it), not to the individual channel. An approved draft is then valid for every channel in that group.
3. Have the gate accept any approval whose rule-set key matches the target channel's current rule set. This avoids duplicate review work, and it avoids approvals that expire unused because the gate wanted a second sign-off for the same content.
4. Re-split the group as soon as the rules diverge. If one channel gains a distinct constraint, such as a length cap, a format restriction or an extra content check, its rule set no longer matches. It then needs its own check, or at least a delta check covering only the differing rule.
5. Derive the grouping automatically from the rule definitions rather than maintaining it by hand. That way a change to one channel's rules invalidates the shared approval and prevents silent drift.

Signal that this is needed: approvals routinely expire unused, or reviewers approve the same content twice with no difference in what they checked.

Limit: sharing is only safe while the rule sets are truly identical. Any real difference must be checked on its own.
