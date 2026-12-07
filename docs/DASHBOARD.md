# Dashboard example

A compact overview card plus a detailed subview, built with
[Mushroom](https://github.com/piitaya/lovelace-mushroom) cards (install it via
HACS → Frontend first).

## Entity IDs

Home Assistant builds the entity IDs from the device name and the entity names
in the language your system was set up in. The examples below assume a device
called `medela_pump` on an English system:

| Entity | ID used below |
|---|---|
| Session state | `sensor.medela_pump_session_state` |
| Pumping | `binary_sensor.medela_pump_pumping` |
| Session timer | `sensor.medela_pump_session_timer` |
| Phase | `sensor.medela_pump_phase` |
| Vacuum level | `sensor.medela_pump_vacuum_level` |
| Battery | `sensor.medela_pump_battery` |
| Charging | `binary_sensor.medela_pump_charging` |
| Connection | `sensor.medela_pump_connection` |
| Connect now | `button.medela_pump_connect_now` |

Check yours under **Settings → Devices & services → Medela Breast Pump → your
pump** and search and replace `medela_pump` in the YAML if they differ.

## Compact overview card

Shows whether the pump is running, the session time, battery and charging
state. Tapping it opens the detailed subview.

```yaml
type: custom:mushroom-template-card
primary: Breast pump
secondary: >-
  {% if is_state('binary_sensor.medela_pump_pumping', 'on') %}
    Pumping · {{ (states('sensor.medela_pump_session_timer') | int(0) / 60) | round(0) | int }} min
  {% else %}
    {{ states('sensor.medela_pump_session_state') | replace('_', ' ') | capitalize }}
  {% endif %}
  · {{ states('sensor.medela_pump_battery') }} %
icon: >-
  {{ 'mdi:pump' if is_state('binary_sensor.medela_pump_pumping', 'on') else 'mdi:pump-off' }}
icon_color: >-
  {% if is_state('binary_sensor.medela_pump_pumping', 'on') %}green
  {% elif states('sensor.medela_pump_battery') | int(100) < 20 %}red
  {% else %}grey{% endif %}
badge_icon: >-
  {{ 'mdi:battery-charging' if is_state('binary_sensor.medela_pump_charging', 'on') else '' }}
badge_color: amber
tap_action:
  action: navigate
  navigation_path: medela-pump
```

## Detailed subview

Add a new view to your dashboard, set its URL to `medela-pump`, enable
**Subview**, switch the editor to YAML and paste:

```yaml
title: Breast pump
path: medela-pump
subview: true
cards:
  - type: vertical-stack
    cards:
      - type: custom:mushroom-chips-card
        chips:
          - type: entity
            entity: sensor.medela_pump_battery
          - type: entity
            entity: sensor.medela_pump_connection
          - type: conditional
            conditions:
              - entity: binary_sensor.medela_pump_charging
                state: "on"
            chip:
              type: entity
              entity: binary_sensor.medela_pump_charging
      - type: custom:mushroom-entity-card
        entity: binary_sensor.medela_pump_pumping
        icon_color: green
      - type: horizontal-stack
        cards:
          - type: custom:mushroom-entity-card
            entity: sensor.medela_pump_session_state
          - type: custom:mushroom-entity-card
            entity: sensor.medela_pump_session_timer
      - type: horizontal-stack
        cards:
          - type: custom:mushroom-entity-card
            entity: sensor.medela_pump_phase
          - type: custom:mushroom-entity-card
            entity: sensor.medela_pump_vacuum_level
      - type: history-graph
        title: Last 24 hours
        hours_to_show: 24
        entities:
          - entity: binary_sensor.medela_pump_pumping
          - entity: sensor.medela_pump_battery
      - type: custom:mushroom-entity-card
        entity: button.medela_pump_connect_now
        tap_action:
          action: perform-action
          perform_action: button.press
          target:
            entity_id: button.medela_pump_connect_now
```

## Optional: where is the pump?

With [Bermuda BLE Trilateration](https://github.com/agittins/bermuda) and a
few Bluetooth proxies, Home Assistant can estimate which room the pump is in.
Bermuda creates its own device for the pump; add its area sensor to the chips
card, for example:

```yaml
          - type: entity
            entity: sensor.medela_pump_area
            icon: mdi:map-marker
```

The exact ID depends on the name Bermuda gives the device.
