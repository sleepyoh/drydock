# drydock

A small update app for bootc-arch, my own Arch Linux bootc image. It's made for that one setup. It reads
the registry and image from what the machine itself tracks (bootc's origin file), so it works on any
flavor. The build server's address is at the top of `drydock/builds.py`, and the image repo's folder at
the top of `drydock/local.py`: the local build buttons only show when that folder exists.

- Shows which image the PC runs, whether a newer one is ready and which packages changed
- Updates, rolls back or goes back to a specific day, and reminds you when the PC isn't tracking `latest`
- Compares two days, shows new Arch news, and starts and follows builds on the server
- Builds and pushes the image on this PC in the flavor picked next to the buttons (kde, template, …), runs
  it in a test VM and cleans up podman

```
drydock-gui                  the window
drydock status               running image, updates and server builds
drydock changes [OLD NEW]    changed packages, e.g. drydock changes 20261204 20261205
```

## Tests

```
python -m venv --system-site-packages .venv && .venv/bin/pip install pytest
.venv/bin/python -m pytest
```
