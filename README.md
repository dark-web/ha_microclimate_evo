# Microclimate Evo for Home Assistant

A custom integration for Microclimate Evo reptile thermostats that connect to
Microclimate's Blynk cloud. Each thermostat is one device.

**Status: early.** It reads the thermostat, can change the 8 schedule setpoints of each heating
channel, and can switch the on/off channel. These writes have only been tested against a fake cloud.
It is not made or supported by Microclimate.

## Install

Needs Home Assistant 2026.3 or later. Tested on 2026.10.4 only.

1. In HACS, add `https://github.com/dark-web/ha_microclimate_evo` as a custom repository of type Integration, and install it.
2. Restart Home Assistant.
3. Go to **Settings > Devices & services > Add integration** and choose **Microclimate Evo**.
4. Enter a name, the model and the thermostat's Blynk token. Repeat for each thermostat.

Anyone who has the token can control the heating. Do not post it in an issue.

## Entities

| Entity | For | Writable |
|---|---|---|
| Temperature, current setpoint, power, ramp time, low and high alarm limits, mode, control, output type | each heating channel | no |
| Period 1 to 8 setpoint, with the period's time in the `time` attribute | each heating channel | yes, 5 to 40 °C |
| State, temperature, low and high alarm limits, mode, control, output type, on time, off time, periodic interval and duration | the on/off channel | no |
| Switch | the on/off channel | yes, in constant mode with fixed control |
| Cloud connection | the thermostat | no |
| Raw v*N* (disabled by default) | every Blynk pin | no |

- Entities are named after the channel names set in the Microclimate app when they are first added.
- The thermostat reaches a period's setpoint **at** the period's time. With a 120-minute ramp, a 09:00 period starts to ramp at 07:00.
- Period times are not the same on every thermostat. Check the `time` attribute before you copy a schedule to it.
- The setpoints are only available in Multi mode with heating or cooling control, and nothing is written in any other setup. In fixed control the same values are an output percentage, not a temperature.
- The output type shows as unknown for pulse, because its value has not been seen yet.
- Switching a channel to Multi in the app can put its times in order, so a period's number can change. Go by the `time` attribute.
- The switch is unavailable outside constant mode with fixed control, because the thermostat then decides the output itself. The switch shows what the channel is set to, and the state shows its actual output.
- The on and off times are only shown while the on/off channel is in day and night or periodic mode. In periodic mode they are the start and finish.
- The periodic interval is the value the Microclimate app shows, which it keeps in v55. The channel's own pin for it seems to be v115, and it is not known which one the thermostat uses.
- A setpoint is sent only if it differs and the thermostat is online. It is then read back from the cloud, which shows it was stored but not that the thermostat applied it.
- Setpoints are left out if the thermostat is set to °F.

The Evo Connected Pro is untested, and its humidity sensor only shows as a raw pin.

## Help identify the pins

On the thermostat's device page, choose **Download diagnostics**. The file lists every pin value.
The token is removed, but check the values for anything else private before you share the file.
