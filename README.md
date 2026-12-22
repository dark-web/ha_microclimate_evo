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
| Switch | the on/off channel | yes, in constant or day and night mode with fixed control |
| Cloud connection | the thermostat | no |
| Raw v*N* (disabled by default) | every Blynk pin | no |

- Entities are named after the channel names set in the Microclimate app when they are first added.
- The thermostat reaches a period's setpoint **at** the period's time. With a 120-minute ramp, a 09:00 period starts to ramp at 07:00.
- Period times are not the same on every thermostat. Check the `time` attribute before you copy a schedule to it.
- The setpoints are only available in Multi mode with heating or cooling control, and nothing is written in any other setup. In fixed control the same values are an output percentage, not a temperature.
- Switching a channel to Multi in the app can put its times in order, so a period's number can change. Go by the `time` attribute.
- The switch is unavailable in multi, periodic and seasonal mode, and in heating or cooling control. It has not been tested there.
- In day and night mode, the thermostat's own on and off times may switch the output again after you use the switch.
- The on and off times are only shown while the on/off channel is in day and night or periodic mode. In periodic mode they are the start and finish.
- The periodic interval is the value the Microclimate app shows, which it keeps in v55. The channel's own pin for it seems to be v115, and it is not known which one the thermostat uses.
- A setpoint is sent only if it differs and the thermostat is online. It is then read back from the cloud, which shows it was stored but not that the thermostat applied it.
- Setpoints are left out if the thermostat is set to °F.

The Evo Connected Pro is untested, and its humidity sensor only shows as a raw pin.

## Schedule card

The integration includes a dashboard card that draws a heating channel's 8 periods and ramps across 24 hours.
It loads by itself, so there is nothing else to install. After an update, reload the page or reopen the app if the card is missing.

1. Edit a dashboard, choose **Add card** and search for **Evo schedule**.
2. Choose the channel's **current setpoint** sensor. Use one card for each heating channel.

Drag a point to change its time and temperature. To set exact values, or the ramp, tap a point and use the boxes below the graph.
Dragging moves in steps of 5 minutes and 0.5 °C.

- **Nothing is sent until you press Save to thermostat.** Until then, the grey line shows the schedule the thermostat has.
- A point can't pass the periods next to it, because the thermostat can put period times in order and move temperatures to other periods.
- Where two periods are closer together than the ramp, the line is dotted. What the thermostat does there is not known.
- The card is read-only, and says why, if the thermostat is offline or in °F, or if the channel isn't in Multi mode with heating or cooling control.
- An automation that writes setpoints will replace what you save here the next time it runs.
- The line for the current time uses Home Assistant's time zone and assumes the thermostat's clock agrees.

In YAML:

```yaml
type: custom:evo-schedule-card
entity: sensor.rex_lamp_a_current_setpoint
title: Rex # optional
```

## Help identify the pins

On the thermostat's device page, choose **Download diagnostics**. The file lists every pin value.
The token is removed, but check the values for anything else private before you share the file.
