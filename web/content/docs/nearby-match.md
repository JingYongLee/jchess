+++
title = "Nearby Match"
description = "Set up a Bluetooth game on supported Android and Linux devices."
weight = 90
+++

**Nearby Match** lets two nearby players play an over-the-board game over Bluetooth Low Energy without an internet connection.

## Supported platforms

- **Android** and **Linux** (Linux requires the optional `jchess-ble-bridge` BlueZ helper).
- **Windows, iOS, and macOS** Bluetooth Nearby Match is not currently supported.

## Hosting or joining a match

1. Enable Bluetooth (and Nearby Devices / Location permissions on Android if prompted).
2. One player opens **Play → Nearby Match → Host Challenge**, chooses Standard or Chess960 and a time control, and waits for the opponent.
3. The second player opens **Play → Nearby Match → Join Game**, selects the host from the nearby list, and starts playing.
4. Both devices synchronize moves, draw offers, resignations, and clock ticks over Bluetooth.
