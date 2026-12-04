# Build drydock

## Context

drydock shows which sleepy-arch image the PC runs and what a newer one changes, and updates, rolls back
or goes back to a specific day. You want everything from `PLAN.md` plus the extras we discussed, except
update notifications.

The app lives in this project. sleepy-arch gets two small changes:

1. `Justfile`: `just rechunk` adds two labels (step 1).
2. A build script that installs drydock into the image, like `10blacksail.sh` (step 5).

## The window

    +-------------------------------------------------------------+
    |  Update ready                                               |
    |  Running  3 Dec 16:05   ->   New  4 Dec 17:40               |
    |                                                             |
    |  14 updated, 4 added, 0 removed                             |
    |    linux       ...              (important packages first)  |
    |    mesa        26.1.0-1  ->  26.2.0-1                       |
    |    gamescope   new                                          |
    |                                                             |
    |  Arch news since your image:  <title, opens in browser>     |
    |                                                             |
    |  [ Update ]  [ Roll back ]  [ Other days... ]               |
    |                                                             |
    |  Server builds:  arch ok   plasma ok   gnome ok   [ Build ] |
    +-------------------------------------------------------------+

When the PC is on an older day's image, the top of the window says so and "Switch to latest" replaces
"Update":

    +-------------------------------------------------------------+
    |  Not tracking latest: this PC stays on 2 Dec                |
    |  Running  2 Dec 16:05   ->   Latest  4 Dec 17:40            |
    |  ...                                                        |
    |  [ Switch to latest ]  [ Roll back ]  [ Other days... ]     |
    +-------------------------------------------------------------+

- **Other days:** pick two dates to compare, or one to go back to.
- **Build:** pick arch, plasma or gnome, then follow the log.
- After an update, rollback or going back, the main button becomes "Restart".

## sleepy-arch labels

In the `rechunk` recipe of `~/Documents/Projekt/bootc linux/Arch/sleepy-arch/Justfile`, before chunkah runs:

```bash
# drydock reads these labels from the registry to show what's new in an image
version=$(podman run --rm --network=none "${target_image}:${tag}" sh -c '. /etc/os-release; echo "$IMAGE_VERSION"')
packages=$(podman run --rm --network=none "${target_image}:${tag}" pacman -Q | gzip -9 | base64 -w0)
```

And next to chunkah's existing `--label` line:

```bash
--label "sleepy.image-version=${version}" --label "sleepy.packages=${packages}" \
```

The four dated images already in the registry have no labels. You can go back to them, but not compare them.

## Files (`drydock/`)

| File | Job |
|---|---|
| `registry.py` | List the dates in the registry, read an image's labels over HTTP |
| `system.py` | Running version, tracked tag, installed packages, whether a restart is waiting, the bootc commands |
| `changes.py` | Compare two package lists, important packages first |
| `builds.py` | Server build status, start a build, follow its log (over ssh) |
| `news.py` | Arch news posted since the running image was built |
| `cli.py` | `drydock status`, `drydock changes [OLD NEW]` |
| `gui/` | The window. Only calls the functions above |

Packaging follows blacksail: `pyproject.toml`, `packaging/arch/PKGBUILD`, `data/drydock.desktop`, `tests/`.
Python's standard library covers everything except PySide6.

## Details that matter

- **Update:** `bootc upgrade` through `pkexec`, with a progress bar (see `progress.py`).
- **Going back to a day:** `pkexec bootc switch <registry>/sleepy-arch:YYYYMMDD`. The PC then follows that
  day's tag until you press "Switch to latest" (`pkexec bootc switch <registry>/sleepy-arch:latest`).
- **Which tag the PC tracks:** read from the running image's `.origin` file in `/sysroot/state/deploy/`,
  which is readable without root. The running image's ID is in `/proc/cmdline`. This also works if you
  switched in the terminal. `drydock status` shows the same reminder.
- **Update ready:** the same file has the running image's digest. If it differs from the digest of `latest`
  in the registry, there's an update. This works without the new labels.
- **Restart waiting:** `/run/composefs/staged-deployment` exists (from bootc's source, works without
  root). A queued rollback leaves no such file, so the window remembers that one itself.
- **Build:** refused while any server build is running. The server has 5.8 GB RAM and one arch build
  peaked at 3.7 GB.
- **Closing the window** is blocked while bootc is running.
- **Registry, server or news unreachable:** that part says so and the rest still works.

## Order

1. `git init`, update `PLAN.md` to match this plan, add the labels, then the core functions and CLI with tests
2. The window, read-only: status, changes, news, comparing two days
3. Update, Roll back, Restart and going back to a day
4. Server build status, Build button and log
5. PKGBUILD, then `12drydock.sh` in sleepy-arch. This renumbers the initramfs and cleanup scripts and
   updates `build.sh` and the table in sleepy-arch's `CLAUDE.md`

Work is split between three agents as in `PLAN.md`, after I've written the function names and data types.
`builds.py` and `news.py` go to agent 1.

I ask before committing or pushing in sleepy-arch, and before creating the GitHub repo that step 5
needs (the PKGBUILD downloads from it).

## Verification

`just build`, `just disk-image` and `just run-vm` can be run freely on this PC, without asking.

- **Labels:** `just check`, `just build`, `just rechunk`. The decoded package label must match
  `pacman -Q` run in the image.
- **Core:** pytest in a virtual environment (pytest isn't in the image), with saved registry, ssh and news
  responses. Then `drydock status` against the real registry.
- **Window:** offscreen Qt tests, then open it on the PC and check the read-only parts.
- **bootc commands:** in the sleepy-arch test VM (`just run-vm`), never first on the real PC. Go back to an
  older day, restart, switch to `latest`, restart, roll back, restart. Test `bootc upgrade` too, once a
  newer `latest` exists. Check `bootc status` and the
  "Not tracking latest" reminder each time.
- **Build button:** start one real build, only after asking you, since it pushes a new `latest`.
