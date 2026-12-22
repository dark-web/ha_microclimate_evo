# Microclimate Evo for Home Assistant

A custom integration for Microclimate Evo reptile thermostats that connect to
Microclimate's Blynk cloud. Each thermostat is one device.

**Status: early. This version only reads.** It never changes a thermostat setting.
It is not made or supported by Microclimate.

## Install

Needs Home Assistant 2026.3 or later. Tested on 2026.10.4 only.

1. In HACS, add `https://github.com/dark-web/ha_microclimate_evo` as a custom repository of type Integration, and install it.
2. Restart Home Assistant.
3. Go to **Settings > Devices & services > Add integration** and choose **Microclimate Evo**.
4. Enter a name, the model and the thermostat's Blynk token. Repeat for each thermostat.

Anyone who has the token can control the heating. Do not post it in an issue.

## Entities

- **Cloud connection**: whether the thermostat is connected to the cloud.
- **Raw v*N***: the value of each Blynk pin, updated every 30 seconds. These are disabled by default and are for working out what each pin means.

## Help identify the pins

On the thermostat's device page, choose **Download diagnostics**. The file lists every pin value.
The token is removed, but check the values for anything else private before you share the file.
