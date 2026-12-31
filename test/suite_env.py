"""Let the suites run where the directories of root have no owner the hooks can recognise.

Inside a user namespace that maps only the caller's uid (the codex sandbox on Linux: bwrap), every file
of an unmapped account, root included, is reported as owned by the overflow uid (65534). There
hooks/lib/run_dir.py refuses every state directory, because `/`, `/tmp` and `/home` then look like some
other account's, and it is right to: from inside, root and a stranger look the same. The hooks that
keep state fall silent, by design, and nine suites came back red for whoever ran them there: the
external partner, every round (p-ea81b469fa, 2026-12-31).

So there, and only there, plugin() gives the suite a throwaway copy of the plugin in which that one check
also takes the overflow uid for root, and says so. Every case still runs and every other byte is the
plugin's, so a real defect still comes back red. The plugin itself does not change: what it does in such a
place is refuse, and the suites do not test that place's refusal.

Not a suite: the name does not end in `-branches.py`.
"""
import os
import shutil
import tempfile

OWNER = "owner_ok = st.st_uid in (os.getuid(), 0)"


def root_unmapped(root_uid, overflow_uid, uid_map):
    """True when `/` shows the overflow uid AND this namespace maps no account to that number. On an
    ordinary host the map covers it, so a `/` that really belongs to `nobody` is not this case."""
    if root_uid != overflow_uid:
        return False
    rows = [[int(x) for x in line.split()] for line in uid_map.splitlines() if line.strip()]
    return bool(rows) and not any(first <= overflow_uid < first + count for first, _, count in rows)


def _overflow_here():
    """-> the overflow uid when root shows as it here, else None."""
    try:
        with open("/proc/sys/kernel/overflowuid") as fh:
            overflow = int(fh.read())
        with open("/proc/self/uid_map") as fh:
            uid_map = fh.read()
        return overflow if root_unmapped(os.lstat("/").st_uid, overflow, uid_map) else None
    except (OSError, ValueError):  # no /proc: macOS, Windows
        return None


OVERFLOW = _overflow_here()


def plugin(path):
    """-> `path`, or in such a sandbox the copy described above (inside this run's TMPDIR, removed with it)."""
    if OVERFLOW is None:
        return path
    copy = os.path.join(tempfile.mkdtemp(prefix="plugin-"), os.path.basename(path))
    shutil.copytree(path, copy)
    target = os.path.join(copy, "hooks", "lib", "run_dir.py")
    with open(target, encoding="utf-8") as fh:
        src = fh.read()
    if src.count(OWNER) != 1:
        raise SystemExit("suite_env: the owner check of run_dir.py is not where this expects it")
    with open(target, "w", encoding="utf-8") as fh:
        fh.write(src.replace(OWNER, OWNER[:-1] + ", %d)" % OVERFLOW))
    print("(sandbox: root shows as uid %d here, so this runs on a copy of the plugin whose run_dir.py takes "
          "that uid for root; nothing else differs)" % OVERFLOW)
    return copy
