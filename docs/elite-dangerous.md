# Elite Dangerous (Steam, Proton)

Profile: `config/elite_dangerous.yaml` (`duostick --config elite_dangerous`).

1. Start the Duostick service before the game. A device created after the game starts is not seen.
2. In Steam, open the game's Properties > Controller and disable Steam Input, so Steam does not wrap the virtual device.
3. In the game: Options > Controls. Choose **Duostick Virtual Joystick** for the flight controls and bind its axes and buttons. Elite stores bindings by device name, so keep `device_name` in `settings.yaml` unchanged.
4. If the game also lists two "T.16000M" devices, see [the hidraw section in troubleshooting.md](troubleshooting.md#the-physical-sticks-show-up-in-a-game-hidraw).

Elite keeps both hats apart, so both can stay mapped as hats.

Elite stores bindings by the virtual slot, not by the physical control. If you move a control to a different game axis or button in the profile, rebind it in Elite once.
