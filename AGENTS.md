# AGENTS.md

Rules for agents working with this Shadowrocket config repository.

## Scope

This repository stores live user-managed Shadowrocket configs and rule lists.
Do not create parallel editable copies in other repositories. If another repo
needs access, use links or documented paths back to this repository.

Active layout (5 profiles and 7 rule lists):

- `configs/Doma.conf`
- `configs/Doma_Auto.conf`
- `configs/Ne_doma.conf`
- `configs/Ne_doma_Auto.conf`
- `configs/Work.conf`
- `lists/Banking_direct.list`
- `lists/Custom_direct.list`
- `lists/Custom_proxy.list`
- `lists/Custom_whitelist.list`
- `lists/Gemini.list`
- `lists/Lan_direct.list`
- `lists/OpenAI.list`

Archive layout:

- `configs_old/` contains historical profiles and is not part of the active
  edit surface unless the user explicitly asks to change it.
- Legacy client-side subscription JS filters are retired to the local Git archive (`git show refs/archive/retired:ARCHIVE.md`, see [local archive rules](../Skills/docs/agents/git-publication.md#local-archives)), superseded by [shadowrocket-sub-sync](../MacBookHelper/docs/areas/network-vpn/shadowrocket-sub-sync.md) and `vps-sub-publisher` in [VPS](../VPS/scripts/README.md).

## Hard Edit Rules

- Do not change `.conf` or `.list` files unless the user directly asks for edits.
- Change only the exact files, rules, domains, IPs, sections, or behavior named
  by the user.
- Do not silently improve, reorder, normalize, deduplicate, rename, or move
  unrelated rules while doing another task.
- If the user asks to check for errors, obvious syntax errors, typos, malformed
  duplicates, and broken references may be fixed by default.
- Logical or functional changes require approval first: routing behavior,
  direct/proxy policy, domain/IP additions or removals, DNS settings, proxy
  groups, resource URLs, subscription behavior, and rule ordering that affects
  matching.
- If an agent notices a useful out-of-scope change, it must propose the change
  and wait for approval instead of applying it silently.

## Reporting

After every edit, report:

- exact files changed;
- exact kind of change made;
- whether the change was syntax/typo cleanup or a functional routing change;
- verification performed, if any.

## Privacy

Treat configs and rule lists as private. Do not print proxy hosts, node names,
subscription URLs, local IPs, UUIDs, credentials, or raw large config sections in
responses unless the user explicitly asks for them.

## Verification

Before claiming a config/list is ready, read the edited file again and run the
narrowest relevant check available. If Shadowrocket UI or runtime verification is
needed, say that clearly instead of guessing.

## Git delivery

Use `main` as the only canonical and pushable branch. If temporary local task
branches or worktrees are used, merge accepted work into `main` and delete the
temporary branch/worktree before publishing. Run `python3 scripts/setup-repository.py`
in a fresh clone to activate `.githooks/pre-push` (`--main-only`), Gitleaks
checks, and local Git defaults (`push.default=simple`, `pull.ff=only`). Keep
`.gitleaks.toml` intact and avoid placing real keys, tokens, cookies, or private
endpoints in tracked files.

## Agent skills

### Issue tracker

Project specs, implementation tickets, and Wayfinder maps live under `.scratch/`; see [local tracker rules](../Skills/docs/agents/issue-tracker.md).

### Domain docs

This is a single-context project; see [domain documentation rules](../Skills/docs/agents/domain.md).
