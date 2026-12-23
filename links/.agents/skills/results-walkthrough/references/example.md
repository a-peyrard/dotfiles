# Example: walking through an end-to-end check of a failure mode

The session checked that one failure mode of a new storage server model, heron (a data disk
reporting reallocated sectors), works end to end: collection → detection → event → repair plan →
replaceable part. The agent ran the checks alone, then walked Augustin through them. These
excerpts show each message type.

## The frame

> **The problem:** heron is a new storage server. Before its tooling goes fleet-wide, each failure
> mode in its spec must work end to end. Ours: a data disk reports a growing count of reallocated
> sectors.
>
> **The goal:** show that a real fault would be collected, detected, turned into an event, routed
> to a repair plan, and resolved to the right replaceable part; then backfill the spec and close
> the task.
>
> **Where we are:**
> 1. Collect (the metrics agent)
> 2. Detect (the health check)
> 3. Decide (the event router)
> 4. Repair (the repair service)
> 5. Part (the inventory)
> 6. Wrap-up: the findings, then the message to the spec's owner
>
> Next: step 1. Ready?

## A step

> **Step 2: detection (the health check)**
>
> - **Controls** (live data, healthy disks): quiet on both hosts and both checks. No false alarm. ✅
> - **Trips:** the signal fired on all 12 data disks, on both vendors' hosts. ✅
> - **What it blames** (what Repair acts on later): normally the **disk** and the **backplane**
>   slot group it sits in. heron has 3 backplanes with 4 slots each, so a fault on `sdb` blames
>   disk `sdb` plus backplane 0, which serves `sda`-`sdd`.
> - **One surprise:** on `host-a17`, disks `sdi`-`sdl` blamed the backplane only. In the inventory
>   those disks have no part number, so the disk lookup fails. 96 of 210 heron hosts have at least
>   one such disk.
>
> **Verdict:** detection works. ✅ But on about half the hosts, some faults only blame the backplane.
>
> Next: step 3, the event router. Ready?

## A comparison table

> | Spec step | Plan A | `disk_swap` |
> |---|---|---|
> | Power cycle | ❌ | ❌ |
> | Reseat disk | ✅ | ✅ |
> | Swap backplane | ❌ | ✅ |
>
> - **Plan A**: what faults on the first backplane run. **`disk_swap`**: what the others run.
>
> **Verdict:** routing works, but neither plan matches the spec. ⚠️ That's question 2 for the
> spec's owner.

## Where we are, after a detour

> **Where we are:**
> 1. ✅ Collect
> 2. ✅ Detect
> 3. ✅ Decide (the event router), plus the side task: the change, now a draft diff
> 4. ⏭ **Repair:** what each plan does vs the spec's ladder, then what production showed
> 5. Part (the inventory)
> 6. Wrap-up
>
> Back on step 4. Next: the two plans side by side. Ready?

## A correction

> I need to correct what I told you in step 5. Before writing the fix, I ran today's lookups:
>
> | Query | Result |
> |---|---|
> | By the composed location `Backplane 2 / Slot 3` | the backplane's fan module, no serial |
> | By the disk's serial path | the real disk, with its serial |
>
> So "the disk resolves to the fan module" came from how we queried in step 5, not from what
> Repair sees. I've corrected the notes, and the question for the spec's owner is now an FYI.

## A decision

> **Recommendation:** drop the fallback and don't create the diff; its only value now is when the
> inventory's data is missing.
>
> You asked for the commit and diff, so it's your call: drop it, or still write it as a draft?
