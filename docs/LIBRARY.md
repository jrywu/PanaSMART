# pypanasmart

Control Taiwan Panasonic Smart App appliances (air conditioners and
dehumidifiers, with more device types through their TaiSEIA services):

- **On the LAN.** Each Panasonic Wi-Fi module (CZ-T006/T007, built-in
  PIOT-V2) answers TaiSEIA 101 frames over SOAP on TCP 57223 with no
  login. The library finds modules (ARP, a subnet scan, or IPs you give),
  reads every service in one frame, and writes commands with a read-back.
- **Through the Smart App cloud** (optional): device list and names, a
  fallback when the module can't be reached, and the hourly power log.
- **Energy meter.** A lifetime kWh total from the appliance's own counter,
  with the cloud log as a fallback; its state can be saved and restored.
- **Device info without hard-coded lists.** The module's REGISTER answer
  gives brand, model and every service with its range; the library builds
  the command list and the extra features (ECONAVI, nanoeX, filter alert,
  PM2.5, ...) from it.

It is the engine of the [PanaSMART](https://github.com/jrywu/PanaSMART)
Home Assistant integration and has no Home Assistant dependency.

## Install

```
pip install pypanasmart
```

## LAN only, no account

```python
import asyncio
from pypanasmart import PanaSmart

async def main():
    api = PanaSmart()
    appliances = await api.async_init_local_only(["192.168.21.0/24"])
    for a in appliances:
        await a.async_update()
        print(a.get_name(), a.get_model(), a.get_local_host(), a.get_status())
        for f in a.get_features():
            print("  ", f.key, f.platform, a.get_feature_value(f))

asyncio.run(main())
```

## With a Smart App account

```python
import aiohttp
from pypanasmart import PanaSmart, AuthError

async with aiohttp.ClientSession() as session:
    api = PanaSmart(token_path="/path/to/token.json")
    await api.async_login("user", "password", session)
    await api.async_setup_local(scan=True)      # use modules on the LAN first
    ac = api.get_appliance_by_name("LivingRoom")
    await ac.async_set_feature("econavi", True)
    await ac.async_update_energy()
    print(ac.get_energy_kwh(), ac.get_energy_source())
```

`set_cloud_control(False)` keeps status and control on the LAN even with
an account (the cloud then only lists devices).

## Safety

Reads are harmless. Writes change the appliance, exactly as the Smart App
or the remote would. The REGISTER, SERVICE LIST and read-all frames are
read-only.

## License

Apache-2.0. See LICENSE and NOTICE for the projects this work learned from.

## Disclaimer

Unofficial community library, not affiliated with or endorsed by Panasonic. Panasonic is a trademark of Panasonic Holdings Corporation and is named only to describe compatible appliances.
