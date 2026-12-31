"""Is this suite running where the directories of root have no owner the hooks can recognise?

Inside a user namespace that maps only the caller's uid (the codex sandbox on Linux: bwrap), every file
of an unmapped account, root included, is reported as owned by the overflow uid (65534). There
hooks/lib/run_dir.py refuses every state directory, because `/`, `/tmp` and `/home` then look like some
other account's, and it is right to: from inside, root and a stranger look the same. The hooks that
keep state fall silent, by design, and the cases that drive them came back red for whoever ran the
suites there: the external partner, every round (p-ea81b469fa; 10 suites on 2026-12-31).

So the cases that need that state are SKIPPED there, by name, and say so. A skip is not a pass: the run
outside the sandbox decides. Nothing in the plugin changes, and nothing here asks whether a case
failed: the only question is who owns `/`, so a real defect anywhere else is never hidden.

Not a suite: the name does not end in `-branches.py`.
"""
import os
import sys


def root_unmapped(root_uid, overflow_uid, uid_map):
    """True when `/` shows the overflow uid AND this namespace maps no account to that number. On an
    ordinary host the map covers it, so a `/` that really belongs to `nobody` is not this case."""
    if root_uid != overflow_uid:
        return False
    rows = [[int(x) for x in line.split()] for line in uid_map.splitlines() if line.strip()]
    return bool(rows) and not any(first <= overflow_uid < first + count for first, _, count in rows)


def _here():
    try:
        with open("/proc/sys/kernel/overflowuid") as fh:
            overflow = int(fh.read())
        with open("/proc/self/uid_map") as fh:
            uid_map = fh.read()
        return root_unmapped(os.lstat("/").st_uid, overflow, uid_map)
    except (OSError, ValueError):  # no /proc: macOS, Windows
        return False


ROOT_UNMAPPED = _here()
SKIPPED = "skipped (sandbox): root's directories have no known owner here"


def skip_suite():
    """Call before any case. In such a sandbox, print why and end the run."""
    if ROOT_UNMAPPED:
        print("SKIPPED, NOT PASSED: %s. In this sandbox `/` shows an unmapped uid, so the hooks refuse to "
              "keep state (hooks/lib/run_dir.py) and stay silent, by design. No case ran; run it outside "
              "the sandbox for a result." % " ".join([os.path.basename(sys.argv[0])] + sys.argv[1:]))
        sys.exit(0)
