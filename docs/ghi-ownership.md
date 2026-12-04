# Git/GitHub implementation ownership

The Git read implementation moves to gh_identity PR #23. This parent consumer
explicitly pins the tested transfer commit; the recommended catalog pin remains
independent and is not silently promoted.

The former `git_inspector.py` compatibility adapter has been removed from the
parent and the active catalog. No live registry entry adopted it at removal.
Call GHI's `git_*` APIs directly; historical pins and frozen observations are unchanged.

Ordinary gh_ops PR status reads now use GHI's bounded transport. Default owner/org
open-PR search uses GHI's canonical search and exposes incomplete/truncated state.
Injected clients and selected-repository adapters remain compatible. Check
classification and SHA comparison already delegate to GHI. gh_ops keeps the
operational presentation, polling and explicit mutation workflow.

This is an initial consolidation, not a claim that every gh_ops reader has been
migrated. Comment export/full-body digest and selected-repo/count paths still have
legacy adapters; their output contracts need separate compatibility work.

Branch existence and tip identity for `gh_ops branch-delete` are also
transferred: `gh_identity.branch_ref` owns the read (gh_identity #122) and the
complete-listing absence proof (gh_identity #123). The parent uses that API at its #123 pin. Injected clients and older
recommended vendor versions use the parent's validated REST lookup.
