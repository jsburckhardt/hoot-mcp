Status: done

# Review — #48
One-line behavioural change in a read-only helper; MSAL `search(now=0)` only disables expiry filtering/deletion for this read (the cache is not saved from this path). Self-reviewed; negative check done. Tier high (auth) → owner.
