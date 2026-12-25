# Microclimate Evo for Home Assistant

A custom integration for Microclimate Evo reptile thermostats that connect to
Microclimate's Blynk cloud. Each thermostat is one device.

**Status: early.** It reads the thermostat, can change the 8 schedule periods and ramp time of each
heating channel, and can switch the on/off channel. Setpoint changes have worked on a real thermostat.
Changes to period times and ramp time have only been tested against a fake cloud.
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
| Temperature, current setpoint, power, low and high alarm limits, mode, control, output type | each heating channel | no |
| Period 1 to 8 setpoint, with the period's time in the `time` attribute | each heating channel | yes, 5 to 40 °C in steps of 0.5 |
| Period 1 to 8 time | each heating channel | yes, to the minute |
| Ramp time | each heating channel | yes, 0 to 180 minutes |
| State, temperature, low and high alarm limits, mode, control, output type, on time, off time, periodic interval and duration | the on/off channel | no |
| Switch | the on/off channel | yes, in constant or day and night mode with fixed control |
| Cloud connection | the thermostat | no |
| Last reported | the thermostat | no |
| Raw v*N* (disabled by default) | every Blynk pin | no |

- Entities are named after the channel names set in the Microclimate app when they are first added.
- The thermostat reaches a period's setpoint **at** the period's time. With a 120-minute ramp, a 09:00 period starts to ramp at 07:00.
- Period times are not the same on every thermostat. Check the `time` attribute before you copy a schedule to it.
- The setpoints, period times and ramp time are only available in Multi mode with heating or cooling control, and nothing is written in any other setup. In fixed control the setpoints are an output percentage, not a temperature.
- A period's time must stay between the times of the periods either side of it. To move several, start with the first if they move earlier, or the last if they move later. The **Set schedule** action does this for you.
- The 0 to 180 minute limit on the ramp time is this integration's. The thermostat's own range is not known.
- Switching a channel to Multi in the app can put its times in order, so a period's number can change. Go by the `time` attribute.
- The switch is unavailable in multi, periodic and seasonal mode, and in heating or cooling control. It has not been tested there.
- In day and night mode, the thermostat's own on and off times may switch the output again after you use the switch.
- The on and off times are only shown while the on/off channel is in day and night or periodic mode. In periodic mode they are the start and finish.
- The periodic interval is the value the Microclimate app shows, which it keeps in v55. The channel's own pin for it seems to be v115, and it is not known which one the thermostat uses.
- The thermostat works in steps of 0.5 °C, so other setpoints are rounded to the nearest step before they are sent.
- A value is sent only if it differs and the thermostat is online. It is then read back from the cloud, which shows it was stored but not that the thermostat applied it.
- Setpoints are left out if the thermostat is set to °F.

## Set a whole schedule

`microclimate_evo.set_schedule` sets all 8 periods of a heating channel, and the ramp time if you
give it. Choose the channel's **current setpoint** sensor. Put the times in quotes, in order.

```yaml
action: microclimate_evo.set_schedule
target:
  entity_id: sensor.rex_lamp_a_current_setpoint
data:
  ramp: 120
  periods:
    - {time: "00:00", temperature: 24}
    - {time: "03:00", temperature: 23}
    - {time: "06:00", temperature: 24}
    - {time: "09:00", temperature: 26}
    - {time: "12:00", temperature: 29}
    - {time: "15:00", temperature: 31}
    - {time: "18:00", temperature: 29}
    - {time: "21:00", temperature: 26}
```

Each value is sent and read back on its own, so it takes several seconds. If it fails part way, the
error says that the schedule may be part-changed.

## Polling

The thermostat is read every 30 seconds. To change this, choose **Configure** on the integration's
page and enter 15 to 300 seconds. Each reading is two requests, and Blynk
[counts requests](https://docs.blynk.io/en/message-usage) towards the quota of the account, which is
Microclimate's, so do not poll more often than you need.

## Know when a thermostat stops

Blynk keeps the last value of every pin, so a crashed thermostat's readings still look normal.
**Last reported** is when its clock was last seen to move, to the minute. If the cloud itself cannot
be reached, the entity is unavailable instead. How a crashed Evo behaves has not been seen, so this is
an inference from how its clock pin moves.

[![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fdark-web%2Fha_microclimate_evo%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fmicroclimate_evo%2Fevo_not_reporting.yaml)

This blueprint alerts you after 15 minutes of silence. If you give it the smart plug that powers the
Evo, it first turns the power off for 10 seconds, then tells you whether the Evo came back. It resets
at most once every 6 hours by default, because a reset interrupts the heating.

- It treats the plug as always on, and turns it on if it finds it off for 2 minutes. Disable the automation before you switch the plug off yourself.
- An outage that stops only the Evo's Wi-Fi looks the same as a crash.
- It is not a safety device. Use a separate over-temperature cut-out.

The Evo Connected Pro is untested, and its humidity sensor only shows as a raw pin.

## Schedule card

The integration includes a dashboard card that draws a heating channel's 8 periods and ramps across 24 hours.
It loads by itself, so there is nothing else to install. If the card is missing or lacks a setting described here after an
update, the browser is showing a saved copy: clear its cache for Home Assistant, or in the iPhone app use **Settings** >
**Reset frontend cache**.

<img src="docs/schedule-card.png" width="500" alt="The schedule card with one point being moved">

1. Edit a dashboard, add a card, open the **By card** tab and choose **Evo schedule**.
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
curve_entity: sensor.rex_climate_target_temperature # optional
temperature_entity: sensor.rex_lamp_a_temperature # optional
```

### Compare with a target curve and a probe

<img src="docs/schedule-card-compare.png" width="500" alt="The schedule card with a target curve and measured temperatures">

_The readings in this picture are simulated._

The card can draw two more lines on the same graph as the setpoints and ramps. Both are optional, and you choose the
sensors in the card's editor. Point at the graph, or tap it on a phone, to read all the values at that time.

**Temperature probe** (`temperature_entity`) draws the measured temperature so far today. Any temperature sensor will do.
A new card starts with the channel's own probe. The readings come from Home Assistant's history, so a sensor left out of
the recorder only has its present value. The line has a gap where the sensor was unavailable.

**Curve to compare with** (`curve_entity`) draws a target curve. It works with [Vivarium Climate](https://github.com/dark-web/ha_vivarium_climate)'s target temperature sensor, and with
any sensor that has a `curve_today` attribute: a list of `{time: "HH:MM", temperature: number}` in °C, in time order.
If an automation copies setpoints to the thermostat a day ahead, periods that have passed can already hold tomorrow's
values, so they may not match today's curve.

## Help identify the pins

On the thermostat's device page, choose **Download diagnostics**. The file lists every pin value.
The token is removed, but check the values for anything else private before you share the file.
