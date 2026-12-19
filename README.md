# Beszel Home Assistant Integration

Monitor Beszel systems, containers and network probes in Home Assistant.

Requires Beszel 0.18.0 or newer; see [hacs.json](hacs.json) for the minimum Home
Assistant version.

## Installation

Add this repository as a custom integration repository in HACS, download
**Beszel**, and restart Home Assistant.

For manual installation, copy `custom_components/beszel/` into your Home
Assistant `config/custom_components/` directory and restart.

## Configuration

Open **Settings → Devices & Services → Add Integration**, search for **Beszel**,
and enter your Beszel Hub URL, username (or email) and password.

To monitor more disks, configure the Beszel agent using the
[additional disks guide](https://beszel.dev/guide/additional-disks). Network
probe sensors need Beszel Hub and agents 0.20.0 or newer with
[Network Monitors](https://beszel.dev/guide/network-monitors) configured.

## Development

Install the
[shared Mise configuration](https://github.com/maxexcloo/dotfiles#shared-tools--tasks),
then run the checks from the repository root:

```sh
mise run check
```

## Licence

AGPL-3.0 - see [LICENSE](LICENSE).
