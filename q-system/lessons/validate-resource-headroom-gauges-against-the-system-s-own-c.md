---
id: validate-resource-headroom-gauges-against-the-system-s-own-c
kind: methodology
title: Validate resource-headroom gauges against the system's own counters
date: 2026-12-25
prose_accepted: 2026-12-25 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a guard decides whether to start new work based on a 'free' or 'available' resource figure, three things tend to go wrong together. Check each one on purpose.

1. Pin down what the number actually means. Labels like 'free %' or 'available' often count more than you think. A memory figure, for example, may include every page that is not locked or compressed, such as reclaimable cache and inactive pages. That is not the same as 'room to launch something new without pressure.' Before building logic on a metric:
- Write down, in one sentence, the decision the number is supposed to support.
- Derive the number from the platform's raw counters yourself.
- Add a test that compares your computed value with those native counters on the same machine. Fail the test if they disagree beyond a tolerance.
- If the convenient metric doesn't match the decision, build the right one from the underlying counters instead of reusing the label.

2. Test the measurement itself, not just the logic downstream of it. A common gap is that every test injects the resource value through a seam, so the threshold logic is covered but the code that reads the value never runs. A reading that is always too high, or always too low, then passes every test. To close the gap:
- Capture real counter output from a machine under heavy load and save it as a fixture.
- Run the actual parsing and computation code against that fixture.
- Assert that it reports low headroom.
- Add a matching fixture from an idle machine.
- Treat 'the gauge reads near-constant across very different states' as a failing condition.

3. Measure who actually holds the resource before assuming the guard can fix it. An admission check can stop new work from starting. It cannot reclaim what is already held by other long-lived processes. Before relying on the guard:
- Take a per-process or per-process-group snapshot during the incident window.
- Group consumers by owner, such as your workload, interactive applications, and helper or background processes.
- Count how many instances of each exist. Many small helper processes can add up to a large share.
- If most usage sits outside your control, say plainly that the guard is a throttle, not a remedy.
- Treat reducing the dominant consumers as separate work, for example by capping helper process counts, recycling sessions, or setting per-process limits.

RCA habit: classify each cause by type, such as implicit contract, missing test, or capacity. The fix for each type is different, and a single patch rarely covers all three.
