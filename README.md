# SolarEdge MeterProxy – Home Assistant app

Home Assistant app (formerly add-on) that brings any third-party PV inverter
into your **SolarEdge** energy balance. It emulates WattNode revenue meters on
the SolarEdge RS485 bus (Modbus RTU) and fills them with values from Home
Assistant sensors or MQTT.

```
HA sensors / MQTT ──► MeterProxy app ──► USB-RS485 adapter ──► SolarEdge RS485 (Modbus multi-device)
                          ▲
   MeterProxy integration (setup dialogs, status entities)
```

The project has two parts:

| Part | Repository | Installed via |
|---|---|---|
| **App** – RS485/Modbus, sources, fail-safe logic | this repository | *Settings → Apps* (app repository) |
| **Integration** – setup dialogs, status entities | [danisahni/ha-solaredge-meterproxy](https://github.com/danisahni/ha-solaredge-meterproxy) | Home Assistant Marketplace |

> **⚠️ Use at your own risk.** Once the emulated meter is configured on the
> inverter, the inverter depends on it – if it stops answering, the inverter
> goes to fault and stops the battery. Read
> [risks and limitations](https://github.com/danisahni/ha-solaredge-meterproxy#important-risks-and-limitations)
> before you start.

## Installation

1. [![Add repository][repo-badge]][repo-link] or *Settings → Apps → Install
   app → ⋮ → Repositories* → add
   `https://github.com/danisahni/ha-solaredge-meterproxy-app`.
2. Install **SolarEdge MeterProxy**, enable *Watchdog*, start it.
3. Install the integration – see
   [danisahni/ha-solaredge-meterproxy](https://github.com/danisahni/ha-solaredge-meterproxy#installation).

Full documentation (setup, inverter settings, fail-safe behaviour, MQTT
payload, troubleshooting): [DOCS.md](solaredge_meterproxy/DOCS.md) and the
[integration README](https://github.com/danisahni/ha-solaredge-meterproxy).

## Development

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pytest                      # incl. end-to-end over a pseudo-terminal
ruff check .
```

The end-to-end tests send real RTU traffic over pseudo-terminals and are
skipped on Windows. There, `sh scripts/test-linux.sh` (Git Bash, Docker) runs
the whole suite in a Linux container.

The app exposes a small token-protected HTTP API on port 8099 (internal
network only): `GET /api/health`, `/api/info`, `/api/config`, `/api/status`,
`PUT /api/config`.

Release: Home Assistant offers an update as soon as `main` has a new version
in `config.yaml`, and then pulls the ready-made image from ghcr.io – so the
image must exist first:

1. On a branch: bump the version in `solaredge_meterproxy/config.yaml` and
   `solaredge_meterproxy/app/semp/__init__.py` (a test checks they match), add a
   `CHANGELOG.md` entry, push.
2. Run the *Publish images* workflow on that branch (Actions → Publish images →
   Run workflow). The packages on ghcr.io must be public (once, in the package
   settings).
3. Merge into `main`, tag `vX.Y.Z`, create a GitHub release.

## Disclaimer

Not affiliated with, endorsed by or supported by SolarEdge or WattNode. All
product names are trademarks of their owners. Provided "as is", without
warranty of any kind (MIT license).

## License

MIT – see [LICENSE](LICENSE).

[repo-badge]: https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg
[repo-link]: https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fdanisahni%2Fha-solaredge-meterproxy-app
