# AdsRentCyber

A prototype billboard marketplace for studying one question: **how do you make sure a public screen only shows
what was approved, even when the network, a player or a user account is hostile?**

Advertisers book days on a board and send a picture. The board owner approves it. The platform signs a playlist,
and the player beside the screen checks that signature, and every picture, before it shows anything.

## Run

Needs Python 3.12 or newer on Linux. The first start installs what it needs.

```bash
git clone https://github.com/Susandhamala/dooh.git && cd dooh
./start.sh            # portal + one paired screen
./start.sh lan        # all of it, plus a secret link for your other computers
./start.sh pi         # portal + a door on your Wi-Fi for Raspberry Pi screens
./start.sh portal     # portal only
./start.sh reset      # delete local data and start clean
```

- Portal: http://127.0.0.1:5050
- Screen: http://127.0.0.1:5100 (press F11 for full screen)

| Username | Password | Role |
|---|---|---|
| `susan` | `susan` | user |
| `user1` to `user5` | same as username | users; `user1`, `user2` and `user3` own boards |
| `dhamala` | `dhamala` | superadmin |

These passwords are public on purpose, so the pages only open on this computer. `./start.sh pi` opens a second address
(port 5051) for screens only: it answers signed requests from paired players and nothing else. `./start.sh lan` also opens the pages to browsers that
have used the secret link it prints. Use it only on a network you trust: the traffic is not encrypted.

**Raspberry Pi screens:** see [docs/RASPBERRY_PI.md](docs/RASPBERRY_PI.md).

## Five-minute demo

1. Sign in as `susan`, open **New Road Gate screen**, book today and upload a picture.
2. Sign in as `user1`, open **My boards**, open the request and approve it.
3. Under **My boards**, press **Pair a screen** for that board and run the command it gives. The ad appears.
4. Stop the portal (Ctrl+C) with the screen from step 3 still running: it keeps playing from its own verified copy.
5. Start the portal, sign in as `dhamala`, open **Security lab** and run all attacks. Then look at **Control room**
   and **Audit log**.

## API for other programs

Sign in, open **Developer** and make a key. The guide is at http://127.0.0.1:5050/developer/docs, and the OpenAPI file at
`/api/v1/openapi.json`.

```bash
export ARC_KEY="arc_..."
python3 examples/client.py boards
```

With `./start.sh lan`, other computers on your network reach the API at `http://LAPTOP:5050/api/v1` with a key. They don't
need the secret link.

## Tests and measurements

```bash
.venv/bin/pytest -q            # all tests
.venv/bin/python -m lab        # 21 attacks + timings, saved in docs/results/
```

## Where things are

| Path | What |
|---|---|
| `adsrent/` | The portal: pages (`web.py`), rules (`services.py`), keys, login and audit (`security.py`), player API (`device_api.py`), public API (`api.py`, `keys.py`, `openapi.json`) |
| `examples/client.py` | Sample program that uses the public API |
| `player/` | The screen player; `agent.py` holds every check it makes |
| `pi/` | Installer that turns a Raspberry Pi into a screen |
| `controls.py` | The list of security controls under study |
| `lab/` | One attack per control, and the runner |
| `tests/` | Portal, API, player and attack tests |
| `docs/DESIGN.md` | Architecture, threat model, controls and known limits |
| `docs/THESIS.md` | Thesis working draft: question, method, results, what is left to write |
